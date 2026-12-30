"""File de tâches. Trois voies : « gpu » (une génération à la fois), « net » (téléchargements) et « pub » (publications et statistiques, jamais bloquées par un long téléchargement)."""
import json
import threading
import time
import traceback

from . import config, db


class Cancelled(Exception):
    pass


class UserError(Exception):
    """Erreur attendue, dont le message est montré tel quel."""


HANDLERS = {}
_wake = {"gpu": threading.Event(), "net": threading.Event(), "pub": threading.Event()}
_cancel: set[str] = set()
_started = False


def handler(kind, lane="gpu"):
    def deco(fn):
        HANDLERS[kind] = (fn, lane)
        return fn
    return deco


class Ctx:
    """Donné à chaque tâche pour publier sa progression et savoir si on l'arrête."""

    def __init__(self, job):
        self.job, self.id, self.project_id = job, job["id"], job["project_id"]
        self._last, self._lo, self._hi = 0.0, 0.0, 1.0

    def check(self):
        if self.id in _cancel:
            raise Cancelled()

    def span(self, lo, hi):
        """Les progress() suivants (0 à 1) sont ramenés dans [lo, hi]."""
        self._lo, self._hi = lo, hi

    def progress(self, frac, message=None):
        self.check()
        p = self._lo + (self._hi - self._lo) * max(0.0, min(1.0, frac))
        if message is None:
            if time.time() - self._last < 0.4:
                return
            db.run("UPDATE jobs SET progress=? WHERE id=?", p, self.id)
        else:
            db.run("UPDATE jobs SET progress=?, message=? WHERE id=?", p, message, self.id)
        self._last = time.time()


def submit(kind, project_id=None, **params) -> dict:
    _, lane = HANDLERS[kind]
    same = db.q("SELECT * FROM jobs WHERE kind=? AND project_id IS ? AND params=? AND status IN('queued','running')",
                kind, project_id, json.dumps(params))
    if same:
        return view(same[0])
    jid = db.new_id()
    db.run("INSERT INTO jobs(id,lane,kind,project_id,params,status,created,message) VALUES(?,?,?,?,?,?,?,?)",
           jid, lane, kind, project_id, json.dumps(params), "queued", time.time(), "En attente")
    _wake[lane].set()
    return get(jid)


def view(r):
    r["params"] = json.loads(r["params"] or "{}")
    return r


def get(jid):
    r = db.q("SELECT * FROM jobs WHERE id=?", jid)
    return view(r[0]) if r else None


def recent(limit=60):
    return [view(r) for r in db.q("SELECT * FROM jobs ORDER BY created DESC LIMIT ?", limit)]


def cancel(jid):
    j = get(jid)
    if not j:
        return
    if j["status"] == "queued":
        db.run("UPDATE jobs SET status='cancelled', finished=?, message='Annulée' WHERE id=?", time.time(), jid)
    elif j["status"] == "running":
        _cancel.add(jid)
        db.run("UPDATE jobs SET message='Arrêt en cours' WHERE id=?", jid)


def retry(jid):
    j = get(jid)
    return submit(j["kind"], j["project_id"], **j["params"]) if j else None


def busy_project(pid) -> bool:
    return bool(db.q("SELECT id FROM jobs WHERE project_id=? AND status IN('queued','running')", pid))


def execute(j):
    db.run("UPDATE jobs SET status='running', started=?, message='Démarrage' WHERE id=?", time.time(), j["id"])
    ctx = Ctx(j)
    try:
        HANDLERS[j["kind"]][0](ctx, **j["params"])
        ctx.check()
        db.run("UPDATE jobs SET status='done', progress=1, finished=? WHERE id=?", time.time(), j["id"])
    except Cancelled:
        db.run("UPDATE jobs SET status='cancelled', finished=?, message='Annulée' WHERE id=?", time.time(), j["id"])
    except Exception as e:
        expected = isinstance(e, UserError)
        if not expected:
            config.LOGS.mkdir(parents=True, exist_ok=True)
            with open(config.LOGS / "erreurs.log", "a", encoding="utf-8") as f:
                f.write(f"\n[{time.strftime('%F %T')}] {j['kind']} {j['id']}\n{traceback.format_exc()}")
        msg = str(e) if expected else f"{type(e).__name__} : {e}"
        db.run("UPDATE jobs SET status='failed', error=?, finished=?, message='Échec' WHERE id=?",
               msg[:2000], time.time(), j["id"])
    finally:
        _cancel.discard(j["id"])


def _loop(lane):
    while True:
        r = db.q("SELECT * FROM jobs WHERE lane=? AND status='queued' ORDER BY created LIMIT 1", lane)
        if not r:
            _wake[lane].wait(2)
            _wake[lane].clear()
            continue
        execute(view(r[0]))


def start():
    """Démarre les voies. Une tâche coupée par un arrêt brutal est marquée interrompue : la relancer
    reprend où elle en était, car chaque résultat déjà produit est réutilisé."""
    global _started
    if _started:
        return
    _started = True
    db.run("UPDATE jobs SET status='interrupted', message='Interrompue par la fermeture du logiciel', finished=? "
           "WHERE status='running'", time.time())
    for lane in _wake:
        threading.Thread(target=_loop, args=(lane,), daemon=True, name=f"voie-{lane}").start()

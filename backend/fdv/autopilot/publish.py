"""File de publication : calendrier, envoi, confirmation par la plateforme, nouveaux essais et statistiques.
Une vidéo n'est « publiée » que lorsque la plateforme l'a confirmé."""
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from .. import config, db, jobs
from ..jobs import UserError, handler
from . import accounts, checks, learn, notify, seo, store
from .platforms import ALL, Later, Reconnect, Refused

STATUS = {"a_valider": "À valider", "programmee": "Programmée", "envoi": "Envoi en cours", "traitement": "Vérification par la plateforme", "chez_plateforme": "Programmée chez YouTube", "a_finir": "À finir dans TikTok",
          "publiee": "Publiée", "privee": "Envoyée, pas publique", "echec": "Échec", "annulee": "Annulée"}
WAITING = ("a_valider", "programmee")
BUSY = ("programmee", "a_valider", "envoi", "traitement", "chez_plateforme", "a_finir", "publiee", "privee")
LATE = 3 * 3600            # au-delà, une publication manquée (PC éteint) attend le créneau suivant
TRIES = [120, 600, 1800, 7200, 6 * 3600]
AGES = [1, 3, 6, 12, 24, 36, 48, 72, 96, 168, 336, 720]


# --- calendrier ---
def taken(account, skip=None) -> list[float]:
    return [p["at"] or p["published"] for p in store.q(f"SELECT id, at, published FROM ap_posts WHERE account_id=? AND status IN({','.join('?' * len(BUSY))})", account, *BUSY) if p["id"] != skip and (p["at"] or p["published"])]


def slot(account, after=None, skip=None) -> tuple[float, str]:
    """Premier créneau libre : bonnes heures, jours permis, nombre par jour et écart minimal entre deux vidéos du même compte."""
    s = store.settings()
    hours, why = learn.hours(account)
    used, start = taken(account, skip), max(after or 0, time.time() + 1200)
    day = datetime.fromtimestamp(start).replace(hour=0, minute=0, second=0, microsecond=0)
    for k in range(60):
        d = day + timedelta(days=k)
        if d.weekday() not in s["days"]:
            continue
        same = [t for t in used if datetime.fromtimestamp(t).date() == d.date()]
        if len(same) >= max(1, s["per_day"]):
            continue
        for h in hours:
            t = (d + timedelta(hours=h)).timestamp()
            if t >= start and all(abs(t - u) >= s["gap"] * 3600 for u in used):
                return t, why
    return start, "aucun créneau libre dans les 60 jours : première heure possible"


def conflicts(account, at, skip=None) -> str:
    gap = store.settings()["gap"]
    near = [t for t in taken(account, skip) if abs(t - at) < gap * 3600]
    return f"Une autre vidéo est prévue sur ce compte à {datetime.fromtimestamp(min(near, key=lambda t: abs(t - at))):%H h %M}, à moins de {gap} h." if near else ""


# --- création ---
def prepare(pid, targets, *, approve=False, at=None, now=False) -> list[dict]:
    """Une publication par compte, avec le texte de sa plateforme. Rien ne part ici."""
    v = store.get("videos", pid)
    if not v or not v["seo"]:
        raise UserError("Prépare d'abord les textes de cette vidéo.")
    c = checks.run(pid)
    if not c["ok"]:
        store.edit("videos", pid, checks=c)
        raise UserError("Cette vidéo a un défaut à corriger avant : " + next(x["text"] for x in c["rows"] if x["level"] == "defaut"))
    out = []
    for aid in targets:
        a = store.get("accounts", aid)
        if not a or a["state"] == "deconnecte":
            raise UserError("Ce compte n'est plus connecté.")
        if store.one(f"SELECT id FROM ap_posts WHERE project_id=? AND account_id=? AND status IN({','.join('?' * len(BUSY))})", pid, aid, *BUSY):
            continue          # jamais deux fois la même vidéo sur le même compte
        bad = [x for x in checks.fits(a["platform"], c) if x["level"] == "defaut"]
        if bad:
            store.remember("operation", f"{a['name']} : vidéo non proposée", bad[0]["text"], account=aid, project=pid)
            if len(targets) == 1:
                raise UserError(bad[0]["text"])
            continue
        when, why = (time.time(), "tout de suite") if now else (at, "choisi par toi") if at else slot(aid)
        t = seo.for_platform(v["seo"], a["platform"])
        thumb = v["thumb"] or ""
        fid = db.new_id()
        store.add("posts", id=fid, project_id=pid, account_id=aid, platform=a["platform"], status="programmee" if approve else "a_valider", at=when, title=t["title"], text=t["text"], hashtags=t["hashtags"], thumb=thumb, file=c["file"],
                  progress={}, options={"seconds": c["seconds"], "tall": c["tall"], "why": why, "cover_ms": (v["checks"] or {}).get("cover_ms", 0), "origin": v["origin"]}, created=time.time())
        out.append(store.get("posts", fid))
    return out


def rewrite(pid):
    """Les textes changés dans la préparation suivent dans les publications encore à valider. Celles déjà validées ne bougent pas."""
    v = store.get("videos", pid)
    for p in store.q("SELECT id, platform FROM ap_posts WHERE project_id=? AND status='a_valider'", pid):
        store.edit("posts", p["id"], **seo.for_platform(v["seo"], p["platform"]))


def approve(post_id):
    p = need(post_id)
    if p["status"] != "a_valider":
        raise UserError("Cette publication n'attend plus de validation.")
    at = p["at"]
    if not at or at < time.time() - 60:
        at = slot(p["account_id"], skip=post_id)[0]
    store.edit("posts", post_id, status="programmee", at=at)
    store.remember("operation", f"Validée : {p['title']}", account=p["account_id"], project=p["project_id"])


def need(post_id) -> dict:
    p = store.get("posts", post_id)
    if not p:
        raise UserError("Cette publication n'existe plus.")
    return p


def change(post_id, b):
    p = need(post_id)
    if p["status"] not in (*WAITING, "echec"):
        raise UserError("Trop tard pour modifier : l'envoi a commencé.")
    lim, v = ALL[p["platform"]].limits, {}
    if "title" in b:
        v["title"] = str(b["title"]).strip()[:lim["title"] or 200]
    if "text" in b:
        v["text"] = str(b["text"]).strip()[:lim["text"]]
    if "hashtags" in b:
        v["hashtags"] = list(dict.fromkeys(t for t in (seo.tag(str(x)) for x in b["hashtags"]) if t))[:30]
    if "at" in b:
        if float(b["at"]) < time.time() - 60:
            raise UserError("Cette heure est déjà passée.")
        v["at"] = float(b["at"])
        v["options"] = {**(p["options"] or {}), "why": "choisi par toi"}
    if "visibility" in b:
        if b["visibility"] not in ("public", "unlisted", "private", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"):
            raise UserError("Visibilité inconnue.")
        v["options"] = {**(v.get("options") or p["options"] or {}), "visibility": b["visibility"]}
    if v:
        store.edit("posts", post_id, **v)
    return conflicts(p["account_id"], v["at"], post_id) if "at" in v else ""


def cancel(post_id):
    p = need(post_id)
    if p["status"] in ("envoi", "traitement"):
        for j in db.q("SELECT id, params FROM jobs WHERE kind='ap_publish' AND status IN('queued','running')"):
            if post_id in j["params"]:
                jobs.cancel(j["id"])
        if p["status"] == "traitement":
            raise UserError("La plateforme a déjà reçu la vidéo. Retire-la depuis son application.")
    elif p["status"] == "chez_plateforme":
        try:
            ALL[p["platform"]].cancel(store.get("accounts", p["account_id"]), p)
        except (Later, Reconnect, Refused) as e:
            raise UserError(f"YouTube n'a pas confirmé l'annulation : {e}")
    elif p["status"] not in (*WAITING, "echec"):
        raise UserError("Cette publication est déjà en ligne ou terminée.")
    store.edit("posts", post_id, status="annulee", error="")
    store.remember("operation", f"Annulée : {p['title']}", account=p["account_id"], project=p["project_id"])


def again(post_id):
    p = need(post_id)
    if p["status"] not in ("echec", "annulee"):
        raise UserError("Seule une publication en échec ou annulée peut être relancée.")
    if p["error"].startswith("YouTube a refusé") or p["platform"] == "tiktok":
        store.edit("posts", post_id, external=None, progress={})
    store.edit("posts", post_id, status="programmee", at=max(p["at"] or 0, time.time()), tries=0, next_try=0, error="")


# --- envoi ---
@handler("ap_publish", lane="pub")
def job_publish(ctx, post):
    p = store.get("posts", post)
    if not p or p["status"] not in ("programmee", "envoi"):
        return
    a, pf = store.get("accounts", p["account_id"]), ALL[p["platform"]]
    if not Path(p["file"]).exists():
        return fail(p, "Le fichier de la vidéo a été déplacé ou supprimé.")
    ctx.progress(.02, f"{pf.name} : envoi")
    store.edit("posts", post, status="envoi", error="")

    def keep(fraction=None, **v):
        if v:
            store.edit("posts", post, **v)
        ctx.check()
        if fraction is not None:
            ctx.progress(.05 + .9 * fraction)
    o = p["options"] or {}
    work = {**p, "seconds": o.get("seconds"), "tall": o.get("tall"), "thumb": thumb_file(p)}
    try:
        r = pf.publish(a, work, keep)
        store.edit("posts", post, status=r["status"], error=r.get("error", ""), tries=0, next_try=time.time() + 20)
        ctx.progress(1, f"{pf.name} : reçue, en attente de confirmation")
    except Later as e:
        again_later(p, str(e), e.wait)
    except Reconnect as e:
        accounts.lost(a, str(e))
        store.edit("posts", post, status="programmee", error=str(e), next_try=time.time() + 1800)
    except Refused as e:
        fail(p, str(e))
    except (KeyError, ValueError, IndexError, TypeError) as e:
        fail(p, f"Réponse inattendue de {pf.name} ({type(e).__name__} : {e})")
    except jobs.Cancelled:
        if store.get("posts", post)["status"] == "envoi":
            store.edit("posts", post, status="programmee")
        raise


def thumb_file(p) -> str:
    f = config.PROJECTS / p["project_id"] / p["thumb"] if p["thumb"] else None
    return str(f) if f and f.exists() else ""


def again_later(p, why, wait=0):
    n = p["tries"] + 1
    if n > len(TRIES) + 3:
        return fail(p, why + f". {n} essais sans succès.")
    store.edit("posts", p["id"], status="programmee", tries=n, next_try=time.time() + (wait or TRIES[min(n, len(TRIES)) - 1]), error=why)


def fail(p, why):
    store.edit("posts", p["id"], status="echec", error=why[:500])
    store.remember("operation", f"Échec : {p['title']}", why, account=p["account_id"], project=p["project_id"])
    notify.send("erreur", f"{ALL[p['platform']].name} : publication impossible", f"{p['title']}. {why}", "#pilote/publications")


@handler("ap_check", lane="pub")
def job_check(ctx):
    """Demande à chaque plateforme où en sont les vidéos envoyées."""
    todo = store.q("SELECT * FROM ap_posts WHERE status IN('traitement','chez_plateforme','a_finir','privee') AND next_try<=? ORDER BY next_try LIMIT 20", time.time())
    for k, p in enumerate(todo):
        ctx.progress(k / len(todo), "Confirmation des publications")
        a, now = store.get("accounts", p["account_id"]), time.time()
        if not a or a["state"] != "ok":
            store.edit("posts", p["id"], next_try=now + 1800)
            continue
        try:
            r = ALL[p["platform"]].check(a, p)
        except Reconnect as e:
            accounts.lost(a, str(e))
            continue
        except (Later, Refused, KeyError, ValueError, IndexError, TypeError) as e:
            store.edit("posts", p["id"], next_try=now + 300, error=str(e)[:300])
            continue
        sent = now - (p["at"] or p["created"])
        wait = {"traitement": 30 if sent < 900 else 600, "chez_plateforme": max(120, min(3600, (p["at"] or now) - now + 60)), "a_finir": 300 if sent < 7200 else 3600, "privee": 6 * 3600}.get(r["status"], 0)
        v = {k: r[k] for k in ("url", "external") if r.get(k)}
        if r["status"] == "publiee":
            store.edit("posts", p["id"], status="publiee", error="", published=p["at"] if p["status"] == "chez_plateforme" and p["at"] else now, stats_at=0, **v)
            store.remember("operation", f"Publiée : {p['title']}", f"{ALL[p['platform']].name} l'a confirmé.", account=a["id"], project=p["project_id"])
            notify.send("info", f"Publiée sur {ALL[p['platform']].name}", p["title"], "#pilote/publications")
        elif r["status"] == "echec":
            fail(p, r["error"])
        elif r["status"] in ("a_finir", "privee") and sent > 8 * 86400:
            store.edit("posts", p["id"], next_try=now + 30 * 86400, **v)          # abandonné dans les brouillons : on cesse de demander
        else:
            if r["status"] == "a_finir" and p["status"] != "a_finir":
                notify.send("attention", "Termine ta vidéo dans TikTok", f"« {p['title']} » attend dans ta boîte de réception TikTok. Le texte est prêt à copier.", "#pilote/publications")
            if r["status"] == "traitement" and sent > 86400:
                fail(p, f"{ALL[p['platform']].name} n'a rien confirmé en 24 heures. Regarde dans son application avant de relancer.")
                continue
            store.edit("posts", p["id"], status=r["status"], error=r.get("error", ""), next_try=now + wait, **v)


# --- statistiques ---
def due(now=None) -> list[dict]:
    """Relevés fréquents au début, puis de plus en plus espacés."""
    now, out = now or time.time(), []
    for p in store.q("SELECT p.* FROM ap_posts p JOIN ap_accounts a ON a.id=p.account_id WHERE p.status='publiee' AND p.external IS NOT NULL AND a.state='ok' AND p.published>?", now - 45 * 86400):
        age, last = (now - p["published"]) / 3600, ((p["stats_at"] or 0) - p["published"]) / 3600
        if any(last < h <= age for h in AGES):
            out.append(p)
    return out


@handler("ap_stats", lane="pub")
def job_stats(ctx, post=None):
    rows = [store.get("posts", post)] if post else due()
    for k, p in enumerate(rows):
        ctx.progress(k / len(rows), f"Statistiques {k + 1} sur {len(rows)}")
        a, now = store.get("accounts", p["account_id"]), time.time()
        try:
            s = ALL[p["platform"]].stats(a, p)
        except Reconnect as e:
            accounts.lost(a, str(e))
            continue
        except Refused as e:
            store.edit("posts", p["id"], stats_at=now, error=str(e)[:300])
            continue
        except (Later, KeyError, ValueError, TypeError) as e:
            store.edit("posts", p["id"], error=f"Statistiques : {e}"[:300])
            continue
        secs = (p["options"] or {}).get("seconds")
        if s.get("completion") is None and s.get("watch") and secs:
            s["completion"] = min(1, s["watch"] / secs)
        main = ("views", "likes", "comments", "shares", "saves", "watch", "completion", "followers")
        store.add("stats", post_id=p["id"], at=now, age=now - p["published"], **{m: s.get(m) for m in main}, raw={k: v for k, v in s.items() if k not in main} or None)
        store.edit("posts", p["id"], stats_at=now, error="")
        try:
            for c in ALL[p["platform"]].comments(a, p):
                store.run("INSERT INTO ap_comments VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET likes=excluded.likes", f"{p['platform']}:{c['id']}", p["id"], c["text"], c["likes"], now)
        except (Later, Reconnect, Refused, KeyError, ValueError):
            pass
    for a in store.q("SELECT * FROM ap_accounts WHERE state='ok' AND checked<?", time.time() - 12 * 3600):
        ctx.check()
        accounts.check(a)
    learn.review()


def tick(now=None):
    """Appelée toutes les vingt secondes, Autopilot en marche ou non : ce qui a été programmé part à l'heure."""
    now = now or time.time()
    for p in store.q("SELECT * FROM ap_posts WHERE status='envoi'"):          # coupé en plein envoi par un arrêt du PC
        if not db.q("SELECT id FROM jobs WHERE kind='ap_publish' AND status IN('queued','running') AND params LIKE ?", f"%{p['id']}%"):
            store.edit("posts", p["id"], status="programmee", next_try=0)
    for p in store.q("SELECT p.*, a.state AS astate, a.options AS aopt FROM ap_posts p JOIN ap_accounts a ON a.id=p.account_id WHERE p.status='programmee' AND p.next_try<=?", now):
        if p["astate"] != "ok":
            continue
        o = {**json.loads(p["aopt"] or "{}"), **(p["options"] or {})}
        early = p["platform"] == "youtube" and o.get("platform_clock", True) and o.get("visibility", "public") == "public" and p["at"] > now + 960
        if p["at"] < now - LATE and not p["tries"] and not p["progress"]:
            at, _ = slot(p["account_id"], now, p["id"])
            store.edit("posts", p["id"], at=at)
            store.remember("operation", f"Reprogrammée : {p['title']}", f"Le logiciel était fermé à l'heure prévue. Nouvelle heure : {datetime.fromtimestamp(at):%d/%m à %H h %M}.", account=p["account_id"], project=p["project_id"])
        elif early or p["at"] <= now:
            jobs.submit("ap_publish", p["project_id"], post=p["id"])
    if store.one("SELECT id FROM ap_posts WHERE status IN('traitement','chez_plateforme','a_finir','privee') AND next_try<=?", now):
        jobs.submit("ap_check")
    if due(now) or store.one("SELECT id FROM ap_accounts WHERE state='ok' AND checked<?", now - 12 * 3600):
        jobs.submit("ap_stats")

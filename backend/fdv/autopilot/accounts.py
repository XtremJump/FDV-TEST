"""Comptes connectés : clés de l'application, autorisation dans le navigateur de l'utilisateur, état et déconnexion."""
import secrets
import time

from .. import db
from ..jobs import UserError
from . import notify, secret, store
from .platforms import ALL, Later, Reconnect, Refused

_waiting = {}          # state → demande en cours, valable dix minutes


def family(pid) -> str:
    return "meta" if pid in ("facebook", "instagram") else pid


def platform(pid):
    if pid not in ALL:
        raise UserError("Plateforme inconnue.")
    return ALL[pid]


def save_keys(pid, keys):
    p = platform(pid)
    got = {k: str(keys.get(k, "")).strip() for k, _, _ in p.keys}
    if not all(got.values()):
        raise UserError("Remplis toutes les cases.")
    secret.put(f"app:{family(pid)}", **got)


def start(pid, root) -> str:
    """Adresse à ouvrir dans le navigateur habituel : la connexion se fait chez la plateforme, le logiciel ne voit jamais le mot de passe."""
    p = platform(pid)
    if p.login != "navigateur":
        raise UserError("Cette plateforme se connecte avec un jeton.")
    if not p.configured():
        raise UserError("Enregistre d'abord les clés de ton application.")
    for k in [k for k, v in _waiting.items() if v["at"] < time.time() - 600]:
        _waiting.pop(k)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(72)[:96]
    back = f"{root}/connexion/{pid}/"
    _waiting[state] = {"platform": pid, "verifier": verifier, "back": back, "at": time.time()}
    return p.auth_url(back, state, verifier)


def finish(pid, state, code) -> list[dict]:
    w = _waiting.pop(state or "", None)
    if not w or w["platform"] != pid or w["at"] < time.time() - 600:
        raise UserError("Cette connexion a expiré ou ne vient pas du logiciel. Recommence depuis la page Comptes connectés.")
    return keep([{**a, "platform": pid} for a in talk(ALL[pid].exchange, code, w["back"], w["verifier"])])


def link(pid, token) -> list[dict]:
    p = platform(pid)
    if not p.configured():
        raise UserError("Enregistre d'abord l'ID et la clé secrète.")
    return keep(talk(p.link, token.strip()))


def talk(fn, *a):
    try:
        return fn(*a)
    except (Later, Reconnect, Refused) as e:
        raise UserError(str(e))
    except (KeyError, ValueError, IndexError) as e:
        raise UserError(f"Réponse inattendue de la plateforme ({type(e).__name__}).")


def keep(found) -> list[dict]:
    out = []
    for a in found:
        old = store.one("SELECT * FROM ap_accounts WHERE platform=? AND external=?", a["platform"], a["external"])
        aid = old["id"] if old else db.new_id()
        secret.put(aid, **a["tokens"])
        pic = a["picture"] if str(a["picture"]).startswith("https://") else ""
        if old:
            store.edit("accounts", aid, name=a["name"], picture=pic, state="ok", error="", checked=time.time())
        else:
            store.add("accounts", id=aid, platform=a["platform"], external=a["external"], name=a["name"], picture=pic, state="ok", options=a["options"], created=time.time(), checked=time.time())
            store.save_settings({"accounts": store.settings()["accounts"] + [aid]})
        store.remember("operation", f"{ALL[a['platform']].name} : {a['name']} connecté", account=aid)
        out.append(store.get("accounts", aid))
    for a in out:
        check(a)
    return out


def check(a) -> dict:
    """Vérifie l'autorisation pour de vrai, et relève le nombre d'abonnés du jour."""
    try:
        p = ALL[a["platform"]].profile(a)
        store.edit("accounts", a["id"], name=p.get("name") or a["name"], state="ok", error="", checked=time.time())
        if p.get("followers") is not None:
            store.run("INSERT INTO ap_audience VALUES(?,?,?) ON CONFLICT(account_id,day) DO UPDATE SET followers=excluded.followers", a["id"], time.strftime("%Y-%m-%d"), p["followers"])
    except Reconnect as e:
        lost(a, str(e))
    except (Later, Refused, KeyError, IndexError, ValueError) as e:
        store.edit("accounts", a["id"], error=str(e)[:300], checked=time.time())
    return store.get("accounts", a["id"])


def lost(a, why):
    store.edit("accounts", a["id"], state="a_reconnecter", error=why[:300], checked=time.time())
    notify.send("attention", f"{ALL[a['platform']].name} : reconnecte {a['name']}", why, "#pilote/comptes")


def drop(aid):
    a = store.get("accounts", aid)
    if not a:
        raise UserError("Ce compte n'existe plus.")
    if a["platform"] in ("youtube", "tiktok") and store.one("SELECT count(*) n FROM ap_accounts WHERE platform=?", a["platform"])["n"] == 1:
        ALL[a["platform"]].revoke(a)
    secret.drop(aid)
    # L'historique et les apprentissages de ce compte restent : ils servent s'il est reconnecté.
    store.edit("accounts", aid, state="deconnecte", error="")
    store.save_settings({"accounts": [x for x in store.settings()["accounts"] if x != aid]})
    store.run("UPDATE ap_posts SET status='annulee', error='Compte déconnecté' WHERE account_id=? AND status IN('a_valider','programmee')", aid)
    store.remember("operation", f"{ALL[a['platform']].name} : {a['name']} déconnecté", account=aid)


def live() -> list[dict]:
    return store.q("SELECT * FROM ap_accounts WHERE state!='deconnecte' ORDER BY platform, name")

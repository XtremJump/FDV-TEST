"""Apprentissage. Chaque vidéo publiée est comparée aux autres du même compte, au même âge. Les réglages qui réussissent reviennent plus souvent, les autres
sont encore essayés de temps en temps. Peu de données donne peu de certitude : c'est calculé, et dit. Une moyenne plus haute n'est jamais présentée comme une cause."""
import math
import random
import statistics
import time
from datetime import datetime

from .. import db
from ..engines import script, subtitles
from . import store

THEMES = {"espace": "Espace et astronomie", "histoire": "Événements historiques", "mystere": "Mystères", "science": "Découvertes scientifiques", "technologie": "Technologies",
          "insolite": "Faits insolites", "nature": "Animaux et nature", "actualite": "Actualités", "perso": "Tes propres thèmes"}
HOOKS = {"question": ("Question", "une question précise que le spectateur ne peut pas s'empêcher de vouloir résoudre"),
         "chiffre": ("Chiffre fort", "le chiffre le plus frappant du sujet, dit tout de suite et rendu concret"),
         "paradoxe": ("Paradoxe", "deux faits qui semblent se contredire"),
         "scene": ("En pleine action", "le moment le plus intense, au présent, sans aucune introduction"),
         "idee_recue": ("Idée reçue", "ce que presque tout le monde croit, et qui est faux")}
THUMBS = {"impact": "Texte géant", "bandeau": "Bandeau de couleur", "image": "Image seule"}
DIMS = {"theme": "Thème", "hook": "Accroche", "type": "Style narratif", "duration": "Durée", "format": "Format", "voice": "Voix", "style": "Style visuel", "subtitles": "Sous-titres",
        "thumb": "Miniature", "series": "Série", "hour": "Heure", "weekday": "Jour"}
DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
START_HOURS = [12, 18, 20]
GOALS = {"abonnes": {"views": .25, "completion": .2, "talk": .2, "follow": .35}, "vues": {"views": .55, "completion": .25, "talk": .1, "follow": .1}, "echanges": {"views": .2, "completion": .2, "talk": .45, "follow": .15}}
MATURE = 36 * 3600          # avant, les chiffres bougent trop pour être comparés
PRIOR = 4                   # il faut environ quatre vidéos pour peser autant que l'absence d'avis


def label(dim, v) -> str:
    from ..engines.voice import voices
    if dim == "theme":
        return THEMES.get(v, v)
    if dim == "hook":
        return HOOKS.get(v, (v,))[0]
    if dim == "type":
        return script.TYPES.get(v, (v,))[0]
    if dim == "style":
        return script.STYLES.get(v, (v,))[0]
    if dim == "subtitles":
        return subtitles.STYLES.get(v, v)
    if dim == "thumb":
        return THUMBS.get(v, v)
    if dim == "duration":
        return f"{v} s"
    if dim == "hour":
        return f"{v} h"
    if dim == "weekday":
        return DAYS[int(v)]
    if dim == "series":
        return "Épisode d'une série" if str(v) in ("True", "1", "oui") else "Vidéo seule"
    if dim == "voice":
        return next((x["name"] for x in voices.listing() if x["id"] == v), str(v))
    return str(v)


def snapshot(rows) -> dict | None:
    """Le relevé le plus proche de 72 heures : comparer une vidéo d'un jour à une vidéo d'un mois n'apprendrait rien."""
    ok = [r for r in rows if MATURE <= r["age"] <= 9 * 86400 and r["views"] is not None]
    return min(ok, key=lambda r: abs(r["age"] - 72 * 3600)) if ok else None


def rates(s) -> dict:
    v = max(s["views"] or 0, 30)
    talk = [(s["comments"], 3), (s["shares"], 3), (s["saves"], 2), (s["likes"], 1)]
    known = [(x, w) for x, w in talk if x is not None]
    return {"views": math.log2((s["views"] or 0) + 10), "completion": s["completion"], "talk": math.log2(1 + 1000 * sum(x * w for x, w in known) / v) if known else None,
            "follow": math.log2(1 + 1000 * max(0, s["followers"]) / v) if s["followers"] is not None else None}


SPREAD = {"views": 3, "completion": .3, "talk": 3, "follow": 3}        # écart qui vaut une note pleine


def results(account=None) -> list[dict]:
    """Une ligne par publication assez ancienne : ses réglages, ses chiffres et sa note entre -1 et 1 par rapport au compte."""
    posts = store.q("SELECT p.*, v.features, v.test_id, v.score AS vscore FROM ap_posts p JOIN ap_videos v ON v.project_id=p.project_id WHERE p.status='publiee' AND p.published IS NOT NULL"
                    + (" AND p.account_id=?" if account else "") + " ORDER BY p.published", *([account] if account else []))
    stats = {}
    for r in store.q("SELECT * FROM ap_stats"):
        stats.setdefault(r["post_id"], []).append(r)
    out = []
    for p in posts:
        s = snapshot(stats.get(p["id"], []))
        if s:
            d = datetime.fromtimestamp(p["published"])
            out.append({"post": p["id"], "account": p["account_id"], "project": p["project_id"], "title": p["title"], "at": p["published"], "test": p["test_id"], "score": (p["vscore"] or {}).get("total"),
                        "tags": p["hashtags"] or [], "features": {**(p["features"] or {}), "hour": d.hour, "weekday": d.weekday()}, "stats": s, "rates": rates(s)})
    goal = GOALS[store.settings()["goal"]]
    for acc in {r["account"] for r in out}:
        mine = [r for r in out if r["account"] == acc]
        for r in mine:
            others = [o for o in mine if o is not r]
            parts = {}
            for k, w in goal.items():
                base = [o["rates"][k] for o in others if o["rates"][k] is not None]
                if r["rates"][k] is not None and len(base) >= 3:
                    parts[k] = (max(-1, min(1, (r["rates"][k] - statistics.median(base)) / SPREAD[k])), w)
            r["note"] = sum(x * w for x, w in parts.values()) / sum(w for _, w in parts.values()) if parts else None
            r["parts"] = {k: round(x, 2) for k, (x, _) in parts.items()}
    return out


def beliefs(rows, dim) -> dict:
    """Ce que l'on sait de chaque réglage : moyenne ramenée vers zéro tant qu'il y a peu de vidéos, et incertitude."""
    got = {}
    for r in rows:
        v = r["features"].get(dim)
        if v is not None and r["note"] is not None:
            got.setdefault(v, []).append(r["note"])
    out = {}
    for v, x in got.items():
        n = len(x)
        mean = sum(x) / (n + PRIOR)
        var = (statistics.pvariance(x) * n + .12 * PRIOR) / (n + PRIOR)
        sd = math.sqrt(var / (n + 1))
        out[v] = {"n": n, "mean": round(mean, 3), "sd": round(sd, 3), "raw": round(sum(x) / n, 3), "level": "insuffisant" if n < 3 else "tendance" if n >= 8 and abs(mean) > 1.64 * sd else "indice"}
    return out


def choose(dim, options, rows, explore=.3):
    """Tirage de Thompson : chaque réglage tire une note au hasard dans ce qu'on sait de lui. Un réglage inconnu a une grande incertitude, donc sa chance."""
    options = list(dict.fromkeys(options))
    if len(options) == 1:
        return options[0], "seul choix permis par tes réglages"
    b = beliefs(rows, dim)
    wide = .5 + explore
    draw = lambda v: random.gauss(b[v]["mean"], b[v]["sd"] * (.6 + 2 * explore)) if v in b else random.gauss(0, .35 * wide)
    best = max(options, key=draw)
    x = b.get(best)
    if not x:
        return best, "pas encore essayé" if b else "point de départ, aucune donnée"
    if x["n"] < 3:
        return best, f"à confirmer, {x['n']} vidéo(s) seulement"
    top = max((v for v in options if v in b), key=lambda v: b[v]["mean"])
    return best, (f"meilleur résultat moyen sur {x['n']} vidéos" if best == top else f"nouvel essai pour comparer, {x['n']} vidéos déjà vues") + (" (indice, pas une preuve)" if x["level"] != "tendance" else "")


def hours(account, rows=None) -> tuple[list[int], str]:
    """Meilleures heures constatées sur ce compte. Sans assez de publications, des heures de départ, annoncées comme telles."""
    s = store.settings()
    if s["hours"]:
        return sorted(s["hours"]), "heures choisies par toi"
    b = beliefs(rows if rows is not None else results(account), "hour")
    known = {h: x for h, x in b.items() if x["n"] >= 3}
    if sum(x["n"] for x in b.values()) < 9 or len(known) < 2:
        return START_HOURS, f"heures de départ, pas encore assez de publications pour savoir ({sum(x['n'] for x in b.values())} sur 9)"
    good = sorted(known, key=lambda h: -known[h]["mean"])[:2]
    fresh = [h for h in range(9, 22) if h not in b]
    return sorted(good + ([random.choice(fresh)] if fresh and random.random() < s["explore"] else [])), f"heures les mieux placées sur {sum(x['n'] for x in b.values())} publications"


# --- essais comparés ---
def test_open() -> dict | None:
    return store.one("SELECT * FROM ap_tests WHERE status='en_cours' ORDER BY created LIMIT 1")


def test_start(options, why="") -> dict | None:
    """Un seul essai à la fois, sur un seul réglage : sinon on ne saurait pas lequel a joué."""
    if test_open():
        return None
    done = [t["dimension"] for t in store.q("SELECT dimension FROM ap_tests ORDER BY created DESC LIMIT 4")]
    can = [d for d in ("hook", "duration", "thumb", "type", "subtitles") if len(options.get(d, [])) >= 2]
    can = [d for d in can if d not in done] or can
    if not can:
        return None
    b, dim = beliefs(results(), can[0]), can[0]
    arms = sorted(options[dim], key=lambda v: -(b[v]["mean"] if v in b else 0))
    arms = [arms[0], next((v for v in arms[1:] if v not in b), arms[1])]
    tid = db.new_id()
    store.add("tests", id=tid, dimension=dim, arms=arms, status="en_cours", why=why or "Comparer deux façons de faire en ne changeant que ce réglage", created=time.time())
    store.remember("test", f"Essai lancé : {DIMS[dim].lower()}", f"« {label(dim, arms[0])} » contre « {label(dim, arms[1])} », en alternance.", data_test=tid)
    return store.get("tests", tid)


def test_arm(t) -> object:
    n = {str(a): 0 for a in t["arms"]}
    for v in store.q("SELECT features FROM ap_videos WHERE test_id=? AND status NOT IN('echec','refusee')", t["id"]):
        k = str((v["features"] or {}).get(t["dimension"]))
        n[k] = n.get(k, 0) + 1
    return min(t["arms"], key=lambda a: n[str(a)])


def test_review(rows) -> None:
    t = test_open()
    if not t:
        return
    side = []
    for a in t["arms"]:
        by = {}
        for r in rows:
            if r["test"] == t["id"] and r["features"].get(t["dimension"]) == a and r["note"] is not None:
                by.setdefault(r["project"], []).append(r["note"])      # une vidéo publiée sur trois comptes compte pour une
        side.append([sum(x) / len(x) for x in by.values()])
    n = [len(x) for x in side]
    if min(n) < 5:
        return
    gap = statistics.mean(side[0]) - statistics.mean(side[1])
    err = math.sqrt(sum(statistics.variance(x) / len(x) for x in side)) or 1e-6
    sure = abs(gap) > 2 * err
    if not sure and min(n) < 8:
        return
    names = [label(t["dimension"], a) for a in t["arms"]]
    win = 0 if gap > 0 else 1
    text = f"« {names[win]} » fait mieux que « {names[1 - win]} » sur {sum(n)} vidéos. L'écart dépasse le hasard habituel, mais le sujet des vidéos a pu jouer aussi." if sure else f"Aucune différence démontrée entre « {names[0]} » et « {names[1]} » sur {sum(n)} vidéos : les deux restent utilisés."
    store.edit("tests", t["id"], status="termine", closed=time.time(), result={"n": n, "means": [round(statistics.mean(x), 3) for x in side], "gap": round(gap, 3), "error": round(err, 3), "winner": t["arms"][win] if sure else None, "text": text})
    store.remember("test", f"Essai terminé : {DIMS[t['dimension']].lower()}", text)


# --- stratégie ---
def trend(rows) -> dict | None:
    """Baisse ou hausse des vues : cinq dernières publications contre les précédentes du même compte."""
    if len(rows) < 10:
        return None
    v = [r["stats"]["views"] for r in rows]
    new, old = statistics.median(v[-5:]), statistics.median(v[-15:-5])
    return {"ratio": round((new + 1) / (old + 1), 2), "new": new, "old": old, "n": len(v)}


def review() -> dict:
    """Relit tous les résultats et met la stratégie à jour. Un changement n'est écrit que s'il y en a un."""
    s, rows = store.settings(), results()
    test_review(rows)
    old = store.value("strategy", {})
    new = {"explore": s["explore"], "prefer": {}, "avoid": {}, "drops": [], "n": len(rows)}
    for dim in ("theme", "hook", "type", "duration", "thumb", "subtitles", "voice", "style"):
        b = beliefs(rows, dim)
        good = [v for v, x in b.items() if x["n"] >= 3 and x["mean"] > .05 and x["mean"] > x["sd"]]
        bad = [v for v, x in b.items() if x["n"] >= 5 and x["mean"] < -.1 and -x["mean"] > 1.3 * x["sd"]]
        if good:
            new["prefer"][dim] = sorted(good, key=lambda v: -b[v]["mean"])[:3]
        if bad and len(b) > len(bad):
            new["avoid"][dim] = bad
    for a in store.q("SELECT * FROM ap_accounts"):
        t = trend([r for r in rows if r["account"] == a["id"]])
        if t and t["ratio"] < .65:
            new["drops"].append({"account": a["id"], "name": a["name"], **t})
    if new["drops"]:
        new["explore"] = min(.8, s["explore"] + .3)
    pick = lambda d: {k: d.get(k) for k in ("prefer", "avoid")} | {"drops": sorted(x["account"] for x in d.get("drops", []))}
    if pick(new) != pick(old):
        changes = []
        for x in new["drops"]:
            if x["account"] not in [y["account"] for y in old.get("drops", [])]:
                changes.append(f"Baisse sur {x['name']} : {x['new']:.0f} vues en médiane contre {x['old']:.0f} avant. Davantage de nouveaux essais jusqu'à la reprise.")
        if old.get("drops") and not new["drops"]:
            changes.append("Les vues sont revenues à leur niveau : retour au rythme d'essais normal.")
        for word, k in (("Plus souvent", "prefer"), ("Moins souvent", "avoid")):
            for dim, v in new[k].items():
                fresh = [x for x in v if x not in (old.get(k) or {}).get(dim, [])]
                if fresh:
                    changes.append(f"{word}, {DIMS[dim].lower()} : {', '.join(label(dim, x) for x in fresh)}.")
        if changes:
            store.remember("strategie", "Stratégie ajustée", " ".join(changes), prefer=new["prefer"], avoid=new["avoid"], n=len(rows))
            new["since"] = time.time()
    new.setdefault("since", old.get("since"))
    store.keep("strategy", new)
    return new


def allowed(dim, options) -> list:
    """Retire ce qui échoue nettement, sans jamais vider la liste. Une fois sur dix, il a quand même une nouvelle chance : un public change."""
    if random.random() < .1:
        return list(options)
    bad = (store.value("strategy", {}).get("avoid") or {}).get(dim, [])
    return [o for o in options if o not in bad] or list(options)


def profile(account) -> dict:
    """Ce que l'on sait du public d'un compte, avec le nombre de vidéos derrière chaque affirmation."""
    rows = results(account)
    dims = {}
    for d in DIMS:
        b = beliefs(rows, d)
        dims[d] = [{"value": v, "label": label(d, v), **x} for v, x in sorted(b.items(), key=lambda t: -t[1]["mean"])]
    return {"n": len(rows), "rated": sum(r["note"] is not None for r in rows), "dims": dims, "trend": trend(rows), "interests": store.value(f"interests:{account}")}


def calibration(rows) -> dict | None:
    """Le score interne annonce-t-il quelque chose ? Corrélation de rang avec les vrais résultats, à partir de dix vidéos."""
    x = [(r["score"], r["note"]) for r in rows if r["score"] is not None and r["note"] is not None]
    if len(x) < 10:
        return {"n": len(x), "value": None}

    def ranks(v):
        o = sorted(v)
        return [(o.index(a) + len(o) - 1 - o[::-1].index(a)) / 2 for a in v]
    a, b = ranks([p for p, _ in x]), ranks([p for _, p in x])
    if len(set(a)) < 2 or len(set(b)) < 2:
        return {"n": len(x), "value": 0}
    return {"n": len(x), "value": round(statistics.correlation(a, b), 2)}

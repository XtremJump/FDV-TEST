"""Bilans du jour et de la semaine, chiffres du tableau de bord. Chaque recommandation cite les données qui la fondent."""
import statistics
import time
from datetime import datetime, timedelta

from . import learn, store
from .platforms import ALL


def latest() -> dict:
    """Dernier relevé de chaque publication."""
    return {r["post_id"]: r for r in store.q("SELECT * FROM ap_stats ORDER BY at")}


def _at(rows, when):
    """Valeur connue à une date : le dernier relevé d'avant."""
    r = [x for x in rows if x["at"] <= when]
    return r[-1] if r else None


def series(days=30) -> dict:
    """Vues cumulées par plateforme et abonnés par compte, jour par jour, pour les courbes."""
    end = datetime.now().replace(hour=23, minute=59, second=59)
    marks = [end - timedelta(days=k) for k in range(days - 1, -1, -1)]
    by, plat = {}, {p["id"]: p["platform"] for p in store.q("SELECT id, platform FROM ap_posts")}
    for r in store.q("SELECT post_id, at, views FROM ap_stats WHERE views IS NOT NULL ORDER BY at"):
        by.setdefault(r["post_id"], []).append(r)
    views = {}
    for pid, rows in by.items():
        line = views.setdefault(plat.get(pid, "?"), [0] * days)
        for k, m in enumerate(marks):
            x = _at(rows, m.timestamp())
            line[k] += x["views"] if x else 0
    fol, names = {}, {a["id"]: f"{ALL[a['platform']].name}, {a['name']}" for a in store.q("SELECT * FROM ap_accounts")}
    for r in store.q("SELECT * FROM ap_audience ORDER BY day"):
        fol.setdefault(r["account_id"], []).append(r)
    keys, followers = [m.strftime("%Y-%m-%d") for m in marks], {}
    for a, rows in fol.items():
        line = []
        for d in keys:
            x = [r for r in rows if r["day"] <= d]
            line.append(x[-1]["followers"] if x else None)
        followers[names.get(a, a)] = line
    return {"days": keys, "views": {ALL[p].name if p in ALL else p: v for p, v in views.items()}, "followers": followers}


def totals(days=30) -> dict:
    """Totaux, et ce que la période a apporté comparé à la période précédente."""
    now, posts = time.time(), {p["id"]: p for p in store.q("SELECT * FROM ap_posts")}
    by = {}
    for r in store.q("SELECT * FROM ap_stats ORDER BY at"):
        by.setdefault(r["post_id"], []).append(r)
    cols = ("views", "likes", "comments", "shares")
    out = {c: 0 for c in cols}
    gain, before = dict(out), dict(out)
    kept, plat = [], {}
    for pid, rows in by.items():
        last = rows[-1]
        a, b = _at(rows, now - days * 86400), _at(rows, now - 2 * days * 86400)
        for c in cols:
            v = last[c] or 0
            out[c] += v
            gain[c] += v - ((a or {}).get(c) or 0)
            before[c] += ((a or {}).get(c) or 0) - ((b or {}).get(c) or 0)
        if last["completion"]:
            kept.append(last["completion"])
        if pid in posts:
            plat[posts[pid]["platform"]] = plat.get(posts[pid]["platform"], 0) + (last["views"] or 0)
    fol = {}
    for r in store.q("SELECT a.* FROM ap_audience a JOIN ap_accounts c ON c.id=a.account_id WHERE c.state!='deconnecte' ORDER BY day"):
        fol.setdefault(r["account_id"], []).append(r)
    day = lambda k: (datetime.now() - timedelta(days=k)).strftime("%Y-%m-%d")
    total = sum(r[-1]["followers"] for r in fol.values())
    base = sum(next((x["followers"] for x in reversed(r) if x["day"] <= day(days)), r[0]["followers"]) for r in fol.values())
    count = lambda *s: sum(p["status"] in s for p in posts.values())
    return {"all": out, "gain": gain, "before": before, "days": days, "completion": statistics.mean(kept) if kept else None, "platforms": {ALL[p].name: v for p, v in plat.items() if p in ALL}, "followers": total if fol else None,
            "followers_gain": total - base if fol else None, "published": count("publiee"), "planned": count("programmee", "chez_plateforme"), "to_approve": count("a_valider"), "to_finish": count("a_finir"), "failed": count("echec")}


def ranking(most=5) -> dict:
    last = latest()
    rows = [{"id": p["id"], "project": p["project_id"], "title": p["title"], "platform": p["platform"], "url": p["url"], "published": p["published"], **{k: last[p["id"]][k] for k in ("views", "likes", "comments", "shares", "completion", "age")}}
            for p in store.q("SELECT * FROM ap_posts WHERE status='publiee'") if p["id"] in last]
    old = sorted([r for r in rows if r["age"] > 86400], key=lambda r: -(r["views"] or 0))
    return {"best": old[:most], "worst": old[::-1][:most] if len(old) >= 2 * most else [], "all": sorted(rows, key=lambda r: -(r["published"] or 0))[:200]}


def advice() -> list[dict]:
    """Recommandations tirées des chiffres, avec leur degré de certitude."""
    s, rows, out = store.settings(), learn.results(), []
    add = lambda text, why, sure="indice": out.append({"text": text, "why": why, "sure": sure})
    if not store.one("SELECT id FROM ap_accounts WHERE state='ok'"):
        add("Connecte au moins un compte pour publier et mesurer.", "Aucun compte connecté.", "certain")
    n = sum(r["note"] is not None for r in rows)
    if n < 8:
        add(f"Continue à publier régulièrement avant de changer de recette : {n} vidéo(s) comparables sur les 8 nécessaires.", "Il faut plusieurs vidéos d'au moins 36 heures sur un même compte pour comparer.", "certain")
    for dim in ("theme", "hook", "duration", "type", "thumb", "hour"):
        b = {v: x for v, x in learn.beliefs(rows, dim).items() if x["n"] >= 3}
        if len(b) >= 2:
            hi, lo = max(b, key=lambda v: b[v]["mean"]), min(b, key=lambda v: b[v]["mean"])
            if b[hi]["mean"] - b[lo]["mean"] > b[hi]["sd"] + b[lo]["sd"]:
                add(f"{learn.DIMS[dim]} : privilégie « {learn.label(dim, hi)} » plutôt que « {learn.label(dim, lo)} ».", f"Résultats moyens sur {b[hi]['n']} et {b[lo]['n']} vidéos. D'autres raisons sont possibles.", b[hi]["level"] if b[hi]["level"] != "insuffisant" else "indice")
    for x in (store.value("strategy", {}) or {}).get("drops", []):
        add(f"{x['name']} : change d'angle, les vues baissent.", f"Médiane de {x['new']:.0f} vues sur les cinq dernières, contre {x['old']:.0f} avant.")
    keep = [r["stats"]["completion"] for r in rows[-8:] if r["stats"]["completion"]]
    if len(keep) >= 4 and statistics.mean(keep) < .45:
        add("Raccourcis les vidéos ou renforce les premières secondes.", f"Les spectateurs regardent en moyenne {statistics.mean(keep):.0%} des {len(keep)} dernières vidéos.")
    t = totals(7)
    if t["to_approve"]:
        add(f"{t['to_approve']} publication(s) attendent ta validation.", "Elles ne partiront pas sans toi.", "certain")
    if t["to_finish"]:
        add(f"{t['to_finish']} brouillon(s) à finir dans TikTok.", "TikTok demande que tu appuies toi-même sur Publier.", "certain")
    if s["goal_followers"] and t["followers"] is not None and t["followers_gain"] and t["followers_gain"] > 0 and t["followers"] < s["goal_followers"]:
        weeks = (s["goal_followers"] - t["followers"]) / t["followers_gain"]
        add(f"Objectif de {s['goal_followers']} abonnés : environ {weeks:.0f} semaine(s) si le rythme actuel se maintient.", f"{t['followers_gain']:+.0f} abonnés en sept jours. Une projection, pas une promesse.")
    return out


def write(kind):
    """Bilan « jour » ou « semaine », gardé dans l'historique."""
    days = 1 if kind == "jour" else 7
    t = totals(days)
    n = lambda x: f"{x:,.0f}".replace(",", " ")
    since = time.time() - days * 86400
    done = store.one("SELECT count(*) n FROM ap_posts WHERE status='publiee' AND published>?", since)["n"]
    made = store.one("SELECT count(*) n FROM ap_videos WHERE created>? AND origin='autopilot'", since)["n"]
    lines = [f"{made} vidéo(s) lancée(s), {done} publication(s) confirmée(s).", f"{n(t['gain']['views'])} vues gagnées" + (f", contre {n(t['before']['views'])} la période d'avant." if t["before"]["views"] else ".")]
    if t["followers_gain"] is not None:
        lines.append(f"{t['followers_gain']:+.0f} abonné(s), {n(t['followers'])} au total.")
    if t["failed"]:
        lines.append(f"{t['failed']} publication(s) en échec à regarder.")
    rec = advice()[:4]
    store.remember("bilan", "Bilan du jour" if kind == "jour" else "Bilan de la semaine", " ".join(lines), period=kind, advice=rec, totals=t)


def due():
    """Un bilan par jour après 20 heures, et un par semaine le dimanche."""
    d = datetime.now()
    if d.hour < 20:
        return
    for kind, mark, ok in (("jour", d.strftime("%Y-%m-%d"), True), ("semaine", d.strftime("%G-%V"), d.weekday() == 6)):
        if ok and store.value(f"report:{kind}") != mark:
            write(kind)
            store.keep(f"report:{kind}", mark)

"""Adresses de l'Autopilot. Aucune ne renvoie de clé ni de jeton."""
import html
import json
import re
import time
import webbrowser

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse

from .. import config, db, jobs, pipeline
from ..engines import render, script
from ..engines.voice import voices
from ..jobs import UserError
from . import accounts, checks, engine, learn, publish, report, seo, startup, store, thumb, topics, viral
from .platforms import ALL

router = APIRouter()
R = "/api/pilote"


def number(v, lo, hi, name):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise UserError(f"{name} : nombre attendu.")
    if not lo <= v <= hi:
        raise UserError(f"{name} : entre {lo} et {hi}.")
    return v


def why_of(v):
    v["why"] = json.loads(v["why"]) if v and v.get("why") else {}
    return v


def video(v) -> dict:
    p = db.get_project(v["project_id"])
    v = why_of(v)
    f = v["features"] or {}
    return {**v, "title": p["title"] if p else "Projet supprimé", "poster": p["doc"].get("poster") if p else None, "exported": bool(p and p["doc"].get("render")), "job": jobs.get(v["job_id"]) if v["job_id"] else None,
            "status_name": engine.STATUS.get(v["status"], v["status"]), "choices": [{"name": learn.DIMS[k], "value": learn.label(k, x), "why": v["why"].get(k, "")} for k, x in f.items() if k in learn.DIMS and x is not None]}


def post(p, accs=None) -> dict:
    a = (accs or {}).get(p["account_id"]) or store.get("accounts", p["account_id"]) or {}
    o = p["options"] or {}
    return {**{k: v for k, v in p.items() if k not in ("progress", "file", "options")}, "account": a.get("name", "Compte supprimé"), "picture": a.get("picture", ""), "account_state": a.get("state"), "status_name": publish.STATUS.get(p["status"], p["status"]), "platform_name": ALL[p["platform"]].name,
            "why": o.get("why", ""), "seconds": o.get("seconds"), "visibility": o.get("visibility") or (a.get("options") or {}).get("visibility")}


# --- vue d'ensemble ---
@router.get(R + "/ping")
def ping():
    return {"ok": True}


@router.get(R + "/options")
def options():
    pair = lambda d: [{"id": k, "name": v[0] if isinstance(v, tuple) else v} for k, v in d.items()]
    return {"themes": pair(learn.THEMES), "hooks": pair(learn.HOOKS), "thumbs": pair(learn.THUMBS), "sources": pair(topics.SOURCES), "marks": topics.MARKS, "post_status": publish.STATUS, "video_status": engine.STATUS, "fonts": list(thumb.FONTS),
            "true_types": topics.TRUE_TYPES, "false_types": topics.FALSE_TYPES}


@router.get(R + "/state")
def state():
    s = store.settings()
    rows = [video(v) for v in store.q("SELECT * FROM ap_videos WHERE origin='autopilot' ORDER BY created DESC LIMIT 30")]
    return {"settings": s, "blocked": store.value("blocked", "") if s["on"] else "", "videos": rows, "pace": engine.pace(s), "spent": engine.spent(), "test": test_view(learn.test_open()),
            "topics": store.one("SELECT count(*) n FROM ap_topics WHERE status IN('propose','retenu')")["n"], "notes": store.q("SELECT * FROM ap_notes WHERE seen=0 ORDER BY id DESC LIMIT 20"), "windows": config.WINDOWS}


@router.get(R + "/dashboard")
def dashboard(days: int = 30):
    days = min(365, max(7, days))
    accs = {a["id"]: a for a in store.q("SELECT * FROM ap_accounts")}
    nxt = [post(p, accs) for p in store.q("SELECT * FROM ap_posts WHERE status IN('a_valider','programmee','envoi','traitement','chez_plateforme','a_finir') ORDER BY at LIMIT 8")]
    return {"totals": report.totals(days), "series": report.series(days), "ranking": report.ranking(), "next": nxt, "advice": report.advice(), "reports": store.memory(("bilan",), 14)}


@router.post(R + "/report")
def make_report(b: dict = Body()):
    report.write("semaine" if b.get("kind") == "semaine" else "jour")
    return store.memory(("bilan",), 14)


@router.post(R + "/notes/seen")
def seen():
    store.run("UPDATE ap_notes SET seen=1 WHERE seen=0")
    return {"ok": True}


# --- réglages ---
@router.put(R + "/settings")
def put_settings(b: dict = Body()):
    v = {}
    lists = {"themes": set(learn.THEMES), "sources": set(topics.SOURCES), "formats": set(render.FORMATS), "styles": set(script.STYLES), "voices": {x["id"] for x in voices.listing()}, "accounts": {a["id"] for a in accounts.live()}}
    for k, x in b.items():
        if k in lists:
            if not isinstance(x, list) or not set(x) <= lists[k]:
                raise UserError(f"Choix inconnu ({k}).")
            if not x and k in ("sources", "formats", "styles", "voices"):
                raise UserError("Garde au moins un choix.")
            v[k] = list(dict.fromkeys(x))
        elif k in ("on", "series", "tests", "ai_notice", "background", "notify", "autostart"):
            v[k] = bool(x)
        elif k in ("own_themes", "avoid"):
            v[k] = str(x)[:600]
        elif k in ("per_day", "stock"):
            v[k] = int(number(x, 1, 20, "Nombre de vidéos"))
        elif k == "durations":
            v[k] = sorted({int(number(d, 5, 3600, "Durée")) for d in x or []})
            if not v[k]:
                raise UserError("Garde au moins une durée.")
        elif k == "hours":
            v[k] = sorted({int(number(h, 0, 23, "Heure")) for h in x})
        elif k == "days":
            v[k] = sorted({int(number(h, 0, 6, "Jour")) for h in x})
            if not v[k]:
                raise UserError("Garde au moins un jour.")
        elif k in ("work_from", "work_to"):
            v[k] = int(number(x, 0, 24, "Heure"))
        elif k == "gap":
            v[k] = number(x, 0, 72, "Écart")
        elif k == "min_score":
            v[k] = int(number(x, 0, 95, "Note"))
        elif k == "explore":
            v[k] = number(x, 0, .8, "Part de nouveautés")
        elif k == "disk_free":
            v[k] = number(x, 5, 500, "Espace libre")
        elif k in ("budget", "rent_price", "goal_followers"):
            v[k] = number(x, 0, 1e9, "Valeur")
        elif k in ("autonomy", "goal", "truth", "quality", "music"):
            if x not in {"autonomy": ("scenario", "validation", "complet"), "goal": tuple(learn.GOALS), "truth": ("vrai", "invente", "mixte"), "quality": tuple(pipeline.QUALITIES), "music": ("ia", "nappe", "aucune")}[k]:
                raise UserError(f"Choix inconnu ({k}).")
            v[k] = x
        elif k == "brand":
            c = {n: str(x[n])[:40] for n in ("color", "text", "font", "place", "signature") if n in x} | ({"frame": bool(x["frame"])} if "frame" in x else {})
            if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", c[n]) for n in ("color", "text") if n in c) or c.get("font", "Anton") not in thumb.FONTS or c.get("place", "bas") not in ("haut", "centre", "bas"):
                raise UserError("Identité visuelle incorrecte.")
            v[k] = c
        else:
            raise UserError(f"Réglage inconnu : {k}")
    if "autostart" in v:
        startup.autostart(v["autostart"])
    was = store.settings()["on"]
    s = store.save_settings(v)
    if s["on"] != was:
        store.remember("operation", "Autopilot activé" if s["on"] else "Autopilot coupé", f"{s['per_day']} vidéo(s) par jour, autonomie : {s['autonomy']}." if s["on"] else "La vidéo en cours s'arrête à la fin de son étape. Les publications déjà programmées partiront.")
        if s["on"]:
            store.keep("searched", 0)
    return state()


@router.post(R + "/quit")
def quit_all():
    startup.quitting = True
    return {"ok": True}


# --- sujets et séries ---
@router.get(R + "/topics")
def list_topics():
    return {"topics": store.q("SELECT * FROM ap_topics WHERE status IN('propose','retenu') ORDER BY status DESC, total DESC, created DESC LIMIT 120"), "series": [{**s, "episodes": store.q("SELECT id, title, episode, status FROM ap_topics WHERE series_id=? ORDER BY episode", s["id"])} for s in store.q("SELECT * FROM ap_series ORDER BY created DESC LIMIT 20")]}


@router.post(R + "/topics/search")
def search_topics():
    return jobs.submit("ap_topics")


@router.post(R + "/topics")
def add_topic(b: dict = Body()):
    truth = "invente" if b.get("truth") == "invente" else "vrai"
    kind = b.get("type")
    allowed = topics.TRUE_TYPES if truth == "vrai" else topics.FALSE_TYPES
    return topics.add(str(b.get("title", "")), str(b.get("angle", ""))[:400], theme=b.get("theme") if b.get("theme") in learn.THEMES else "perso", truth=truth, type=kind if kind in allowed else allowed[0], status="retenu")


@router.post(R + "/topics/{tid}/{what}")
def decide_topic(tid, what):
    t = store.get("topics", tid)
    if not t or t["status"] not in ("propose", "retenu"):
        raise UserError("Ce sujet n'est plus disponible.")
    if what == "keep":
        store.edit("topics", tid, status="retenu")
    elif what == "drop":
        store.edit("topics", tid, status="rejete")
        store.remember("decision", f"Sujet écarté par toi : {t['title']}")
    elif what == "make":      # sans attendre l'Autopilot, et même s'il est coupé
        v = engine.start(t, "manuel")
        store.edit("videos", v["project_id"], status="prete")
        jobs.submit("generate", v["project_id"], stop_after_script=True)
        return {"project": v["project_id"]}
    else:
        raise UserError("Action inconnue.")
    return {"ok": True}


@router.post(R + "/series/{sid}/{what}")
def decide_series(sid, what):
    if not store.get("series", sid) or what not in ("stop", "resume"):
        raise UserError("Série introuvable.")
    store.edit("series", sid, status="active" if what == "resume" else "arretee")
    return list_topics()


# --- préparation d'une vidéo, faite à la main ou par l'Autopilot ---
@router.get(R + "/projects")
def projects():
    known = {v["project_id"]: v for v in store.q("SELECT * FROM ap_videos")}
    return [{**p, "score": ((known.get(p["id"]) or {}).get("score") or {}).get("total"), "seo": bool((known.get(p["id"]) or {}).get("seo")), "thumb": (known.get(p["id"]) or {}).get("thumb"), "status": (known.get(p["id"]) or {}).get("status")} for p in db.list_projects()]


@router.get(R + "/videos/{pid}")
def read_video(pid):
    p = db.get_project(pid)
    if not p:
        raise KeyError("Ce projet n'existe plus.")
    v = store.get("videos", pid) or {"project_id": pid, "origin": "manuel", "status": "prete", "features": {}, "score": None, "seo": None, "thumb": "", "checks": None, "why": None, "job_id": None, "error": ""}
    r = p["doc"].get("render")
    base = pipeline.folder(pid)
    images = [{"scene": s["id"], "file": s["assets"]["image"]["file"]} for s in p["doc"]["scenes"] if s["assets"].get("image") and (base / s["assets"]["image"]["file"]).exists()]
    accs = {a["id"]: a for a in store.q("SELECT * FROM ap_accounts")}
    return {**video(v), "title": p["title"], "format": p["doc"]["brief"]["format"], "images": images, "scenes": [viral.spoken(s) for s in p["doc"]["scenes"]], "render": {"at": r["at"], "duration": r["duration"], "size": r["size"]} if r else None,
            "posts": [post(x, accs) for x in store.q("SELECT * FROM ap_posts WHERE project_id=? ORDER BY created DESC", pid)], "accounts": [public(a) for a in accounts.live()], "busy": jobs.busy_project(pid)}


@router.post(R + "/videos/{pid}/{what}")
def act_video(pid, what, b: dict = Body(default={})):
    if not db.get_project(pid):
        raise KeyError("Ce projet n'existe plus.")
    if what == "score":
        return jobs.submit("ap_score", pid)
    if what == "improve":
        hook = b.get("hook") or None
        if hook and hook not in learn.HOOKS:
            raise UserError("Accroche inconnue.")
        return jobs.submit("ap_improve", pid, hook=hook)
    if what == "prepare":
        return jobs.submit("ap_prepare", pid)
    if what == "thumb":
        return jobs.submit("ap_thumb", pid, style=str(b.get("style", "impact")), text=str(b.get("text", ""))[:40], scene=b.get("scene") or None)
    v = engine.adopt(pid)
    if what == "check":
        store.edit("videos", pid, checks={**checks.run(pid), "cover_ms": (v["checks"] or {}).get("cover_ms", 0)})
    elif what == "approve":
        if v["status"] == "attente_scenario":
            engine.move(pid, "production")
            store.remember("decision", "Scénario validé par toi", project=pid)
        elif v["status"] == "a_valider":
            wait = store.q("SELECT id FROM ap_posts WHERE project_id=? AND status='a_valider'", pid)
            if wait:
                for p in wait:
                    publish.approve(p["id"])
            else:      # un défaut avait empêché de préparer les publications : le contrôle est refait maintenant
                live = [a["id"] for a in accounts.live() if a["id"] in (v["targets"] or [])]
                if not live:
                    raise UserError("Choisis d'abord où publier cette vidéo.")
                publish.prepare(pid, live, approve=True)
            engine.move(pid, "planifiee", error="")
        else:
            raise UserError("Cette vidéo n'attend pas de validation.")
    elif what == "refuse":
        engine.move(pid, "refusee", error="Refusée par toi")
        if v["job_id"]:
            jobs.cancel(v["job_id"])
        store.run("UPDATE ap_posts SET status='annulee' WHERE project_id=? AND status IN('a_valider','programmee')", pid)
        store.remember("decision", "Vidéo refusée par toi", str(b.get("why", ""))[:300], project=pid)
    elif what == "retry":
        if v["status"] not in ("echec", "refusee"):
            raise UserError("Cette vidéo n'est pas à relancer.")
        d = pipeline.doc_of(pid)
        engine.move(pid, "finition" if d.get("render") else "production" if d["scenes"] else "scenario", error="")
    elif what == "publish":
        made = publish.prepare(pid, [str(x) for x in b.get("accounts", [])], approve=True, at=float(b["at"]) if b.get("at") else None, now=bool(b.get("now")))
        if not made:
            raise UserError("Cette vidéo est déjà publiée ou prévue sur ces comptes.")
        if v["status"] == "a_valider":
            engine.move(pid, "planifiee")
    else:
        raise UserError("Action inconnue.")
    return read_video(pid)


@router.patch(R + "/videos/{pid}/seo")
def edit_seo(pid, b: dict = Body()):
    v = store.get("videos", pid)
    if not v or not v["seo"]:
        raise UserError("Prépare d'abord les textes de cette vidéo.")
    s = v["seo"]
    if "title" in b:
        s["title"] = str(b["title"]).strip()[:100] or s["title"]
    for k, t in (b.get("texts") or {}).items():
        if k in ALL:
            s["texts"][k] = str(t)[:5000]
    if "hashtags" in b:
        old = {t["tag"]: t for t in s["hashtags"]}
        s["hashtags"] = [old.get(t) or {"tag": t, "relevance": None, "seen": None, "mine": None} for t in dict.fromkeys(seo.tag(str(x)) for x in b["hashtags"]) if t][:30]
    store.edit("videos", pid, seo=s)
    publish.rewrite(pid)
    return read_video(pid)


# --- publications et calendrier ---
@router.get(R + "/posts")
def posts(status: str = "", since: float = 0, until: float = 0):
    accs, last = {a["id"]: a for a in store.q("SELECT * FROM ap_accounts")}, report.latest()
    rows = store.q("SELECT * FROM ap_posts ORDER BY coalesce(at, created) DESC LIMIT 500")
    keep = [p for p in rows if (not status or p["status"] == status) and (not since or (p["published"] or p["at"] or 0) >= since) and (not until or (p["published"] or p["at"] or 0) < until)]
    return [{**post(p, accs), "stats": {k: last[p["id"]][k] for k in ("at", "views", "likes", "comments", "shares", "completion")} if p["id"] in last else None} for p in keep]


@router.patch(R + "/posts/{fid}")
def edit_post(fid, b: dict = Body()):
    warn = publish.change(fid, b)
    return {**post(publish.need(fid)), "warning": warn}


@router.post(R + "/posts/{fid}/{what}")
def act_post(fid, what):
    do = {"approve": publish.approve, "cancel": publish.cancel, "retry": publish.again}.get(what)
    if what == "now":
        p = publish.need(fid)
        if p["status"] not in publish.WAITING:
            raise UserError("Cette publication est déjà partie.")
        store.edit("posts", fid, status="programmee", at=time.time(), next_try=0)
    elif what == "stats":
        p = publish.need(fid)
        if p["status"] != "publiee":
            raise UserError("Pas de statistiques avant la publication.")
        return jobs.submit("ap_stats", post=fid)
    elif do:
        do(fid)
    else:
        raise UserError("Action inconnue.")
    v = store.get("videos", publish.need(fid)["project_id"])
    if v and v["status"] == "a_valider" and what in ("approve", "now"):
        engine.move(v["project_id"], "planifiee")
    return post(publish.need(fid))


@router.get(R + "/hours")
def best_hours():
    return [{"account": a["name"], "platform": ALL[a["platform"]].name, "hours": h, "why": w} for a in accounts.live() for h, w in [learn.hours(a["id"])]]


# --- comptes ---
def public(a) -> dict:
    return {k: a[k] for k in ("id", "platform", "name", "picture", "state", "error", "options", "checked")} | {"platform_name": ALL[a["platform"]].name, "gives": list(ALL[a["platform"]].gives)}


@router.get(R + "/accounts")
def list_accounts(req: Request):
    root = str(req.base_url).rstrip("/")
    port = req.url.port
    out = []
    for p in ALL.values():
        out.append({"id": p.id, "name": p.name, "login": p.login, "keys": [{"id": k, "name": n} for k, n, _ in p.keys], "configured": p.configured(), "steps": p.steps, "note": p.note, "console": p.console, "back": f"http://127.0.0.1:{port}/connexion/{p.id}/" if p.login == "navigateur" else "", "root": root})
    return {"platforms": out, "accounts": [public(a) for a in accounts.live()]}


@router.post(R + "/keys/{pid}")
def put_keys(pid, b: dict = Body()):
    accounts.save_keys(pid, b)
    return {"ok": True}


@router.post(R + "/connect/{pid}")
def connect(pid, req: Request, b: dict = Body(default={})):
    if accounts.platform(pid).login == "jeton":
        return {"accounts": [public(a) for a in accounts.link(pid, str(b.get("token", "")))]}
    url = accounts.start(pid, f"http://127.0.0.1:{req.url.port}")
    return {"url": url, "opened": webbrowser.open(url)}


@router.get("/connexion/{pid}/", response_class=HTMLResponse)
def connected(pid, state: str = "", code: str = "", error: str = "", error_description: str = ""):
    try:
        if error or not code:
            raise UserError(error_description or "La connexion a été refusée ou interrompue.")
        got = accounts.finish(pid, state, code)
        title, text = "Compte connecté", ", ".join(a["name"] for a in got) + ". Tu peux fermer cet onglet et revenir dans FDV Studio."
    except UserError as e:
        title, text = "Connexion impossible", str(e)
    return f"""<!doctype html><html lang="fr"><meta charset="utf-8"><title>FDV Studio</title><body style="font:17px system-ui;background:#17171a;color:#ececee;display:grid;place-content:center;height:100vh;margin:0;text-align:center"><h1>{html.escape(title)}</h1><p>{html.escape(text)}</p></body></html>"""


@router.post(R + "/accounts/{aid}/check")
def check_account(aid):
    a = store.get("accounts", aid)
    if not a or a["state"] == "deconnecte":
        raise UserError("Ce compte n'est plus connecté.")
    return public(accounts.check(a))


@router.patch(R + "/accounts/{aid}")
def edit_account(aid, b: dict = Body()):
    a = store.get("accounts", aid)
    ok = {"youtube": {"visibility": ("public", "unlisted", "private"), "platform_clock": (True, False), "kids": (True, False)}, "tiktok": {"mode": ("brouillon", "directe"), "visibility": ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY")}, "instagram": {"feed": (True, False)}}
    if not a or any(v not in ok.get(a["platform"], {}).get(k, ()) for k, v in b.items()):
        raise UserError("Réglage de compte inconnu.")
    store.edit("accounts", aid, options={**(a["options"] or {}), **b})
    return public(store.get("accounts", aid))


@router.delete(R + "/accounts/{aid}")
def drop_account(aid):
    accounts.drop(aid)
    return {"ok": True}


# --- apprentissage ---
def test_view(t):
    if not t:
        return None
    n = {str(a): 0 for a in t["arms"]}
    for v in store.q("SELECT features FROM ap_videos WHERE test_id=?", t["id"]):
        k = str((v["features"] or {}).get(t["dimension"]))
        n[k] = n.get(k, 0) + 1
    return {**t, "name": learn.DIMS[t["dimension"]], "sides": [{"label": learn.label(t["dimension"], a), "n": n[str(a)]} for a in t["arms"]]}


@router.get(R + "/growth")
def growth():
    rows = learn.results()
    dims = {}
    for d in learn.DIMS:
        dims[d] = {"name": learn.DIMS[d], "rows": [{"label": learn.label(d, v), **x} for v, x in sorted(learn.beliefs(rows, d).items(), key=lambda t: -t[1]["mean"])]}
    st = store.value("strategy", {}) or {}
    names = lambda k: [{"name": learn.DIMS[d], "values": [learn.label(d, x) for x in v]} for d, v in (st.get(k) or {}).items()]
    return {"videos": len({r["project"] for r in rows}), "posts": len(rows), "rated": sum(r["note"] is not None for r in rows), "snapshots": store.one("SELECT count(*) n FROM ap_stats")["n"], "comments": store.one("SELECT count(*) n FROM ap_comments")["n"], "dims": dims,
            "strategy": {"explore": st.get("explore", store.settings()["explore"]), "prefer": names("prefer"), "avoid": names("avoid"), "drops": st.get("drops", []), "since": st.get("since")}, "accounts": [{**public(a), "profile": learn.profile(a["id"])} for a in accounts.live()],
            "memory": store.memory(("strategie", "lecon", "test", "decision"), 80), "tests": [test_view(t) for t in store.q("SELECT * FROM ap_tests ORDER BY created DESC LIMIT 20")], "calibration": learn.calibration(rows), "advice": report.advice(), "goal": store.settings()["goal"]}


@router.get(R + "/analytics")
def analytics(days: int = 30):
    days = min(365, max(7, days))
    return {"totals": report.totals(days), "series": report.series(days), "ranking": report.ranking(10)}


@router.get(R + "/posts/{fid}/curve")
def curve(fid):
    p = publish.need(fid)
    rows = store.q("SELECT at, age, views, likes, comments, shares, completion, watch, raw FROM ap_stats WHERE post_id=? ORDER BY at", fid)
    return {"post": post(p), "rows": [{k: v for k, v in r.items() if k != "raw"} for r in rows], "retention": next(((r["raw"] or {}).get("curve") for r in reversed(rows) if (r["raw"] or {}).get("curve")), None)}


@router.get(R + "/history")
def history(kind: str = "", limit: int = 300):
    rows = store.memory((kind,) if kind else (), min(1000, max(1, limit)))
    names = {a["id"]: a["name"] for a in store.q("SELECT id, name FROM ap_accounts")}
    return [{**r, "account": names.get(r["account_id"])} for r in rows]

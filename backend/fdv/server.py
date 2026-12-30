"""API locale et interface. N'écoute que sur 127.0.0.1."""
import mimetypes
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .autopilot import api as pilot, startup
from . import __version__, audio, components, config, db, downloads, hardware, jobs, library, pipeline, registry, remote, voicebench
from .engines import comfy, controle, demande, llm, render, script, subtitles, synth, verite
from .engines.voice import voices
from .engines.voice.textfr import sentences
from .jobs import UserError

app = FastAPI(title="FDV Studio", docs_url=None, redoc_url=None, openapi_url=None)
WEB = Path(__file__).parent / "web"
REPO = "XtremJump/FDV-TEST"
mimetypes.add_type("text/javascript", ".js")   # le registre Windows donne parfois un mauvais type


@app.middleware("http")
async def guard(req: Request, call_next):
    """Un site ouvert dans le navigateur ne doit pas pouvoir piloter le logiciel : hôte local exigé, et en-tête
    propre à l'interface pour toute modification (un autre site ne peut pas l'ajouter sans autorisation)."""
    if req.headers.get("host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
        return JSONResponse({"detail": "Accès refusé"}, 403)
    if req.method not in ("GET", "HEAD") and req.headers.get("x-fdv") != "1":
        return JSONResponse({"detail": "Accès refusé"}, 403)
    startup.touched = time.time()
    return await call_next(req)


@app.exception_handler(UserError)
async def user_error(_, e):
    return JSONResponse({"detail": str(e)}, 400)


@app.exception_handler(KeyError)
async def key_error(_, e):
    return JSONResponse({"detail": str(e.args[0]) if e.args else "Introuvable"}, 404)


def project(pid):
    p = db.get_project(pid)
    if not p:
        raise HTTPException(404, "Ce projet n'existe plus.")
    p["layout"] = render.layout(p["doc"])
    p["busy"] = jobs.busy_project(pid)
    for s in p["doc"]["scenes"]:
        im = s["assets"].get("image")
        s["pending"] = verite.pending(s) if p["doc"]["brief"].get("truth") == "vrai" else []
        s["stale_image"] = bool(im) and not pipeline.current(pid, im, pipeline.image_sig(p["doc"], s))
        s["sentences"] = sentences(s["narration"])
        lines = (s["assets"].get("voice") or {}).get("lines", [])
        s["stale_voice"] = [(l["text"], l.get("voice")) for l in lines] != pipeline.spoken(p["doc"], s)
    return p


# --- général ---
@app.get("/api/options")
def options():
    pair = lambda d: [{"id": k, "name": v[0] if isinstance(v, tuple) else v} for k, v in d.items()]
    return {"version": __version__, "brief": pipeline.BRIEF, "types": [{"id": k, "name": v[0], "factual": v[1], "never_true": k in verite.NEVER_TRUE} for k, v in script.TYPES.items()], "styles": pair(script.STYLES), "cameras": pair(script.CAMERAS), "shots": pair(script.SHOTS),
            "transitions": pair(script.TRANSITIONS), "ambiences": pair(synth.AMBIENCES), "grades": pair(render.GRADES), "subtitles": pair(subtitles.STYLES),
            "emotions": pair(voices.EMOTIONS), "qualities": [{"id": k, "name": v[0], "note": v[1]} for k, v in pipeline.QUALITIES.items()],
            "moments": pair(script.MOMENTS), "defects": controle.KINDS, "library": library.KINDS, "formats": list(render.FORMATS), "profiles": [{"id": k, **v} for k, v in render.PROFILES.items()]}


@app.post("/api/understand")
def understand(b: dict = Body()):
    """Réglages que la demande impose noir sur blanc : affichés pendant la frappe, sans IA."""
    return demande.explicit(str(b.get("prompt", ""))[:8000])


@app.get("/api/status")
def status():
    return {"hardware": hardware.snapshot(), "jobs": jobs.recent(40), "llm": llm.available()[0]}


@app.get("/api/engines")
def engines_state():
    ok = lambda t: {"ok": t[0], "why": t[1]}
    from .engines.voice.engines import CHAIN
    return {"components": components.listing(), "packs": registry.listing(), "models_dir": str(config.models_dir()), "bench": voicebench.results(), "tasks": remote.tasks(), "card": comfy.card(),
            "voice_engines": [{"id": e.id, "name": e.name, **ok(e.available())} for e in CHAIN],
            "ready": {"scenario": ok(llm.available()), "images": ok(comfy.ready(config.load()["image_engine"])), "video": ok(comfy.ready(config.load()["video_engine"])), "musique": ok(comfy.ready("ace_step"))}}


@app.get("/api/history")
def history():
    return db.q("SELECT g.*, p.title FROM generations g LEFT JOIN projects p ON p.id=g.project_id ORDER BY g.id DESC LIMIT 200")


@app.get("/api/settings")
def get_settings():
    s = config.load()
    s["comfy_token"] = bool(s["comfy_token"])       # le mot de passe reste dans le fichier de réglages
    return {**s, "home": str(config.HOME), "models_dir_actual": str(config.models_dir()), "exports_dir_actual": str(config.exports_dir()), "llm_models": llm.models()}


@app.put("/api/settings")
def put_settings(b: dict = Body()):
    for k in ("models_dir", "exports_dir"):
        if b.get(k):
            p = Path(b[k])
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                raise UserError(f"Dossier inutilisable : {p}")
            if not p.is_absolute():
                raise UserError("Indique un chemin complet, par exemple D:\\Modeles.")
    b.pop("comfy_token", None)
    if "comfy_url" in b:
        b["comfy_url"] = remote.clean_url(b["comfy_url"])
    now = {**config.load(), **b}
    if now["remote"] and not now["comfy_url"]:
        raise UserError("Indique d'abord l'adresse de la machine louée.")
    for t in registry.TASKS:
        if t["setting"] in b and b[t["setting"]] not in [registry.VOICE_IDS.get(i, i) for i in t["packs"]] + ["auto"] * (t["id"] == "voix"):
            raise UserError("Moteur inconnu pour cette tâche.")
    config.save(b)
    return get_settings()


@app.get("/api/remote")
def remote_state():
    return {**remote.check(), "choices": [{"id": p["id"], "name": p["name"], "role": p["role"], "size": sum(f["size"] for f in p["files"]), "vram": p["vram"]} for p in remote.packs()]}


@app.post("/api/remote/script")
def remote_script(b: dict = Body()):
    ids = [str(x) for x in b.get("packs", [])]
    return {"script": remote.script(ids), "size": remote.size(ids)}


@app.post("/api/remote/renew")
def remote_renew():
    """Nouveau mot de passe : l'ancienne machine n'est plus reconnue."""
    config.save({"comfy_token": ""})
    remote.token()
    return {"ok": True}


@app.post("/api/open")
def open_folder(b: dict = Body()):
    """Ouvre l'Explorateur sur un dossier connu du logiciel (jamais un chemin libre)."""
    p = {"exports": config.exports_dir(), "journaux": config.LOGS, "modeles": config.models_dir()}.get(b.get("what"))
    if not p:
        raise UserError("Dossier inconnu.")
    p.mkdir(parents=True, exist_ok=True)
    if config.WINDOWS:
        os.startfile(p)
    else:
        subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"path": str(p)}


@app.get("/api/update")
def check_update():
    try:
        v = httpx.get(f"https://raw.githubusercontent.com/{REPO}/HEAD/VERSION", timeout=6, follow_redirects=True)
        latest = v.text.strip() if v.status_code == 200 else None
    except httpx.HTTPError:
        latest = None
    num = lambda s: tuple(int(x) for x in s.split(".") if x.isdigit())
    return {"current": __version__, "latest": latest, "available": bool(latest and num(latest) > num(__version__))}


@app.post("/api/update")
def run_update():
    if not config.WINDOWS:
        raise UserError("La mise à jour automatique n'existe que sous Windows.")
    s = Path(__file__).resolve().parents[2] / "installer" / "mettre-a-jour.ps1"
    if not s.exists():
        raise UserError("Le script de mise à jour est absent. Réinstalle le logiciel.")
    tmp = Path(tempfile.gettempdir()) / "fdv-mise-a-jour.ps1"
    shutil.copyfile(s, tmp)   # le script remplace son propre dossier : il s'exécute depuis une copie
    subprocess.Popen(["powershell", "-ExecutionPolicy", "Bypass", "-File", str(tmp), "-Dossier", str(Path(__file__).resolve().parents[2]), "-Attendre", str(os.getpid())], creationflags=0x10)
    startup.quitting = True      # sinon l'Autopilot garderait le logiciel ouvert en arrière-plan, et la mise à jour attendrait toujours
    return {"ok": True}


# --- tâches ---
@app.post("/api/jobs/{jid}/cancel")
def cancel(jid):
    jobs.cancel(jid)
    return jobs.get(jid)


@app.post("/api/jobs/{jid}/retry")
def retry(jid):
    return jobs.retry(jid)


@app.post("/api/install/{cid}")
def install(cid):
    return jobs.submit("install", component=cid)


@app.post("/api/download/{pid}")
def download(pid):
    return jobs.submit("download", pack=pid)


@app.delete("/api/download/{pid}")
def undownload(pid):
    if pid not in registry.BY_ID:
        raise HTTPException(404, "Modèle inconnu")
    comfy.stop()
    from .engines.voice.engines import release_gpu
    release_gpu()
    downloads.delete_pack(pid)
    return {"ok": True}


@app.post("/api/bench")
def bench(b: dict = Body()):
    return jobs.submit("voice_bench", engine=b.get("engine", "voxcpm2"), voice=b.get("voice", "homme-documentaire"))


@app.get("/api/bench/{engine}/{name}")
def bench_file(engine, name):
    return _file(config.HOME / "mesures", f"{engine}/{name}")


# --- projets ---
@app.get("/api/projects")
def projects():
    return db.list_projects()


@app.post("/api/projects")
def create(b: dict = Body()):
    if b.get("mode", "ia") == "ia":      # ce que la demande dit en toutes lettres vaut pour les réglages non précisés
        b = {**{k: v for k, v in demande.explicit(str(b.get("prompt", ""))).items() if k not in b}, **b}
    doc = pipeline.new_doc(b)
    if doc["brief"]["quality"] not in pipeline.QUALITIES or doc["brief"]["type"] not in script.TYPES or doc["brief"]["style"] not in script.STYLES:
        raise UserError("Réglages du projet incorrects.")
    if doc["brief"]["mode"] not in ("ia", "texte") or doc["brief"]["format"] not in render.FORMATS or not 5 <= int(doc["brief"]["duration"]) <= 3600:
        raise UserError("Réglages du projet incorrects.")
    t = (doc["brief"]["prompt"] or doc["brief"]["source_text"]).strip()
    p = db.create_project(" ".join(t.split()[:8]) or "Nouveau projet", doc)
    if b.get("library"):
        db.edit_project(p["id"], lambda d: [library.use(d, pipeline.folder(p["id"]), str(x)) for x in b["library"][:12]])
    return db.get_project(p["id"])


@app.get("/api/projects/{pid}")
def read(pid):
    return project(pid)


@app.delete("/api/projects/{pid}")
def remove(pid):
    project(pid)
    if jobs.busy_project(pid):
        raise UserError("Une génération est en cours : arrête-la avant de supprimer le projet.")
    db.run("DELETE FROM projects WHERE id=?", pid)
    shutil.rmtree(pipeline.folder(pid), ignore_errors=True)
    return {"ok": True}


@app.post("/api/projects/{pid}/duplicate")
def duplicate(pid):
    p = project(pid)
    doc = db.get_project(pid)["doc"]
    doc["script"]["title"] = (doc["script"]["title"] or p["title"]) + " (copie)"
    q = db.create_project(doc["script"]["title"], doc)
    shutil.copytree(pipeline.folder(pid), pipeline.folder(q["id"]), dirs_exist_ok=True, ignore=shutil.ignore_patterns("cache", "montage"))
    return q


@app.patch("/api/projects/{pid}")
def edit(pid, b: dict = Body()):
    """Réglages du projet et du scénario (titre, musique, personnages)."""
    def f(d):
        for k, v in (b.get("brief") or {}).items():
            if k in pipeline.BRIEF and k not in ("mode",):
                d["brief"][k] = v
        for k in ("title", "synopsis", "look", "music"):
            if k in (b.get("script") or {}):
                d["script"][k] = str(b["script"][k])
        for c in (b.get("script") or {}).get("characters", []):
            cur = next((x for x in d["script"]["characters"] if x["id"] == c.get("id")), None)
            if cur:
                cur.update(name=str(c["name"]), look=str(c["look"]), voice=c.get("voice") or cur.get("voice"))
            else:
                d["script"]["characters"].append({"id": db.new_id(), "name": str(c["name"]), "look": str(c["look"]), "voice": c.get("voice")})
        for c in (b.get("script") or {}).get("places", []):
            new, group = {"name": str(c["name"]), "look": str(c["look"]), "light": str(c.get("light", "")), "inside": bool(c.get("inside"))}, d["script"].setdefault("places", [])
            cur = next((x for x in group if x["id"] == c.get("id")), None)
            cur.update(new) if cur else group.append({"id": db.new_id(), **new})
        if "remove_place" in b:
            d["script"]["places"] = [c for c in d["script"].get("places", []) if c["id"] != b["remove_place"]]
            for s in d["scenes"]:
                if s.get("place") == b["remove_place"]:
                    s["place"] = ""
        if "remove_character" in b:
            d["script"]["characters"] = [c for c in d["script"]["characters"] if c["id"] != b["remove_character"]]
            for s in d["scenes"]:
                s["characters"] = [c for c in s["characters"] if c != b["remove_character"]]
                s["dialogue"] = [x for x in s.get("dialogue", []) if x["who"] != b["remove_character"]]
        if "order" in b:
            by = {s["id"]: s for s in d["scenes"]}
            if sorted(b["order"]) != sorted(by):
                raise UserError("Ordre des plans incorrect : recharge le projet.")
            d["scenes"] = [by[i] for i in b["order"]]
        if b.get("clear_warnings"):
            d["warnings"] = []
    db.edit_project(pid, f)
    return project(pid)


FIELDS = {"title": str, "chapter": str, "narration": str, "voice": (str, type(None)), "emotion": str, "speed": (int, float, type(None)), "line_opts": dict, "visual": str, "motion_prompt": str,
          "shot": str, "camera": str, "light": str, "nature": str, "characters": list, "ambience": str, "sfx": str, "transition": str, "motion": str, "tail": (int, float),
          "clip_speed": (int, float), "duration": (int, float), "seed": int, "volume": (int, float), "ambience_volume": (int, float), "grade": (str, type(None)), "place": str, "dialogue": list, "sounds": list}


def _rows(rows, keys):
    """Listes venant de l'interface : seules les clés attendues sont gardées, en texte."""
    if len(rows) > 12 or not all(isinstance(x, dict) for x in rows):
        raise UserError("Liste incorrecte.")
    return [{k: str(x.get(k, ""))[:600] for k in keys} for x in rows]


CHOICES = {"ambience": synth.AMBIENCES, "shot": script.SHOTS, "camera": script.CAMERAS, "transition": script.TRANSITIONS}


@app.patch("/api/projects/{pid}/scenes/{sid}")
def edit_scene(pid, sid, b: dict = Body()):
    def f(d):
        s = db.scene_of(d, sid)
        before = s["visual"]
        for k, v in b.items():
            if k not in FIELDS or not isinstance(v, FIELDS[k]):
                raise UserError(f"Réglage de plan incorrect : {k}")
            if k == "dialogue":
                known = {c["id"] for c in d["script"]["characters"]}
                v = [x for x in _rows(v, ("who", "text", "emotion")) if x["who"] in known]
            elif k == "sounds":
                v = [x | {"when": x["when"] if x["when"] in script.MOMENTS else "continu"} for x in _rows(v, ("what", "when"))]
            elif k in CHOICES and v and v not in CHOICES[k]:
                raise UserError(f"Valeur inconnue pour ce réglage : {v[:40]}")
            s[k] = v
        if "ambience" in b:
            s["ambience_kept"] = True      # choisi à la main : plus jamais remplacé
        if {"ambience", "sounds"} & set(b):
            s["sounds_old"] = False
        elif "visual" in b and b["visual"].strip() != before.strip():
            s["sounds_old"] = True         # l'ambiance et les bruits seront revus d'après la nouvelle image
        if "motion_prompt" in b:
            s["motion_old"] = False
        elif "visual" in b and b["visual"].strip() != before.strip():
            s["motion_old"] = True
        if {"visual", "shot", "light", "characters", "place"} & set(b):
            s["fix"] = ""                  # correction prévue pour l'ancienne image
            for a in ("image", "clip"):
                if s["assets"].get(a):
                    s["assets"][a]["edited"] = True
        s["tail"], s["duration"] = min(60, max(0, s["tail"])), min(120, max(1, s["duration"]))
        s["clip_speed"] = min(4, max(.25, s["clip_speed"]))
        if "narration" in b:
            s["checks"] = []
    db.edit_project(pid, f)
    return project(pid)


@app.post("/api/projects/{pid}/scenes")
def add_scene(pid, b: dict = Body()):
    """Ajoute un plan vide, ou duplique / coupe un plan existant."""
    def f(d):
        after = b.get("after")
        i = next((k for k, s in enumerate(d["scenes"]) if s["id"] == after), len(d["scenes"]) - 1)
        if b.get("split"):
            s = d["scenes"][i]
            parts = sentences(s["narration"])
            if len(parts) < 2:
                raise UserError("Ce plan ne contient qu'une phrase : impossible de le couper.")
            m = len(parts) // 2
            new = {**s, "id": db.new_id(), "narration": " ".join(parts[m:]), "assets": {k: v for k, v in s["assets"].items() if k == "image"}, "seed": s["seed"] + 1}
            s["narration"], s["transition"], s["assets"]["clip"] = " ".join(parts[:m]), "coupe", None
        elif b.get("copy"):
            new = {**d["scenes"][i], "id": db.new_id()}
        else:
            new = script.new_scene(chapter=d["scenes"][i]["chapter"] if d["scenes"] else "", seed=len(d["scenes"]) + 1)
        d["scenes"].insert(i + 1, new)
    db.edit_project(pid, f)
    return project(pid)


@app.delete("/api/projects/{pid}/scenes/{sid}")
def delete_scene(pid, sid):
    def f(d):
        d["scenes"].remove(db.scene_of(d, sid))
    db.edit_project(pid, f)
    return project(pid)


ACTIONS = {"script", "generate", "voices", "image", "clip", "character", "music", "rewrite", "render", "place", "sounds", "verify"}


@app.post("/api/projects/{pid}/run/{kind}")
def run(pid, kind, b: dict = Body(default={})):
    project(pid)
    if kind not in ACTIONS:
        raise HTTPException(404, "Action inconnue")
    allowed = {"generate": {"stop_after_script", "export"}, "voices": {"scene"}, "image": {"scene"}, "clip": {"scene"}, "character": {"character"}, "place": {"place"},
               "verify": {"scene"}, "rewrite": {"scene", "instruction"}, "render": {"profile", "codec", "container", "subs", "draft"}}.get(kind, set())
    if set(b) - allowed:
        raise UserError("Paramètre inconnu.")
    return jobs.submit(kind, pid, **b)


@app.post("/api/projects/{pid}/line")
def redo_line(pid, b: dict = Body()):
    """Refait une seule phrase : nouvelle prise, autre émotion ou consigne. Les autres phrases ne bougent pas."""
    def f(d):
        s = db.scene_of(d, b["scene"])
        if b["text"] not in sentences(s["narration"]):
            raise UserError("Cette phrase a changé : relance la voix du plan.")
        o = s["line_opts"].setdefault(b["text"], {})
        if b.get("retake"):
            o["take"] = o.get("take", 0) + 1
        for k in ("emotion", "style"):
            if k in b:
                o[k] = str(b[k])[:200]
    db.edit_project(pid, f)
    return jobs.submit("voices", pid, scene=b["scene"])


@app.post("/api/projects/{pid}/scenes/{sid}/try")
def choose_try(pid, sid, b: dict = Body()):
    """Garde un autre essai d'image que celui choisi par le contrôle."""
    def f(d):
        im = db.scene_of(d, sid)["assets"].get("image") or {}
        t = next((t for t in im.get("tries", []) if t["n"] == b.get("n")), None)
        if not t or not (pipeline.folder(pid) / t["file"]).exists():
            raise UserError("Cet essai n'existe plus.")
        im.update(file=t["file"], score=t["score"], issues=t["issues"], checked=True)
    db.edit_project(pid, f)
    return project(pid)


# --- bibliothèque ---
@app.get("/api/library")
def list_library():
    return library.listing()


@app.post("/api/library")
def save_library(b: dict = Body()):
    """Garde un personnage, un décor ou le style d'un projet."""
    d, kind, base = project(str(b.get("project")))["doc"]["script"], b.get("kind"), pipeline.folder(str(b.get("project")))
    if kind == "style":
        return library.add(kind, {"name": b.get("name") or d["title"], "look": d["look"], "music": d["music"]})
    x = next((x for x in d.get("characters" if kind == "personnage" else "places", []) if x["id"] == b.get("item")), None)
    if not x:
        raise UserError("Élément introuvable dans ce projet.")
    return library.add(kind, x, base / x["ref"] if x.get("ref") else None, x.get("consent"))


@app.post("/api/projects/{pid}/library/{lid}")
def use_library(pid, lid):
    project(pid)
    db.edit_project(pid, lambda d: library.use(d, pipeline.folder(pid), lid))
    return project(pid)


@app.delete("/api/library/{lid}")
def drop_library(lid):
    library.remove(lid)
    return {"ok": True}


@app.get("/bibliotheque/{rel:path}")
def library_file(rel):
    return _file(library.folder(), rel)


async def _save_upload(up: UploadFile, dest: Path, limit=4 << 30):
    dest.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(dest, "wb") as f:
        while b := await up.read(1 << 20):
            n += len(b)
            if n > limit:
                raise UserError("Fichier trop volumineux.")
            f.write(b)


@app.post("/api/projects/{pid}/import")
async def import_media(pid, kind: str = Form(), scene: str = Form(""), character: str = Form(""), place: str = Form(""), consent: str = Form("non"), file: UploadFile = File()):
    """Importe une image, une vidéo ou un son. Le fichier est réellement lu avant d'être accepté."""
    project(pid)
    ext = Path(file.filename or "").suffix.lower()
    allowed = {"image": render.IMAGES, "clip": {".mp4", ".mov", ".mkv", ".webm", ".avi"}, "music": {".mp3", ".wav", ".flac", ".m4a", ".ogg"}, "sfx": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
               "character": render.IMAGES, "place": render.IMAGES}.get(kind)
    if kind == "character" and consent != "oui":
        raise UserError("Pour un visage de référence, confirme que tu as l'accord de la personne, ou que ce n'est pas une personne réelle.")
    if not allowed or ext not in allowed:
        raise UserError("Format de fichier non pris en charge.")
    rel = f"imports/{db.new_id()}{ext}"
    dest = pipeline.folder(pid) / rel
    await _save_upload(file, dest)
    info = render.probe(dest)
    if kind in ("music", "sfx") and not info["audio"] or kind not in ("music", "sfx") and not info["width"]:
        dest.unlink()
        raise UserError("Ce fichier est illisible.")

    def f(d):
        a = {"file": rel, "origin": "import", "name": file.filename}
        if kind == "music":
            d["music"] = a
            d["brief"]["music"] = "import"
        elif kind == "character":
            next(c for c in d["script"]["characters"] if c["id"] == character).update(ref=rel, consent={"accord": True, "date": time.strftime("%Y-%m-%d %H:%M:%S")})
        elif kind == "place":
            next(c for c in d["script"].get("places", []) if c["id"] == place)["ref"] = rel
        else:
            s = db.scene_of(d, scene)
            s["assets"][kind] = a
            if kind == "clip":
                s["motion"] = "video"
            elif kind == "image":
                s["assets"]["clip"] = None
    db.edit_project(pid, f)
    return project(pid)


@app.get("/api/projects/{pid}/narration.wav")
def narration(pid):
    p = project(pid)
    return FileResponse(pipeline.export_wav(pid), filename=f"{p['title'][:60]} - narration.wav", media_type="audio/wav")


def _file(root: Path, rel: str):
    p = (root / rel).resolve()
    if not p.is_relative_to(root.resolve()) or not p.is_file():
        raise HTTPException(404, "Fichier introuvable")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/media/{pid}/{rel:path}")
def media(pid, rel):
    return _file(config.PROJECTS / Path(pid).name, rel)


@app.get("/api/projects/{pid}/export")
def last_export(pid):
    r = project(pid)["doc"].get("render")
    if not r or not Path(r["file"]).exists():
        raise HTTPException(404, "Aucune vidéo exportée, ou fichier déplacé.")
    return FileResponse(r["file"], filename=Path(r["file"]).name)


# --- voix ---
@app.get("/api/voices")
def list_voices():
    return voices.listing()


@app.post("/api/voices/design")
def design(b: dict = Body()):
    vid = voices.create_described(b.get("name", ""), b.get("description", ""), b.get("light", "homme"))
    return {"id": vid, "job": jobs.submit("voice_candidates", voice=vid)}


@app.post("/api/voices/prepare")
def prepare_voices(b: dict = Body(default={})):
    if b.get("voice"):
        voices.get(b["voice"])
    return jobs.submit("voice_prepare", voice=b.get("voice"))


@app.post("/api/voices/{vid}/candidates")
def more(vid):
    voices.get(vid)
    return jobs.submit("voice_candidates", voice=vid)


@app.post("/api/voices/{vid}/choose")
def choose(vid, b: dict = Body()):
    voices.choose(vid, int(b["n"]))
    return voices.get(vid)


@app.post("/api/voices/clone")
async def clone(name: str = Form(""), owner: str = Form(""), consent: str = Form("non"), transcript: str = Form(""), light: str = Form("homme"), file: UploadFile = File()):
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / ("voix" + Path(file.filename or "").suffix.lower()[:6])
        await _save_upload(file, p, 200 << 20)
        try:
            audio.decode(p)
        except RuntimeError:
            raise UserError("Cet enregistrement est illisible. Utilise un fichier WAV, MP3 ou M4A.")
        return {"id": voices.create_cloned(name, p, transcript, owner, consent == "oui", light)}


@app.delete("/api/voices/{vid}")
def drop_voice(vid):
    voices.delete(vid)
    return {"ok": True}


@app.post("/api/voices/{vid}/sample")
def sample(vid, b: dict = Body()):
    voices.get(vid)
    if not str(b.get("text", "")).strip():
        raise UserError("Écris une phrase à lire.")
    return jobs.submit("voice_sample", voice=vid, text=str(b["text"])[:600], emotion=b.get("emotion", "neutre"), style=str(b.get("style", ""))[:200], speed=float(b.get("speed", 1)),
                       pitch=float(b.get("pitch", 0)), take=int(b.get("take", 0)))


@app.get("/api/voices/last-sample")
def last_sample():
    import json
    f = config.VOICES / "ecoutes" / "derniere.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else None


@app.get("/voix/{rel:path}")
def voice_file(rel):
    return _file(config.VOICES, rel)


app.include_router(pilot.router)


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def unknown(rest):
    raise HTTPException(404, "Adresse inconnue")


if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")

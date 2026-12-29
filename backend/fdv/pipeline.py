"""Chaîne de production : recherche, scénario, voix, images, plans animés, musique, montage.
Chaque résultat porte la signature de ce qui l'a produit : relancer ne refait que ce qui a changé."""
import hashlib
import json
import re
import shutil
import time
from pathlib import Path

import httpx

from . import audio, config, db
from .engines import comfy, render, research, script, synth
from .engines.voice import engines as voice_engines
from .engines.voice import voices
from .engines.voice.narrator import Narrator
from .engines.voice.textfr import sentences
from .jobs import UserError, handler

BRIEF = {"prompt": "", "mode": "ia", "source_text": "", "duration": 60, "type": "documentaire-histoire", "style": "photorealiste", "voice": "homme-documentaire",
         "speed": 1.0, "pitch": 0.0, "format": "9:16", "quality": "equilibre", "subtitles": "mobile", "research": True, "review": True, "grade": "cinema", "grain": False,
         "vignette": False, "title_card": True, "outro": "", "music": "ia", "music_volume": .5, "ambience_volume": .35}
QUALITIES = {"rapide": ("Rapide", "Images animées par des mouvements de caméra"),
             "equilibre": ("Équilibré", "Un plan sur trois est une vraie vidéo IA"),
             "cinema": ("Cinéma", "Tous les plans sont de vraies vidéos IA")}


def folder(pid) -> Path:
    return config.PROJECTS / pid


def new_doc(brief) -> dict:
    b = {**BRIEF, **{k: v for k, v in brief.items() if k in BRIEF}}
    return {"brief": b, "script": {"title": "", "synopsis": "", "look": "", "music": "", "characters": [], "facts": []}, "sources": [], "scenes": [],
            "music": None, "warnings": [], "render": None, "poster": None}


def sig(*a):
    return hashlib.sha1(json.dumps(a, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:14]


def doc_of(pid):
    p = db.get_project(pid)
    if not p:
        raise UserError("Ce projet n'existe plus.")
    return p["doc"]


def patch_scene(pid, sid, fn):
    db.edit_project(pid, lambda d: fn(db.scene_of(d, sid)))


def warn(pid, *msgs):
    def f(d):
        for m in msgs:
            if m and m not in d["warnings"]:
                d["warnings"].append(m)
    if msgs:
        db.edit_project(pid, f)


# --- étapes ---
def do_script(ctx, pid):
    d = doc_of(pid)
    b, sources, notes = d["brief"], [], []
    if b["mode"] == "texte":
        sc, scenes = script.from_text(b)
    else:
        if not b["prompt"].strip():
            raise UserError("Décris d'abord la vidéo que tu veux.")
        if b["research"] and script.TYPES.get(b["type"], ("", False))[1]:
            ctx.progress(.02, "Recherche documentaire")
            try:
                sources = research.search(script.queries(b, ctx), check=ctx.check)
            except (httpx.HTTPError, KeyError, ValueError):
                notes.append("Recherche documentaire impossible (pas d'accès à Wikipédia) : les faits de cette vidéo ne sont pas vérifiés.")
            if not sources and not notes:
                notes.append("Aucune source trouvée : les faits de cette vidéo ne sont pas vérifiés.")
        sc, scenes = script.write(b, sources, ctx)

    def f(x):
        x.update(script=sc, scenes=scenes, sources=[{k: v for k, v in s.items() if k != "text"} for s in sources], warnings=notes, music=None, render=None)
    db.edit_project(pid, f)


def do_voices(ctx, pid, only=None):
    nar, base = Narrator(ctx), folder(pid)

    def run(light):
        scenes = [s for s in doc_of(pid)["scenes"] if only is None or s["id"] == only]
        used = set()
        for i, s in enumerate(scenes):
            ctx.progress(i / max(1, len(scenes)), f"Voix : plan {i + 1} sur {len(scenes)}")
            b = doc_of(pid)["brief"]
            v = nar.scene(base / "voix", s["narration"], s["voice"] or b["voice"], emotion=s["emotion"], speed=float(s["speed"] or b["speed"]),
                          pitch=float(b["pitch"]), options=s["line_opts"], light=light)
            if v["file"]:
                v["file"] = "voix/" + v["file"]
            used |= set(v.get("engines", []))
            patch_scene(pid, s["id"], lambda x: x["assets"].__setitem__("voice", v if v["file"] else None))
        return used
    t = time.time()
    used = run(False)
    if voice_engines.LIGHT.id in used and len(used) > 1:
        # Une panne en cours de route changerait de narrateur au milieu de la vidéo : on refait tout avec la voix de secours.
        nar.notes.append("La narration a été refaite entièrement avec la voix de secours pour garder un seul narrateur.")
        run(True)
    elif voice_engines.LIGHT.id in used and voice_engines.VOXCPM.id in nar.down:
        nar.notes.append(f"Voix légère utilisée à la place de VoxCPM2 : {nar.down[voice_engines.VOXCPM.id]}")
    warn(pid, *nar.notes)
    for e in {x["engine"] for x in nar.stats}:
        st = [x for x in nar.stats if x["engine"] == e]
        db.log_generation(pid, only, "voix", e, sum(x["took"] for x in st), max((x["vram_mb"] or 0 for x in st), default=0) or None, f"{len(st)} prise(s)")
    ctx.progress(1, "Voix terminées")


def image_sig(doc, s):
    refs = [c.get("ref") for c in doc["script"]["characters"] if c["id"] in s["characters"] and c.get("ref")]
    return sig(script.compose_prompt(doc, s), doc["brief"]["format"], s["seed"], refs)


def do_image(ctx, pid, sid, force=False):
    d = doc_of(pid)
    s = db.scene_of(d, sid)
    cur, k = s["assets"].get("image"), image_sig(d, s)
    if cur and not force and (cur.get("origin") == "import" or cur.get("sig") == k) and (folder(pid) / cur["file"]).exists():
        return
    refs = [folder(pid) / c["ref"] for c in d["script"]["characters"] if c["id"] in s["characters"] and c.get("ref")]
    if refs and not comfy.ready("klein")[0]:
        refs = []
        warn(pid, "FLUX.2 klein n'est pas installé : les personnages sont décrits par le texte, leur ressemblance peut varier.")
    rel = f"images/{sid}-{k}-{int(time.time())}.png"
    r = comfy.image(script.compose_prompt(d, s), d["brief"]["format"], s["seed"], folder(pid) / rel, ctx, refs)
    db.log_generation(pid, sid, "image", r["engine"], r["seconds"], r["vram_mb"])
    patch_scene(pid, sid, lambda x: x["assets"].update(image={"file": rel, "sig": k, "origin": "ia"}))


def wants_clip(doc, i) -> bool:
    s = doc["scenes"][i]
    if s["motion"] != "auto":
        return s["motion"] == "video"
    return {"rapide": False, "equilibre": i % 3 == 0, "cinema": True}[doc["brief"]["quality"]]


def do_clip(ctx, pid, sid, force=False):
    """Anime l'image du plan. Un plan long est prolongé : chaque suite repart de la dernière image."""
    d = doc_of(pid)
    s = db.scene_of(d, sid)
    img, cur = s["assets"].get("image"), s["assets"].get("clip")
    if cur and cur.get("origin") == "import" and not force:
        return
    if not img:
        raise UserError("Ce plan n'a pas d'image à animer.")
    need = next(x["duration"] for x in render.layout(d) if x["id"] == sid) + .7
    parts = max(1, min(3, -(-need // (comfy.CLIP_SECONDS * 1.35)))) if need else 1
    engine, prompt = config.load()["video_engine"], script.motion_prompt(s)
    k = sig(img["file"], prompt, d["brief"]["format"], s["seed"], engine, parts)
    if cur and not force and cur.get("sig") == k and (folder(pid) / cur["file"]).exists():
        return
    base, src, files = folder(pid) / "plans", folder(pid) / img["file"], []
    base.mkdir(parents=True, exist_ok=True)
    lo, hi = ctx._lo, ctx._hi
    t = 0
    for p in range(int(parts)):
        ctx.span(lo + (hi - lo) * p / parts, lo + (hi - lo) * (p + 1) / parts)
        f = base / f"{sid}-{k}-{p}.mp4"
        if not f.exists() or force:
            r = comfy.clip(prompt, d["brief"]["format"], s["seed"] + p, src, f, ctx)
            t += r["seconds"]
            db.log_generation(pid, sid, "vidéo", engine, r["seconds"], r["vram_mb"])
        files.append(f)
        src = base / f"{sid}-{k}-{p}.png"
        audio.ffmpeg(["-sseof", "-0.5", "-i", f, "-update", "1", "-q:v", "1", src])
    ctx.span(lo, hi)
    rel = f"plans/{sid}-{k}-{int(time.time())}.mp4"
    if len(files) == 1:
        shutil.copyfile(files[0], folder(pid) / rel)
    else:
        lst = base / f"{sid}.txt"
        lst.write_text("".join(f"file '{f.as_posix()}'\n" for f in files), "utf-8")
        audio.ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-an", folder(pid) / rel])
        lst.unlink()
    patch_scene(pid, sid, lambda x: x["assets"].update(clip={"file": rel, "sig": k, "origin": "ia"}))


def do_character(ctx, pid, cid):
    d = doc_of(pid)
    c = next((c for c in d["script"]["characters"] if c["id"] == cid), None)
    if not c:
        raise UserError("Personnage introuvable.")
    rel = f"personnages/{cid}-{int(time.time())}.png"
    style = script.STYLES[d["brief"]["style"]][1]
    r = comfy.image(f"Character reference, waist-up portrait of {c['look']}, facing camera, neutral expression, plain grey background, even soft light. {style}. No text.",
                    "4:5", int(time.time()) % 100000, folder(pid) / rel, ctx)
    db.log_generation(pid, None, "personnage", r["engine"], r["seconds"], r["vram_mb"], c["name"])
    db.edit_project(pid, lambda x: [y.__setitem__("ref", rel) for y in x["script"]["characters"] if y["id"] == cid])


def do_music(ctx, pid, force=False):
    d = doc_of(pid)
    kind, cur = d["brief"]["music"], d.get("music")
    if kind == "aucune":
        return db.edit_project(pid, lambda x: x.__setitem__("music", None))
    if cur and cur.get("origin") == "import" and not force:
        return
    total = sum(x["duration"] for x in render.layout(d))
    want = min(240, max(30, round(total / 15 + .5) * 15))
    if kind == "ia" and not comfy.ready("ace_step")[0]:
        kind = "nappe"
        warn(pid, "ACE-Step n'est pas installé : la musique est une nappe simple calculée par le logiciel, pas une composition IA.")
    k = sig(kind, d["script"]["music"], want)
    if cur and cur.get("sig") == k and not force and (folder(pid) / cur["file"]).exists():
        return
    (folder(pid) / "sons").mkdir(parents=True, exist_ok=True)
    seed, t = int(time.time()) % 100000 if force else 7, time.time()
    if kind == "ia":
        rel = f"sons/musique-{k}-{seed}.flac"
        tags = d["script"]["music"] or "cinematic ambient, strings, soft piano, slow, emotional"
        comfy.music(tags + ", instrumental, no vocals", want, seed, folder(pid) / rel, ctx)
    else:
        rel = f"sons/nappe-{k}-{seed}.wav"
        audio.save(folder(pid) / rel, synth.pad(want, "clair" if d["brief"]["type"] in ("humour", "publicite", "commercial", "tourisme", "educatif") else "cinema", seed))
    db.log_generation(pid, None, "musique", kind, time.time() - t)
    db.edit_project(pid, lambda x: x.__setitem__("music", {"file": rel, "sig": k, "origin": kind}))


def do_sfx(ctx, pid):
    if not comfy.ready("sfx")[0]:
        return
    d = doc_of(pid)
    for s in d["scenes"]:
        k = sig(s["sfx"])
        cur = s["assets"].get("sfx")
        if not s["sfx"].strip() or cur and (cur.get("origin") == "import" or cur.get("sig") == k):
            continue
        ctx.check()
        rel = f"sons/{s['id']}-{k}.flac"
        dur = next(x["duration"] for x in render.layout(d) if x["id"] == s["id"])
        r = comfy.sound(s["sfx"], dur, s["seed"], folder(pid) / rel, ctx)
        db.log_generation(pid, s["id"], "bruitage", "sfx", r["seconds"], r["vram_mb"])
        patch_scene(pid, s["id"], lambda x: x["assets"].update(sfx={"file": rel, "sig": k, "origin": "ia"}))


def do_render(ctx, pid, profile=None, codec="h264", container="mp4", subs=None, draft=False):
    d = doc_of(pid)
    if profile and profile not in render.PROFILES or codec not in ("h264", "h265") or container not in ("mp4", "mov"):
        raise UserError("Réglage d'export inconnu.")
    size = render.PROFILES[profile]["size"] if profile else render.FORMATS[d["brief"]["format"]]
    t = time.time()
    if draft:
        out = folder(pid) / "apercu.mp4"
    else:
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", d["script"]["title"] or "Ma vidéo").strip(" .")[:80] or "Ma vidéo"
        out, i = config.exports_dir() / f"{name}.{container}", 2
        while out.exists():
            out, i = config.exports_dir() / f"{name} ({i}).{container}", i + 1
    r = render.render(d, folder(pid), out, ctx, size=size, codec=codec, subs=subs, draft=draft)
    render.poster(out, folder(pid) / "affiche.jpg", min(2.0, r["duration"] / 2))
    db.log_generation(pid, None, "aperçu" if draft else "export", "ffmpeg", time.time() - t, detail=str(out))

    def f(x):
        x["poster"] = "affiche.jpg"
        x["preview" if draft else "render"] = {"file": str(out) if not draft else "apercu.mp4", "at": time.time(), "duration": r["duration"], "size": list(r["size"]), "codec": codec}
    db.edit_project(pid, f)


# --- tâches ---
@handler("script")
def job_script(ctx):
    do_script(ctx, ctx.project_id)


@handler("generate")
def job_generate(ctx, stop_after_script=False, export=True):
    """De la demande à la vidéo finie. Relancée, elle reprend là où elle s'était arrêtée."""
    pid = ctx.project_id
    if not doc_of(pid)["scenes"]:
        ctx.span(0, .1)
        do_script(ctx, pid)
        if stop_after_script:
            return
    ctx.span(.1, .25)
    do_voices(ctx, pid)
    d = doc_of(pid)
    for c in d["script"]["characters"]:
        if not c.get("ref") and comfy.ready("klein")[0]:
            ctx.progress(0.99, f"Portrait de {c['name']}")
            do_character(ctx, pid, c["id"])
    n = len(d["scenes"])
    clips = [i for i in range(n) if wants_clip(d, i)]
    mid = .85 if not clips else .4
    for i, s in enumerate(d["scenes"]):
        ctx.span(.25 + (mid - .25) * i / n, .25 + (mid - .25) * (i + 1) / n)
        ctx.progress(0, f"Image {i + 1} sur {n}")
        do_image(ctx, pid, s["id"])
    for j, i in enumerate(clips):
        ctx.span(mid + (.85 - mid) * j / len(clips), mid + (.85 - mid) * (j + 1) / len(clips))
        ctx.progress(0, f"Vidéo {j + 1} sur {len(clips)}")
        do_clip(ctx, pid, d["scenes"][i]["id"])
    ctx.span(.85, .9)
    ctx.progress(0, "Musique et bruitages")
    do_music(ctx, pid)
    do_sfx(ctx, pid)
    ctx.span(.9, 1)
    do_render(ctx, pid, draft=not export)


@handler("voices")
def job_voices(ctx, scene=None):
    do_voices(ctx, ctx.project_id, scene)


@handler("image")
def job_image(ctx, scene):
    ctx.progress(0, "Nouvelle image")
    patch_scene(ctx.project_id, scene, lambda s: s.__setitem__("seed", int(time.time()) % 1_000_000))
    do_image(ctx, ctx.project_id, scene, force=True)


@handler("clip")
def job_clip(ctx, scene):
    ctx.progress(0, "Animation du plan")
    do_clip(ctx, ctx.project_id, scene, force=True)
    patch_scene(ctx.project_id, scene, lambda s: s.__setitem__("motion", "video"))


@handler("character")
def job_character(ctx, character):
    ctx.progress(0, "Portrait de référence")
    do_character(ctx, ctx.project_id, character)


@handler("music")
def job_music(ctx):
    ctx.progress(0, "Musique")
    do_music(ctx, ctx.project_id, force=True)


@handler("rewrite")
def job_rewrite(ctx, scene, instruction):
    ctx.progress(.1, "Réécriture du plan")
    d = doc_of(ctx.project_id)
    new = script.rewrite(d, db.scene_of(d, scene), instruction, ctx)
    patch_scene(ctx.project_id, scene, lambda s: s.update(new))


@handler("render")
def job_render(ctx, **kw):
    do_render(ctx, ctx.project_id, **kw)


@handler("voice_candidates")
def job_candidates(ctx, voice):
    Narrator(ctx).candidates(voice)


@handler("voice_prepare")
def job_prepare(ctx, voice=None):
    """Fixe le timbre des voix qui n'ont pas encore d'enregistrement de référence, pour pouvoir les écouter et les comparer."""
    todo = [v["id"] for v in voices.listing() if not v["ready"] and voice in (None, v["id"])]
    nar = Narrator(ctx)
    for k, vid in enumerate(todo):
        ctx.span(k / len(todo), (k + 1) / len(todo))
        nar.reference(vid)


@handler("voice_sample")
def job_sample(ctx, voice, text, emotion="neutre", style="", speed=1.0, pitch=0.0, take=0):
    """Écoute d'une voix sur un texte libre, sans projet."""
    ctx.progress(.1, "Préparation de la voix")
    nar = Narrator(ctx)
    r = nar.scene(config.VOICES / "ecoutes", text[:600], voice, emotion=emotion, speed=speed, pitch=pitch, 
                  options={k: {"take": take, "style": style} for k in sentences(text[:600])})
    r["notes"] = nar.notes
    (config.VOICES / "ecoutes" / "derniere.json").write_text(json.dumps(r, ensure_ascii=False), "utf-8")


def export_wav(pid) -> Path:
    """Narration complète, calée sur la vidéo, en WAV 48 kHz 24 bits."""
    import numpy as np
    d = doc_of(pid)
    lay = render.layout(d)
    x = np.zeros(int(sum(p["duration"] for p in lay) * audio.SR) + 1, "float32")
    found = False
    for p, s in zip(lay, d["scenes"]):
        v = s["assets"].get("voice")
        if v and v.get("file"):
            y = audio.decode(folder(pid) / v["file"]) * s["volume"]
            a = int((p["start"] + p["voice_at"]) * audio.SR)
            y = y[:len(x) - a]
            x[a:a + len(y)] += y
            found = True
    if not found:
        raise UserError("La narration n'a pas encore été générée.")
    out = folder(pid) / "narration.wav"
    audio.save(out, x)
    return out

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
from .engines import cinema, comfy, controle, llm, render, research, script, synth, verite
from .engines.voice import engines as voice_engines
from .engines.voice import voices
from .engines.voice.narrator import Narrator
from .engines.voice.textfr import sentences
from .jobs import UserError, handler

BRIEF = {"prompt": "", "truth": "", "links": "", "mode": "ia", "source_text": "", "duration": 60, "type": "documentaire-histoire", "style": "photorealiste", "voice": "homme-documentaire",
         "speed": 1.0, "pitch": 0.0, "format": "9:16", "quality": "equilibre", "subtitles": "mobile", "research": True, "review": True, "grade": "cinema", "grain": False,
         "vignette": False, "title_card": True, "outro": "", "music": "ia", "music_volume": .4, "ambience_volume": .35}
QUALITIES = {"rapide": ("Rapide", "Images animées par des mouvements de caméra"),
             "equilibre": ("Équilibré", "Un plan sur trois est une vraie vidéo IA"),
             "cinema": ("Cinéma", "Tous les plans sont de vraies vidéos IA"),
             "ultra": ("Ultra", "Tout en vidéo IA, quatre essais par image et plans ratés refaits : compter une nuit pour quelques minutes")}
# essais par image, passages de correction des images, reprises d'un plan animé
EFFORT = {"rapide": (1, 1, 0), "equilibre": (2, 1, 1), "cinema": (3, 2, 1), "ultra": (4, 2, 2)}
KEEP_CLIP = 5       # note sous laquelle une image nette vaut mieux qu'un plan animé raté
KEEP_ALIVE = 3      # avec des gens ou des animaux : les figer en plein geste se voit plus qu'un défaut isolé


def folder(pid) -> Path:
    return config.PROJECTS / pid


def new_doc(brief) -> dict:
    b = {**BRIEF, **{k: v for k, v in brief.items() if k in BRIEF}}
    if "grain" not in brief and b["quality"] in ("cinema", "ultra") and b["style"] in script.REAL_STYLES:
        b["grain"] = True      # une texture commune à tous les plans : elle efface l'aspect trop lisse des images calculées
    return {"brief": b, "script": {"title": "", "synopsis": "", "look": "", "music": "", "characters": [], "places": [], "facts": []}, "sources": [], "scenes": [],
            "music": None, "warnings": [], "render": None, "poster": None, "quality": None}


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


def dialogue(doc, s) -> list[dict]:
    """Répliques du plan, chacune avec la voix de son personnage."""
    people = {c["id"]: c for c in doc["script"]["characters"]}
    return [{**l, "voice": people.get(l["who"], {}).get("voice") or doc["brief"]["voice"]} for l in s.get("dialogue") or [] if l["text"].strip()]


def spoken(doc, s) -> list[tuple]:
    """Ce qui doit être dit dans le plan : (phrase, voix)."""
    return [(t, s["voice"] or doc["brief"]["voice"]) for t in sentences(s["narration"])] + [(t, l["voice"]) for l in dialogue(doc, s) for t in sentences(l["text"])]


# --- étapes ---
def do_script(ctx, pid):
    d = doc_of(pid)
    b, sources, notes = d["brief"], [], []
    if b["mode"] == "texte":
        sc, scenes = script.from_text(b)
    else:
        if not b["prompt"].strip():
            raise UserError("Décris d'abord la vidéo que tu veux.")
        b = verite.fit(b)
        if b["truth"] == "vrai":
            try:
                sources, notes = verite.investigate(b, ctx)
            except httpx.HTTPError:
                raise UserError("La recherche de sources a échoué : vérifie ta connexion Internet. Rien n'a été écrit, pour ne rien inventer.")
        elif not b["truth"] and b["research"] and script.TYPES.get(b["type"], ("", False))[1]:
            ctx.progress(.02, "Recherche documentaire")
            try:
                sources = research.search(script.queries(b, ctx), check=ctx.check)
            except (httpx.HTTPError, KeyError, ValueError):
                notes.append("Recherche documentaire impossible (pas d'accès à Wikipédia) : les faits de cette vidéo ne sont pas vérifiés.")
            if not sources and not notes:
                notes.append("Aucune source trouvée : les faits de cette vidéo ne sont pas vérifiés.")
        sc, scenes = script.write({**b, **{f"_{k}": [x for x in d["script"].get(k, []) if x.get("kept")] for k in ("characters", "places")}}, sources, ctx)
        notes += sc.pop("notes", [])

    def f(x):
        x.update(script=sc, scenes=scenes, sources=[{k: v for k, v in s.items() if k != "text" or b.get("truth") == "vrai"} for s in sources], warnings=notes, music=None, render=None, quality=None)
        x["brief"]["type"] = b["type"]
    db.edit_project(pid, f)


def do_voices(ctx, pid, only=None):
    nar, base = Narrator(ctx), folder(pid)

    def run(light):
        scenes = [s for s in doc_of(pid)["scenes"] if only is None or s["id"] == only]
        used = set()
        for i, s in enumerate(scenes):
            ctx.progress(i / max(1, len(scenes)), f"Voix : plan {i + 1} sur {len(scenes)}")
            b = doc_of(pid)["brief"]
            pause, tone = voices.delivery(b["type"])
            v = nar.scene(base / "voix", s["narration"], s["voice"] or b["voice"], emotion=tone if s["emotion"] == "neutre" else s["emotion"], speed=float(s["speed"] or b["speed"]),
                          pitch=float(b["pitch"]), options=s["line_opts"], light=light, dialogue=dialogue(doc_of(pid), s), pause=pause)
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


TALK_PART, TALK_LOST = 72 / 25, 6 / 25       # InfiniteTalk : durée utile d'un morceau, et ce que le premier perd au raccord


def talk_parts(seconds) -> int:
    return max(1, -(-(round(seconds * 25) + 6) // 72))


def breathe(doc):
    """Voix plus courtes que la durée demandée : le temps manquant devient des silences de jeu, un regard après une réplique, un souffle après une phrase. Jamais plus qu'un film n'en mettrait."""
    b, sc = doc["brief"], doc["scenes"]
    if b["mode"] != "ia" or not sc or any(s["tail"] or s["assets"].get("image") for s in sc):
        return
    miss = b["duration"] - sum(x["duration"] for x in render.layout(doc))
    if miss < b["duration"] * .06:
        return
    room = [1.6 if s["dialogue"] else 1.5 if not s["narration"].strip() else .6 for s in sc]
    k = min(1, miss / sum(room))
    for s, r in zip(sc, room):
        s["tail"] = round(r * k, 2)
    for s, p in zip(sc, render.layout(doc)):
        # Un morceau de plan parlé coûte 9 min sur une RTX 3060 : pas pour une seconde de silence.
        over = p["duration"] - TALK_PART * (max(1, talk_parts(p["duration"])) - 1) + TALK_LOST
        if s["dialogue"] and talk_parts(p["duration"]) > 1 and over < 1.2 and s["tail"] - over > .5:
            s["tail"] = round(s["tail"] - min(s["tail"], over + .02), 2)


# --- images ---
def references(doc, s) -> list[str]:
    """Portraits des personnages du plan, puis décor : ce que le générateur doit reconnaître."""
    refs = [c["ref"] for c in doc["script"]["characters"] if c["id"] in s["characters"] and c.get("ref")]
    place = next((p for p in doc["script"].get("places", []) if p["id"] == s.get("place") and p.get("ref")), None)
    return (refs + ([place["ref"]] if refs and place else []))[:3]


def image_sig(doc, s):
    return sig(script.compose_prompt(doc, {**s, "fix": ""}), doc["brief"]["format"], s["seed"], references(doc, s))


def wanted(doc, s) -> str:
    """Ce que le contrôle doit retrouver dans l'image."""
    people = "; ".join(f"{c['name']}: {c['look']}" for c in doc["script"]["characters"] if c["id"] in s["characters"])
    return s["visual"] + (f"\nCharacters: {people}" if people else "") + era(doc)


def era(doc) -> str:
    intent = doc["script"].get("intent") or {}
    return f"\nTime and place: {intent.get('epoque', '')}, {intent.get('lieu', '')}" if intent.get("epoque") else ""


def climates(doc, s) -> list:
    """Climats admis pour ce plan. Rien à vérifier en intérieur."""
    place = next((p for p in doc["script"].get("places", []) if p["id"] == s.get("place")), {})
    return cinema.zones(s, place, (doc["script"].get("intent") or {}).get("climats") or [])


def avoid(doc):
    return (doc["script"].get("intent") or {}).get("erreurs_a_eviter") or []


def can_see(pid=None) -> bool:
    """Le contrôle par l'IA est-il possible ? Sinon on le dit, une fois."""
    if not config.load()["vision_check"]:
        return False
    ok, why = controle.available()
    if not ok and pid:
        warn(pid, f"Les images n'ont pas été contrôlées par l'IA : {why}")
    return ok


def is_photo(doc) -> bool:
    return doc["brief"]["style"] in script.REAL_STYLES


def judge(pid, fn, *a, **kw) -> dict | None:
    """Un contrôle impossible ne doit jamais arrêter la vidéo : l'élément reste « non vérifié »."""
    try:
        return fn(*a, **kw)
    except UserError as e:
        warn(pid, f"Contrôle par l'IA interrompu : {e}")
        return None


def keep(r):
    return {"score": r["score"], "issues": controle.words(r), "fix": r["fix"]} if r else {"score": None, "issues": "", "fix": ""}


def current(pid, a, k) -> bool:
    """Une image ou un plan des versions 0.1 n'a pas la même signature : il reste valable tant que son plan n'est pas modifié."""
    before = bool(a) and "score" not in a and not a.get("edited")
    return bool(a) and (a.get("origin") == "import" or before or a.get("sig") == k) and (folder(pid) / a["file"]).exists()


def do_images(ctx, pid, sids, force=False, effort=None):
    """Tire plusieurs essais par plan, les fait noter, garde le meilleur, et refait seulement ceux qui ont un défaut visible.
    Les essais sont groupés : la carte ne change de modèle qu'entre deux passages."""
    count, rounds, _ = effort or EFFORT[doc_of(pid)["brief"]["quality"]]
    see = can_see(pid)
    if not see:
        count, rounds = 1, 1
    # Un visage parlant coûte ensuite 9 min de calcul par morceau : son image mérite des essais de plus.
    more = 2 if see and rounds > 1 and any(db.scene_of(doc_of(pid), x).get("dialogue") for x in sids) else 0
    base, rounds = rounds, rounds + more
    todo, lo, hi = [], ctx._lo, ctx._hi
    for sid in sids:
        d = doc_of(pid)
        s = db.scene_of(d, sid)
        cur = s["assets"].get("image")
        if force or not current(pid, cur, image_sig(d, s)) or see and "tries" in cur and not cur.get("checked"):
            todo.append(sid)
    if todo and references_missing(doc_of(pid), todo):
        warn(pid, "FLUX.2 klein n'est pas installé : les personnages sont décrits par le texte, leur ressemblance peut varier.")
    for turn in range(rounds):
        if not todo:
            break
        a, b = lo + (hi - lo) * turn / rounds, lo + (hi - lo) * (turn + 1) / rounds
        for j, sid in enumerate(todo):
            for n in range(count):
                x = (j + n / count) / len(todo) * (.7 if see else 1)
                ctx.span(a + (b - a) * x, a + (b - a) * (x + (.7 if see else 1) / count / len(todo)))
                ctx.progress(0, ("Image" if not turn else "Correction de l'image") + f" {j + 1} sur {len(todo)}" + (f", essai {n + 1}" if count > 1 else ""))
                _try_image(ctx, pid, sid, turn * count + n, fresh=force and turn == 0 and n == 0)
        if not see:
            break
        again = []
        for j, sid in enumerate(todo):
            ctx.span(a + (b - a) * (.7 + .3 * j / len(todo)), a + (b - a) * (.7 + .3 * (j + 1) / len(todo)))
            ctx.progress(0, f"Contrôle de l'image {j + 1} sur {len(todo)}")
            best = _judge_images(ctx, pid, sid)
            if best is not None and best < controle.PASS and (turn + 1 < base or turn + 1 < rounds and db.scene_of(doc_of(pid), sid).get("dialogue")):
                again.append(sid)
        todo = again
    ctx.span(lo, hi)


def references_missing(doc, sids) -> bool:
    return any(references(doc, db.scene_of(doc, x)) for x in sids) and not comfy.ready("klein")[0]


def _try_image(ctx, pid, sid, n, fresh=False):
    """Un essai. Déjà fait avec les mêmes réglages : il est repris tel quel."""
    d = doc_of(pid)
    s = db.scene_of(d, sid)
    k, cur = image_sig(d, s), s["assets"].get("image")
    tries = [] if fresh or not cur or cur.get("sig") != k else cur.get("tries", [])
    if any(t["n"] == n and (folder(pid) / t["file"]).exists() for t in tries):
        return
    refs = [folder(pid) / x for x in references(d, s)] if comfy.ready("klein")[0] else []
    rel = f"images/{sid}-{k}-{n}-{int(time.time())}.png"
    r = comfy.image(script.compose_prompt(d, s), d["brief"]["format"], s["seed"] + n * 7919, folder(pid) / rel, ctx, refs)
    db.log_generation(pid, sid, "image", r["engine"], r["seconds"], r["vram_mb"])
    tries = tries + [{"n": n, "file": rel, "score": None, "issues": "", "seen": False}]
    # Le premier essai s'affiche tout de suite ; le contrôle choisira ensuite.
    head = tries[0] if len(tries) == 1 or not cur or cur.get("sig") != k else {"file": cur["file"], "score": cur.get("score"), "issues": cur.get("issues", "")}
    patch_scene(pid, sid, lambda x: x["assets"].update(image={"file": head["file"], "score": head["score"], "issues": head["issues"], "sig": k, "origin": "ia", "tries": tries, "checked": False}))


def _judge_images(ctx, pid, sid) -> float | None:
    d = doc_of(pid)
    s = db.scene_of(d, sid)
    im, fixes = s["assets"]["image"], []
    refs = [folder(pid) / x for x in references(d, s)]
    for t in im["tries"]:
        if t.get("seen") or not (folder(pid) / t["file"]).exists():
            continue
        r = judge(pid, controle.review_image, folder(pid) / t["file"], wanted(d, s), avoid=avoid(d), refs=refs, climates=climates(d, s), photo=is_photo(d), check=ctx.check)
        if r is None:
            return None
        t.update(keep(r), seen=True)
    known = [t for t in im["tries"] if t["score"] is not None]
    if not known:
        return None
    best = max(known, key=lambda t: t["score"])
    close = [t for t in known if t["score"] >= best["score"] - 1][:4]
    if len(close) > 1:
        k = judge(pid, controle.prefer, [folder(pid) / t["file"] for t in close], wanted(d, s), photo=is_photo(d), check=ctx.check)
        best = close[k] if k is not None else best

    def f(x):
        x["assets"]["image"] = {**im, "file": best["file"], "score": best["score"], "issues": best["issues"], "checked": True}
        if best["score"] < controle.PASS:
            x["fix"] = best.get("fix", "")
            if len(known) > 1 and all(controle.KINDS["mains"] in t["issues"] for t in known):
                # Aucune main réussie : on les éloigne du regard, comme le ferait un cadreur, au lieu de retirer la même image.
                x["fix"] = "Face and work are the focus, hands small in the frame and partly hidden behind the object. " + x["fix"]
    patch_scene(pid, sid, f)
    return best["score"]


# --- plans animés ---
def wants_clip(doc, i) -> bool:
    s = doc["scenes"][i]
    if s["motion"] != "auto":
        return s["motion"] == "video"
    if s.get("dialogue") and doc["brief"]["quality"] != "rapide" and comfy.ready("infinitetalk")[0]:
        return True
    return {"rapide": False, "equilibre": i % 3 == 0}.get(doc["brief"]["quality"], True)


def speaks(s) -> bool:
    """Un seul personnage parle à l'image et sa voix est prête : ses lèvres peuvent être synchronisées."""
    lines = (s["assets"].get("voice") or {}).get("lines", [])
    return bool(lines) and all(l.get("who") for l in lines) and len({l["who"] for l in lines}) == 1


def clip_plan(doc, s) -> dict:
    """Comment tourner le plan : moteur, nombre de morceaux, signature."""
    p = next(x for x in render.layout(doc) if x["id"] == s["id"])
    img, prompt = s["assets"].get("image"), script.motion_prompt(s)
    talk = speaks(s) and comfy.ready("infinitetalk")[0]
    engine = "infinitetalk" if talk else config.load()["video_engine"]
    if talk:
        parts, mood = talk_parts(p["duration"]), script.acting(s)
        prompt += f". Expression: {mood}, held until the end" if mood else ""
        extra = [s["assets"]["voice"]["file"], round(p["voice_at"], 3), round(p["duration"], 2)]
    else:
        once = comfy.CLIP_SECONDS * render.stretch(32 if comfy.ready("rife")[0] else 16)       # ce qu'un seul morceau peut couvrir
        parts, extra = int(max(1, min(3, -(-(p["duration"] + .3) // once)))), []
    return {"engine": engine, "prompt": prompt, "parts": int(parts), "place": p, "talk": talk, "fps": comfy.CLIP_FPS.get(engine, 16),
            "sig": sig(img["file"] if img else "", prompt, doc["brief"]["format"], s["seed"], engine, parts, *extra)}


def do_clips(ctx, pid, sids, force=False):
    """Tourne les plans, les fait contrôler, refait les ratés, puis affine ceux qui sont gardés. Un plan qui reste mauvais est remplacé par son image, avec un mouvement de caméra."""
    _match_motions(ctx, pid, sids)
    extra, see, lo, hi = EFFORT[doc_of(pid)["brief"]["quality"]][2], can_see(pid), ctx._lo, ctx._hi
    todo = []
    for sid in sids:
        d = doc_of(pid)
        s = db.scene_of(d, sid)
        cur = s["assets"].get("clip")
        if cur and cur.get("origin") == "import" and not force:
            continue
        if not s["assets"].get("image"):
            raise UserError("Ce plan n'a pas d'image à animer.")
        k = clip_plan(d, s)["sig"]
        if not force and (current(pid, cur, k) or (s["assets"].get("clip_refused") or {}).get("sig") == k):
            continue
        todo.append(sid)
    turns, base = (1 + extra if see else 1), int(time.time()) % 90000 + 10 if force else 0
    best = {}
    left = list(todo)
    for turn in range(turns):
        a, b = lo + (hi - lo) * .85 * turn / turns, lo + (hi - lo) * .85 * (turn + 1) / turns
        for j, sid in enumerate(left):
            ctx.span(a + (b - a) * .92 * j / len(left), a + (b - a) * .92 * (j + 1) / len(left))
            ctx.progress(0, ("Vidéo" if not turn else "Nouvelle prise") + f" {j + 1} sur {len(left)}")
            best.setdefault(sid, []).append({"files": _shoot(ctx, pid, sid, base + turn, turn > 0), "score": None, "issues": "", "take": turn})
        again = []
        for j, sid in enumerate(left):
            t = best[sid][-1]
            d = doc_of(pid)
            s = db.scene_of(d, sid)
            raw = _join(pid, sid, t["files"], clip_plan(d, s))
            t["raw"] = raw
            if see:
                ctx.span(a + (b - a) * (.92 + .08 * j / len(left)), a + (b - a) * (.92 + .08 * (j + 1) / len(left)))
                ctx.progress(0, f"Contrôle du plan {j + 1} sur {len(left)}")
                r = judge(pid, controle.review_clip, raw, wanted(d, s) + "\nMovement: " + s["motion_prompt"], empty=not script.peopled(s), until=clip_plan(d, s)["place"]["duration"], photo=is_photo(d), check=ctx.check)
                t.update({k: v for k, v in keep(r).items() if k != "fix"}, alive=bool(r and r.get("alive")))
            else:
                t["issues"] = " ; ".join(controle.measure_clip(raw))
            # Gardé tout de suite : on sait pourquoi une prise a été refusée, même si le calcul est interrompu.
            notes = [{"take": x["take"], "score": x["score"], "issues": x["issues"]} for x in best[sid]]
            patch_scene(pid, sid, lambda x, notes=notes: x["assets"].update(clip_tries=notes))
            if t["score"] is not None and t["score"] < controle.PASS and turn + 1 < turns:
                again.append(sid)
        left = again
        if not left:
            break
    for j, sid in enumerate(todo):
        ctx.span(lo + (hi - lo) * (.85 + .15 * j / len(todo)), lo + (hi - lo) * (.85 + .15 * (j + 1) / len(todo)))
        ctx.progress(0, f"Netteté et fluidité {j + 1} sur {len(todo)}")
        _keep_clip(ctx, pid, sid, max(best[sid], key=lambda t: -1 if t["score"] is None else t["score"]), force)
    ctx.span(lo, hi)


def _shoot(ctx, pid, sid, take, calm=False) -> list:
    """Une prise. Un plan long est prolongé : chaque suite repart de la dernière image. Un morceau déjà calculé est repris."""
    d = doc_of(pid)
    s = db.scene_of(d, sid)
    c, base = clip_plan(d, s), folder(pid) / "plans"
    base.mkdir(parents=True, exist_ok=True)
    src, files, fmt = folder(pid) / s["assets"]["image"]["file"], [], d["brief"]["format"]
    lo, hi, parts = ctx._lo, ctx._hi, c["parts"]
    if c["talk"]:
        sound = base / f"{sid}-{c['sig']}.wav"
        audio.ffmpeg(["-i", folder(pid) / s["assets"]["voice"]["file"], "-af", f"adelay={round(c['place']['voice_at'] * 1000)}:all=1,apad=whole_dur={c['place']['duration'] + 1.2:.2f}", "-ar", 16000, "-ac", 1, sound])
    for p in range(parts):
        ctx.span(lo + (hi - lo) * p / parts, lo + (hi - lo) * (p + 1) / parts)
        f = base / f"{sid}-{c['sig']}-t{take}-{p}.mp4"
        if not f.exists():
            seed = s["seed"] + p + take * 5003
            if c["talk"]:
                so_far = _glue(files, base / f"{sid}-avant.mp4", 9, 25) if files else None
                r = comfy.talk(c["prompt"] + ". The person speaks naturally, precise lip movements, small head movements, blinking", fmt, seed, src, sound, f, ctx, so_far)
            else:
                # Une seconde prise abandonne la consigne de mouvement : c'est elle qui fait apparaître des choses (« soldiers standing » dans une vallée vide).
                still = ". Very little happens: only the slightest natural movement, every object stays exactly where it is, nothing enters the picture" + ("" if script.peopled(s) else ". The place is completely deserted") if calm else ""
                if p and not calm:      # sans cela, chaque morceau rejoue le geste : l'homme rentre son bois, puis ressort avec
                    still = ". This is the next moment: the movement already under way goes on in the same direction, slows down and comes to rest, nobody turns back or starts again"
                r = comfy.clip((script.motion_prompt({**s, "motion_prompt": ""}) if calm else c["prompt"]) + still, fmt, seed, src, f, ctx)
            db.log_generation(pid, sid, "vidéo", c["engine"], r["seconds"], r["vram_mb"])
        files.append(f)
        if not c["talk"] and p + 1 < parts:
            src = f.with_suffix(".png")
            audio.ffmpeg(["-sseof", "-0.5", "-i", f, "-update", "1", "-q:v", "1", src])
    ctx.span(lo, hi)
    return files


def _glue(files, out, drop, fps):
    """Colle les morceaux d'un plan. Chaque suite commence par `drop` images déjà vues : elles sont retirées."""
    if len(files) == 1:
        shutil.copyfile(files[0], out)
        return out
    fc = "".join(f"[{k}:v]trim=start_frame={drop if k else 0},setpts=PTS-STARTPTS[v{k}];" for k in range(len(files))) + "".join(f"[v{k}]" for k in range(len(files))) + f"concat=n={len(files)}:v=1[v]"
    audio.ffmpeg([x for f in files for x in ("-i", f)] + ["-filter_complex", fc, "-map", "[v]", "-r", fps, "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p", "-an", out])
    return out


def _join(pid, sid, files, c):
    out = files[0].with_name(files[0].stem + "-brut.mp4")
    return _glue(files, out, 9 if c["talk"] else 1, c["fps"]) if not out.exists() else out


def _keep_clip(ctx, pid, sid, t, force):
    d = doc_of(pid)
    c = clip_plan(d, db.scene_of(d, sid))
    if t["score"] is not None and t["score"] < (KEEP_ALIVE if t.get("alive") else KEEP_CLIP) and not force and not c["talk"]:
        patch_scene(pid, sid, lambda x: x["assets"].update(clip=None, clip_refused={"sig": c["sig"], "issues": t["issues"], "score": t["score"]}))
        return
    if force and t["score"] is not None and t["score"] < KEEP_CLIP:      # demandé à la main : il est gardé, mais jamais en silence
        n = next(i for i, x in enumerate(d["scenes"]) if x["id"] == sid) + 1
        warn(pid, f"Plan {n} : la nouvelle prise a un défaut visible ({t['issues'] or 'rendu raté'}). Relance-la, ou choisis « image » pour ce plan.")
    rel, done = f"plans/{sid}-{c['sig']}-{int(time.time())}.mp4", []
    if comfy.can_polish():
        for k, f in enumerate(t["files"]):       # morceau par morceau : la mémoire ne dépend pas de la longueur du plan
            out = f.with_name(f.stem + "-net.mp4")
            if not out.exists():
                try:
                    r = comfy.polish(f, c["fps"], out, ctx)
                except UserError as e:
                    warn(pid, f"Finition des plans animés impossible, ils gardent leur netteté d'origine : {e}")
                    break
                if r is None:
                    break
                db.log_generation(pid, sid, "finition", r["engine"], r["seconds"], r["vram_mb"])
            done.append(out)
    if len(done) == len(t["files"]):
        fps = render.probe(done[0])["fps"]
        _glue(done, folder(pid) / rel, (9 if c["talk"] else 1) * round(fps / c["fps"]), round(fps))
    else:
        shutil.copyfile(t["raw"], folder(pid) / rel)
    patch_scene(pid, sid, lambda x: x["assets"].update(clip={"file": rel, "sig": c["sig"], "origin": "ia", "engine": c["engine"], "talk": c["talk"], "score": t["score"], "issues": t["issues"], "takes": t["take"] + 1}, clip_refused=None))


# --- références ---
def _best_of(ctx, pid, make, want, count):
    """Une référence sert à toute la vidéo : on en tire plusieurs et on garde la plus juste."""
    see = can_see()
    files = [make(n) for n in range(count if see else 1)]
    if not see:
        return files[0]
    marks = [judge(pid, controle.review_image, folder(pid) / f, want, photo=is_photo(doc_of(pid)), check=ctx.check) for f in files]
    return max(zip(files, marks), key=lambda x: x[1]["score"] if x[1] else -1)[0]


def do_place(ctx, pid, lid):
    d = doc_of(pid)
    p = next((x for x in d["script"].get("places", []) if x["id"] == lid), None)
    if not p:
        raise UserError("Décor introuvable.")
    look, at = f"Empty location, no people. {p['look']}. {p.get('light', '')}", int(time.time())

    def make(n):
        rel = f"decors/{lid}-{at}-{n}.png"
        r = comfy.image(f"wide establishing shot. {look}. {script.STYLES[d['brief']['style']][1]}. {script.REAL if is_photo(d) else ''}. No text.", d["brief"]["format"], at % 100000 + n * 7919, folder(pid) / rel, ctx)
        db.log_generation(pid, None, "décor", r["engine"], r["seconds"], r["vram_mb"], p["name"])
        return rel
    rel = _best_of(ctx, pid, make, look + era(d), 2)
    db.edit_project(pid, lambda x: [y.__setitem__("ref", rel) for y in x["script"]["places"] if y["id"] == lid])


def do_character(ctx, pid, cid):
    d = doc_of(pid)
    c = next((c for c in d["script"]["characters"] if c["id"] == cid), None)
    if not c:
        raise UserError("Personnage introuvable.")
    style, at = script.STYLES[d["brief"]["style"]][1], int(time.time())
    when = (d["script"].get("intent") or {}).get("epoque", "").strip()[:60]
    worn = f"Clothes made and fastened as in {when}. " if when else ""       # le portrait habille le personnage dans tous les plans

    def make(n):
        rel = f"personnages/{cid}-{at}-{n}.png"
        r = comfy.image(f"Waist-up portrait of one single person: {c['look']}. {worn}Facing the viewer, neutral expression, plain grey background, even soft light. {style}. {script.REAL if is_photo(d) else ''}. No text.",
                        "4:5", at % 100000 + n * 7919, folder(pid) / rel, ctx)
        db.log_generation(pid, None, "personnage", r["engine"], r["seconds"], r["vram_mb"], c["name"])
        return rel
    rel = _best_of(ctx, pid, make, f"Portrait of one single person on a plain grey background: {c['look']}" + (f"\nTime and place: {when}, in a photo studio" if when else ""), 1 if d["brief"]["quality"] == "rapide" else 3)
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


def _match_sounds(ctx, pid):
    """Une image réécrite ne garde pas les sons de l'ancienne : pas de feu qui crépite sous des mammifères endormis."""
    d = doc_of(pid)
    old = [s for s in d["scenes"] if s.get("sounds_old")]
    if not old or not llm.available()[0]:
        return
    ctx.progress(0, "Sons accordés aux nouvelles images")
    for s, r in zip(old, judge(pid, script.sounds_for, old, d["brief"], check=ctx.check) or []):
        def f(x, r=r):
            kept = x.get("ambience_kept")
            x.update(ambience=x["ambience"] if kept else r["ambience"], sounds=script.no_voice(r["sounds"]), sounds_old=False)
            kept or cinema.at_sea(x, next((p for p in d.get("script", {}).get("places", []) if p["id"] == x.get("place")), None))
        patch_scene(pid, s["id"], f)


def _match_motions(ctx, pid, sids):
    d = doc_of(pid)
    old = [s for s in d["scenes"] if s["id"] in sids and s.get("motion_old")]
    for s in [s for s in old if s.get("dialogue")]:
        patch_scene(pid, s["id"], lambda x: x.update(motion_prompt="the person speaks, small head movement", motion_old=False))
    old = [s for s in old if not s.get("dialogue")]
    if not old or not llm.available()[0]:
        return
    ctx.progress(0, "Mouvements accordés aux nouvelles images")
    for s, m in zip(old, judge(pid, script.motions_for, old, d["brief"], check=ctx.check) or []):
        patch_scene(pid, s["id"], lambda x, m=m: x.update(motion_prompt=m.strip(), motion_old=False))


def do_sfx(ctx, pid):
    """Fonds sonores réalistes et bruits des actions visibles. Sans le modèle, les fonds calculés du logiciel servent, et c'est dit."""
    _match_sounds(ctx, pid)
    d = doc_of(pid)
    if not comfy.ready("sfx")[0]:
        if any(s["ambience"] != "aucune" or s.get("sounds") or s["sfx"].strip() for s in d["scenes"]):
            warn(pid, "Stable Audio 3 n'est pas installé : les ambiances sont calculées par le logiciel et les bruitages sont absents.")
        return
    places, made, n = {p["id"]: p for p in d["script"].get("places", [])}, {}, len(d["scenes"])

    def make(prompt, seconds, seed, name, sid):
        """Un même son demandé deux fois n'est calculé qu'une fois."""
        k = sig(prompt, round(seconds), seed)
        rel = f"sons/{name}-{k}.flac"
        if k not in made and not (folder(pid) / rel).exists():
            r = comfy.sound(prompt, seconds, seed, folder(pid) / rel, ctx)
            db.log_generation(pid, sid, "bruitage", "sfx", r["seconds"], r["vram_mb"], prompt[:120])
        made[k] = rel
        return {"file": rel, "sig": k, "origin": "ia"}
    for i, (s, lay) in enumerate(zip(d["scenes"], render.layout(d))):
        ctx.progress(i / n)
        got, cur = {}, s["assets"].get("sfx")
        if s["sfx"].strip() and not (cur and cur.get("origin") == "import"):
            got["sfx"] = make(s["sfx"], min(12, lay["duration"]), 1, s["id"], s["id"])
        got["bed"] = None
        if s["ambience"] in synth.PROMPTS:
            inside = cinema.indoors(s, places.get(s.get("place")))
            got["bed"] = make(synth.PROMPTS[s["ambience"]] + (", heard from inside a room" if inside else ", wide open space") + ", continuous natural field recording, steady, no music, no voices", 11, 7, "fond", s["id"])
        got["sounds"] = [{**make(x["what"].strip().rstrip(".") + ", close realistic foley recording, no music, no voices", min(10, lay["duration"]) if x["when"] == "continu" else 4, 11 + j, s["id"], s["id"]),
                          "what": x["what"], "when": x["when"]} for j, x in enumerate(s.get("sounds") or []) if x["what"].strip()]
        patch_scene(pid, s["id"], lambda x: x["assets"].update(got))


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
    report = None
    if not draft:
        ctx.progress(1, "Contrôle final")
        report = quality(controle.final(out, d, render.layout(d), r["mix"]), d, r["mix"])
    db.log_generation(pid, None, "aperçu" if draft else "export", "ffmpeg", time.time() - t, detail=str(out))

    def f(x):
        x["poster"] = "affiche.jpg"
        if report is not None:
            x["quality"] = report
        x["preview" if draft else "render"] = {"file": str(out) if not draft else "apercu.mp4", "at": time.time(), "duration": r["duration"], "size": list(r["size"]), "codec": codec}
    db.edit_project(pid, f)


def quality(rows, doc, mix=None) -> dict:
    """Rapport final : défauts restants, corrections faites, et ce qui n'a pas pu être vérifié."""
    fixed, add = [], lambda level, area, text, scene=None: rows.append({"level": level, "area": area, "text": text, "scene": scene})
    seen = unseen = 0
    for i, s in enumerate(doc["scenes"]):
        a = s["assets"]
        im, cl, no = a.get("image") or {}, a.get("clip") if s["motion"] != "image" else None, a.get("clip_refused")
        shown = cl or im
        if s.get("corrected"):
            fixed.append({"text": s["corrected"], "scene": i})
        if im.get("score") is not None and len(im.get("tries", [])) > 1:
            first = min(im["tries"], key=lambda t: t["n"])
            if first.get("score") is not None and im["score"] > first["score"]:
                fixed.append({"text": f"Meilleure image choisie parmi {len(im['tries'])}" + (f" (écarté : {first['issues']})" if first.get("issues") else ""), "scene": i})
        if cl and cl.get("takes", 1) > 1:
            fixed.append({"text": f"Plan animé refait, prise {cl['takes']} gardée", "scene": i})
        if no and not cl:
            add("attention", "Image", f"Plan animé raté, remplacé par son image avec un mouvement de caméra : {no['issues'] or 'défaut visible'}", i)
        for l in (a.get("voice") or {}).get("lines", []):
            if l.get("takes", 1) > 1 and not l.get("doubt"):
                fixed.append({"text": f"Phrase relue {l['takes']} fois jusqu'à une prononciation correcte : « {l['text'][:60]} »", "scene": i})
        if shown.get("origin") != "ia":
            continue
        if shown.get("score") is None:
            unseen += 1
            if shown.get("issues"):
                add("attention", "Image", shown["issues"], i)
        else:
            seen += 1
            if shown["score"] < controle.PASS:
                add("defaut" if shown["score"] < 4 else "attention", "Image", shown["issues"] or "Rendu moins réaliste que le reste", i)
        if s.get("dialogue") and not (cl or {}).get("talk"):
            add("attention", "Lèvres", "Le personnage parle sans que ses lèvres bougent en même temps" + ("" if comfy.ready("infinitetalk")[0] else " : InfiniteTalk n'est pas installé"), i)
    if seen and not any(x["area"] == "Image" for x in rows):
        add("ok", "Image", f"{seen} plan(s) contrôlé(s) sans défaut visible")
    if unseen:
        add("inconnu", "Image", f"{unseen} plan(s) non contrôlé(s) par l'IA")
    for x in (mix or {}).get("lowered", []):
        fixed.append({"text": f"Fond sonore baissé de {x['by']:.0f} dB sous la voix", "scene": x["scene"]})
    bad, warnings = sum(x["level"] == "defaut" for x in rows), sum(x["level"] == "attention" for x in rows)
    rank = {"defaut": 0, "attention": 1, "inconnu": 2, "ok": 3}
    return {"score": round(max(0, 10 - 2 * bad - 5 * min(1, warnings / max(4, len(doc["scenes"])))), 1), "items": sorted(rows, key=lambda x: rank[x["level"]]), "fixed": fixed, "at": time.time()}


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
    db.edit_project(pid, breathe)
    d = doc_of(pid)
    n = len(d["scenes"])
    used = {c for s in d["scenes"] for c in s["characters"]}
    for c in d["script"]["characters"]:
        if c["id"] in used and not c.get("ref") and comfy.ready("klein")[0]:
            ctx.progress(0.99, f"Portrait de {c['name']}")
            do_character(ctx, pid, c["id"])
    for p in d["script"].get("places", []):
        if not p.get("ref") and comfy.ready("klein")[0] and sum(s.get("place") == p["id"] and bool(s["characters"]) for s in d["scenes"]) > 1:
            ctx.progress(0.99, f"Décor : {p['name']}")
            do_place(ctx, pid, p["id"])
    clips = [i for i in range(n) if wants_clip(d, i)]
    mid = .85 if not clips else .4
    ctx.span(.25, mid)
    do_images(ctx, pid, [s["id"] for s in d["scenes"]])
    if clips:
        ctx.span(mid, .85)
        do_clips(ctx, pid, [d["scenes"][i]["id"] for i in clips])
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
    do_images(ctx, ctx.project_id, [scene], force=True)


@handler("clip")
def job_clip(ctx, scene):
    ctx.progress(0, "Animation du plan")
    do_clips(ctx, ctx.project_id, [scene], force=True)
    patch_scene(ctx.project_id, scene, lambda s: s.__setitem__("motion", "video"))


@handler("character")
def job_character(ctx, character):
    ctx.progress(0, "Portrait de référence")
    do_character(ctx, ctx.project_id, character)


@handler("place")
def job_place(ctx, place):
    ctx.progress(0, "Décor de référence")
    do_place(ctx, ctx.project_id, place)


@handler("sounds")
def job_sounds(ctx):
    ctx.progress(0, "Ambiances et bruitages")
    do_sfx(ctx, ctx.project_id)


@handler("music")
def job_music(ctx):
    ctx.progress(0, "Musique")
    do_music(ctx, ctx.project_id, force=True)


@handler("rewrite")
def job_rewrite(ctx, scene, instruction):
    ctx.progress(.1, "Réécriture du plan")
    d = doc_of(ctx.project_id)
    new = script.rewrite(d, db.scene_of(d, scene), instruction, ctx)
    if d["brief"].get("truth") == "vrai" and new["narration"]:
        new.update(verite.recheck(d, new["narration"], ctx))
    patch_scene(ctx.project_id, scene, lambda s: s.update(new))


@handler("verify")
def job_verify(ctx, scene):
    """Revérifie un plan dont l'utilisateur a changé le texte. Rien n'est réécrit : les phrases sans preuve sont signalées."""
    d = doc_of(ctx.project_id)
    ctx.progress(.1, "Vérification des phrases")
    rows = sentences(db.scene_of(d, scene)["narration"])
    if not d["sources"] or not rows:
        raise UserError("Ce plan n'a ni texte ni source à vérifier.")
    got = verite.verify(rows, d["sources"], ctx)
    proofs = [{"text": t, **p} for t, v in zip(rows, got) if v["ok"] for p in v["proofs"]]
    patch_scene(ctx.project_id, scene, lambda s: s.update(
        proofs=proofs, sources=list(dict.fromkeys(p["source"] for p in proofs)), nature="source" if proofs else "a_verifier",
        cleared=[t for t, v in zip(rows, got) if v["ok"]], checks=[f"{v['why']} « {t} »" for t, v in zip(rows, got) if not v["ok"]]))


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

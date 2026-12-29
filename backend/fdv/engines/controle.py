"""Contrôle qualité. Deux regards : des mesures sans IA (noir, flou, image figée, saut, dérive des couleurs, niveaux sonores)
et l'œil du modèle local (mains, visages, anatomie, anachronismes). Ce qui n'a pas pu être vérifié est dit, jamais compté comme bon."""
import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .. import audio, config
from ..jobs import UserError
from . import llm

KINDS = {"mains": "Mains ou doigts incorrects", "visage": "Visage déformé", "anatomie": "Anatomie impossible", "double": "Sujet ou partie du corps en double", "objet": "Objet déformé",
         "flottant": "Élément qui flotte", "lumiere": "Lumière ou ombres incohérentes", "epoque": "Anachronisme", "science": "Erreur scientifique", "sujet": "Ne montre pas ce qui est demandé", "lieu": "Paysage ou architecture d'une autre région",
         "texte": "Texte ou logo parasite", "artificiel": "Rendu artificiel", "materiel": "Matériel de tournage visible", "continuite": "Personnage ou décor différent"}
# Sans objet pour un dessin ou une peinture
PHOTO_ONLY = {"artificiel", "lumiere"}
BODY = {"mains", "visage", "anatomie", "double"}      # ce que l'œil humain ne pardonne pas
PASS = 7


def available():
    return llm.available()


# --- mesures sans IA ---
def _frames(src, w=160, count=None, color=False):
    """Images réduites, en gris ou en couleur : tableau (n, h, w[, 3])."""
    from .render import probe
    p = probe(src)
    if not p["width"]:
        raise RuntimeError("image illisible")
    h = max(2, round(w * p["height"] / p["width"] / 2) * 2)
    out = audio.ffmpeg(["-i", src, "-vf", f"scale={w}:{h}:flags=area", *(["-frames:v", count] if count else []), "-fps_mode", "passthrough", "-pix_fmt", "rgb24" if color else "gray", "-f", "rawvideo", "-"])
    return np.frombuffer(out, "uint8").reshape((-1, h, w, 3) if color else (-1, h, w)).astype("float32")


def measure_image(src) -> list[str]:
    """Défauts techniques d'une image, en clair."""
    x = _frames(src, 512, 1)[0]
    out = []
    if x.mean() < 6:
        return ["Image noire"]
    if x.std() < 5:
        return ["Image presque unie"]
    # Netteté des 5 % de zones les plus détaillées : un arrière-plan flou voulu ne compte pas.
    lap = np.abs(4 * x[1:-1, 1:-1] - x[:-2, 1:-1] - x[2:, 1:-1] - x[1:-1, :-2] - x[1:-1, 2:])
    h, w = (n // 16 * 16 for n in lap.shape)
    blocks = lap[:h, :w].reshape(h // 16, 16, w // 16, 16).mean((1, 3)).ravel()
    if np.quantile(blocks, .95) < 3.0:
        out.append("Image floue")
    for side in (x[:6], x[-6:], x[:, :6], x[:, -6:]):
        if side.max() < 8 and x.mean() > 25:
            out.append("Bande noire au bord")
            break
    return out


def measure_clip(src) -> list[str]:
    """Défauts techniques d'un plan animé."""
    x = _frames(src, 128, color=True)
    if len(x) < 8:
        return ["Plan trop court"]
    g = x.mean(3)
    d = np.abs(np.diff(g, axis=0)).mean((1, 2))
    out, med = [], float(np.median(d))
    if g[len(g) // 4:].mean() < 5:
        out.append("Plan noir")
    if np.mean(d < .12) > .5:
        out.append("Plan figé")
    near = np.array([np.median(d[max(0, i - 6):i + 7]) for i in range(len(d))])
    if np.any((d > 14) & (d > 6 * np.maximum(near, .4))):
        out.append("Saut brutal au milieu du plan")
    lum = g.mean((1, 2))
    flick = np.abs(np.diff(lum, 2))
    if float(np.median(flick)) > 1.6 and med > .3:
        out.append("Scintillement")
    drift = np.abs(x[-4:].mean((0, 1, 2)) - x[:4].mean((0, 1, 2)))
    if drift.max() - drift.min() > 26:
        out.append("Couleurs qui dérivent pendant le plan")
    return out


# --- l'œil du modèle ---
def _shot(src, tmp, name, at=None, vf=None, side=1024) -> str:
    """Vue JPEG en base64."""
    f = Path(tmp) / f"{name}.jpg"
    scale = f"scale='if(gt(iw,ih),{side},-2)':'if(gt(iw,ih),-2,{side})':flags=lanczos"
    audio.ffmpeg([*(["-ss", f"{at:.3f}"] if at else []), "-i", src, "-frames:v", 1, "-vf", ",".join(x for x in (vf, scale) if x), "-q:v", 3, f])
    return base64.b64encode(f.read_bytes()).decode()


_SYS = ("You are the picky quality supervisor of a film studio. You inspect AI-generated pictures before broadcast. You report only what you can actually see, with its location. "
        "You never invent a defect to look strict, and you never forgive a visible one.")


def _ask(prompt, images, check=None, extra=None):
    from .script import I, S, _arr, _enum, _obj
    r = llm.ask_json(_SYS, prompt, _obj(seen=S, subjects=_arr(_obj(what=S, left_end=S, right_end=S, heads=I, limbs=S), hi=8), defects=_arr(_obj(kind=_enum(KINDS), where=S, detail=S, severity=I), hi=6), matches={"type": "boolean"}, realism=I, fix=S, **(extra or {})),
                     temperature=.1, check=check, images=images)
    for x in r["subjects"]:      # recompté ici : le modèle décrit parfois deux têtes sans en tirer la conclusion
        if x["heads"] > 1 and not any(d["kind"] in ("double", "anatomie") and d["severity"] >= 3 for d in r["defects"]):
            r["defects"].append({"kind": "double", "where": x["what"][:80], "detail": f"{x['heads']} têtes sur un seul corps", "severity": 3})
            r["fix"] = r["fix"] or "each body has exactly one single head"
    for d in r["defects"]:
        d["severity"] = min(3, max(1, d["severity"]))
    r["realism"] = min(10, max(0, r["realism"]))
    return r


_GUIDE = """Work in this order.
1. "seen": describe in one or two sentences what is really in the picture, before reading anything into it.
2. "subjects": every person or animal large enough to judge, from left to right, one entry per BODY. Follow the outline of the body from one end to the other: "left_end" and "right_end" say what is really there (head, tail, back, hidden...).
 "heads": number of heads attached to this one body. "limbs": arms or legs that you can see, and the number of fingers of clearly visible hands. Empty list if there is no living being.
3. "defects": visible errors only. kind: mains = hands, visage = face, anatomie = extra, missing or fused limbs, double = duplicated head, body part or cloned subject, objet = broken or melted object, flottant = floating element,
 lumiere = inconsistent light or shadow, epoque = anachronism, science = scientifically wrong, sujet = main subject missing or wrong, texte = stray text, artificiel = plastic, CGI or painted look, materiel = film equipment, continuite = differs from the reference.
 severity: 3 = any viewer would notice at once, 2 = noticeable on a second look, 1 = minor. "detail" and "where" in French, one short phrase each. Empty list if nothing is wrong.
4. "matches": does it show the main subject and action of the request?
5. "realism": 0 to 10, 10 = indistinguishable from a real photograph.
6. "fix": one short English phrase to ADD to the generation prompt so the worst defect disappears, stated positively (what must be seen, with exact numbers). Empty if no defect.
Every "where" and "detail" is written in French."""


_PLACE = """
7. "region": looking only at the vegetation, soil, light and buildings of picture 1, which real region and climate of the world does it look like? One short phrase, in French.
 "region_ok": could it really be the requested place and period? False if the plants, soil or building materials belong elsewhere. True if no place is requested or if the background cannot be judged.
 "region_fix": if false, the vegetation, soil and building materials that must be seen instead, in English, 15 words maximum. Otherwise empty.
8. "asked": number of people or animals that the request states explicitly, 0 if it gives no exact number. "count": number really visible in picture 1."""


def _place(r):
    """Le lieu et le nombre de sujets sont demandés à part : interrogé seulement sur les « défauts », le modèle laisse passer une savane en Gaule."""
    if r.get("region_ok") is False:
        r["defects"].append({"kind": "lieu", "where": "", "detail": f"on dirait : {r['region'][:80]}", "severity": 2})
        r["fix"] = ". ".join(x for x in (r["region_fix"].strip().rstrip("."), r["fix"].strip()) if x)
    if 0 < r.get("asked", 0) <= 8 and r["count"] != r["asked"] and not any(d["kind"] == "sujet" for d in r["defects"]):
        r["defects"].append({"kind": "sujet", "where": "", "detail": f"{r['count']} au lieu de {r['asked']}", "severity": 2})


def score(r, tech=(), photo=True, strict=False) -> float:
    """Note sur 10. Un défaut majeur suffit à refuser l'image, quelle que soit son allure générale.
    strict : pour une image fixe, vite refaite, une main, un visage ou un lieu faux suffit aussi. Un plan animé coûte six minutes : il garde le barème courant."""
    bad = [d for d in r["defects"] if photo or d["kind"] not in PHOTO_ONLY]
    # L'aspect artificiel est déjà compté par le réalisme : seul un cas flagrant pèse en plus.
    s = 10 - sum({1: .4, 2: 3.1 if strict and d["kind"] in ("mains", "visage", "lieu") else 2 if d["kind"] in BODY else 1.2, 3: 4}[d["severity"]] for d in bad if d["kind"] != "artificiel" or d["severity"] == 3) - 4 * (not r["matches"]) - 3 * len(tech)
    if photo:
        s -= max(0, 7 - r["realism"]) * .6
    return round(max(0, min(10, s)), 1)


def review_image(src, wanted, *, avoid=(), refs=(), photo=True, check=None) -> dict:
    """Examine une image. wanted : ce qu'elle doit montrer. refs : portraits ou décor de référence. Renvoie {score, defects, fix, tech}."""
    from .script import I, S
    tech = measure_image(src)
    with tempfile.TemporaryDirectory() as t:
        views = [_shot(src, t, "all")]
        # Deux moitiés agrandies : une main ou un visage y occupe assez de place pour être jugé.
        from .render import probe
        p = probe(src)
        tall = (p["height"] or 1) >= (p["width"] or 1)
        views += [_shot(src, t, f"z{k}", vf=f"crop=iw:ih*0.55:0:ih*{y}" if tall else f"crop=iw*0.55:ih:iw*{y}:0") for k, y in enumerate((0, .45))]
        ref = [_shot(r, t, f"r{k}", side=640) for k, r in enumerate(list(refs)[:2])]
        ask = (f"Picture 1 is the whole picture. Pictures 2 and 3 are enlarged halves of the SAME picture, to inspect details: they are not extra subjects.\n"
               + (f"The last {len(ref)} picture(s) are references: the same character or place must be recognisable in picture 1. Report a clear difference as continuite.\n" if ref else "")
               + f"\nRequested picture:\n{wanted}\n" + (f"\nTypical mistakes for this topic: {'; '.join(avoid)}\n" if avoid else "") + "\n" + _GUIDE + _PLACE)
        r = _ask(ask, views + ref, check, {"region": S, "region_ok": {"type": "boolean"}, "region_fix": S, "asked": I, "count": I})
        _place(r)
    return {"score": score(r, tech, photo, strict=True), "defects": r["defects"], "fix": r["fix"].strip()[:200], "tech": tech, "seen": r["seen"], "realism": r["realism"], "matches": r["matches"]}


def prefer(files, wanted, *, photo=True, check=None) -> int | None:
    """La meilleure de plusieurs images presque à égalité. La question est posée dans les deux ordres : si la réponse change, elle dépend de la place des images et non de leur qualité, et elle est ignorée (None)."""
    a = _best(files, wanted, photo, check)
    b = len(files) - 1 - _best(files[::-1], wanted, photo, check)
    return a if a == b else None


def _best(files, wanted, photo, check) -> int:
    from .script import I, S, _arr, _obj
    with tempfile.TemporaryDirectory() as t:
        views = [_shot(f, t, str(k), side=896) for k, f in enumerate(files)]
        r = llm.ask_json(_SYS, f"""These {len(files)} pictures, in order, are alternatives for the same shot of a film:
{wanted}

For each one, in one sentence: {'what looks computer-generated or wrong, and what looks like a real photograph' if photo else 'its errors and its qualities'}.
Then "best": the number (1 to {len(files)}) of the one a demanding director would keep: correct anatomy first, then {'closest to a real photograph' if photo else 'visual quality'}, then fidelity to the request.""",
                         _obj(notes=_arr(S, len(files), len(files)), best=I), temperature=.1, check=check, images=views)
    return min(len(files), max(1, r["best"])) - 1


def review_clip(src, wanted, *, photo=True, check=None) -> dict:
    """Examine un plan animé sur cinq instants : ce qui change de forme entre deux instants est un défaut."""
    from .render import probe
    tech, dur = measure_clip(src), probe(src)["duration"]
    with tempfile.TemporaryDirectory() as t:
        views = [_shot(src, t, str(k), at=dur * f, side=768) for k, f in enumerate((0, .25, .5, .75, .94))]
        r = _ask(f"These 5 pictures are successive instants of ONE continuous shot, in order. Requested shot:\n{wanted}\n\n"
                 "Compare them carefully: the same subjects must keep their identity, number, shape, limbs and size. Report anything that melts, splits, merges, appears or disappears without reason, "
                 "grows an extra limb or moves in a physically impossible way. Normal movement, a camera move and motion blur are not defects.\n\n" + _GUIDE, views, check)
    return {"score": score(r, tech, photo), "defects": r["defects"], "fix": r["fix"].strip()[:200], "tech": tech, "seen": r["seen"], "realism": r["realism"], "matches": r["matches"]}


def words(r) -> str:
    """Défauts d'un examen, lisibles d'un coup d'œil."""
    return " ; ".join(list(r.get("tech", [])) + [f"{KINDS[d['kind']]} ({d['detail']})" if d["detail"] else KINDS[d["kind"]] for d in r.get("defects", []) if d["severity"] >= 2])


# --- vidéo finale ---
def loudness(path) -> dict:
    r = subprocess.run([config.tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, **config.NO_WINDOW)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr.decode("utf-8", "replace"))
    if not m:
        return {}
    d = json.loads(m[0])
    num = lambda k: float(d[k]) if "inf" not in d[k] else None
    return {"lufs": num("input_i"), "peak": num("input_tp"), "range": num("input_lra")}


def final(video, doc, lay, mix=None) -> list[dict]:
    """Contrôle du fichier exporté, tel qu'il sera publié. Renvoie des lignes {level, area, text, scene?}."""
    from .render import probe
    out = []
    add = lambda level, area, text, scene=None: out.append({"level": level, "area": area, "text": text, "scene": scene})
    p, total = probe(video), sum(x["duration"] for x in lay)
    if not p["width"]:
        raise UserError("La vidéo exportée est illisible.")
    add("ok" if abs(p["duration"] - total) < .15 else "defaut", "Montage", f"Durée {p['duration']:.1f} s pour {total:.1f} s prévues".replace(".", ","))
    want = doc["brief"].get("duration")
    if doc["brief"]["mode"] == "ia" and want and abs(total - want) > max(4, want * .15):
        add("attention", "Demande", f"Durée demandée {want} s, obtenue {total:.0f} s")
    j = subprocess.run([config.tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(video), "-vf", "scale=320:-2,blackdetect=d=0.6:pix_th=0.06:pic_th=0.99,freezedetect=n=-68dB:d=2.5", "-an", "-f", "null", "-"],
                       capture_output=True, **config.NO_WINDOW).stderr.decode("utf-8", "replace")
    at = lambda t: next((k for k, x in enumerate(lay) if x["start"] <= t < x["start"] + x["duration"]), len(lay) - 1)
    faults = 0
    for a, d in re.findall(r"black_start:([\d.]+).*?black_duration:([\d.]+)", j):
        a, d = float(a), float(d)
        if a > .1 and a + d < total - 1.0 and d > 1.1:
            faults += 1
            add("defaut", "Montage", f"Écran noir de {d:.1f} s à {a:.1f} s".replace(".", ","), at(a))
    for a in re.findall(r"freeze_start: ([\d.]+)", j):
        k = at(float(a))
        if doc["scenes"][k]["camera"] != "fixe":
            faults += 1
            add("attention", "Montage", f"Image immobile à {float(a):.0f} s", k)
    if not faults:
        add("ok", "Montage", "Aucun écran noir ni image figée")
    voiced = any((s["assets"].get("voice") or {}).get("file") for s in doc["scenes"])
    lv = loudness(video)
    if lv.get("lufs") is None:
        add("defaut" if voiced else "ok", "Son", "Aucun son" if voiced else "Vidéo muette")
    else:
        good = abs(lv["lufs"] + 14) < 1.8 and lv["peak"] is not None and lv["peak"] <= -.5
        add("ok" if good else "attention", "Son", f"Niveau {lv['lufs']:.1f} LUFS, crête {lv['peak']:.1f} dB (cible -14 LUFS, sous -0,5 dB)".replace(".", ","))
    if mix and mix.get("lines"):
        low = [x for x in mix["lines"] if x["margin"] < 8]
        for x in low[:6]:
            add("attention", "Son", f"Voix peu détachée du fond : {x['margin']:.0f} dB d'écart", x["scene"])
        if not low:
            add("ok", "Son", f"Voix toujours au-dessus du fond, d'au moins {min(x['margin'] for x in mix['lines']):.0f} dB")
    for i, s in enumerate(doc["scenes"]):
        for l in (s["assets"].get("voice") or {}).get("lines", []):
            if l.get("doubt"):
                add("attention", "Voix", f"Prononciation à réécouter : « {l['text'][:70]} »", i)
            if l["end"] > l["start"] and len(l["text"]) / (l["end"] - l["start"]) > 24:
                add("attention", "Sous-titres", f"Lecture très rapide : « {l['text'][:70]} »", i)
        for c in s.get("checks", []):
            add("attention", "Faits", c, i)
    if voiced and not any(x["area"] == "Voix" for x in out):
        known = [l.get("wer") for s in doc["scenes"] for l in (s["assets"].get("voice") or {}).get("lines", [])]
        add(*(("ok", "Voix", "Toutes les phrases relues sans faute repérée") if known and all(w is not None for w in known) else ("inconnu", "Voix", "Prononciation non vérifiée : le contrôle des voix n'est pas installé")))
    return out

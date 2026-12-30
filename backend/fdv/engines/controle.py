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
                     temperature=.1, check=check, images=images, limit=2000)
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
4. "matches": does it show the main subject and action of the request? The side from which people are seen (front, profile, back) never matters: it is not a defect either.
5. "realism": 0 to 10, 10 = indistinguishable from a real photograph.
6. "fix": one short English phrase to ADD to the generation prompt so the worst defect disappears, stated positively (only what must be seen, with exact numbers; never name the thing to remove). Empty if no defect.
Every "where" and "detail" is written in French."""


CLIMATES = {"tempere": "temperate: oak or beech woods, damp green grass, dark soil", "mediterraneen": "mediterranean: olive trees, garrigue, pale dry stone", "continental_froid": "cold continental: birch, fir, steppe, snow",
            "montagne": "high mountains: rock, alpine meadows, snow peaks", "polaire": "ice and tundra", "desert": "desert: sand, bare rock, no trees", "savane": "savanna: ochre earth, dry yellow grass, flat-topped acacia trees",
            "tropical": "tropical: palms, bamboo, jungle, red earth", "ville": "city, almost no vegetation", "mer": "open sea or under water", "espace": "outer space or another planet", "invisible": "indoors, or background too blurred or too close to tell"}

_PLACE = """You are a geographer and botanist. Look only at the plants, soil and buildings of this picture. Do not guess what the author wanted.
"trees": the trees and plants that you really see. "ground": colour and nature of the soil. "walls": building materials.
"climate": the climate zone where such a landscape exists. "second": another possible zone, or the same one.
"people": number of persons or large animals in the foreground or middle distance. Do not count tiny or blurred silhouettes far away.
"zip": true if you see a zip fastener on a garment.
"garments": the clothes and headgear of the people, by their usual names. "glass": true if a window of a building has glass panes. "chimney": true if you see a fireplace built into a wall, or a chimney. A fire on the ground = false.
"fittings": how the clothes are closed (buttons, laces, zip...), and the taps, lamps, sockets and small objects of the room, as you see them."""
_MODERN = r"\bzip\w*|velcro|plastic|polyester|\bnylon|power outlet|light switch|wall switch|wall plug|electrical? (?:socket|outlet)|sneakers?|smartphone|\bled\b|wrist ?watch|fluorescent|television"
_OLD = r"\b(?:[1-9]\d{2}|1[0-8]\d{2}|19[0-2]\d)\b|avant (?:J|notre)|\bav\. ?J|antiqu|médiév|moyen[- ]âge|gaul|romain|préhist|napol"
_BEFORE = r"\b(?:[1-9]\d{2}|1[0-7]\d{2})\b|avant (?:J|notre)|\bav\. ?J|antiqu|médiév|moyen[- ]âge|gaul|romain|préhist|âge d[ue]"       # avant les vêtements d'usine
_ANCIENT = r"avant (?:J|notre)|\bav\. ?J|gaul|préhist|néolith|âge d[ue]"       # ni vitres ni colombages ; Rome avait déjà quelques vitres
_SEWN = r"\b(?:hoodies?|hooded (?:sweat\w*|jackets?)|sweat ?shirts?|t-?shirts?|jeans|denim|tracksuits?|baseball caps?|fedoras?|trench ?coats?|puffer|parkas?|neckties?)\b"
_NEGATIVE = r"\b(?:remove|delete|erase|eliminate|avoid|without|instead|replace|get rid|do not|don't|not|no|never|fewer|less)\b"


def _positive(fix) -> str:
    """« remove all glass bottles » fait dessiner des bouteilles : le générateur ne comprend que ce qu'on doit voir."""
    return ". ".join(x.strip() for x in re.split(r"[.;,]\s+|[.;,]$", fix) if x.strip() and not re.search(_NEGATIVE, x, re.I))


def _place(r, view, climates, asked, check=None, period=""):
    """Le lieu et le nombre de sujets sont regardés à part, sans dire au modèle ce qu'on attend : sinon il répond ce qu'on espère. La comparaison est faite ici."""
    from .script import I, S, _enum, _obj
    zones = [k for k in CLIMATES if k not in ("espace", "mer") or k in climates]      # sinon un village poussiéreux devient « espace »
    p = llm.ask_json(_SYS, _PLACE, _obj(trees=S, ground=S, walls=S, climate=_enum(zones), second=_enum(zones), people=I, zip={"type": "boolean"}, garments=S, glass={"type": "boolean"}, chimney={"type": "boolean"}, fittings=S), temperature=.1, check=check, images=[view], limit=600,
                     silent={"trees": "", "ground": "", "walls": "", "climate": "invisible", "second": "invisible", "people": asked, "zip": False, "garments": "", "glass": False, "chimney": False, "fittings": ""})
    if climates == ["mer"]:
        # En pleine mer, le modèle répond par la température (« continental froid ») : seule la terre ferme est une erreur.
        ashore = re.search(r"(?<!no )(?<!without )(?<!not )\b(?:trees?|oaks?|palms?|grass|bushes|forest|meadow|soil|sand)\b", f"{p['trees']} . {p['ground']}", re.I)
        if ashore:
            r["defects"].append({"kind": "lieu", "where": "", "detail": "de la terre ferme en pleine mer", "severity": 2})
            r["fix"] = "open water all around up to the horizon" + (". " + r["fix"] if r["fix"] else "")
    elif climates and "invisible" != p["climate"] and not {p["climate"], p["second"]} & set(climates):
        r["defects"].append({"kind": "lieu", "where": "", "detail": f"paysage de type {p['climate']}", "severity": 2})
        r["fix"] = ". ".join(x for x in (CLIMATES[climates[0]].split(": ", 1)[-1], r["fix"].strip()) if x)
    old = bool(re.search(_OLD, period, re.I))
    new = re.search(_MODERN, p.get("fittings", ""), re.I)
    if old and p.get("zip"):
        new, severe = ["fermeture éclair"], 3
    else:      # « no visible buttons, laces, or zippers » : cité pour dire qu'il n'y en a pas
        severe = 2
        if new and re.search(rf"\b(?:no|without|not|nor)\b[^.;]*{re.escape(new[0])}", p["fittings"], re.I):
            new = None
    if old and new:
        r["defects"].append({"kind": "epoque", "where": "", "detail": f"détail moderne : {new[0].lower()}", "severity": severe})
        r["fix"] = "clothes closed only with buttons or laces, fittings of the period" + (". " + r["fix"] if r["fix"] else "")
    said = lambda rx, text: next((m[0].lower() for m in re.finditer(rx, text, re.I) if not re.search(r"\b(?:no|without|not|nor)\b[^.;,]*$", text[:m.start()], re.I)), None)
    sewn = re.search(_BEFORE, period, re.I) and said(_SEWN, p.get("garments", ""))
    if sewn:
        r["defects"].append({"kind": "epoque", "where": "", "detail": f"vêtement moderne : {sewn}", "severity": 3})
        r["fix"] = "hand-woven clothes of the period on every person" + (". " + r["fix"] if r["fix"] else "")
    if re.search(_ANCIENT, period, re.I):
        built = "vitres" if p.get("glass") else "colombages" if said(r"half[- ]timber\w*|timber[- ]fram\w+", p.get("walls", "")) else "cheminée" if p.get("chimney") else None
        if built:
            r["defects"].append({"kind": "epoque", "where": "", "detail": f"maison d'une autre époque : {built}", "severity": 3})
            r["fix"] = ("an open fire on the earth floor in the middle of the room, smoke rising to the thatched roof" if built == "cheminée" else "walls of smooth earth daub, small openings closed by wooden shutters, thatched roofs") + (". " + r["fix"] if r["fix"] else "")
    # Les deux comptes doivent être faux : chacun se trompe parfois seul. Un objet demandé (« one bowl ») n'est pas une personne.
    if 0 < asked <= 8 and p["people"] != asked and len(r.get("subjects", [])) not in (0, asked):
        r["defects"] = [d for d in r["defects"] if d["kind"] != "sujet"]
        # Un figurant de trop autour d'un sujet seul gêne peu ; trois guerriers devenus quatre contredisent la narration.
        r["defects"].append({"kind": "sujet", "where": "", "detail": f"{p['people']} au lieu de {asked}", "severity": 3 if asked > 1 or not p["people"] else 1})
        r["fix"] = f"exactly {asked} " + ("people or animals" if asked > 1 else "person or animal") + (". " + r["fix"] if r["fix"] else "")
    return p


def _count(r, views, check=None):
    """Objets que la demande chiffre (« four funnels ») : comptés à part, sans dire le nombre attendu. Les deux lectures doivent être fausses."""
    from .script import I, S, _obj
    for x in r.get("things", [])[:2]:
        if not 2 <= x["number"] <= 8 or re.search(r"\b(?:people|persons?|m[ae]n|wom[ae]n|child\w*|crowd)\b", x["what"], re.I):
            continue
        seen = llm.ask_json("You describe pictures exactly.", f"Count the {x['what']} in this picture.\n\"list\": name each one from left to right with its position.\n\"number\": how many you listed. 0 if they are hidden or impossible to count.",
                             _obj(list=S, number=I), temperature=.1, check=check, images=views[:1], limit=500, silent={"number": 0})["number"]
        if seen in (0, x["number"]):
            continue
        again = llm.ask_json("You describe pictures exactly.", f"Picture 1 is the whole picture, the others are enlarged halves of the same picture. How many {x['what']} does picture 1 really show? Some may be partly hidden by another.\n\"why\": what you see. \"number\": the exact count.",
                             _obj(why=S, number=I), temperature=.1, check=check, images=views, limit=500, silent={"number": 0})["number"]
        if again not in (0, x["number"]):
            r["defects"].append({"kind": "objet", "where": "", "detail": f"{x['what']} : {again} au lieu de {x['number']}", "severity": 3})
            r["fix"] = f"exactly {x['number']} {x['what']}, all visible" + (". " + r["fix"] if r["fix"] else "")


def _heads(r, halves, check=None):
    """Tête cachée par une hotte ou une poutre : invisible sur l'image entière, vue à chaque fois sur les moitiés agrandies."""
    from .script import I, S, _obj
    for v in halves:
        # Mots vérifiés sur 36 vraies images : demander « où sont les yeux » faisait écrire des coordonnées, et le bas d'une image verticale passait pour un corps sans tête.
        p = llm.ask_json("You describe pictures exactly.", """This is an enlarged part of a picture.
"why": at most 25 words, only the three largest persons: for each person large enough to see a face and whose shoulders are visible, say if the forehead and eyes are visible, seen from behind, cut by the edge of the picture, or covered by an object, and which one.
"covered": number of persons whose forehead and eyes are covered by an OBJECT inside the picture. Seen from behind, in shadow, or cut by the edge of the picture = 0.""",
                         _obj(why=S, covered=I), temperature=.1, check=check, images=[v], limit=400, silent={"covered": 0})
        if p.get("covered", 0) > 0:
            r["defects"].append({"kind": "visage", "where": "", "detail": "une personne sans tête visible", "severity": 3})
            r["fix"] = "every person's head and face are fully visible, nothing in front of them" + (". " + r["fix"] if r["fix"] else "")
            return


# --- second avis ---
_NORMAL = {"mains": "Fingers side by side, closed, gripping, bent, dirty, partly hidden or out of focus are NORMAL. Real only if you can count more than five fingers on one hand, or if a clearly visible, sharp finger melts into another or into an object.",
           "visage": "Shadow, dirt, wrinkles, profile view and blur are NORMAL. Real only if an eye, nose or mouth is missing, doubled or melted.",
           "anatomie": "Limbs hidden behind a body, an object or grass are NORMAL. Real only if a limb is clearly extra, cut or fused."}
_NORMAL["double"] = _NORMAL["anatomie"]


def _confirm(views, claim, normal, check=None) -> bool:
    """Un collègue affirme un défaut : est-il vraiment là ? Le modèle répète volontiers « doigts fusionnés » devant des mains correctes."""
    from .script import S, _obj
    r = llm.ask_json("You are the fair chief inspector of a film studio. Your colleague reports many defects that do not exist. You check each report with your own eyes before anything is thrown away.",
                     f"""Your colleague's report: "{claim}"

{normal}
"evidence": describe precisely what is really visible at that place, without repeating the report.
"innocent": the most ordinary explanation of what the colleague saw.
"real": true only if the evidence cannot be explained in an ordinary way and an attentive viewer would notice it.""", _obj(evidence=S, innocent=S, real={"type": "boolean"}), temperature=.1, check=check, images=views, limit=600, silent={"real": True})
    return bool(r["real"])


def score(r, tech=(), photo=True, strict=False) -> float:
    """Note sur 10. Un défaut majeur suffit à refuser l'image, quelle que soit son allure générale.
    strict : pour une image fixe, vite refaite, une main, un visage ou un lieu faux suffit aussi. Un plan animé coûte six minutes : il garde le barème courant."""
    bad = [d for d in r["defects"] if photo or d["kind"] not in PHOTO_ONLY]
    # L'aspect artificiel est déjà compté par le réalisme : seul un cas flagrant pèse en plus.
    s = 10 - sum({1: .4, 2: 3.1 if strict and d["kind"] in ("mains", "visage", "lieu") else 2 if d["kind"] in BODY else 1.2, 3: 4}[d["severity"]] for d in bad if d["kind"] != "artificiel" or d["severity"] == 3) - 4 * (not r["matches"]) - 3 * len(tech)
    if photo:
        s -= max(0, 7 - r["realism"]) * .6
    return round(max(0, min(10, s)), 1)


def review_image(src, wanted, *, avoid=(), refs=(), climates=(), photo=True, check=None) -> dict:
    """Examine une image. wanted : ce qu'elle doit montrer. refs : portraits ou décor de référence. Renvoie {score, defects, fix, tech}."""
    from .script import I, S, _arr, _obj
    tech, tiles = measure_image(src), []
    with tempfile.TemporaryDirectory() as t:
        views = [_shot(src, t, "all")]
        # Deux moitiés agrandies : une main ou un visage y occupe assez de place pour être jugé.
        from .render import probe
        p = probe(src)
        tall = (p["height"] or 1) >= (p["width"] or 1)
        views += [_shot(src, t, f"z{k}", vf=f"crop=iw:ih*0.55:0:ih*{y}" if tall else f"crop=iw*0.55:ih:iw*{y}:0") for k, y in enumerate((0, .45))]
        ref = [_shot(r, t, f"r{k}", side=640) for k, r in enumerate(list(refs)[:2])]
        ask = (f"Picture 1 is the whole picture. Pictures 2 and 3 are enlarged halves of the SAME picture, to inspect details: they are not extra subjects.\n"
               + (f"The last {len(ref)} picture(s) are references: the same character or place must be recognisable in picture 1. Expression, angle, pose, light, framing and dirt normally change from one shot to the next. Report continuite only for another face shape, hair colour, beard, age or clothing.\n" if ref else "")
               + f"\nRequested picture:\n{wanted}\n" + (f"\nTypical mistakes for this topic: {'; '.join(avoid)}\n" if avoid else "") + "\n" + _GUIDE + '\n7. "asked": number of PEOPLE OR ANIMALS that the request states explicitly for the main group, 0 if it gives no exact number. Objects never count: one bowl = 0.')
        ask += '\n8. "things": objects or parts of objects (never people or animals) for which the REQUEST gives an exact number of two or more, such as "four funnels". Empty list if none.'
        r = _ask(ask, views + ref, check, {"asked": I, "things": _arr(_obj(what=S, number=I), hi=3)})
        if not photo:
            r["defects"] = [d for d in r["defects"] if d["kind"] not in PHOTO_ONLY]
        for d in [d for d in r["defects"] if d["kind"] in _NORMAL and d["severity"] >= 2 and "têtes sur un seul corps" not in d["detail"]][:3]:
            tiles = tiles or [_shot(src, t, f"q{k}", vf=f"crop=iw*0.55:ih*0.55:iw*{x}:ih*{y}") for k, (x, y) in enumerate(((0, 0), (.45, 0), (0, .45), (.45, .45)))]
            if not _confirm(views[:1] + tiles, f"{KINDS[d['kind']]} : {d['where']}, {d['detail']}", "Picture 1 is the whole picture, the others are its four enlarged corners.\n" + _NORMAL[d["kind"]], check):
                d["severity"] = 1
        p = _place(r, views[0], climates, r.get("asked", 0), check, wanted.partition("Time and place:")[2])
        if photo and p.get("people", 0) > 0:
            _heads(r, views[1:3], check)
        _count(r, views, check)
    return {"score": score(r, tech, photo, strict=True), "defects": r["defects"], "fix": _positive(r["fix"])[:200], "tech": tech, "seen": r["seen"], "realism": r["realism"], "matches": r["matches"]}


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
                         _obj(notes=_arr(S, len(files), len(files)), best=I), temperature=.1, check=check, images=views, limit=900, silent={"best": 1})
    return min(len(files), max(1, r["best"])) - 1


_WHO = r"\b(?:m[ae]n|wom[ae]n|child(?:ren)?|boys?|girls?|people|persons?|figures?|silhouettes?|soldiers?|passengers?|sailors?|someone|somebody|human)\b"
MOVES = {"apparition": "Quelque chose apparaît ou tombe de nulle part", "physique": "Un objet bouge tout seul ou contre la physique", "fusion": "Un corps ou un objet fond, se divise ou se déforme",
         "identite": "Une personne change de visage ou de vêtements", "epoque": "Anachronisme",
         "fige": "Image fixe"}
FATAL = {"apparition", "physique", "fusion"}         # aucune allure générale ne les rachète

_CLIP = """These {n} pictures are successive instants of ONE continuous shot, in order. Requested shot:
{wanted}

Work in this order.
1. "seen": what happens from the first to the last instant.
2. "ordinary": every difference that is ordinary in a real film: the camera moves, turns or gets closer, so everything shifts, grows or leaves the frame; people and animals walk, turn, blink; smoke, fire, water, dust, clouds, hair, cloth and light change shape; motion blur. A slow shot is ordinary too: a computer has measured that these pictures do differ.
3. "pours": is there a stream of liquid, sand or matter that starts in empty air, or an object that enters without anyone carrying it? Say what and where, or "no".
4. "defects": only what is impossible in a real film and is NOT in your "ordinary" list. kind: apparition = matter or object coming from nowhere, physique = object that moves, tips or floats by itself, fusion = body or solid object that melts, splits, or gains or loses a limb,
 identite = the same person gets another face or other clothes, epoque = object or clothes from the wrong period, fige = smoke, people or the whole picture seem not to move. severity: 3 = any viewer would notice at once, 2 = on a second look, 1 = minor. "requested": true only if the requested Movement explicitly asks for this very event. "detail" in French, one short phrase. Empty list if nothing is wrong.
5. "alive": are people or animals visible in the shot?
6. "newcomer": person, animal, vehicle or solid object (never liquid, smoke or dust) that is absent from the first picture and visible in a later one, even at the edge or far away. Describe its clothes or look, or "no".
7. "newcomer_fits": could it belong to the requested time and place? Modern shirt, trousers or jeans in an ancient scene = false. True if there is no newcomer."""


def _no(text) -> bool:
    return bool(re.match(r"\W*(no|none|non|aucune?|nothing)\b", text, re.I)) or not text.strip()


# Le modèle croit souvent une fumée lente « figée » et classe cela en défaut grave. L'immobilité est mesurée par measure_clip, pas par lui.
_STILL = r"\bstati(?:c|que)|identi(?:cal|que)|immobile|image fixe|\bfig[ée]|frozen|\bboucle|\bloop|répét|repeat|(?:zero|no|aucun|sans) (?:movement|motion|mouvement)|ne (?:se déplace|bouge)"
# La matière qui tombe est voulue dans ces scènes : le doute profite alors au plan.
_FALLS = r"\b(rain\w*|pour\w*|snow\w*|hail|waterfall|fountain|spill\w*|ash(?:es)?|meteor\w*|drip\w*)\b"


def review_clip(src, wanted, *, empty=False, until=None, photo=True, check=None) -> dict:
    """Examine un plan animé, sur la seule partie montée (until, en secondes). Deux lectures à des instants différents, puis chaque défaut grave est revérifié :
    une prise coûte six minutes, elle n'est jugée ratée que sur un défaut sûr. empty : le lieu doit rester désert, toute personne qui surgit est refusée."""
    from .render import probe
    from .script import I, S, _arr, _enum, _obj
    tech, dur = measure_clip(src), probe(src)["duration"]
    end = min(dur, until or dur) - .08
    found, grave, alive, seen, ghost = {}, set(), False, "", None
    words_of = lambda t: {w[:5] for w in re.findall(r"[a-z]{3,}", t.lower())} - {"the", "and", "a", "from", "with", "into", "that", "this", "man", "men", "woman", "wearin", "one", "its", "it", "modern"[:5], "small", "large"}
    planned = words_of(wanted.partition("Movement:")[2])      # « a block of ice falls » demandé n'est ni un intrus ni un objet qui se déforme
    with tempfile.TemporaryDirectory() as t:
        for turn, marks in enumerate(((0, .25, .5, .75, 1), (0, .12, .37, .62, .87))):
            views = [_shot(src, t, f"{turn}{k}", at=end * f, side=768) for k, f in enumerate(marks)]
            r = llm.ask_json(_SYS, _CLIP.format(n=len(views), wanted=wanted), _obj(seen=S, ordinary=_arr(S, hi=8), pours=S, defects=_arr(_obj(kind=_enum(MOVES), detail=S, severity=I, requested={"type": "boolean"}), hi=5), alive={"type": "boolean"}, newcomer=S, newcomer_fits={"type": "boolean"}),
                             temperature=.1, check=check, images=views, limit=2000)
            seen, alive = seen or r["seen"], alive or r["alive"]
            if not _no(r["pours"]) and not any(d["kind"] == "apparition" for d in r["defects"]):
                r["defects"].append({"kind": "apparition", "detail": r["pours"][:120], "severity": 2})
            if empty and not _no(r["newcomer"]) and re.search(_WHO, r["newcomer"], re.I):
                ghost = {"kind": "apparition", "detail": f"quelqu'un apparaît dans un lieu vide : {r['newcomer'][:80]}", "severity": 3}
            elif not _no(r["newcomer"]) and not r["newcomer_fits"] and not any(d["kind"] == "epoque" for d in r["defects"]):
                r["defects"].append({"kind": "epoque", "detail": r["newcomer"][:120], "severity": 3})
            for d in r["defects"]:
                if d["kind"] == "fige" or d["kind"] in FATAL and re.search(_STILL, d["detail"], re.I):
                    continue
                d["severity"] = min(3, max(1, d["severity"]))
                if d["severity"] >= 2 and d["kind"] in FATAL and not (d["kind"] == "apparition" and re.search(_FALLS, wanted, re.I)):
                    grave.add(turn)
                old = found.get(d["kind"])
                found[d["kind"]] = {**(d if not old or d["severity"] > old["severity"] else old), "views": (old or {}).get("views") or views}
        for d in found.values():
            # Un défaut éliminatoire à chaque lecture, même décrit autrement (« ça tombe du ciel », « le bol bascule seul ») : c'est retenu. Interrogé de nouveau, le modèle invente toujours une excuse (« quelqu'un verse, hors champ »).
            expected = d["kind"] != "identite" and (d.get("requested") or len(planned & words_of(d["detail"])) >= 2)
            sure = not expected and d["kind"] == "epoque" or not expected and d["kind"] in FATAL and len(grave) > 1 and not (d["kind"] == "apparition" and re.search(_FALLS, wanted, re.I))
            if d["severity"] >= 2 and not sure and not _confirm(d["views"], f"{MOVES[d['kind']]} : {d['detail']}",
                                                   "The pictures are successive instants of one film shot. A moving camera, walking people, smoke, fire, dust, water, cloth, hair, changing light and motion blur are NORMAL. "
                                                   "Matter pouring out of empty air, a solid object that changes shape or moves by itself, or a body part that appears or vanishes in full view is NOT normal. "
                                                   + (f"This movement was requested by the director and is NORMAL: {wanted.partition('Movement:')[2].strip()} " if expected else "") +
                                                   "Judge only what the pictures show: someone off camera, a hidden wire or a special effect are NOT acceptable explanations.", check):
                d["severity"] = 1
        if ghost:
            found["apparition"] = ghost
    defects = [{"kind": d["kind"], "where": "", "detail": d["detail"], "severity": d["severity"]} for d in found.values()]
    s = 10 - sum(.4 if d["severity"] == 1 else (6 if d["kind"] in FATAL or d["kind"] == "epoque" and d["severity"] == 3 else 4 if d["severity"] == 3 else 1.5) for d in defects) - 3 * len(tech)
    return {"score": round(max(0, s), 1), "defects": defects, "fix": "", "tech": tech, "seen": seen,
            # Des gens qui étaient dans l'image ne sont pas figés en plein geste. Des intrus, si : l'image de départ n'en contient pas.
            "alive": alive and not any(d["severity"] >= 2 and d["kind"] in ("epoque", "apparition") for d in defects)}


NAMES = {**MOVES, **KINDS}


def words(r) -> str:
    """Défauts d'un examen, lisibles d'un coup d'œil."""
    return " ; ".join(list(r.get("tech", [])) + [f"{NAMES[d['kind']]} ({d['detail']})" if d["detail"] else NAMES[d["kind"]] for d in r.get("defects", []) if d["severity"] >= 2])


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
        faults += 1
        add("attention", "Montage", f"Image immobile à {float(a):.0f} s", at(float(a)))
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

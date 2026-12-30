"""Miniatures : la meilleure image de la vidéo, un texte court, et toujours la même identité visuelle."""
import re
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

from .. import audio, config, pipeline
from ..engines import controle, render
from ..jobs import UserError
from . import learn, store

FONTS = {"Anton": "Anton", "Poppins ExtraBold": "Poppins ExtraBold", "Poppins SemiBold": "Poppins SemiBold"}


def pixels(path, w=160, h=160, at=None) -> np.ndarray:
    raw = audio.ffmpeg((["-ss", at] if at else []) + ["-i", path, "-frames:v", 1, "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return np.frombuffer(raw[:w * h * 3], dtype="u1").reshape(h, w, 3).astype("f4") / 255


def appeal(x) -> dict:
    """Contraste, netteté, couleur et lumière : ce qui fait qu'une petite image se remarque."""
    y = x @ np.array([.299, .587, .114], "f4")
    contrast = float(np.percentile(y, 95) - np.percentile(y, 5))
    sharp = float(np.abs(np.diff(y, axis=0)).mean() + np.abs(np.diff(y, axis=1)).mean())
    colour = float((x.max(2) - x.min(2)).mean())
    light = float(y.mean())
    return {"contrast": contrast, "sharp": sharp, "colour": colour, "light": light,
            "note": round(10 * min(1, .45 * min(1, contrast / .75) + .25 * min(1, sharp / .09) + .15 * min(1, colour / .35) + .15 * max(0, 1 - abs(light - .45) / .4)), 1)}


def shots(pid, doc) -> list[dict]:
    """Une image par plan, avec sa note et le moment où elle apparaît."""
    out, base = [], pipeline.folder(pid)
    for s, l in zip(doc["scenes"], render.layout(doc)):
        im = s["assets"].get("image")
        if not im or not (base / im["file"]).exists():
            continue
        a = appeal(pixels(base / im["file"]))
        q = im.get("score")
        out.append({"scene": s["id"], "file": im["file"], "note": round(a["note"] * .6 + (q if q is not None else 6) * .4, 1), "ms": int(1000 * (l["start"] + l["duration"] * .5)), "visual": s["visual"]})
    return sorted(out, key=lambda x: -x["note"])


def _ass(c):
    c = c.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", c):
        c = "ffffff"
    return f"&H00{c[4:6]}{c[2:4]}{c[:2]}".upper()


def _lines(text, tall):
    w = text.upper().replace("{", "(").replace("}", ")").replace("\\", "").split()
    if len(w) < 2 or not tall and len(" ".join(w)) <= 14:
        return [" ".join(w)] if w else []
    best = min(range(1, len(w)), key=lambda i: abs(len(" ".join(w[:i])) - len(" ".join(w[i:]))))
    return [" ".join(w[:best]), " ".join(w[best:])]


def compose(image: Path, out: Path, text, style, tall, brand):
    """L'image, un voile sous le texte, puis le texte. Tout reste au centre : les plateformes rognent les bords."""
    w, h = (1080, 1920) if tall else (1920, 1080)
    lines = [] if style == "image" else _lines(text, tall)
    font = FONTS.get(brand["font"], "Anton")
    size = min(int((250 if tall else 260)), int(w * .86 / max([len(l) for l in lines] or [1]) * (2.35 if font == "Anton" else 1.45)))
    block = int(size * 1.12 * len(lines))
    centre = {"haut": .27, "centre": .5, "bas": .66 if tall else .74}.get(brand["place"], .66)
    y0 = int(h * centre - block / 2)
    vf = [f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}", "eq=contrast=1.08:saturation=1.12", "unsharp=5:5:0.4"]
    if lines and style == "bandeau":
        vf.append(f"drawbox=x=0:y={y0 - int(size * .12)}:w={w}:h={block + int(size * .3)}:color=0x{brand['color'].lstrip('#')}@0.94:t=fill")
    elif lines:      # assombrit doucement derrière le texte, sans bord visible
        for k in range(12):
            m = int(size * (1.5 - k * .12))
            vf.append(f"drawbox=x=0:y={max(0, y0 - m)}:w={w}:h={block + 2 * m}:color=black@0.045:t=fill")
    if brand["frame"]:
        vf.append(f"drawbox=x=0:y=0:w={w}:h={h}:color=0x{brand['color'].lstrip('#')}:t=14")
    band = style == "bandeau"
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: t,{font},{size},{_ass(brand['text'])},&H00FFFFFF,&H00101010,&H78000000,0,0,0,0,100,100,0,0,1,{0 if band else size * .045:.0f},{0 if band else size * .03:.0f},8,40,40,0,1
Style: s,Poppins SemiBold,{int(w * .032) if tall else 40},&H00FFFFFF,&H00FFFFFF,&H00101010,&H78000000,0,0,0,0,100,100,0,0,1,3,1,8,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [f"Dialogue: 0,0:00:00.00,0:00:05.00,t,,0,0,0,,{{\\pos({w // 2},{y0 + int(k * size * 1.12)})}}" + (f"{{\\c{_ass(brand['color'])}&}}" if k and not band else "") + l for k, l in enumerate(lines)]
    if brand["signature"].strip():
        sig = re.sub(r"[{}\\\n]", "", brand["signature"])[:40]
        ev.append(f"Dialogue: 0,0:00:00.00,0:00:05.00,s,,0,0,0,,{{\\pos({w // 2},{int(h * (.2 if tall else .05))})}}{sig}")
    with tempfile.TemporaryDirectory() as t:      # chemins relatifs : les « : » de Windows cassent les filtres de FFmpeg
        shutil.copytree(config.ASSETS / "fonts", Path(t) / "polices")
        (Path(t) / "t.ass").write_text(head + "\n".join(ev) + "\n", "utf-8")
        audio.ffmpeg(["-i", image.resolve(), "-frames:v", 1, "-vf", ",".join(vf + ["ass=t.ass:fontsdir=polices"]), "-q:v", 3, out.resolve()], cwd=t)


def make(ctx, pid, texts, style="impact", text=None, scene=None) -> dict:
    """Choisit l'image, compose la miniature et la note. scene et text : choix faits à la main."""
    d = pipeline.doc_of(pid)
    if style not in learn.THUMBS:
        raise UserError("Style de miniature inconnu.")
    ctx.progress(.1, "Miniature : choix de l'image")
    found = shots(pid, d)
    if not found:
        raise UserError("Il faut au moins une image dans la vidéo pour créer une miniature.")
    pick = next((x for x in found if x["scene"] == scene), None)
    if not pick:
        top, pick = found[:4], found[0]
        if len(top) > 1 and pipeline.can_see():
            k = pipeline.judge(pid, controle.prefer, [pipeline.folder(pid) / x["file"] for x in top], f"The most striking thumbnail for a video titled « {d['script']['title']} »: one clear subject, strong emotion or mystery", photo=pipeline.is_photo(d), check=ctx.check)
            pick = top[k] if k is not None else pick
    text = (text if text is not None else (texts or [""])[0]).strip()[:40]
    tall = d["brief"]["format"] in ("9:16", "4:5")
    rel = f"miniatures/{int(time.time() * 1000)}.jpg"
    out = pipeline.folder(pid) / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    ctx.progress(.7, "Miniature : composition")
    compose(pipeline.folder(pid) / pick["file"], out, text, style, tall, store.settings()["brand"])
    a = appeal(pixels(out))
    words = len(text.split()) if style != "image" else 0
    note = max(0, a["note"] - max(0, words - 4) * 1.5)
    return {"file": rel, "scene": pick["scene"], "text": text if style != "image" else "", "style": style, "ms": pick["ms"], "note": round(note, 1), "why": f"contraste {a['contrast']:.0%}, {words} mot(s)", "at": time.time()}

"""Dernier contrôle avant publication : le fichier est réellement lu en entier, tel qu'il partirait."""
import re
import subprocess
from pathlib import Path

from .. import config, db, pipeline
from ..engines import controle, render, verite
from ..engines.demande import plain
from . import store, viral
from .platforms import ALL


def grams(text, n=4) -> set:
    w = re.findall(r"\w+", plain(text))
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def twin(pid, doc) -> tuple[str, float] | None:
    """La vidéo publiée ou prévue qui ressemble le plus à celle-ci, d'après ce qui est dit."""
    mine, best = grams(" ".join(viral.spoken(s) for s in doc["scenes"])), None
    if len(mine) < 8:
        return None
    for r in store.q("SELECT DISTINCT project_id FROM ap_posts WHERE project_id!=? AND status NOT IN('annulee','echec')", pid):
        p = db.get_project(r["project_id"])
        if p:
            o = grams(" ".join(viral.spoken(s) for s in p["doc"]["scenes"]))
            k = len(mine & o) / max(1, min(len(mine), len(o)))
            if not best or k > best[1]:
                best = (p["title"], k)
    return best


def subtitles_ok(path: Path, seconds) -> tuple[bool, str]:
    try:
        t = path.read_text("utf-8-sig")
    except OSError:
        return False, "fichier de sous-titres absent"
    at = [int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000 for h, m, s, ms in re.findall(r"(\d+):(\d\d):(\d\d),(\d{3})", t)]
    a, b = at[::2], at[1::2]
    if not a:
        return False, "aucun sous-titre"
    if any(y < x for x, y in zip(a, b)) or any(y < x - .05 for x, y in zip(a, a[1:])) or max(b) > seconds + 1:
        return False, "sous-titres mal calés"
    return True, f"{len(a)} sous-titres calés"


def run(pid, ctx=None) -> dict:
    """{ok, rows} : ok est faux dès qu'un défaut empêche de publier."""
    d, rows = pipeline.doc_of(pid), []
    add = lambda level, area, text: rows.append({"level": level, "area": area, "text": text})
    r = d.get("render")
    f = Path(r["file"]) if r else None
    if not f or not f.exists():
        return {"ok": False, "rows": [{"level": "defaut", "area": "Fichier", "text": "Aucune vidéo exportée, ou fichier déplacé."}], "seconds": 0, "tall": False}
    p = render.probe(f)
    if not p["width"] or p["duration"] < 1:
        return {"ok": False, "rows": [{"level": "defaut", "area": "Fichier", "text": "La vidéo est illisible."}], "seconds": 0, "tall": False}
    if ctx:
        ctx.progress(.3, "Contrôle avant publication")
    e = subprocess.run([config.tool("ffmpeg"), "-v", "error", "-i", str(f), "-f", "null", "-"], capture_output=True, **config.NO_WINDOW)
    bad = e.returncode or e.stderr.strip()
    add("defaut" if bad else "ok", "Fichier", "Le fichier est abîmé : exporte-le de nouveau." if bad else "Lu en entier sans erreur")
    w, h, tall = p["width"], p["height"], p["height"] > p["width"]
    add("ok" if min(w, h) >= 1080 else "defaut", "Dimensions", f"{w} × {h}, {p['fps']:.0f} images par seconde")
    wants = any(viral.spoken(s) for s in d["scenes"])
    if not p["audio"]:
        add("defaut" if wants else "attention", "Son", "La vidéo n'a pas de son")
    else:
        lv = controle.loudness(f)
        low = lv.get("lufs") is None or lv["lufs"] < -28
        add("defaut" if low and wants else "ok", "Son", "Le son est absent ou presque inaudible" if low else f"Niveau {lv['lufs']:.0f} LUFS")
        x = subprocess.run([config.tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(f), "-af", "silencedetect=n=-45dB:d=3", "-vn", "-f", "null", "-"], capture_output=True, **config.NO_WINDOW).stderr.decode("utf-8", "replace")
        gap = [float(v) for v in re.findall(r"silence_duration: ([\d.]+)", x)]
        if gap and wants:
            add("attention", "Son", f"Silence de {max(gap):.0f} secondes")
    if wants and d["brief"]["subtitles"] != "aucun":
        ok, t = subtitles_ok(f.with_suffix(".srt"), p["duration"])
        add("ok" if ok else "defaut", "Sous-titres", t[0].upper() + t[1:])
    t = twin(pid, d)
    if t and t[1] > .5:
        add("defaut", "Doublon", f"Dit presque la même chose que « {t[0]} » ({t[1]:.0%} en commun)")
    elif t and t[1] > .25:
        add("attention", "Doublon", f"Proche de « {t[0]} » ({t[1]:.0%} en commun)")
    else:
        add("ok", "Doublon", "Aucune vidéo semblable")
    if d["brief"].get("truth") == "vrai":
        loose = sum(len(verite.pending(s)) + len(s.get("checks") or []) for s in d["scenes"])
        add("defaut" if loose else "ok", "Faits", f"{loose} phrase(s) sans preuve à relire" if loose else "Chaque phrase a sa source")
    q = d.get("quality") or {}
    for x in q.get("items", []):
        if x["level"] in ("defaut", "attention"):
            add(x["level"], x["area"], x["text"] + (f" (plan {x['scene'] + 1})" if x.get("scene") is not None else ""))
    if r.get("at") and store_changed(pid, d, r["at"]):
        add("attention", "Fichier", "Le projet a changé depuis cet export")
    return {"ok": not any(x["level"] == "defaut" for x in rows), "rows": rows, "seconds": p["duration"], "tall": tall, "width": w, "height": h, "file": str(f), "at": r.get("at")}


def store_changed(pid, d, at) -> bool:
    """Une voix ou une image refaite après l'export n'est pas dans le fichier."""
    a = [s["assets"].get(k) for s in d["scenes"] for k in ("image", "clip")]
    folder = pipeline.folder(pid)
    return any(x and (folder / x["file"]).exists() and (folder / x["file"]).stat().st_mtime > at for x in a)


def fits(platform, c) -> list[dict]:
    """Ce qu'une plateforme donnée n'accepterait pas."""
    p, out = ALL[platform], []
    if c["seconds"] > p.limits["seconds"]:
        out.append({"level": "defaut", "area": p.name, "text": f"Trop longue : {p.limits['seconds'] // 60} minutes au plus"})
    if c["seconds"] < 3:
        out.append({"level": "defaut", "area": p.name, "text": "Trop courte : 3 secondes au moins"})
    if platform in ("tiktok", "instagram") and not c["tall"]:
        out.append({"level": "attention", "area": p.name, "text": "Vidéo horizontale : elle s'affichera avec de grandes bandes"})
    return out

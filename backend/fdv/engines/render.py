"""Montage FFmpeg. Chaque plan est rendu à part (et gardé en cache), puis assemblé à l'image près."""
import hashlib
import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .. import audio, config, hardware
from ..jobs import UserError
from . import subtitles, synth
from .voice.voices import delivery

FPS = 30
FORMATS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350), "21:9": (2560, 1080)}
PROFILES = {
    "tiktok": {"name": "TikTok", "format": "9:16", "size": [1080, 1920], "subtitles": "mobile"},
    "shorts": {"name": "YouTube Shorts", "format": "9:16", "size": [1080, 1920], "subtitles": "mobile"},
    "youtube": {"name": "YouTube 1080p", "format": "16:9", "size": [1920, 1080], "subtitles": "classique"},
    "youtube4k": {"name": "YouTube 4K (agrandi)", "format": "16:9", "size": [3840, 2160], "subtitles": "classique"},
    "carre": {"name": "Carré 1:1", "format": "1:1", "size": [1080, 1080], "subtitles": "classique"},
    "portrait": {"name": "Portrait 4:5", "format": "4:5", "size": [1080, 1350], "subtitles": "mobile"},
    "cinema": {"name": "Cinéma 21:9", "format": "21:9", "size": [2560, 1080], "subtitles": "classique"},
}
GRADES = {
    "naturel": ("Naturel", ""),
    "cinema": ("Cinéma (orange et bleu)", "curves=r='0/0 0.25/0.22 0.75/0.79 1/1':b='0/0.04 0.25/0.28 0.75/0.70 1/0.94',eq=contrast=1.06:saturation=1.05"),
    "chaud": ("Chaud", "colorbalance=rm=.05:bm=-.06:rh=.03:bh=-.05,eq=saturation=1.05"),
    "froid": ("Froid", "colorbalance=rm=-.05:bm=.06:bs=.04,eq=contrast=1.04"),
    "noir-blanc": ("Noir et blanc", "hue=s=0,eq=contrast=1.12:gamma=.97"),
    "vintage": ("Ancien", "curves=preset=vintage,eq=saturation=.75"),
    "eclatant": ("Éclatant", "eq=contrast=1.08:saturation=1.28"),
}
XFADE = {"fondu": "fade", "noir": "fadeblack", "blanc": "fadewhite", "glisse": "smoothleft", "zoom": "zoomin", "cercle": "circleopen", "flou": "hblur", "pixels": "pixelize"}
TRANS_SECONDS = {"noir": 1.0, "blanc": .7, "fondu": .7, "flou": .5, "glisse": .5, "zoom": .5, "cercle": .7, "pixels": .6}
TAG = ["-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def probe(path) -> dict:
    r = subprocess.run([config.tool("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,nb_frames,r_frame_rate:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True, encoding="utf-8", **config.NO_WINDOW)
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s["codec_type"] == "video"), {})
    a = next((s for s in d.get("streams", []) if s["codec_type"] == "audio"), None)
    num, _, den = (v.get("r_frame_rate") or "0/1").partition("/")
    return {"duration": float(d.get("format", {}).get("duration", 0) or 0), "fps": float(num) / max(1.0, float(den or 1)), "width": v.get("width"), "height": v.get("height"), "codec": v.get("codec_name"),
            "audio": a and a["codec_name"]}


def _camera(kind, frames):
    """Mouvement simulé sur une image, au sous-pixel (zoompan de FFmpeg tremble). Renvoie le filtre perspective."""
    t = f"(on/{max(1, frames - 1)})"
    e = f"(0.35*{t}+0.65*(0.5-0.5*cos(PI*{t})))"   # départ et arrivée adoucis
    z, cx, cy = {
        "fixe": ("1.03", ".5", ".5"), "zoom_avant": (f"(1.02+.13*{e})", ".5", ".5"), "zoom_arriere": (f"(1.15-.13*{e})", ".5", ".5"),
        "travelling_avant": (f"(1.02+.24*{e})", ".5", f"(.5-.02*{e})"), "pano_gauche": ("1.16", f"(.565-.13*{e})", ".5"),
        "pano_droite": ("1.16", f"(.435+.13*{e})", ".5"), "haut": ("1.16", ".5", f"(.565-.13*{e})"), "bas": ("1.16", ".5", f"(.435+.13*{e})"),
        "epaule": ("1.07", f"(.5+.012*sin(on/19)+.006*sin(on/7.3))", "(.5+.010*sin(on/23+1)+.005*sin(on/8.1))"),
        "aerien": (f"(1.20-.14*{e})", ".5", f"(.54-.05*{e})"),
        "travelling_arriere": (f"(1.26-.24*{e})", ".5", f"(.48+.02*{e})"), "travelling_lateral": ("1.2", f"(.42+.16*{e})", ".5"),
        "orbite": (f"(1.12+.06*{e})", f"(.46+.08*{e})", ".5"), "mise_au_point": (f"(1.03+.02*{e})", ".5", ".5"),
    }.get(kind, ("1.03", ".5", ".5"))
    l, r = f"W*({cx}-.5/{z})", f"W*({cx}+.5/{z})"
    u, d = f"H*({cy}-.5/{z})", f"H*({cy}+.5/{z})"
    return f"perspective=x0='{l}':y0='{u}':x1='{r}':y1='{u}':x2='{l}':y2='{d}':x3='{r}':y3='{d}':interpolation=cubic:sense=source:eval=frame"


def _even(x):
    return int(x) // 2 * 2


def _mezz():
    return (["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "constqp", "-qp", "15"] if hardware.nvenc()
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14"]) + TAG + ["-r", str(FPS), "-video_track_timescale", "30000"]


def render_shot(src: Path, out: Path, *, frames, size, camera, grade, speed=1.0, smooth=False):
    """Un plan muet, exactement `frames` images. Une vidéo trop courte est ralentie (1,35 max) puis tenue sur la dernière image."""
    w, h = size
    is_img = src.suffix.lower() in IMAGES
    g = GRADES.get(grade or "naturel", ("", ""))[1]
    if is_img:
        cw, ch = _even(w * 1.25), _even(h * 1.25)
        vf = [f"scale={cw}:{ch}:force_original_aspect_ratio=increase:flags=lanczos:out_color_matrix=bt709:out_range=tv", f"crop={cw}:{ch}", "setsar=1", "format=yuv444p",
              _camera(camera, frames), f"scale={w}:{h}:flags=lanczos"]
        if camera == "mise_au_point":      # du flou au net, comme une bague tournée à la main
            vf.append(f"split[net][copie];[copie]gblur=sigma={h / 70:.1f}[flou];[flou][net]xfade=transition=fade:duration={min(1.6, frames / FPS * .4):.2f}:offset=0")
        pre = ["-loop", "1", "-framerate", str(FPS), "-i", src]
    else:
        info = probe(src)
        # 32 images par seconde (16 doublées par RIFE) jouées à 30 : cadence parfaite, et un ralenti de 6 % que l'œil ne voit pas.
        speed *= FPS / info["fps"] if 31 <= info["fps"] <= 33 else 1
        smooth = smooth and info["fps"] < 28
        need, have = frames / FPS, info["duration"] / max(.1, speed)
        if not have:
            raise UserError(f"La vidéo « {src.name} » est illisible.")
        # Un ralenti vaut mieux qu'une suite, dont le mouvement peut s'inverser. Les images calculées par RIFE permettent d'aller plus loin.
        k = speed / min(stretch(info["fps"]), max(1.0, need / have))
        vf = [f"setpts=(PTS-STARTPTS)/{k:.5f}"]
        vf.append(f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1" if smooth else f"fps={FPS}")
        vf += [f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}", "setsar=1", "unsharp=5:5:0.2:3:3:0" if min(info["width"] or 0, info["height"] or 0) >= 900 else "unsharp=5:5:0.45:3:3:0",
               "tpad=stop_mode=clone:stop=-1"]
        pre = ["-i", src]
    vf += ([g] if g else []) + ["format=yuv420p"]
    tmp = out.with_name(out.stem + ".tmp.mp4")
    audio.ffmpeg([*pre, "-an", "-vf", ",".join(vf), "-frames:v", frames, *_mezz(), tmp])
    tmp.replace(out)


def stretch(fps) -> float:
    return 1.5 if fps >= 28 else 1.35


def _hash(*a):
    return hashlib.sha1(json.dumps(a, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _stamp(p: Path):
    s = p.stat()
    return [str(p), s.st_size, s.st_mtime_ns]


def layout(doc) -> list[dict]:
    """Place chaque plan sur la ligne de temps. Utilisé par le rendu et par l'interface : une seule vérité."""
    out, t = [], 0.0
    last = len(doc["scenes"]) - 1
    for i, s in enumerate(doc["scenes"]):
        v = s["assets"].get("voice") or {}
        pause = (.35 if doc["brief"]["format"] == "9:16" else .55) * delivery(doc["brief"].get("type"))[0]
        nxt = doc["scenes"][i + 1] if i < last else {}
        if s.get("dialogue") and nxt.get("dialogue"):     # champ, contrechamp : la réponse vient vite, ou coupe la parole
            pause = 0.0 if s["dialogue"][-1]["text"].rstrip().endswith("—") else .12
        lead = .5 if i == 0 and doc["brief"].get("title_card") else .12
        dur = max(1.0, v["seconds"] + lead + pause + s["tail"]) if v.get("seconds") else max(1.0, s["duration"] + s["tail"])
        if i == last:
            dur += .8
        n = max(FPS // 2, round(dur * FPS))
        out.append({"id": s["id"], "start": t, "frames": n, "duration": n / FPS, "voice_at": lead})
        t += n / FPS
    return out


def _sky(scene, folder) -> bool:
    """Le titre se lit-il mieux en haut ? Blanc sur le pont blanc d'un navire, il disparaît ; dans un ciel uni, il ressort."""
    from . import controle
    im = scene["assets"].get("image")
    try:
        x = controle._frames(folder / im["file"], 160)[0]
    except Exception:
        return False
    h, w = x.shape
    x = x[:, int(w * .14):int(w * .86)]       # la largeur qu'occupe un titre
    busy = lambda z: float(np.abs(np.diff(z, axis=1)).mean() * 4 + max(0, z.mean() - 90) * .6)      # détails, et clarté sous des lettres blanches
    return busy(x[int(h * .12):int(h * .34)]) < .75 * busy(x[int(h * .38):int(h * .62)])


def render(doc, folder: Path, out: Path, ctx, *, size, codec="h264", subs=None, draft=False, exact=None):
    """Assemble tout le projet dans `out`. folder : dossier du projet."""
    scenes, b = doc["scenes"], doc["brief"]
    if not scenes:
        raise UserError("Le projet ne contient aucun plan.")
    if draft:
        k = 540 / min(size)
        size = (_even(size[0] * k), _even(size[1] * k))
    size = tuple(_even(x) for x in size)
    lay = layout(doc)
    cache, work = folder / "cache", folder / "montage"
    cache.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    total = sum(x["frames"] for x in lay) / FPS

    # Durée des transitions, en nombre pair d'images, jamais plus de 45 % du plan le plus court voisin
    tr = []
    for i in range(len(scenes) - 1):
        kind = scenes[i]["transition"]
        n = int(TRANS_SECONDS.get(kind, 0) * FPS)
        tr.append(min(n, int(min(lay[i]["frames"], lay[i + 1]["frames"]) * .45)) // 2 * 2 if kind in XFADE else 0)

    todo, shots = [], []
    for i, s in enumerate(scenes):
        a = s["assets"]
        media = a.get("clip") if a.get("clip") and s["motion"] != "image" else a.get("image")
        if not media:
            raise UserError(f"Le plan {i + 1} n'a pas encore d'image.")
        src = folder / media["file"]
        if not src.exists():
            raise UserError(f"Le fichier image ou vidéo du plan {i + 1} a disparu : {media['file']}")
        frames = lay[i]["frames"] + (tr[i - 1] // 2 if i else 0) + (tr[i] // 2 if i < len(tr) else 0)
        smooth = not draft and src.suffix.lower() not in IMAGES and media.get("origin") == "ia"
        # Un plan prévu animé et remplacé par son image ne doit jamais rester immobile.
        camera = "zoom_avant" if a.get("clip_refused") and not a.get("clip") and s["camera"] == "fixe" else s["camera"]
        args = dict(frames=frames, size=size, camera=camera, grade=s["grade"] or b.get("grade"), speed=s["clip_speed"], smooth=smooth)
        f = cache / f"plan-{_hash(_stamp(src), args, hardware.nvenc())}.mp4"
        shots.append(f)
        if not f.exists() and f not in [t[1] for t in todo]:
            todo.append((src, f, args))

    done = 0
    with ThreadPoolExecutor(1 if max(size) > 2600 else 3) as ex:
        for fut in [ex.submit(render_shot, a, f, **kw) for a, f, kw in todo]:
            try:
                fut.result()
                done += 1
                ctx.progress(.55 * done / max(1, len(todo)), f"Montage : plan {done} sur {len(todo)}")
            except BaseException:
                ex.shutdown(wait=False, cancel_futures=True)
                raise

    ctx.progress(.55, "Transitions")
    pieces = []
    for i, f in enumerate(shots):
        head, tail = (tr[i - 1] if i else 0), (tr[i] if i < len(tr) else 0)
        n = lay[i]["frames"] + head // 2 + tail // 2
        if head or tail:
            p = cache / f"corps-{_hash(f.name, head, n - tail)}.mp4"
            if not p.exists():
                audio.ffmpeg(["-i", f, "-vf", f"trim=start_frame={head}:end_frame={n - tail},setpts=PTS-STARTPTS", "-an", *_mezz(), p.with_suffix(".tmp.mp4")])
                p.with_suffix(".tmp.mp4").replace(p)
            pieces.append(p)
        else:
            pieces.append(f)
        if tail:
            kind = XFADE[scenes[i]["transition"]]
            p = cache / f"trans-{_hash(f.name, shots[i + 1].name, kind, tail, n)}.mp4"
            if not p.exists():
                fc = (f"[0:v]trim=start_frame={n - tail}:end_frame={n},setpts=PTS-STARTPTS,fps={FPS},settb=1/{FPS}[a];"
                      f"[1:v]trim=start_frame=0:end_frame={tail},setpts=PTS-STARTPTS,fps={FPS},settb=1/{FPS}[b];"
                      # une image de marge : xfade s'arrête sinon une image trop tôt
                      f"[a]tpad=stop_mode=clone:stop=2[a2];[a2][b]xfade=transition={kind}:duration={tail / FPS:.5f}:offset=0,format=yuv420p[v]")
                audio.ffmpeg(["-i", f, "-i", shots[i + 1], "-filter_complex", fc, "-map", "[v]", "-frames:v", tail, "-an", *_mezz(), p.with_suffix(".tmp.mp4")])
                p.with_suffix(".tmp.mp4").replace(p)
            pieces.append(p)
        ctx.progress(.55 + .1 * (i + 1) / len(shots))
    (work / "liste.txt").write_text("".join(f"file '{p.as_posix()}'\n" for p in pieces), "utf-8")

    ctx.progress(.66, "Mixage du son")
    audible, mix = mix_tracks(doc, lay, folder, work, total, tr)

    lines = [(lay[i]["start"] + lay[i]["voice_at"], l) for i, s in enumerate(scenes) for l in (s["assets"].get("voice") or {}).get("lines", [])]
    subs = subs or b.get("subtitles", "classique")
    talk = next((lay[i]["start"] for i, s in enumerate(scenes) if s.get("dialogue")), total)
    title = (doc["script"]["title"], .3, min(total * .5, 3.6, max(1.8, talk))) if b.get("title_card") else None
    outro = (b.get("outro", "").strip(), max(0, total - 3.2), total) if b.get("outro", "").strip() else None
    (work / "textes.ass").write_text(subtitles.ass(lines, subs, *size, title=title, outro=outro, total=total, high=bool(title) and _sky(scenes[0], folder)), "utf-8")
    shutil.copytree(config.ASSETS / "fonts", work / "polices")

    ctx.progress(.7, "Encodage final")
    vf = []
    if b.get("vignette"):
        vf.append("vignette=PI/5.5")
    if b.get("grain"):
        vf.append("noise=alls=5:allf=t")
    vf += ["ass=textes.ass:fontsdir=polices", f"fade=t=out:st={max(0, total - .7):.3f}:d=0.7", "format=yuv420p"]
    if not b.get("no_fade_in") and size[1] <= size[0]:   # en vertical, la première image doit accrocher tout de suite
        vf.insert(-1, "fade=t=in:st=0:d=0.5")
    music = (work / "musique.wav").exists()
    mv = float(b.get("music_volume", .5))
    # La musique est d'abord égalisée : sans cela, un crescendo passe par-dessus une phrase courte.
    fa = ("[1:a]asplit=2[v][cle];[3:a]loudnorm=I=-16:LRA=6:TP=-3,aresample=48000,volume=%.3f,afade=t=in:d=1.5,afade=t=out:st=%.3f:d=2.5[m];"
          "[m][cle]sidechaincompress=threshold=0.015:ratio=9:attack=30:release=1600[md];[v][2:a][md]amix=inputs=3:normalize=0:duration=first[x]"
          % (mv, max(0, total - 2.6)) if music else "[1:a][2:a]amix=inputs=2:normalize=0:duration=first[x]")
    # loudnorm produit des valeurs invalides sur un silence total (vidéo muette)
    fa += ";[x]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[son]" if audible else ";[x]anull[son]"
    nv, hevc = hardware.nvenc(), codec == "h265"
    if draft:
        enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24"]
    elif nv:
        enc = ["-c:v", "hevc_nvenc" if hevc else "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "24" if hevc else "20", "-b:v", "0"]
    else:
        enc = ["-c:v", "libx265" if hevc else "libx264", "-preset", "medium", "-crf", "21" if hevc else "18"] + (["-x265-params", "log-level=error"] if hevc else [])
    if hevc and not draft:
        enc += ["-tag:v", "hvc1"]   # nécessaire pour la lecture sur iPhone et QuickTime
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part" + out.suffix)
    cmd = ["-f", "concat", "-safe", "0", "-i", "liste.txt", "-i", "voix.wav", "-i", "ambiances.wav", *(["-i", "musique.wav"] if music else []),
           "-filter_complex", f"[0:v]{','.join(vf)}[image];{fa}", "-map", "[image]", "-map", "[son]", *enc, *TAG, "-r", FPS, "-frames:v", sum(x["frames"] for x in lay),
           "-c:a", "aac", "-b:a", "256k" if not draft else "128k", "-movflags", "+faststart", "-metadata", f"title={doc['script']['title']}",
           "-metadata", f"comment={_credit(scenes, doc)}", tmp.resolve()]
    _run_progress(cmd, work, total, lambda f: ctx.progress(.7 + .29 * f), ctx.check)
    tmp.replace(out)
    srt = subtitles.srt(lines)
    if srt and not draft:
        out.with_suffix(".srt").write_text(srt, "utf-8-sig")
    shutil.rmtree(work, ignore_errors=True)
    _clean(cache, {p.name for p in pieces + shots})
    return {"duration": total, "size": size, "mix": mix}


def _credit(scenes, doc) -> str:
    """Dit dans le fichier ce qui vient vraiment de l'IA : une image importée n'est pas annoncée comme générée."""
    ai = []
    for s in scenes:
        a = s["assets"]
        m = a.get("clip") if a.get("clip") and s["motion"] != "image" else a.get("image")
        if m and m.get("origin") == "ia" and "images" not in ai:
            ai.insert(0, "images")
        if (a.get("voice") or {}).get("file") and "voix" not in ai:
            ai.append("voix")
    if (doc.get("music") or {}).get("origin") == "ia":
        ai.append("musique")
    return "Monté avec FDV Studio" + (f". Créé par IA : {', '.join(ai)}" if ai else "")


def _clean(cache, keep, limit=6 * 2 ** 30):
    """Le cache garde les plans utiles et reste sous 6 Go."""
    files = sorted((f for f in cache.glob("*.mp4") if f.name not in keep), key=lambda f: f.stat().st_mtime)
    size = sum(f.stat().st_size for f in cache.glob("*.mp4"))
    for f in files:
        if size <= limit:
            break
        size -= f.stat().st_size
        f.unlink(missing_ok=True)


def _run_progress(args, cwd, total, tell, check):
    p = subprocess.Popen([config.tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-progress", "pipe:1", *map(str, args)], cwd=cwd,
                         stdout=subprocess.PIPE, stderr=open(cwd / "ffmpeg.log", "wb"), text=True, **config.NO_WINDOW)
    try:
        for line in p.stdout:
            check()
            m = re.match(r"out_time_us=(\d+)", line)
            if m:
                tell(min(1, int(m[1]) / 1e6 / total))
    except BaseException:
        p.kill()
        p.wait()
        raise
    if p.wait():
        raise RuntimeError("FFmpeg : " + (cwd / "ffmpeg.log").read_text("utf-8", "replace")[-900:])


def _rms(x) -> float:
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def _db(v) -> float:
    return 20 * float(np.log10(max(v, 1e-6)))


def _loop(x, n):
    """Répète un son par fondu enchaîné jusqu'à n échantillons."""
    fade = min(int(1.5 * audio.SR), len(x) // 3)
    if fade < 100:
        return x[:n]
    r, out = np.linspace(0, 1, fade, dtype="float32")[:, None], x
    while len(out) < n:
        out = np.concatenate([out[:-fade], out[-fade:] * np.sqrt(1 - r) + x[:fade] * np.sqrt(r), x[fade:]])
    return out[:n]


def _bed(x, seconds):
    """Fond enregistré : niveau constant, longueur du plan, entrée et sortie douces."""
    x = _loop(x * (.035 / max(1e-5, _rms(x))), int(seconds * audio.SR)).copy()
    k = min(len(x) // 2, int(.35 * audio.SR))
    ramp = np.linspace(0, 1, k, dtype="float32")[:, None]
    x[:k] *= ramp
    x[-k:] *= ramp[::-1]
    return np.clip(x, -.9, .9)


def _effect(x, seconds):
    """Bruit ponctuel : le silence du début est retiré, pour que le son tombe sur l'action."""
    loud = np.flatnonzero(np.abs(x).max(1) > .08 * max(1e-5, float(np.abs(x).max())))
    if not len(loud):
        return x[:0]
    x = x[max(0, loud[0] - 200):][:int(seconds * audio.SR)].copy()
    x *= .42 / max(1e-5, float(np.abs(x).max()))
    k = min(len(x), int(.25 * audio.SR))
    x[-k:] *= np.linspace(1, 0, k, dtype="float32")[:, None]
    return x


MARGIN = 10.0      # écart voulu entre la voix et le reste, en décibels


def mix_tracks(doc, lay, folder, work, total, tr):
    """Pistes séparées : voix, ambiances et bruitages, musique (la musique baisse seule sous la voix à l'encodage).
    Renvoie (y a-t-il du son, mesures) : l'écart entre la voix et le fond est mesuré phrase par phrase, et le fond baissé là où il gêne."""
    from .script import MOMENTS
    n, sr, b = int(total * audio.SR) + 1, audio.SR, doc["brief"]
    voice, amb = np.zeros(n, "float32"), np.zeros((n, 2), "float32")

    def add(track, x, at, gain=1.0):
        a = max(0, int(at * sr))
        x = x[:max(0, n - a)]
        track[a:a + len(x)] += x * gain
    av = float(b.get("ambience_volume", .35))
    for i, s in enumerate(doc["scenes"]):
        p, a = lay[i], s["assets"]
        g = av * s["ambience_volume"]
        if (a.get("voice") or {}).get("file"):
            add(voice, audio.decode(folder / a["voice"]["file"]), p["start"] + p["voice_at"], s["volume"])
        if not g:
            continue
        bed = a.get("bed") if a.get("bed") and (folder / a["bed"]["file"]).exists() else None
        if s["ambience"] != "aucune":
            x = _bed(audio.decode(folder / bed["file"], 2), p["duration"] + .5) * 2.4 if bed else synth.ambience(s["ambience"], p["duration"] + .5, i)
            add(amb, x, p["start"] - .25, g)
        if a.get("sfx"):
            x = audio.decode(folder / a["sfx"]["file"], 2)
            add(amb, x[:int(p["duration"] * sr)], p["start"], 1.6 * g)
        for x in a.get("sounds") or []:
            if (folder / x["file"]).exists():
                at = MOMENTS.get(x.get("when"), ("", None))[1]
                y = _effect(audio.decode(folder / x["file"], 2), p["duration"] * (1 - (at or 0)))
                add(amb, y, p["start"] + p["duration"] * (at or 0), 1.3 * g)
        if i < len(tr) and s["transition"] in ("glisse", "zoom", "flou"):
            add(amb, synth.whoosh(.7, i), p["start"] + p["duration"] - .4, av * .9)

    m, music = doc.get("music") or {}, None
    if m.get("file") and (folder / m["file"]).exists() and float(b.get("music_volume", .5)) > 0:
        music = _loop(audio.decode(folder / m["file"], 2), n)
        music *= min(2.0, .16 / max(1e-5, _rms(music)), .98 / max(1e-5, float(np.abs(music).max())))      # même force d'une musique à l'autre
        audio.save(work / "musique.wav", music)
    # La musique perd au moins 16 dB sous la voix (compresseur de l'encodage, 20 dB mesurés sous une voix continue) : on en tient compte dans la mesure.
    under = float(b.get("music_volume", .5)) * 10 ** (-16 / 20)
    gain, lines, lowered = np.ones(n, "float32"), [], []
    for i, s in enumerate(doc["scenes"]):
        worst = 0.0
        for l in (s["assets"].get("voice") or {}).get("lines", []):
            u, v = (int((lay[i]["start"] + lay[i]["voice_at"] + l[k]) * sr) for k in ("start", "end"))
            said, bed = _db(_rms(voice[u:v])), _rms(amb[u:v])
            if v - u < sr // 5 or said < -55:
                continue
            back = _rms(music[u:v]) * under if music is not None else 0.0
            room = max(1e-6, 10 ** ((said - MARGIN) / 10) - back ** 2) ** .5      # place qui reste au fond une fois la musique comptée
            k = min(1.0, max(.008, room / max(1e-6, bed)))
            if k < 1:
                gain[max(0, u - sr // 4):v + sr // 3] = np.minimum(gain[max(0, u - sr // 4):v + sr // 3], k)
                worst = max(worst, -_db(k))
            lines.append({"scene": i, "margin": round(said - _db(((bed * k) ** 2 + back ** 2) ** .5), 1)})
        if worst > 1.5:
            lowered.append({"scene": i, "by": round(worst, 1)})
    if lowered or gain.min() < 1:      # baisse progressive : 0,25 s avant la phrase, remontée douce après
        w = int(.24 * sr) | 1
        c = np.concatenate([[0.0], np.cumsum(np.pad(gain, w // 2, mode="edge"), dtype="float64")])
        amb *= ((c[w:] - c[:-w]) / w).astype("float32")[:n, None]
    audio.save(work / "voix.wav", np.stack([voice, voice], 1))
    audio.save(work / "ambiances.wav", amb)
    audible = music is not None or bool(np.abs(voice).max() > 1e-4 or np.abs(amb).max() > 1e-4)
    return audible, {"lines": lines, "lowered": lowered}


def poster(video: Path, out: Path, at=1.0):
    audio.ffmpeg(["-ss", at, "-i", video, "-frames:v", 1, "-vf", "scale='min(720,iw)':-2", "-q:v", 4, out])

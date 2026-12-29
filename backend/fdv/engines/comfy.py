"""Pilote de ComfyUI : démarrage à la demande, envoi des graphes, progression, arrêt propre."""
import json
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psutil
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from .. import config, gpu, hardware, registry
from ..jobs import Cancelled, UserError
from . import workflows
from .voice.engines import venv_python

PORT = 8189   # différent du port habituel (8188) pour ne pas gêner un ComfyUI déjà installé
_proc = None


def _managed():
    return not config.load()["comfy_url"]


def url():
    return (config.load()["comfy_url"] or f"http://127.0.0.1:{PORT}").rstrip("/")


def folder() -> Path:
    return config.RUNTIME / "comfyui" / "ComfyUI"


def installed() -> bool:
    return (folder() / "main.py").exists() and venv_python("comfyui").exists()


def alive() -> bool:
    try:
        return httpx.get(url() + "/system_stats", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def _options() -> list[str]:
    """Options de ComfyUI. Jusqu'à 48 Go de mémoire vive, rien n'est gardé entre les étapes : les deux modèles de Wan 2.2
    saturent sinon 32 Go (0,1 à 0,9 Go libres mesurés, 5,2 Go avec --cache-none, même temps de calcul)."""
    own = config.load()["comfy_args"].split()
    if psutil.virtual_memory().total < 48 * 2 ** 30 and not any(a.startswith(("--cache", "--highvram")) for a in own):
        own.append("--cache-none")
    return own


def start(check=None):
    global _proc
    if alive():
        return
    if not _managed():
        raise UserError(f"Le ComfyUI indiqué dans les réglages ne répond pas ({url()}).")
    if not installed():
        raise UserError("Le moteur d'images et de vidéo (ComfyUI) n'est pas installé : page Moteurs IA.")
    conf = config.HOME / "comfy-modeles.yaml"
    kinds = ["checkpoints", "diffusion_models", "text_encoders", "vae", "loras", "upscale_models"]
    root = config.models_dir()
    for k in kinds:
        (root / k).mkdir(parents=True, exist_ok=True)
    conf.write_text("fdv:\n  base_path: " + json.dumps(str(root).replace("\\", "/")) + "\n  is_default: true\n"
                    + "".join(f"  {k}: {k}/\n" for k in kinds), "utf-8")
    args = [str(venv_python("comfyui")), "-u", "main.py", "--listen", "127.0.0.1", "--port", str(PORT), "--disable-auto-launch",
            "--disable-partner-nodes",           # aucun service payant, jamais
            "--preview-method", "none", "--extra-model-paths-config", str(conf)]
    if not hardware.gpu():
        args.append("--cpu")
    args += _options()
    config.LOGS.mkdir(parents=True, exist_ok=True)
    with open(config.LOGS / "comfyui.log", "w", encoding="utf-8") as log:
        _proc = subprocess.Popen(args, cwd=folder(), stdout=log, stderr=subprocess.STDOUT, **config.NO_WINDOW)
    for _ in range(360):
        if check:
            check()
        if _proc.poll() is not None:
            raise UserError("ComfyUI s'est arrêté au démarrage. Détail : journaux/comfyui.log")
        if alive():
            return
        time.sleep(.5)
    raise UserError("ComfyUI met trop de temps à démarrer. Détail : journaux/comfyui.log")


def stop():
    global _proc
    p, _proc = _proc, None
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(8)
        except subprocess.TimeoutExpired:
            p.kill()


def release():
    """Rend la mémoire graphique sans fermer ComfyUI."""
    try:
        httpx.post(url() + "/free", json={"unload_models": True, "free_memory": True}, timeout=3)
        time.sleep(1.5)
    except httpx.HTTPError:
        pass


def upload(path) -> str:
    with open(path, "rb") as f:
        r = httpx.post(url() + "/upload/image", files={"image": (f"fdv-{uuid.uuid4().hex[:10]}{Path(path).suffix}", f)},
                       data={"overwrite": "true"}, timeout=60)
    r.raise_for_status()
    return r.json()["name"]


def run(graph, out_node, dest: Path, ctx=None) -> dict:
    """Exécute un graphe et enregistre son premier fichier dans dest. Renvoie durée et pic de mémoire."""
    check = ctx.check if ctx else None
    client = uuid.uuid4().hex
    t0, peak = time.time(), 0
    u = urlsplit(url())
    try:
        ws = connect(f"ws://{u.netloc}/ws?clientId={client}", max_size=None, open_timeout=10)
    except (OSError, WebSocketException) as e:
        raise UserError(f"Connexion à ComfyUI impossible ({type(e).__name__}).")
    with ws:
        r = httpx.post(url() + "/prompt", json={"prompt": graph, "client_id": client}, timeout=30)
        if r.status_code != 200:
            raise UserError("ComfyUI refuse le graphe : " + _explain(r))
        pid = r.json()["prompt_id"]
        steps = [k for k, v in graph.items() if "Sampler" in v["class_type"] and "noise_seed" in v["inputs"] or v["class_type"] in
                 ("KSampler", "SamplerCustomAdvanced")]
        while True:
            try:
                if check:
                    check()
            except Cancelled:
                httpx.post(url() + "/interrupt", timeout=5)
                raise
            try:
                msg = ws.recv(timeout=1)
            except TimeoutError:
                g = hardware.gpu()
                peak = max(peak, (g or {}).get("vram_used") or 0)
                if _finished(pid):
                    break
                continue
            except WebSocketException:
                raise UserError("ComfyUI s'est arrêté pendant le calcul. Détail : journaux/comfyui.log")
            if isinstance(msg, bytes):
                continue
            m = json.loads(msg)
            d = m.get("data", {})
            if d.get("prompt_id") not in (None, pid):
                continue
            if m["type"] == "progress" and ctx and d.get("node") in steps:
                ctx.progress((steps.index(d["node"]) + d["value"] / max(1, d["max"])) / len(steps) * .95)
            elif m["type"] == "execution_error":
                e = d.get("exception_message", "erreur inconnue").strip()
                if "out of memory" in e.lower() or "allocation" in e.lower():
                    e = "mémoire de la carte graphique insuffisante. Choisis une qualité plus basse."
                raise UserError(f"ComfyUI, étape {d.get('node_type')} : {e[:500]}")
            elif m["type"] == "execution_success" or m["type"] == "executing" and d.get("node") is None and d.get("prompt_id") == pid:
                break
    h = _outcome(pid, check)
    outs = h.get("outputs", {}).get(out_node, {})
    files = [f for v in outs.values() if isinstance(v, list) for f in v if isinstance(f, dict) and "filename" in f]
    if not files:
        raise UserError("ComfyUI n'a rendu aucun fichier. Détail : journaux/comfyui.log")
    f = files[0]
    with httpx.stream("GET", url() + "/view", params={"filename": f["filename"], "subfolder": f.get("subfolder", ""),
                                                       "type": f.get("type", "output")}, timeout=120) as r:
        r.raise_for_status()
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        with open(tmp, "wb") as o:
            for b in r.iter_bytes():
                o.write(b)
    tmp.replace(dest)
    return {"seconds": time.time() - t0, "vram_mb": peak or None}


def _finished(pid):
    try:
        return httpx.get(f"{url()}/history/{pid}", timeout=10).json().get(pid)
    except (httpx.HTTPError, ValueError):
        return None


def _outcome(pid, check=None, wait=60) -> dict:
    """ComfyUI annonce la fin avant d'écrire le résultat dans son historique : 0,3 à 0,4 s de retard mesuré avec --cache-none. On l'attend."""
    end = time.time() + wait
    while not (h := _finished(pid)) and time.time() < end:
        if check:
            check()
        time.sleep(.1)
    return h or {}


def _explain(r):
    try:
        j = r.json()
        errs = [f"{v['class_type']} : {e['message']} ({e.get('details', '')})" for v in j.get("node_errors", {}).values() for e in v["errors"]]
        return "; ".join(errs)[:900] or j["error"]["message"]
    except (ValueError, KeyError):
        return r.text[:400]


# --- fonctions utilisées par la chaîne de production ---
IMAGE_SIZES = {"16:9": (1536, 864), "9:16": (864, 1536), "1:1": (1152, 1152), "4:5": (1024, 1280), "21:9": (1680, 720)}
CLIP_SIZES = {"wan22_14b": {"16:9": (832, 480), "9:16": (480, 832), "1:1": (640, 640), "4:5": (576, 720), "21:9": (960, 416)},
              "wan22_5b": {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (960, 960), "4:5": (832, 1056), "21:9": (1472, 640)}}
CLIP_SECONDS = 5.0


def _need(pack):
    if _managed() and not registry.pack_installed(pack):
        raise UserError(f"« {registry.BY_ID[pack]['name']} » n'est pas téléchargé (page Moteurs IA).")


def ready(pack):
    if _managed() and not installed():
        return False, "ComfyUI n'est pas installé."
    if _managed() and not registry.pack_installed(pack):
        return False, f"« {registry.BY_ID[pack]['name']} » n'est pas téléchargé."
    return True, ""


def _go(graph_out, dest, ctx):
    return run(graph_out[0], graph_out[1], dest, ctx)


def image(prompt, fmt, seed, dest, ctx=None, refs=()):
    engine = "klein" if refs else config.load()["image_engine"]
    _need(engine)
    gpu.use("comfy")
    start(ctx.check if ctx else None)
    w, h = IMAGE_SIZES[fmt]
    g = workflows.klein(prompt, w, h, seed, [upload(r) for r in refs[:3]]) if engine == "klein" else workflows.z_image(prompt, w, h, seed)
    return {**_go(g, dest, ctx), "engine": engine}


def clip(prompt, fmt, seed, src, dest, ctx=None, engine=None):
    engine = engine or config.load()["video_engine"]
    _need(engine)
    gpu.use("comfy")
    start(ctx.check if ctx else None)
    w, h = CLIP_SIZES[engine][fmt]
    return {**_go(getattr(workflows, engine)(prompt, w, h, seed, upload(src)), dest, ctx), "engine": engine}


def music(tags, seconds, seed, dest, ctx=None):
    _need("ace_step")
    gpu.use("comfy")
    start(ctx.check if ctx else None)
    return {**_go(workflows.ace_step(tags, min(240, max(20, seconds)), seed), dest, ctx), "engine": "ace_step"}


def sound(prompt, seconds, seed, dest, ctx=None):
    _need("sfx")
    gpu.use("comfy")
    start(ctx.check if ctx else None)
    return {**_go(workflows.sfx(prompt, min(12, max(2, seconds)), seed), dest, ctx), "engine": "sfx"}

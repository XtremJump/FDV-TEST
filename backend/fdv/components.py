"""Moteurs à installer : ComfyUI, VoxCPM2, Qwen3-TTS, FFmpeg, Ollama. Chacun a son environnement Python isolé.
Les versions sont figées : une mise à jour d'une bibliothèque ne peut pas casser le logiciel par surprise."""
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from . import config, hardware
from .downloads import extract, fetch
from .engines import comfy, llm
from .engines.voice.engines import QWEN, VOXCPM, venv_python
from .jobs import UserError, handler

COMFY_TAG = "v0.50.0"
GGUF_COMMIT = "6ea2651e7df66d7585f6ffee804b20e92fb38b8a"
VOXCPM_COMMIT = "300e4260b509066151d623dc9c0aa922cf82232b"
CU130, CU128 = "https://download.pytorch.org/whl/cu130", "https://download.pytorch.org/whl/cu128"

COMPONENTS = [
    {"id": "ffmpeg", "name": "FFmpeg", "role": "Montage et encodage", "license": "GPL 3", "size": 210e6, "essential": True},
    {"id": "voxcpm", "name": "Moteur VoxCPM2", "role": "Voix principale", "license": "Apache 2.0", "size": 7.0e9, "essential": True},
    {"id": "comfyui", "name": "ComfyUI " + COMFY_TAG, "role": "Images, vidéos, musique et bruitages", "license": "GPL 3", "size": 7.5e9, "essential": True},
    {"id": "ollama", "name": "Ollama", "role": "Fait tourner le modèle qui écrit le scénario", "license": "MIT", "size": 2.1e9, "essential": True},
    {"id": "qwen-tts", "name": "Moteur Qwen3-TTS", "role": "Voix de secours", "license": "Apache 2.0", "size": 7.0e9, "essential": False},
]


def installed(cid) -> bool:
    if cid == "ffmpeg":
        return shutil.which(config.tool("ffmpeg")) is not None and shutil.which(config.tool("ffprobe")) is not None
    if cid == "ollama":
        return llm.reachable() or bool(_ollama_exe())
    return (config.RUNTIME / cid / "installe.txt").exists() and venv_python(cid).exists()


def listing():
    return [{**c, "installed": installed(c["id"])} for c in COMPONENTS]


def _ollama_exe():
    own = config.RUNTIME / "ollama" / "bin" / "ollama.exe"
    if own.exists():
        return str(own)
    p = shutil.which("ollama")
    if p:
        return p
    if config.WINDOWS:
        q = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        return str(q) if q.exists() else None


_ollama = None


def start_ollama(wait=0):
    """Ouvre un Ollama réservé au logiciel : son propre port et son propre dossier de modèles."""
    global _ollama
    s, exe = config.load(), _ollama_exe()
    u = urlsplit(s["llm_url"])
    if s["llm_provider"] == "ollama" and exe and u.hostname in ("127.0.0.1", "localhost") and not llm.reachable():
        env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{u.port or 11434}"}
        if u.port != 11434:
            env["OLLAMA_MODELS"] = str(config.models_dir() / "ollama")
        config.LOGS.mkdir(parents=True, exist_ok=True)
        with open(config.LOGS / "ollama.log", "w") as log:
            _ollama = subprocess.Popen([exe, "serve"], stdout=log, stderr=log, env=env, **config.NO_WINDOW)
    for _ in range(wait):
        if llm.reachable():
            return True
        time.sleep(1)
    return llm.reachable()


def stop_ollama():
    """Ne ferme que l'Ollama ouvert ici."""
    global _ollama
    p, _ollama = _ollama, None
    if p and p.poll() is None:
        for c in psutil.Process(p.pid).children(recursive=True):   # le modèle chargé vit dans un processus enfant
            c.kill()
        p.kill()


def _run(ctx, args, log, lo, hi, message, cwd=None):
    """Lance une commande en gardant sa sortie dans un journal ; la barre avance doucement pendant ce temps."""
    ctx.progress(lo, message)
    env = {**os.environ, "UV_LINK_MODE": "copy", "UV_HTTP_TIMEOUT": "300", "PYTHONUTF8": "1"}
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"\n> {' '.join(map(str, args))}\n")
        f.flush()
        p = subprocess.Popen(list(map(str, args)), stdout=f, stderr=subprocess.STDOUT, cwd=cwd, env=env, **config.NO_WINDOW)
        t = time.time()
        try:
            while p.poll() is None:
                k = time.time() - t
                ctx.progress(lo + (hi - lo) * k / (k + 180))
                time.sleep(.5)
        except BaseException:
            p.kill()
            p.wait()
            raise
    if p.returncode:
        tail = Path(log).read_text("utf-8", "replace")[-700:]
        raise UserError(f"L'installation a échoué ({message}). Journal : {Path(log).name}\n{tail}")


def _env(ctx, cid, log, torch, index, packages, lo=.1, hi=.95):
    d = config.RUNTIME / cid
    uv = config.tool("uv")
    if not venv_python(cid).exists():
        _run(ctx, [uv, "venv", "--python", "3.12", d / "env"], log, lo, lo + .05, "Création de l'environnement Python")
    py = venv_python(cid)
    # FDV_TORCH_INDEX="" : PyTorch vient de PyPI (machines sans carte NVIDIA, tests)
    idx = os.environ.get("FDV_TORCH_INDEX", index)
    extra = ["--index-url", idx] if idx else []
    _run(ctx, [uv, "pip", "install", "--python", py, *extra, *torch], log, lo + .05, lo + (hi - lo) * .7, "Installation de PyTorch (plusieurs Go)")
    _run(ctx, [uv, "pip", "install", "--python", py, *packages], log, lo + (hi - lo) * .7, hi, "Installation des bibliothèques")


def _zip(ctx, url, into: Path, name, lo, hi):
    """Télécharge une archive GitHub et place son contenu dans into/name."""
    tmp = into / "archive.zip"
    fetch(url, tmp, lambda a, b: ctx.progress(lo + (hi - lo) * (a / b if b else .5)), ctx.check)
    work = into / "extrait"
    shutil.rmtree(work, ignore_errors=True)
    extract(tmp, work)
    shutil.rmtree(into / name, ignore_errors=True)
    next(work.iterdir()).replace(into / name)
    shutil.rmtree(work, ignore_errors=True)
    tmp.unlink()


def _check_driver():
    g = hardware.gpu()
    if g and g["driver"].split(".")[0].isdigit() and int(g["driver"].split(".")[0]) < 580:
        raise UserError(f"Le pilote NVIDIA ({g['driver']}) est trop ancien : installe la version 580 ou plus récente depuis nvidia.com/fr-fr/drivers, puis relance.")


@handler("install", lane="net")
def job_install(ctx, component):
    if component not in {c["id"] for c in COMPONENTS}:
        raise UserError("Composant inconnu.")
    need = next(c["size"] for c in COMPONENTS if c["id"] == component) * 1.8 + 1e9
    config.RUNTIME.mkdir(parents=True, exist_ok=True)
    config.LOGS.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(config.RUNTIME).free < need:
        raise UserError(f"Il faut environ {need / 1e9:.0f} Go libres pour installer ce moteur.")
    d = config.RUNTIME / component
    d.mkdir(parents=True, exist_ok=True)
    (d / "installe.txt").unlink(missing_ok=True)
    log = config.LOGS / f"installation-{component}.log"
    log.write_text("", "utf-8")
    globals()["_install_" + component.replace("-", "_")](ctx, d, log)
    (d / "installe.txt").write_text(time.strftime("%F %T"))
    ctx.progress(1, "Installé et vérifié")


def _install_ffmpeg(ctx, d, log):
    if not config.WINDOWS:
        raise UserError("Sous Linux, installe FFmpeg avec le gestionnaire de paquets.")
    _zip(ctx, "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip", d, "neuf", 0, .9)
    shutil.rmtree(d / "bin", ignore_errors=True)
    (d / "neuf" / "bin").replace(d / "bin")
    shutil.rmtree(d / "neuf", ignore_errors=True)
    _run(ctx, [d / "bin" / "ffmpeg.exe", "-version"], log, .95, 1, "Vérification")


def _install_comfyui(ctx, d, log):
    _check_driver()
    comfy.stop()
    _zip(ctx, f"https://github.com/comfyanonymous/ComfyUI/archive/refs/tags/{COMFY_TAG}.zip", d, "ComfyUI", 0, .05)
    _zip(ctx, f"https://github.com/city96/ComfyUI-GGUF/archive/{GGUF_COMMIT}.zip", d / "ComfyUI" / "custom_nodes", "ComfyUI-GGUF", .05, .08)
    req = d / "ComfyUI" / "requirements.txt"
    _env(ctx, "comfyui", log, ["torch==2.14.1", "torchvision", "torchaudio"], CU130, ["-r", req, "-r", d / "ComfyUI" / "custom_nodes" / "ComfyUI-GGUF" / "requirements.txt"], .08)
    _verify_torch(ctx, "comfyui", log)


def _install_voxcpm(ctx, d, log):
    _check_driver()
    VOXCPM.stop()
    # Version GitHub figée : celle de PyPI (2.0.3) n'a pas le réglage « seed », indispensable pour refaire une phrase.
    _zip(ctx, f"https://github.com/OpenBMB/VoxCPM/archive/{VOXCPM_COMMIT}.zip", d, "source", 0, .04)
    # PyTorch 2.10 : les versions récentes ont retiré torch.jit.script, que VoxCPM utilise encore.
    _env(ctx, "voxcpm", log, ["torch==2.10.0", "torchaudio==2.10.0"], CU128,
         ["transformers==5.3.0", "librosa==0.11.0", "numpy==2.2.6", "pydantic==2.12.3", "huggingface-hub==1.7.1", "soundfile", "einops", "safetensors", "tqdm", "sentencepiece"], .04)
    site = subprocess.run([str(venv_python("voxcpm")), "-c", "import site;print([p for p in site.getsitepackages() if 'site-packages' in p][0])"],
                          capture_output=True, text=True, encoding="utf-8", **config.NO_WINDOW).stdout.strip()
    (Path(site) / "voxcpm-source.pth").write_text(str(d / "source" / "src"), "utf-8")
    _verify_torch(ctx, "voxcpm", log, "import voxcpm;")


def _install_qwen_tts(ctx, d, log):
    _check_driver()
    QWEN.stop()
    _env(ctx, "qwen-tts", log, ["torch==2.10.0", "torchaudio==2.10.0"], CU128, ["qwen-tts==0.1.1"], .02)
    _verify_torch(ctx, "qwen-tts", log, "import qwen_tts;")


def _verify_torch(ctx, cid, log, extra=""):
    """Vérifie que l'import marche et que CUDA voit vraiment la carte : un calcul, pas une simple présence."""
    cuda = "assert torch.cuda.is_available(),'CUDA absent';x=torch.ones(512,512,device='cuda');assert float((x@x).sum())>0;" if hardware.gpu() else ""
    _run(ctx, [venv_python(cid), "-c", f"import torch;{extra}{cuda}print('ok',torch.__version__)"], log, .95, 1, "Vérification du moteur et de CUDA")


def _install_ollama(ctx, d, log):
    if not config.WINDOWS:
        raise UserError("Sous Linux, suis les instructions de ollama.com.")
    # Version portable : rien sur le disque système, et un Ollama déjà ouvert par un autre logiciel n'est pas fermé.
    z = d / "ollama.zip"
    fetch("https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip", z, lambda a, b: ctx.progress(.85 * a / b if b else .4, "Téléchargement d'Ollama"), ctx.check)
    stop_ollama()
    ctx.progress(.86, "Décompression d'Ollama")
    shutil.rmtree(d / "bin", ignore_errors=True)
    extract(z, d / "bin")
    z.unlink()
    if start_ollama(wait=40):
        return
    raise UserError("Ollama est installé mais ne répond pas. Détail : journaux/ollama.log")

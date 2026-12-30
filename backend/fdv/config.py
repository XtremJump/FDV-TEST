"""Dossiers et réglages. Tout ce que le logiciel écrit vit sous HOME."""
import json
import os
import sys
import threading
from pathlib import Path

WINDOWS = sys.platform == "win32"
CHOICE = Path(__file__).resolve().parents[2] / "donnees.txt"


def _default_home() -> Path:
    if os.environ.get("FDV_HOME"):
        return Path(os.environ["FDV_HOME"])
    try:   # dossier choisi à l'installation, par exemple sur un disque plus grand
        chosen = CHOICE.read_text("utf-8-sig").strip()
        if chosen:
            return Path(chosen)
    except OSError:
        pass
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FDVStudio"
    return Path.home() / ".fdv-studio"


HOME = _default_home()
PROJECTS = HOME / "projets"
RUNTIME = HOME / "moteurs"
VOICES = HOME / "voix"
LOGS = HOME / "journaux"
ASSETS = Path(__file__).parent / "assets"

DEFAULTS = {
    "models_dir": "",            # vide = HOME/modeles
    "exports_dir": "",           # vide = Vidéos/FDV Studio
    "llm_provider": "ollama",    # ollama | openai (LM Studio, llama.cpp...)
    "llm_url": "http://127.0.0.1:11435",   # Ollama propre au logiciel : celui des autres logiciels (11434) n'est pas touché
    "llm_model": "gemma4:12b",
    "comfy_url": "",             # vide = ComfyUI géré par le logiciel
    "comfy_args": "",
    "comfy_token": "",           # mot de passe de la machine louée, jamais renvoyé à l'interface
    "remote": False,             # True : images, vidéos et sons calculés sur la machine indiquée par comfy_url
    "vision_check": True,        # contrôle des images et des plans par le modèle local
    "voice_engine": "auto",      # auto | voxcpm2 | qwen3 | legeres
    "video_engine": "wan22_14b",
    "image_engine": "z_image",
    "voice_check": True,         # relecture automatique de la voix par Whisper
    "pronunciations": {},        # {"Evreux": "Évreu"}
}
_lock = threading.Lock()


def ensure_dirs():
    for d in (HOME, PROJECTS, RUNTIME, VOICES, LOGS, models_dir()):
        d.mkdir(parents=True, exist_ok=True)


def load() -> dict:
    f = HOME / "reglages.json"
    try:
        return {**DEFAULTS, **json.loads(f.read_text("utf-8"))}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(changes: dict) -> dict:
    with _lock:
        s = load()
        s.update({k: v for k, v in changes.items() if k in DEFAULTS})
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = HOME / "reglages.json.tmp"
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(HOME / "reglages.json")
    return s


def models_dir() -> Path:
    d = load()["models_dir"]
    return Path(d) if d else HOME / "modeles"


def exports_dir() -> Path:
    d = load()["exports_dir"]
    if d:
        return Path(d)
    v = Path.home() / "Videos"
    return (v if v.exists() else HOME) / "FDV Studio"


def tool(name: str) -> str:
    """Chemin de ffmpeg / ffprobe / uv : version du logiciel d'abord, PATH ensuite."""
    exe = name + (".exe" if WINDOWS else "")
    for p in (RUNTIME / "bin" / exe, RUNTIME / "ffmpeg" / "bin" / exe):
        if p.exists():
            return str(p)
    return name


# Empêche l'ouverture de fenêtres noires à chaque appel d'un outil sous Windows.
NO_WINDOW = {"creationflags": 0x08000000} if WINDOWS else {}

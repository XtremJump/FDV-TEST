"""Carte graphique louée, en option : script d'installation à lancer sur la machine distante, et vérification de la connexion.
Le logiciel ne loue rien et ne crée aucun compte. Le mot de passe est créé ici et n'est connu que des deux machines."""
import secrets
import shlex
from urllib.parse import urlsplit

from . import config, registry
from .engines import comfy
from .jobs import UserError

COMFY = "v0.50.0"
GGUF = "https://github.com/city96/ComfyUI-GGUF"
# Garde posée devant ComfyUI : sans le bon mot de passe, la machine ne répond rien.
GUARD = '''import hmac, os
from aiohttp import web
from server import PromptServer
SECRET = os.environ.get("FDV_JETON", "")

@web.middleware
async def garde(request, handler):
    given = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not SECRET or not hmac.compare_digest(given.encode(), SECRET.encode()):
        return web.Response(status=401)
    return await handler(request)

PromptServer.instance.app.middlewares.insert(0, garde)
NODE_CLASS_MAPPINGS = {}
'''


def packs() -> list[dict]:
    return [p for p in registry.PACKS if p["group"] in ("Images", "Vidéo", "Finition", "Son")]


def token() -> str:
    t = config.load()["comfy_token"]
    if not t:
        t = secrets.token_urlsafe(32)
        config.save({"comfy_token": t})
    return t


def clean_url(u) -> str:
    u = (u or "").strip().rstrip("/")
    if not u:
        return ""
    p = urlsplit(u)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.query or p.fragment:
        raise UserError("Adresse incorrecte. Elle ressemble à https://exemple.proxy.net")
    return u


def script(ids) -> str:
    """Script Bash pour une machine Linux avec carte NVIDIA. Relançable : ce qui est déjà téléchargé est gardé."""
    known = {p["id"]: p for p in packs()}
    if not ids or any(i not in known for i in ids):
        raise UserError("Choisis au moins un modèle à installer.")
    files = {f["dest"]: f for i in ids for f in known[i]["files"]}
    out = ["#!/bin/bash", "# Installe les moteurs de FDV Studio sur une machine louée (Linux, carte NVIDIA). Peut être relancé sans danger.", "set -eu",
           'D="${FDV_DOSSIER:-/workspace/fdv}"', 'mkdir -p "$D" && cd "$D"', "command -v git curl python3 >/dev/null || { apt-get update && apt-get install -y git curl python3 python3-venv; }",
           f"[ -d ComfyUI ] || git clone --depth 1 -b {COMFY} https://github.com/Comfy-Org/ComfyUI", f"[ -d ComfyUI/custom_nodes/ComfyUI-GGUF ] || git clone --depth 1 {GGUF} ComfyUI/custom_nodes/ComfyUI-GGUF",
           "[ -x env/bin/python ] || python3 -m venv --system-site-packages env", "env/bin/python -c 'import torch,sys; sys.exit(not torch.cuda.is_available())' || env/bin/pip install torch torchvision torchaudio",
           "env/bin/pip install -r ComfyUI/requirements.txt -r ComfyUI/custom_nodes/ComfyUI-GGUF/requirements.txt",
           "mkdir -p ComfyUI/custom_nodes/fdv_garde", "cat > ComfyUI/custom_nodes/fdv_garde/__init__.py <<'FIN'", GUARD.rstrip(), "FIN",
           "prend() {  # adresse, fichier, taille", '  f="ComfyUI/models/$2"; mkdir -p "$(dirname "$f")"', '  [ -f "$f" ] && [ "$(stat -c %s "$f")" = "$3" ] && return 0', '  echo "Téléchargement : $2"',
           '  curl -fL --retry 5 -C - -o "$f.part" "$1"', '  [ "$(stat -c %s "$f.part")" = "$3" ] || { echo "Fichier incomplet : $2. Relance le script."; exit 1; }', '  mv "$f.part" "$f"', "}"]
    out += [f"prend {shlex.quote(f['url'])} {shlex.quote(f['dest'])} {f['size']}" for f in files.values()]
    out += [f"export FDV_JETON={shlex.quote(token())}", 'echo "Prêt. Ouvre le port 8188 chez ton hébergeur, puis colle son adresse dans FDV Studio."',
            "cd ComfyUI && exec ../env/bin/python main.py --listen 0.0.0.0 --port 8188 --disable-auto-launch --disable-partner-nodes"]
    return "\n".join(out) + "\n"


def size(ids) -> int:
    known = {p["id"]: p for p in packs()}
    return sum({f["dest"]: f["size"] for i in ids if i in known for f in known[i]["files"]}.values())


def check() -> dict:
    """État de la connexion, en clair."""
    s = config.load()
    if not s["comfy_url"]:
        return {"ok": False, "why": "Aucune adresse enregistrée."}
    if not s["remote"]:
        return {"ok": False, "why": "Désactivée : tout est calculé sur ton PC."}
    comfy._seen = (0.0, "", None)
    i = comfy.inventory()
    if not i:
        return {"ok": False, "why": "La machine ne répond pas, ou refuse le mot de passe."}
    return {"ok": True, "why": "", "name": i["name"], "vram_total": i["vram_total"], "packs": [p["id"] for p in packs() if comfy.ready(p["id"])[0]]}


def tasks() -> list[dict]:
    """Une ligne par tâche : moteurs possibles, compatibilité avec la carte utilisée, moteur réellement employé."""
    from .engines.voice.engines import BY_ID as VOICES
    s, out = config.load(), []
    for t in registry.TASKS:
        rows = []
        for i in t["packs"]:
            p = registry.BY_ID[i]
            if i == "llm":
                from .engines import llm
                ok, why = llm.available()
            elif i in registry.VOICE_IDS:
                ok, why = VOICES[registry.VOICE_IDS[i]].available()
            elif p["group"] == "Voix":
                ok, why = registry.pack_installed(i), "" if registry.pack_installed(i) else "Pas téléchargé."
            else:
                ok, why = comfy.ready(i)
            far = comfy.remote() and p["group"] in ("Images", "Vidéo", "Finition", "Son")
            fits, no = comfy.fits(i) if p.get("min_vram") else (True, "")
            rows.append({"id": i, "value": registry.VOICE_IDS.get(i, i), "name": p["name"], "role": p["role"], "note": p["note"], "ok": ok, "why": why, "fits": fits, "too_big": no, "where": "carte louée" if far else "ton PC"})
        chosen = s[t["setting"]] if t["setting"] else ""
        used = next((r for r in rows if r["ok"] and r["value"] == chosen), None) or (next((r for r in rows if r["ok"]), None) if chosen in ("", "auto") or t["id"] == "voix" else None)
        out.append({"id": t["id"], "name": t["name"], "setting": t["setting"], "chosen": chosen, "used": used and used["id"], "engines": rows, "auto": t["id"] == "voix"})
    return out

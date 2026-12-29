"""Téléchargement des modèles : reprise après coupure, contrôle de taille et d'empreinte, décompression sûre."""
import hashlib
import json
import re
import shutil
import tarfile
import time
import zipfile
from pathlib import Path

import httpx

from . import config, registry
from .jobs import UserError, handler


def human(n):
    return f"{n / 1e9:.1f} Go" if n >= 1e9 else f"{n / 1e6:.0f} Mo"


def fetch(url, dest: Path, tell=lambda done, total: None, check=lambda: None, size=None):
    """Télécharge url vers dest. Un fichier .part permet de reprendre au même endroit."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    sha, fails = None, 0
    while True:
        check()
        have = part.stat().st_size if part.exists() else 0
        if size and have > size:
            part.unlink()
            have = 0
        if size and have == size:
            break
        try:
            with httpx.stream("GET", url, headers={"Accept-Encoding": "identity", **({"Range": f"bytes={have}-"} if have else {})}, follow_redirects=True, timeout=httpx.Timeout(60, connect=20)) as r:
                if r.status_code == 416:
                    break
                if r.status_code in (401, 403, 404):
                    raise UserError(f"Téléchargement refusé (erreur {r.status_code}) : {url}")
                r.raise_for_status()
                if have and r.status_code != 206:
                    have = 0
                # Hugging Face donne l'empreinte SHA-256 des gros fichiers sur la première réponse, avant la redirection.
                for h in [*r.history, r]:
                    e = h.headers.get("x-linked-etag", "").strip('"')
                    if re.fullmatch(r"[0-9a-f]{64}", e):
                        sha = e
                total = have + int(r.headers.get("content-length", 0)) or size or 0
                with open(part, "ab" if have else "wb") as f:
                    for b in r.iter_bytes(1 << 20):
                        f.write(b)
                        have += len(b)
                        tell(have, total)
                        check()
            if total and have < total:
                raise httpx.ReadError("coupure")
            break
        except httpx.HTTPError as e:
            fails += 1
            if fails > 8:
                raise UserError(f"Connexion perdue pendant le téléchargement ({type(e).__name__}). Relance : il reprendra où il s'est arrêté.")
            for _ in range(min(30, 2 ** fails)):
                check()
                time.sleep(1)
        except OSError as e:
            raise UserError(f"Écriture impossible sur le disque : {e.strerror or e}")
    if size and part.stat().st_size != size:
        n = part.stat().st_size
        part.unlink()
        raise UserError(f"Fichier inattendu ({n} octets au lieu de {size}) : {url}")
    if sha:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while b := f.read(1 << 22):
                h.update(b)
                check()
        if h.hexdigest() != sha:
            part.unlink()
            raise UserError(f"« {dest.name} » est abîmé (empreinte différente). Relance le téléchargement.")
    part.replace(dest)


def extract(archive: Path, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip":
        root = folder.resolve()
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if not (root / n).resolve().is_relative_to(root):
                    raise UserError("Archive refusée : chemin suspect.")
            z.extractall(folder)
    else:
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")


@handler("download", lane="net")
def job_download(ctx, pack):
    p = registry.BY_ID.get(pack)
    if not p:
        raise UserError("Modèle inconnu.")
    if p.get("ollama"):
        return pull_ollama(ctx, config.load()["llm_model"])
    files = [f for f in p["files"] if not registry.file_done(f)]
    total = sum(f["size"] for f in files) or 1
    free = shutil.disk_usage(config.HOME if not config.models_dir().exists() else config.models_dir()).free
    if free < total * 1.05 + 2e9:
        raise UserError(f"Espace disque insuffisant : il faut {human(total * 1.05 + 2e9)}, il reste {human(free)}.")
    done, t0, first = 0, time.time(), {}
    for f in files:
        dest = registry.file_path(f)
        name = Path(f["url"]).name

        def tell(have, _):
            first.setdefault("n", done + have)
            speed = (done + have - first["n"]) / max(1, time.time() - t0)
            ctx.progress((done + have) / total, f"{name} : {human(done + have)} sur {human(total)}" + (f", {human(speed)}/s" if speed > 1e5 else ""))
        slow = [0.0]

        def paced(have, tot):
            if time.time() - slow[0] > .7:
                slow[0] = time.time()
                tell(have, tot)
        if f.get("extract"):
            tmp = dest / name
            fetch(f["url"], tmp, paced, ctx.check, f["size"])
            ctx.progress((done + f["size"]) / total, f"Décompression de {name}")
            extract(tmp, dest)
            tmp.unlink()
            (dest / (name + ".ok")).write_text("ok")
        else:
            fetch(f["url"], dest, paced, ctx.check, f["size"])
        done += f["size"]
    ctx.progress(1, "Terminé")


def pull_ollama(ctx, model):
    from .engines import llm
    if config.load()["llm_provider"] != "ollama":
        raise UserError("Charge le modèle depuis ton propre serveur : seul Ollama sait télécharger depuis ici.")
    from .components import start_ollama
    if not start_ollama(wait=20):
        raise UserError("Ollama n'est pas démarré. Installe-le ou ouvre-le, puis relance.")
    with httpx.stream("POST", config.load()["llm_url"] + "/api/pull", json={"model": model}, timeout=httpx.Timeout(None, connect=10)) as r:
        for line in r.iter_lines():
            ctx.check()
            d = json.loads(line or "{}")
            if d.get("error"):
                raise UserError(f"Ollama : {d['error']}")
            if d.get("total"):
                ctx.progress(d.get("completed", 0) / d["total"], f"{model} : {human(d.get('completed', 0))} sur {human(d['total'])}")
    llm._tags = (0.0, [])


def delete_pack(pid):
    """Supprime les fichiers d'un modèle, sauf ceux qu'un autre modèle installé utilise aussi."""
    p = registry.BY_ID[pid]
    if p.get("ollama"):
        raise UserError("Ce modèle appartient à Ollama : supprime-le avec « ollama rm ».")
    shared = {f["dest"] for q in registry.PACKS if q["id"] != pid and registry.pack_installed(q["id"]) for f in q["files"] if not f.get("extract")}
    for f in p["files"]:
        path = registry.file_path(f)
        if f.get("extract"):
            shutil.rmtree(path / f["proof"].split("/")[0], ignore_errors=True)
            (path / (Path(f["url"]).name + ".ok")).unlink(missing_ok=True)
        elif f["dest"] not in shared:
            path.unlink(missing_ok=True)
            path.with_name(path.name + ".part").unlink(missing_ok=True)

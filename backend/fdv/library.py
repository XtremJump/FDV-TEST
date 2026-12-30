"""Bibliothèque réutilisable d'une vidéo à l'autre : personnages, décors et styles visuels, avec leur image de référence et leur voix."""
import json
import shutil
import threading
import time
from pathlib import Path

from . import config, db
from .jobs import UserError

KINDS = {"personnage": "Personnages", "decor": "Décors", "style": "Styles visuels"}
FIELDS = ("name", "look", "light", "voice", "music", "inside")
_lock = threading.Lock()


def folder() -> Path:
    return config.HOME / "bibliotheque"


def listing() -> list[dict]:
    try:
        return json.loads((folder() / "index.json").read_text("utf-8"))
    except (OSError, ValueError):
        return []


def _write(items):
    folder().mkdir(parents=True, exist_ok=True)
    tmp = folder() / "index.json.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(folder() / "index.json")


def get(lid) -> dict:
    x = next((x for x in listing() if x["id"] == lid), None)
    if not x:
        raise UserError("Cet élément n'est plus dans la bibliothèque.")
    return x


def add(kind, data, image: Path | None = None, consent=None) -> dict:
    """Garde un élément. Un même nom du même genre est remplacé : la bibliothèque ne se remplit pas de doublons."""
    if kind not in KINDS or not str(data.get("name", "")).strip():
        raise UserError("Donne un nom à cet élément.")
    item = {"id": db.new_id(), "kind": kind, "created": time.time(), **{k: data[k] for k in FIELDS if data.get(k) not in (None, "")}}
    item["name"] = str(item["name"]).strip()[:80]
    if consent:
        item["consent"] = consent
    if image and image.exists():
        folder().mkdir(parents=True, exist_ok=True)
        item["image"] = item["id"] + image.suffix.lower()
        shutil.copyfile(image, folder() / item["image"])
    with _lock:
        items = listing()
        old = [x for x in items if x["kind"] == kind and x["name"].lower() == item["name"].lower()]
        _write([x for x in items if x not in old] + [item])
        for x in old:
            if x.get("image"):
                (folder() / x["image"]).unlink(missing_ok=True)
    return item


def remove(lid):
    x = get(lid)
    with _lock:
        _write([y for y in listing() if y["id"] != lid])
    if x.get("image"):
        (folder() / x["image"]).unlink(missing_ok=True)


def use(doc, base: Path, lid):
    """Ajoute l'élément à un projet, avec sa propre copie de l'image : supprimer la bibliothèque n'abîme aucun projet."""
    x = get(lid)
    if x["kind"] == "style":
        doc["script"].update({k: x[k] for k in ("look", "music") if x.get(k)})
        return
    ref = None
    if x.get("image") and (folder() / x["image"]).exists():
        ref = f"references/{x['image']}"
        (base / "references").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(folder() / x["image"], base / ref)
    group = doc["script"].setdefault("characters" if x["kind"] == "personnage" else "places", [])
    new = {"id": db.new_id(), "name": x["name"], "look": x.get("look", ""), "kept": True} | ({"ref": ref} if ref else {})
    new |= {"voice": x.get("voice")} if x["kind"] == "personnage" else {"light": x.get("light", ""), "inside": bool(x.get("inside"))}
    if x.get("consent"):
        new["consent"] = x["consent"]
    same = next((y for y in group if y["name"].lower() == new["name"].lower()), None)
    if same:
        same.update({k: v for k, v in new.items() if k != "id"})
    else:
        group.append(new)

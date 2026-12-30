"""Clés et jetons des comptes : un fichier à part, chiffré par Windows pour l'utilisateur de ce PC. Jamais dans la base, le journal, l'interface ni le dépôt."""
import base64
import json
import os
import threading

from .. import config

_lock = threading.RLock()


def _path():
    return config.HOME / "comptes.bin"


def _dpapi(data: bytes, seal: bool) -> bytes:
    """Protection des données de Windows : seul le même utilisateur, sur ce PC, peut relire."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    lib = ctypes.WinDLL("crypt32", use_last_error=True)
    ok = (lib.CryptProtectData if seal else lib.CryptUnprotectData)(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out))
    if not ok:
        raise OSError(f"Protection Windows indisponible ({ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.p, ctypes.c_void_p))


def _read() -> dict:
    try:
        raw = _path().read_bytes()
    except OSError:
        return {}
    try:
        data = base64.b64decode(raw)
        return json.loads(_dpapi(data, False) if config.WINDOWS else data)
    except (ValueError, OSError):
        return {}        # copié d'un autre PC : illisible par principe, il faut reconnecter les comptes


def _write(d):
    data = json.dumps(d).encode()
    f, tmp = _path(), _path().with_suffix(".tmp")
    f.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as h:
        h.write(base64.b64encode(_dpapi(data, True) if config.WINDOWS else data))
    tmp.replace(f)


def get(key) -> dict:
    with _lock:
        return _read().get(key, {})


def put(key, **v):
    with _lock:
        d = _read()
        d[key] = {**d.get(key, {}), **v}
        _write(d)


def drop(key):
    with _lock:
        d = _read()
        if d.pop(key, None) is not None:
            _write(d)

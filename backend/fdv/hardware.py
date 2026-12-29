"""État du matériel : carte graphique, mémoire, disque."""
import shutil
import subprocess
import threading
import time

import psutil

from . import config

_cache = (0.0, None)
_lock = threading.Lock()


def gpu() -> dict | None:
    """Mesures nvidia-smi (None sans carte NVIDIA). Gardées 1 s pour ne pas relancer l'outil sans cesse."""
    global _cache
    with _lock:
        if time.time() - _cache[0] < 1:
            return _cache[1]
        res = None
        try:
            o = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu,driver_version",
                 "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, **config.NO_WINDOW)
            if o.returncode == 0 and o.stdout.strip():
                n, tot, used, util, temp, drv = [x.strip() for x in o.stdout.strip().splitlines()[0].split(",")]
                num = lambda v: int(float(v)) if v.replace(".", "").isdigit() else None
                res = {"name": n, "vram_total": num(tot), "vram_used": num(used), "util": num(util),
                       "temp": num(temp), "driver": drv}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
        _cache = (time.time(), res)
        return res


def snapshot() -> dict:
    m = psutil.virtual_memory()
    d = shutil.disk_usage(config.HOME)
    return {"gpu": gpu(), "ram_total": m.total, "ram_used": m.total - m.available, "cpu": psutil.cpu_percent(),
            "disk_free": d.free, "disk_total": d.total}


_nvenc = None


def nvenc() -> bool:
    """Essaie réellement un encodage NVENC : la présence de l'encodeur dans FFmpeg ne prouve pas qu'il marche."""
    global _nvenc
    if _nvenc is None:
        try:
            _nvenc = subprocess.run([config.tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                                     "color=black:s=640x360:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"],
                                    capture_output=True, timeout=20, **config.NO_WINDOW).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _nvenc = False
    return _nvenc

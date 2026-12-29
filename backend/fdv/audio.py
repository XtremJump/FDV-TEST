"""Outils audio : décodage par FFmpeg, écriture WAV, niveaux. Tout est en 48 kHz."""
import subprocess

import numpy as np
import soundfile as sf

from . import config

SR = 48000


def ffmpeg(args, **kw):
    r = subprocess.run([config.tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                       capture_output=True, **config.NO_WINDOW, **kw)
    if r.returncode:
        raise RuntimeError("FFmpeg : " + r.stderr.decode("utf-8", "replace")[-900:])
    return r.stdout


def decode(path, channels=1, filters=None, sr=SR) -> np.ndarray:
    a = ["-i", path] + (["-af", filters] if filters else []) + ["-f", "f32le", "-ac", channels, "-ar", sr, "-"]
    x = np.frombuffer(ffmpeg(a), dtype="<f4").copy()
    return x if channels == 1 else x.reshape(-1, channels)


def save(path, x, sr=SR, bits=24):
    sf.write(str(path), np.clip(x, -1, 1), sr, subtype=f"PCM_{bits}", format="WAV")


def duration(path) -> float:
    return sf.info(str(path)).duration


def trim(x, sr=SR, floor=0.006, keep=0.04):
    """Retire le silence des bords pour maîtriser nous-mêmes les pauses."""
    loud = np.flatnonzero(np.abs(x) > floor)
    if not len(loud):
        return x
    k = int(keep * sr)
    y = x[max(0, loud[0] - k):loud[-1] + k].copy()
    n = min(int(.008 * sr), len(y) // 2)
    if n:
        y[:n] *= np.linspace(0, 1, n)
        y[-n:] *= np.linspace(1, 0, n)
    return y


def level(x, target_db=-20.0):
    """Met la voix au même niveau d'une phrase à l'autre, sans jamais saturer."""
    voiced = x[np.abs(x) > .01]
    if not len(voiced):
        return x
    g = 10 ** (target_db / 20) / float(np.sqrt(np.mean(voiced ** 2)))
    return x * min(g, .95 / float(np.abs(x).max()))

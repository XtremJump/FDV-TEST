"""Moteurs vocaux interchangeables. Chacun sait dire s'il est utilisable et produire un WAV pour une phrase."""
import json
import queue
import subprocess
import threading
import wave
from pathlib import Path

from ... import config, registry
from ...jobs import Cancelled, UserError


class VoiceError(UserError):
    """fatal=True : le moteur entier est hors service, inutile d'essayer une autre prise."""

    def __init__(self, msg, fatal=False):
        super().__init__(msg)
        self.fatal = fatal


def venv_python(name: str) -> Path:
    d = config.RUNTIME / name / "env"
    return d / ("Scripts/python.exe" if config.WINDOWS else "bin/python")


class WorkerEngine:
    """Moteur sur carte graphique, dans un processus séparé."""
    clones = True

    def __init__(self, id, name, venv, pack):
        self.id, self.name, self.venv, self.pack = id, name, venv, pack
        self.proc, self.replies, self.info, self._n = None, None, {}, 0
        self.lock = threading.Lock()

    def python(self):
        return venv_python(self.venv)

    def model_dir(self):
        return config.models_dir() / "voix" / self.id

    def available(self):
        if not self.python().exists():
            return False, f"{self.name} n'est pas installé (page Moteurs IA)."
        if not registry.pack_installed(self.pack):
            return False, f"Les poids de {self.name} ne sont pas téléchargés (page Moteurs IA)."
        return True, ""

    def command(self):
        return [str(self.python()), "-u", str(Path(__file__).parent / "worker.py"), self.id, str(self.model_dir()), "auto"]

    def _recv(self, timeout, check=None):
        waited = 0
        while True:
            try:
                r = self.replies.get(timeout=.5)
            except queue.Empty:
                waited += .5
                if check:
                    try:
                        check()
                    except Cancelled:
                        self.stop()
                        raise
                if waited >= timeout:
                    self.stop()
                    raise VoiceError(f"{self.name} ne répond plus.", fatal=True)
                continue
            if r is None:
                self.proc = None
                raise VoiceError(f"{self.name} s'est arrêté de façon inattendue. Détail : journaux/voix-{self.id}.log", True)
            return r

    def start(self, check=None):
        if self.proc and self.proc.poll() is None:
            return
        ok, why = self.available()
        if not ok:
            raise VoiceError(why, fatal=True)
        config.LOGS.mkdir(parents=True, exist_ok=True)
        log = open(config.LOGS / f"voix-{self.id}.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen(self.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                     text=True, encoding="utf-8", bufsize=1, **config.NO_WINDOW)
        log.close()
        self.replies = queue.Queue()

        def pump(out, box):
            for line in out:
                try:
                    box.put(json.loads(line))
                except ValueError:
                    pass
            box.put(None)
        threading.Thread(target=pump, args=(self.proc.stdout, self.replies), daemon=True).start()
        self.info = self._recv(600, check)
        if not self.info.get("ready"):
            self.stop()
            raise VoiceError(f"{self.name} n'a pas démarré : {self.info.get('error')}", fatal=True)

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.kill()
            p.wait(10)

    def speak(self, text, out, *, ref=None, ref_text=None, style="", seed=42, speed=1.0, light=None, check=None, quality=10):
        with self.lock:
            self.start(check)
            self._n += 1
            msg = {"id": self._n, "text": text, "out": str(out), "ref": str(ref) if ref else None, "ref_text": ref_text,
                   "style": style, "seed": seed, "steps": quality}
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except OSError:
                self.stop()
                raise VoiceError(f"{self.name} s'est arrêté.", fatal=True)
            r = self._recv(600, check)
            if not r.get("ok"):
                if r.get("oom"):
                    self.stop()
                    raise VoiceError(f"{self.name} : mémoire de la carte graphique insuffisante.", fatal=True)
                raise VoiceError(f"{self.name} : {r.get('error')}")
            r["device"] = self.info.get("device")
            return r


class LightEngine:
    """Voix légères sur processeur (Kokoro et Piper) : dernier secours, marche sans carte graphique."""
    id, name, clones, pack = "legeres", "Voix légères (Kokoro / Piper)", False, "voix_legeres"
    VOICES = {"femme": ("kokoro", 30), "femme2": ("piper", 0), "homme": ("piper", 1)}

    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()

    def available(self):
        try:
            import sherpa_onnx  # noqa: F401
        except ImportError:
            return False, "Le module des voix légères n'est pas installé."
        if not registry.pack_installed(self.pack):
            return False, "Les voix légères ne sont pas téléchargées (page Moteurs IA)."
        return True, ""

    def _tts(self, kind):
        if kind not in self.cache:
            import sherpa_onnx as s
            base = config.models_dir() / "voix" / "legeres"
            if kind == "kokoro":
                d = base / "kokoro-multi-lang-v1_0"
                m = s.OfflineTtsModelConfig(num_threads=4, kokoro=s.OfflineTtsKokoroModelConfig(
                    model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
                    data_dir=str(d / "espeak-ng-data"), lexicon=str(d / "lexicon-us-en.txt"), lang="fr"))
            else:
                d = base / "vits-piper-fr_FR-upmc-medium"
                m = s.OfflineTtsModelConfig(num_threads=4, vits=s.OfflineTtsVitsModelConfig(
                    model=str(d / "fr_FR-upmc-medium.onnx"), tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")))
            self.cache[kind] = s.OfflineTts(s.OfflineTtsConfig(model=m))
        return self.cache[kind]

    def stop(self):
        self.cache.clear()

    def speak(self, text, out, *, speed=1.0, light="homme", check=None, **_):
        import time

        import numpy as np
        ok, why = self.available()
        if not ok:
            raise VoiceError(why, fatal=True)
        kind, sid = self.VOICES.get(light or "homme", self.VOICES["homme"])
        with self.lock:
            t = time.time()
            a = self._tts(kind).generate(text, sid=sid, speed=speed)
        if not len(a.samples):
            raise VoiceError("Les voix légères n'ont rien produit pour cette phrase.")
        x = np.asarray(a.samples, dtype="float32")
        x = x * min(1.0, .97 / max(1e-6, float(np.abs(x).max())))
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(a.sample_rate)
            w.writeframes((x * 32767).astype("<i2").tobytes())
        n, took = len(x) / a.sample_rate, time.time() - t
        return {"ok": True, "sr": a.sample_rate, "seconds": n, "took": took, "rtf": took / n, "vram_mb": None, "device": "cpu"}


VOXCPM = WorkerEngine("voxcpm2", "VoxCPM2", "voxcpm", "voxcpm2")
QWEN = WorkerEngine("qwen3", "Qwen3-TTS", "qwen-tts", "qwen3_tts")
LIGHT = LightEngine()
# Ordre d'essai : moteur principal, secours capable de garder la même voix, secours sur processeur.
CHAIN = [VOXCPM, QWEN, LIGHT]
BY_ID = {e.id: e for e in CHAIN}


def release_gpu():
    VOXCPM.stop()
    QWEN.stop()

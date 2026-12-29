"""Narration : phrase par phrase, avec relecture automatique, nouvelles prises et bascule de secours."""
import hashlib
import json
import tempfile
from pathlib import Path

import numpy as np

from ... import audio, config, gpu
from ...jobs import UserError
from . import ear, engines, voices
from .engines import VoiceError
from .textfr import error_rate, normalize, pause_after, sentences, slips

BREATH = 0.12
MAX_TAKES = 5


class Narrator:
    """Vit le temps d'une tâche. Mémorise les moteurs tombés en panne et prévient l'utilisateur."""

    def __init__(self, ctx=None, engine=None):
        self.ctx, self.down, self.notes, self.stats = ctx, {}, [], []
        self.only = engine          # force un moteur (essais, mesures)
        self.settings = config.load()
        self.check_ear = self.settings["voice_check"] and ear.available()

    def _check(self):
        if self.ctx:
            self.ctx.check()

    def engine(self, light=False):
        """Meilleur moteur encore debout."""
        for e in engines.CHAIN:
            if self.only and e.id != self.only or light and e is not engines.LIGHT or e.id in self.down:
                continue
            ok, why = e.available()
            if ok:
                return e
            self.down[e.id] = why
        raise UserError("Aucun moteur vocal utilisable. " + " ".join(self.down.values()))

    def _fail(self, e, err):
        self.down[e.id] = str(err)
        e.stop()
        self.notes.append(f"{err} Le moteur de secours a pris le relais.")

    def _speak(self, e, text, out, **kw):
        gpu.use("voice" if e.clones else "cpu")
        if e.clones and e is not engines.VOXCPM:
            engines.VOXCPM.stop()
        r = e.speak(text, out, check=self._check, **kw)
        self.stats.append({"engine": e.id, **{k: r.get(k) for k in ("seconds", "took", "rtf", "vram_mb", "device")}})
        return r

    # --- voix de référence ---
    def candidates(self, vid, count=3):
        """Produit plusieurs essais pour une voix décrite ; l'utilisateur garde celui qu'il préfère."""
        v = voices.get(vid)
        e = self.engine()
        if not e.clones:
            raise UserError("La création de voix demande VoxCPM2 ou Qwen3-TTS (page Moteurs IA).")
        config.VOICES.mkdir(parents=True, exist_ok=True)
        voices.write(vid)
        scores = []
        for n in range(1, count + 1):
            if self.ctx:
                self.ctx.progress((n - 1) / count, f"{v['name']} : essai {n} sur {count}")
            out = voices.candidate(vid, n)
            self._speak(e, voices.REF_TEXT, out, style=v["description"], seed=1000 + n * 77, quality=15)
            audio.save(out, audio.level(audio.trim(audio.decode(out))))
            scores.append(error_rate(voices.REF_TEXT, ear.transcribe(out)) if self.check_ear else 0.0)
        voices.write(vid, engine=e.id, scores=scores)
        return scores

    def reference(self, vid):
        v = voices.get(vid)
        if not v["ready"]:
            scores = self.candidates(vid, 3 if self.check_ear else 1)
            # À erreurs proches, le timbre doit correspondre au genre annoncé : une voix d'homme trop aiguë est écartée.
            def rank(k):
                hz = ear.pitch(voices.candidate(vid, k + 1)) if len(scores) > 1 and v["kind"] == "fournie" else 0
                return scores[k] + (hz > 165 if v["gender"] == "homme" else 0 < hz < 140)
            voices.choose(vid, min(range(len(scores)), key=rank) + 1)
            v = voices.get(vid)
        return v

    # --- phrases ---
    def line(self, folder: Path, text, vid, *, emotion="neutre", style="", take=0, speed=1.0, pitch=0.0, light=False) -> dict:
        """Une phrase finie (48 kHz, 24 bits). Déjà faite avec les mêmes réglages : elle est réutilisée."""
        spoken = normalize(text, self.settings["pronunciations"])
        while True:
            e = self.engine(light)
            v = voices.get(vid)
            if e.clones:
                try:
                    v = self.reference(vid)
                except VoiceError as err:
                    self._fail(e, err)
                    continue
            how = ", ".join(x for x in (voices.EMOTIONS.get(emotion, ("", ""))[1], style.strip()) if x)
            key = [spoken, vid, v.get("version") if e.clones else 0, how if e.clones else "", take,
                   round(speed, 3), round(pitch, 2), "clone" if e.clones else "legere", 2]
            sig = hashlib.sha1(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:16]
            wav, meta = folder / f"{sig}.wav", folder / f"{sig}.json"
            if wav.exists() and meta.exists():
                return {**json.loads(meta.read_text("utf-8")), "text": text}   # même son, mais écriture à jour
            folder.mkdir(parents=True, exist_ok=True)
            try:
                m = self._takes(e, v, spoken, how, take, wav, speed, pitch)
            except VoiceError as err:
                self._fail(e, err)
                continue
            m.update(sig=sig, text=text, file=wav.name, voice=vid, emotion=emotion)
            meta.write_text(json.dumps(m, ensure_ascii=False), "utf-8")
            return m

    def _takes(self, e, v, spoken, how, take, wav, speed, pitch):
        best, last = None, None
        tries = MAX_TAKES if e.clones and self.check_ear else 2 if e.clones else 1
        with tempfile.TemporaryDirectory() as tmp:
            for k in range(tries):
                self._check()
                raw = Path(tmp) / f"{k}.wav"
                # Une consigne d'émotion rend la diction moins sûre : après deux essais ratés, la fidélité passe avant l'émotion.
                tone = how if k < 2 else ""
                try:
                    r = self._speak(e, spoken, raw, ref=voices.ref_path(v["id"]) if e.clones else None, ref_text=v.get("ref_text"),
                                    style=tone, seed=42 + take * 101 + k * 13, light=v.get("light"),
                                    speed=speed if not e.clones else 1.0)
                except VoiceError as err:
                    if err.fatal:
                        raise
                    last = err
                    continue
                heard = ear.transcribe(raw) if self.check_ear else ""
                wer = error_rate(spoken, heard) if self.check_ear else None
                wrong = slips(spoken, heard) if self.check_ear else []
                rank = (wer or 0) + .5 * len(wrong)
                if best is None or rank < best[1]:
                    best = (raw, rank, heard, r, wer, wrong)
                limit = max(.12, 1.01 / max(1, len(spoken.split())))   # un mot mal entendu par Whisper reste toléré
                if not self.check_ear or best[1] < .01 or k >= 2 and best[1] <= limit and best[1] < .5:
                    break
            if best is None:
                raise VoiceError(str(last or f"{e.name} n'a rien produit."), fatal=True)
            raw, _, heard, r, wer, wrong = best
            f = []
            if pitch:
                k = 2 ** (pitch / 12)
                f += ["aresample=48000", f"asetrate={48000 * k:.0f}", "aresample=48000", f"atempo={1 / k:.5f}"]
            if e.clones and abs(speed - 1) > .01:
                f.append(f"atempo={max(.5, min(2, speed)):.4f}")
            x = audio.level(audio.trim(audio.decode(raw, filters=",".join(f) or None)))
            audio.save(wav, x)
        return {"engine": e.id, "seconds": len(x) / audio.SR, "wer": wer, "heard": heard, "takes": k + 1,
                "doubt": wer is not None and (wer > .2 or bool(wrong)), "rtf": r.get("rtf")}

    def scene(self, folder: Path, narration, vid, *, emotion="neutre", speed=1.0, pitch=0.0, options=None, light=False) -> dict:
        """Narration d'un plan. options = réglages propres à une phrase : {texte: {take, emotion, style}}."""
        parts, lines, t = [], [], 0.0
        for s in sentences(narration):
            o = (options or {}).get(s, {})
            m = self.line(folder, s, vid, emotion=o.get("emotion") or emotion, style=o.get("style", ""), take=o.get("take", 0),
                          speed=speed, pitch=pitch, light=light)
            x = audio.decode(folder / m["file"])
            lines.append({**m, "start": round(t, 3), "end": round(t + len(x) / audio.SR, 3)})
            gap = np.zeros(int((pause_after(s) + BREATH) / max(.6, speed) * audio.SR), "float32")
            parts += [x, gap]
            t += (len(x) + len(gap)) / audio.SR
        if not parts:
            return {"lines": [], "seconds": 0.0, "file": None}
        whole = np.concatenate(parts[:-1])
        sig = hashlib.sha1("|".join(l["sig"] for l in lines).encode()).hexdigest()[:16]
        out = folder / f"plan-{sig}.wav"
        audio.save(out, whole)
        return {"lines": lines, "seconds": round(len(whole) / audio.SR, 3), "file": out.name, "engines": sorted({l["engine"] for l in lines})}

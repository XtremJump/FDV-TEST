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
SAME_VOICE = .6        # ressemblance minimale entre un ton et la voix de départ (mesurée : .72 pour « grave », .82 pour « mysterieux »)
PARAGRAPH = 420        # au-delà, le modèle perd le fil : on repasse phrase par phrase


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
        """Meilleur moteur encore debout, en commençant par celui choisi dans les réglages."""
        first = self.settings["voice_engine"]
        for e in sorted(engines.CHAIN, key=lambda e: e.id != first):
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

    def tone(self, e, vid, emotion):
        """Enregistrement de la même voix dans ce ton, fait une seule fois. None si aucun essai n'est à la fois juste et ressemblant."""
        if emotion not in voices.TONE_TEXT or not self.check_ear or e is not engines.VOXCPM:
            return None
        text, out = voices.TONE_TEXT[emotion], voices.tone_path(vid, emotion)
        refused = out.with_suffix(".non")
        if out.exists():
            return out, text
        if refused.exists():
            return None
        v = voices.get(vid)
        home, best = ear.fingerprint(voices.ref_path(vid)), None
        with tempfile.TemporaryDirectory() as tmp:
            for k in range(4):
                raw = Path(tmp) / f"{k}.wav"
                try:
                    self._speak(e, text, raw, ref=voices.ref_path(vid), ref_text=v.get("ref_text"), style=voices.EMOTIONS[emotion][1], seed=500 + k * 31, quality=15)
                except VoiceError as err:
                    if err.fatal:
                        raise
                    continue
                wer, same = error_rate(text, ear.transcribe(raw)), ear.similarity(home, ear.fingerprint(raw))
                if wer <= .07 and same >= SAME_VOICE and (best is None or same > best[0]):
                    best = same, audio.level(audio.trim(audio.decode(raw)))
                if best and best[0] > .65:
                    break
        if best is None:
            refused.write_text("aucun essai fidèle", "utf-8")
            return None
        audio.save(out, best[1])
        return out, text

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
            sig, how = self._sig(e, v, spoken, emotion, style, take, speed, pitch)
            wav, meta = folder / f"{sig}.wav", folder / f"{sig}.json"
            if wav.exists() and meta.exists():
                return {**json.loads(meta.read_text("utf-8")), "text": text}   # même son, mais écriture à jour
            folder.mkdir(parents=True, exist_ok=True)
            try:
                tone = self.tone(e, vid, emotion) if e.clones and not style.strip() else None
                m = self._takes(e, v, spoken, how, take, wav, speed, pitch, tone)
            except VoiceError as err:
                self._fail(e, err)
                continue
            m.update(sig=sig, text=text, file=wav.name, voice=vid, emotion=emotion)
            meta.write_text(json.dumps(m, ensure_ascii=False), "utf-8")
            return m

    def _sig(self, e, v, spoken, emotion, style, take, speed, pitch):
        how = ", ".join(x for x in (voices.EMOTIONS.get(emotion, ("", ""))[1], style.strip()) if x)
        key = [spoken, v["id"], v.get("version") if e.clones else 0, how if e.clones else "", take, round(speed, 3), round(pitch, 2), "clone" if e.clones else "legere", 3]
        return hashlib.sha1(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:16], how

    def _takes(self, e, v, spoken, how, take, wav, speed, pitch, tone=None):
        best, last = None, None
        tries = MAX_TAKES if e.clones and self.check_ear else 2 if e.clones else 1
        with tempfile.TemporaryDirectory() as tmp:
            for k in range(tries):
                self._check()
                raw = Path(tmp) / f"{k}.wav"
                # Une consigne d'émotion rend la diction moins sûre : après deux essais ratés, la fidélité passe avant l'émotion.
                style, ref, ref_text = how if k < 2 else "", voices.ref_path(v["id"]) if e.clones else None, v.get("ref_text")
                if tone and k < 3:
                    style, (ref, ref_text) = "", tone
                try:
                    r = self._speak(e, spoken, raw, ref=ref, ref_text=ref_text, style=style, seed=42 + take * 101 + k * 13, light=v.get("light"),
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

    # --- paragraphe d'un seul souffle ---
    def paragraph(self, folder: Path, texts, vid, emotion, speed, pitch):
        """Dit plusieurs phrases d'une traite, puis les sépare. La mélodie et les respirations courent alors d'une phrase à l'autre, comme chez un vrai narrateur.
        Chaque phrase est relue ; au moindre doute rien n'est gardé, et la lecture phrase par phrase prend le relais."""
        spoken = [normalize(t, self.settings["pronunciations"]) for t in texts]
        if not self.check_ear or speed != 1 or pitch or len(texts) < 2 or sum(map(len, spoken)) > PARAGRAPH:
            return
        e = self.engine()
        if e is not engines.VOXCPM:
            return
        try:
            v = self.reference(vid)
            sigs = [self._sig(e, v, s, emotion, "", 0, speed, pitch)[0] for s in spoken]
            if all((folder / f"{g}.json").exists() for g in sigs):
                return
            tone = self.tone(e, vid, emotion)
            if emotion != "neutre" and not tone:
                return
            ref, ref_text = tone or (voices.ref_path(vid), v.get("ref_text"))
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory() as tmp:
                for k in range(3):
                    self._check()
                    raw = Path(tmp) / f"{k}.wav"
                    r = self._speak(e, " ".join(spoken), raw, ref=ref, ref_text=ref_text, style="", seed=42 + k * 13)
                    x = audio.level(audio.trim(audio.decode(raw)))
                    cuts = split_at_pauses(x, spoken)
                    if not cuts:
                        continue
                    heard = []
                    for n, (a, b) in enumerate(cuts):
                        f = Path(tmp) / f"{k}-{n}.wav"
                        audio.save(f, x[a:b])
                        heard.append(ear.transcribe(f))
                    if any(error_rate(s, h) > max(.08, 1.01 / max(1, len(s.split()))) or slips(s, h) for s, h in zip(spoken, heard)):
                        continue
                    for n, ((a, b), s, t, g, h) in enumerate(zip(cuts, spoken, texts, sigs, heard)):
                        y = x[a:b].copy()
                        lead, tail = _edges(y)
                        audio.save(folder / f"{g}.wav", _soft(y))
                        m = {"engine": e.id, "seconds": len(y) / audio.SR, "wer": error_rate(s, h), "heard": h, "takes": k + 1, "doubt": False, "rtf": r.get("rtf"), "sig": g, "text": t,
                             "file": f"{g}.wav", "voice": vid, "emotion": emotion, "lead": round(lead, 3), "tail": round(tail, 3), "next": sigs[n + 1] if n + 1 < len(sigs) else None}
                        (folder / f"{g}.json").write_text(json.dumps(m, ensure_ascii=False), "utf-8")
                    return
        except VoiceError as err:
            if err.fatal:
                self._fail(e, err)

    def scene(self, folder: Path, narration, vid, *, emotion="neutre", speed=1.0, pitch=0.0, options=None, light=False, dialogue=(), pause=1.0) -> dict:
        """Paroles d'un plan : la narration, puis le dialogue. options = réglages propres à une phrase : {texte: {take, emotion, style}}.
        dialogue = [{text, voice, emotion, who}]. pause : longueur des silences, selon le genre."""
        said, told = [], sentences(narration)
        if not light and len(told) > 1 and not any((options or {}).get(s) for s in told):
            self.paragraph(folder, told, vid, emotion, speed, pitch)
        for s in told:
            o = (options or {}).get(s, {})
            said.append((s, vid, o.get("emotion") or emotion, o, None))
        for d in dialogue:
            said += [(s, d["voice"], d.get("emotion") or "neutre", (options or {}).get(s, {}), d.get("who")) for s in sentences(d["text"])]
        placed, lines, t = [], [], 0.0
        for k, (s, who, feel, o, person) in enumerate(said):
            cut = s.rstrip().endswith("—")           # coupé par l'autre
            m = self.line(folder, s.rstrip(" —") if cut else s, who, emotion=o.get("emotion") or feel, style=o.get("style", ""), take=o.get("take", 0), speed=speed, pitch=pitch, light=light)
            x = audio.decode(folder / m["file"])
            size, lead, tail = len(x) / audio.SR, m.get("lead", 0.0), m.get("tail", 0.0)
            lines.append({**m, "text": s, "start": round(t + lead, 3), "end": round(t + size - tail, 3)} | ({"who": person} if person else {}))
            placed.append((t, x))
            want = (pause_after(s) + BREATH) * pause / max(.6, speed)
            if cut:
                gap = -.1
            elif person and k + 1 < len(said) and said[k + 1][4] not in (None, person):
                gap = max(.12, want * .6)              # on se répond plus vite qu'on ne raconte
            else:
                gap = want
            follows = k + 1 < len(said) and m.get("next") and m["next"] == self._next_sig(folder, said[k + 1], speed, pitch)
            t += size + (max(0.0, want * .8 - natural(m, folder)) if follows else gap)      # le modèle enchaîne parfois trop vite : on lui rend une pause humaine
        if not placed:
            return {"lines": [], "seconds": 0.0, "file": None}
        n = max(int(a * audio.SR) + len(x) for a, x in placed)
        whole = np.zeros(n, "float32")
        for a, x in placed:
            a = int(a * audio.SR)
            whole[a:a + len(x)] += x
        sig = hashlib.sha1("|".join(f"{l['sig']}@{l['start']}" for l in lines).encode()).hexdigest()[:16]
        out = folder / f"plan-{sig}.wav"
        audio.save(out, whole)
        return {"lines": lines, "seconds": round(len(whole) / audio.SR, 3), "file": out.name, "engines": sorted({l["engine"] for l in lines})}

    def _next_sig(self, folder, item, speed, pitch):
        """Signature de la phrase suivante : deux phrases dites d'une traite se recollent sans silence ajouté."""
        s, who, feel, o, _ = item
        e = self.engine()
        return self._sig(e, voices.get(who), normalize(s, self.settings["pronunciations"]), o.get("emotion") or feel, o.get("style", ""), o.get("take", 0), speed, pitch)[0]


def natural(m, folder) -> float:
    """Silence déjà présent entre une phrase et la suivante, quand elles ont été dites d'une traite."""
    try:
        return m.get("tail", 0) + json.loads((folder / f"{m['next']}.json").read_text("utf-8")).get("lead", 0)
    except (OSError, ValueError):
        return m.get("tail", 0)


def _edges(x, floor=.012):
    """Silence au début et à la fin, en secondes."""
    loud = np.flatnonzero(np.abs(x) > floor)
    return (loud[0] / audio.SR, (len(x) - loud[-1]) / audio.SR) if len(loud) else (0.0, 0.0)


def _soft(y, ms=6):
    k = min(len(y) // 2, int(ms * audio.SR / 1000))
    y[:k] *= np.linspace(0, 1, k)
    y[-k:] *= np.linspace(1, 0, k)
    return y


def split_at_pauses(x, texts, least=.13):
    """Coupe un enregistrement en autant de morceaux que de phrases, dans les silences. La respiration reste avec la phrase qu'elle prépare. None si le compte n'y est pas."""
    hop = int(.01 * audio.SR)
    e = np.sqrt((x[:len(x) // hop * hop].reshape(-1, hop) ** 2).mean(1))
    quiet, runs, a = e < .022, [], None
    for k, q in enumerate([*quiet, False]):
        if q and a is None:
            a = k
        elif not q and a is not None:
            if a > 5 and k < len(e) - 5 and (k - a) * .01 >= least:
                runs.append((a, k))
            a = None
    need = len(texts) - 1
    if len(runs) < need:
        return None
    # Meilleur choix de silences : longs, et près de l'endroit attendu d'après la longueur du texte.
    size = [len(t) for t in texts]
    aim = [sum(size[:k + 1]) / sum(size) * len(e) for k in range(need)]
    cost = lambda j, r: abs((r[0] + r[1]) / 2 - aim[j]) / len(e) * 6 - min(.9, (r[1] - r[0]) * .01) * 2
    best = [[None] * len(runs) for _ in range(need)]
    for j in range(need):
        for k, r in enumerate(runs):
            before = min(((best[j - 1][q][0], q) for q in range(k) if best[j - 1][q]), default=None) if j else (0, None)
            if before is not None:
                best[j][k] = (before[0] + cost(j, r), before[1])
    if not need:
        return [(0, len(x))]
    k = min((q for q in range(len(runs)) if best[-1][q]), key=lambda q: best[-1][q][0], default=None)
    if k is None:
        return None
    picks = []
    for j in range(need - 1, -1, -1):
        picks.append(runs[k])
        k = best[j][k][1]
    at = []
    for a, b in picks[::-1]:
        # Point le plus calme de la première moitié du silence : avant l'inspiration.
        half = a + max(2, (b - a) // 2)
        at.append((a + int(np.argmin(e[a:half]))) * hop)
    return list(zip([0, *at], [*at, len(x)]))

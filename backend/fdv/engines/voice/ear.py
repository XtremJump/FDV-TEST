"""Contrôle automatique des voix, sur processeur : Whisper relit ce qui est prononcé, et une empreinte
vocale mesure si c'est toujours la même personne d'une phrase à l'autre."""
import threading

import numpy as np

from ... import audio, config, registry

_lock = threading.Lock()
_asr = _spk = None


def available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return False
    return registry.pack_installed("controle_voix")


def _dir():
    return config.models_dir() / "voix" / "controle"


def transcribe(path) -> str:
    """Transcrit en français (par tranches de 28 s, limite de Whisper)."""
    global _asr
    import sherpa_onnx as s
    x = audio.decode(path, sr=16000)
    with _lock:
        if _asr is None:
            d = _dir() / "sherpa-onnx-whisper-small"
            _asr = s.OfflineRecognizer.from_whisper(encoder=str(d / "small-encoder.int8.onnx"), decoder=str(d / "small-decoder.int8.onnx"),
                                                    tokens=str(d / "small-tokens.txt"), language="fr", task="transcribe", num_threads=4)
        out = []
        for i in range(0, max(1, len(x)), 16000 * 28):
            st = _asr.create_stream()
            # Un court silence final évite que Whisper avale le dernier mot.
            st.accept_waveform(16000, np.concatenate([x[i:i + 16000 * 28], np.zeros(8000, "float32")]))
            _asr.decode_stream(st)
            out.append(st.result.text.strip())
    return " ".join(out).strip()


def fingerprint(path) -> np.ndarray:
    global _spk
    import sherpa_onnx as s
    x = audio.decode(path, sr=16000)
    with _lock:
        if _spk is None:
            _spk = s.SpeakerEmbeddingExtractor(s.SpeakerEmbeddingExtractorConfig(
                model=str(_dir() / "wespeaker_en_voxceleb_resnet34_LM.onnx"), num_threads=2))
        st = _spk.create_stream()
        st.accept_waveform(16000, x)
        st.input_finished()
        v = np.array(_spk.compute(st))
    return v / (np.linalg.norm(v) + 1e-9)


def similarity(a, b) -> float:
    return float(np.dot(a, b))


def pitch(path) -> float:
    """Hauteur médiane de la voix en Hz (autocorrélation), 0 si rien n'est voisé."""
    x, sr, n = audio.decode(path, sr=16000), 16000, 1024
    loud, found = np.sqrt((x ** 2).mean()) if len(x) else 0, []
    for i in range(0, len(x) - n, 512):
        f = x[i:i + n] - x[i:i + n].mean()
        if np.sqrt((f ** 2).mean()) < loud * .6:
            continue
        r = np.fft.irfft(np.abs(np.fft.rfft(f * np.hanning(n), 2 * n)) ** 2)[:n]
        lo, hi = sr // 400, sr // 60
        k = lo + int(np.argmax(r[lo:hi]))
        if r[k] > .4 * r[0]:
            found.append(sr / k)
    return float(np.median(found)) if len(found) > 5 else 0.0

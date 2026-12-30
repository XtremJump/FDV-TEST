"""Sons calculés, sans IA : ambiances (vent, pluie...), effets de transition et nappe musicale simple.
Présentés comme tels dans l'interface. Ils servent quand les modèles audio ne sont pas installés."""
import numpy as np

SR = 48000
AMBIENCES = {"aucune": "Aucune", "vent": "Vent", "pluie": "Pluie", "mer": "Mer, vagues sur le rivage", "large": "Haute mer calme", "feu": "Feu", "grondement": "Grondement sourd",
             "nuit": "Nuit, insectes", "ville": "Rumeur de ville", "sousmarin": "Sous l'eau", "espace": "Souffle spatial"}

# La même ambiance, décrite pour le modèle de bruitage.
PROMPTS = {"vent": "wind blowing over open land, gentle gusts", "pluie": "steady rain falling on leaves and ground", "mer": "ocean waves rolling onto a shore", "large": "calm open ocean far from any shore, soft wind, gentle swell, no breaking waves, no insects, no birds", "feu": "large fire crackling and burning",
           "grondement": "deep distant earth rumble, low frequency", "nuit": "quiet night with crickets", "ville": "distant city street ambience, traffic and people far away",
           "sousmarin": "underwater ambience, deep muffled bubbles", "espace": "deep slow evolving drone, vast empty space"}


def _band(rng, n, lo, hi, tilt=0.0):
    """Bruit filtré entre lo et hi (Hz), avec une pente spectrale."""
    f = np.fft.rfftfreq(n, 1 / SR)
    s = rng.normal(size=len(f)) + 1j * rng.normal(size=len(f))
    m = 1 / (1 + (lo / np.maximum(f, 1)) ** 6) / (1 + (f / hi) ** 6) * np.maximum(f, 20.) ** tilt
    x = np.fft.irfft(s * m, n)
    return (x / (np.abs(x).max() + 1e-9)).astype("float32")


def _slow(rng, n, period, lo=0.0, hi=1.0):
    """Variation lente et douce entre lo et hi."""
    k = max(4, int(n / SR / period) + 3)
    return np.interp(np.arange(n), np.linspace(0, n, k), rng.uniform(lo, hi, k)).astype("float32")


def ambience(kind, seconds, seed=0):
    """Ambiance stéréo d'une durée donnée, niveau crête de l'ordre de 0,5."""
    n, rng = max(SR, int(seconds * SR)), np.random.default_rng(seed)
    t = np.arange(n) / SR

    def one():
        if kind == "vent":
            return _band(rng, n, 120, 700, -.5) * _slow(rng, n, 2.5, .25, 1) + .25 * _band(rng, n, 500, 1800) * _slow(rng, n, 1.7, 0, .8)
        if kind == "pluie":
            drops = np.zeros(n, "float32")
            drops[rng.integers(0, n, int(seconds * 90) + 1)] = rng.uniform(.2, 1, int(seconds * 90) + 1)
            k = np.exp(-np.arange(400) / 45) * np.sin(np.arange(400) * .55)
            return .55 * _band(rng, n, 900, 9000, -.3) + .5 * np.convolve(drops, k, "same")
        if kind == "mer":
            w = .5 + .5 * np.sin(2 * np.pi * t / rng.uniform(7, 9) + rng.uniform(0, 6))
            return _band(rng, n, 80, 2500, -.6) * (.2 + .8 * w ** 2.2)
        if kind == "large":
            return _band(rng, n, 60, 500, -.7) * _slow(rng, n, 5, .5, 1) + .25 * _band(rng, n, 200, 900, -.4) * _slow(rng, n, 3, .1, .8)
        if kind == "feu":
            c = np.zeros(n, "float32")
            q = int(seconds * 14) + 1
            c[rng.integers(0, n, q)] = rng.exponential(.5, q)
            return .5 * _band(rng, n, 60, 500, -.5) * _slow(rng, n, .8, .5, 1) + np.clip(np.convolve(c, np.exp(-np.arange(300) / 30) * rng.normal(size=300), "same"), -1, 1) * .6
        if kind == "grondement":
            return _band(rng, n, 25, 110, -.8) * _slow(rng, n, 3, .5, 1)
        if kind == "nuit":
            ch = np.zeros(n)
            for f0 in rng.uniform(3600, 4900, 3):
                ch += np.sin(2 * np.pi * f0 * t) * (np.sin(2 * np.pi * rng.uniform(14, 24) * t) > .1) * (np.sin(2 * np.pi * rng.uniform(.5, 1.1) * t + rng.uniform(0, 6)) > .2)
            return .1 * ch + .35 * _band(rng, n, 100, 500, -.5) * _slow(rng, n, 4, .4, 1)
        if kind == "ville":
            return .7 * _band(rng, n, 50, 420, -.6) * _slow(rng, n, 3, .5, 1) + .2 * _band(rng, n, 300, 1500, -.4) * _slow(rng, n, 1.2, 0, 1)
        if kind == "sousmarin":
            return _band(rng, n, 30, 260, -.7) * _slow(rng, n, 4, .5, 1)
        if kind == "espace":
            return .6 * _band(rng, n, 35, 200, -.6) + .15 * np.sin(2 * np.pi * 55 * t) * _slow(rng, n, 5)
        return np.zeros(n, "float32")
    x = np.stack([one(), one()], 1).astype("float32") * .5
    k = min(n // 2, int(.35 * SR))
    ramp = np.linspace(0, 1, k)[:, None]
    x[:k] *= ramp
    x[-k:] *= ramp[::-1]
    return x


def whoosh(seconds=.7, seed=0):
    n, rng = int(seconds * SR), np.random.default_rng(seed)
    e = np.sin(np.linspace(0, np.pi, n)) ** 2
    x = _band(rng, n, 200, 1400) * e + .4 * _band(rng, n, 1200, 5000) * e ** 3
    pan = np.linspace(.8, .2, n)
    return (np.stack([x * pan, x * (1 - pan)], 1) * .5).astype("float32")


def pad(seconds, mood="cinema", seed=0):
    """Nappe d'accords lents. Volontairement discrète : elle accompagne la voix, ce n'est pas une composition."""
    rng, n = np.random.default_rng(seed), int(seconds * SR)
    minor = [(38, 53, 57, 62), (34, 50, 53, 58), (41, 48, 57, 60), (36, 48, 55, 64)]
    major = [(36, 52, 55, 60), (43, 50, 55, 59), (33, 48, 52, 57), (41, 53, 57, 60)]
    seq, step = (major if mood == "clair" else minor), 7.0
    out = np.zeros((n, 2), "float32")
    for i in range(int(seconds / step) + 1):
        a, m = int(i * step * SR), int((step + 3) * SR)
        m = min(m, n - a)
        if m <= 0:
            break
        t = np.arange(m) / SR
        env = np.clip(t / 2.5, 0, 1) * np.clip((step + 3 - t) / 3, 0, 1)
        for note in seq[i % 4]:
            f = 440 * 2 ** ((note - 69) / 12)
            for side in (0, 1):
                d = 1 + rng.uniform(-.0025, .0025)
                v = sum(np.sin(2 * np.pi * f * d * h * t + rng.uniform(0, 6)) / h ** 1.8 for h in (1, 2, 3, 4))
                out[a:a + m, side] += (v * env * (1 + .15 * np.sin(2 * np.pi * .2 * t + side)) * .06).astype("float32")
    # Réverbération par convolution avec un bruit qui décroît
    k = int(2.2 * SR)
    size = 1 << (n + k).bit_length()
    for s in (0, 1):
        ir = rng.normal(size=k) * np.exp(-np.arange(k) / (.55 * SR))
        ir /= np.sqrt((ir ** 2).sum())
        out[:, s] = .7 * out[:, s] + .4 * np.fft.irfft(np.fft.rfft(out[:, s], size) * np.fft.rfft(ir, size), size)[:n]
    k = min(n // 2, 2 * SR)
    out[:k] *= np.linspace(0, 1, k)[:, None]
    out[-k:] *= np.linspace(1, 0, k)[:, None]
    return (out / (np.abs(out).max() + 1e-9) * .6).astype("float32")

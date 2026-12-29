"""Mesure réelle des moteurs vocaux sur cette machine, avec des textes documentaires.
Tant que cette mesure n'a pas été faite ici, l'interface affiche « non validé »."""
import json
import time

import numpy as np

from . import audio, config, hardware
from .engines.voice import ear, engines, voices
from .engines.voice.narrator import Narrator
from .engines.voice.textfr import error_rate, normalize
from .jobs import UserError, handler

TEXTS = {
    "Paléontologie": "Il y a 66 millions d'années, un astéroïde d'environ 10 kilomètres percute la Terre, dans l'actuel golfe du Mexique. En quelques heures, "
                     "des incendies ravagent des continents entiers. Le ciel s'obscurcit. Pour les grands dinosaures, c'est la fin d'un règne de 160 millions d'années.",
    "Moyen Âge": "Au XIIIe siècle, Paris compte près de 200 000 habitants. Dans les ruelles boueuses, les artisans crient leurs prix, les porcs fouillent les ordures, et les cloches "
                 "de Notre-Dame rythment la journée. Philippe Auguste a fait paver les grandes rues : l'odeur, dit-on, lui était insupportable !",
    "Animalier": "La lionne s'immobilise. À moins de 30 mètres, un jeune gnou s'est éloigné du troupeau. Va-t-elle bondir ? Pas encore... Elle attend le vent, l'instant, l'erreur.",
    "Science": "La lumière du Soleil met environ 8 minutes à nous parvenir. Celle de l'étoile la plus proche voyage plus de 4 ans. Regarder le ciel, c'est donc regarder le passé.",
    "Histoire contemporaine": "Le 20 juillet 1969, à 21 h 17, le module Eagle se pose dans la mer de la Tranquillité. Dans la salle de contrôle, à Houston, personne n'ose respirer. "
                              "Neil Armstrong descend l'échelle, un barreau après l'autre.",
}
MAX_WER, MIN_SIM = .08, .55


def results() -> dict:
    try:
        return json.loads((config.HOME / "mesures-voix.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


@handler("voice_bench")
def job_bench(ctx, engine="voxcpm2", voice="homme-documentaire", long=True):
    e = engines.BY_ID.get(engine)
    if not e:
        raise UserError("Moteur inconnu.")
    if not ear.available():
        raise UserError("Télécharge d'abord « Whisper small + WeSpeaker » : c'est lui qui relit la voix pour la noter.")
    ok, why = e.available()
    if not ok:
        raise UserError(why)
    out = config.HOME / "mesures" / engine
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*"):
        f.unlink()
    nar = Narrator(ctx, engine=engine)
    if e.clones:
        ctx.progress(.02, "Voix de référence")
        nar.reference(voice)
    rows, prints, whole = [], [], []
    for i, (name, text) in enumerate(TEXTS.items()):
        ctx.progress(.1 + .75 * i / len(TEXTS), f"Lecture : {name}")
        r = nar.scene(out, text, voice)
        f = out / r["file"]
        heard = " ".join(l["heard"] or "" for l in r["lines"])
        for l in r["lines"]:
            if l["seconds"] > 2:
                prints.append(ear.fingerprint(out / l["file"]))
        rows.append({"texte": name, "duree": r["seconds"], "erreurs": round(error_rate(text, heard), 4), "entendu": heard, "fichier": f"{engine}/{f.name}",
                     "prises": sum(l["takes"] for l in r["lines"]), "phrases": len(r["lines"]), "wps": round(len(normalize(text).split()) / r["seconds"], 2)})
        whole.append(audio.decode(f))
    ctx.progress(.9, "Identité de la voix")
    sims = [float(a @ b) for k, a in enumerate(prints) for b in prints[k + 1:]]
    st = nar.stats
    x = np.concatenate([np.concatenate([w, np.zeros(audio.SR, "float32")]) for w in whole])
    audio.save(out / "lecture-complete.wav", x)
    wer = float(np.mean([r["erreurs"] for r in rows]))
    sim = min(sims) if sims else 1.0
    g = hardware.gpu()
    rec = {"moteur": engine, "voix": voices.get(voice)["name"], "date": time.strftime("%Y-%m-%d %H:%M"), "appareil": st[-1]["device"], "carte": g["name"] if g else None,
           "erreurs": round(wer, 4), "identite_min": round(sim, 3), "identite_moy": round(float(np.mean(sims)) if sims else 1, 3),
           "rtf": round(sum(s["took"] for s in st) / max(.1, sum(s["seconds"] for s in st)), 3), "vram_mb": max((s["vram_mb"] or 0 for s in st), default=0) or None,
           "textes": rows, "lecture": f"{engine}/lecture-complete.wav", "valide": wer <= MAX_WER and sim >= MIN_SIM,
           "seuils": f"moins de {MAX_WER:.0%} de mots mal compris et ressemblance d'au moins {MIN_SIM}"}
    allr = results()
    allr[engine] = rec
    (config.HOME / "mesures-voix.json").write_text(json.dumps(allr, ensure_ascii=False, indent=1), "utf-8")

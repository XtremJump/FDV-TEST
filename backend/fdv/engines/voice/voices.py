"""Bibliothèque de voix. Une voix = une description + un court enregistrement de référence réutilisé partout,
ce qui garde la même identité vocale d'une phrase à l'autre et d'un projet à l'autre."""
import json
import re
import shutil
import time

from ... import audio, config, db
from ...jobs import UserError

# Phrase lue pour fabriquer la référence d'une voix créée par description.
REF_TEXT = ("Au lever du jour, la brume se retire lentement et découvre la vallée. "
            "Rien ne bouge encore, mais tout est déjà là, prêt à commencer.")

# light : voix légère la plus proche, utilisée en dernier secours.
PRESETS = [
    ("homme-documentaire", "Homme, documentaire", "homme", "A French man in his late forties, warm deep baritone, native Parisian French accent, calm and precise documentary narrator, measured pace"),
    ("homme-grave", "Homme, voix grave", "homme", "A French man in his fifties, very deep resonant bass voice, native French accent, slow and authoritative"),
    ("homme-jeune", "Homme jeune", "homme", "A French man in his early twenties, clear light tenor voice, native French accent, natural and friendly"),
    ("femme", "Femme, naturelle", "femme", "A French woman in her thirties, clear warm voice, native Parisian French accent, natural and engaging"),
    ("femme-documentaire", "Femme, documentaire", "femme", "A French woman in her forties, soft velvety alto voice, native French accent, calm documentary narrator, measured pace"),
    ("journaliste", "Journaliste", "femme2", "A French female news anchor in her thirties, crisp articulation, native French accent, confident, neutral and steady"),
    ("cinema", "Bande-annonce de cinéma", "homme", "A French man, deep gravelly dramatic movie trailer voice, native French accent, intense, slow with strong emphasis"),
    ("tiktok", "TikTok, dynamique", "femme2", "A young French woman in her twenties, bright energetic voice, native French accent, fast lively social media delivery"),
    ("calme", "Calme, apaisante", "femme", "A French woman in her fifties, gentle soothing low voice, native French accent, very calm, slow and reassuring"),
    ("homme-conteur", "Conteur âgé", "homme", "A French man in his seventies, slightly husky warm grandfatherly voice, native French accent, slow captivating storyteller"),
    ("homme-dynamique", "Homme, dynamique", "homme", "A French man in his thirties, bright energetic baritone voice, native French accent, upbeat presenter, lively pace"),
    ("homme-mystere", "Homme, mystère", "homme", "A French man in his forties, low hushed breathy voice, native French accent, suspenseful true crime narrator, slow pace"),
    ("femme-grave", "Femme, voix grave", "femme", "A French woman in her fifties, deep rich contralto voice, native Parisian French accent, elegant and composed narrator"),
    ("femme-jeune", "Femme jeune", "femme2", "A French woman in her early twenties, light clear soprano voice, native French accent, natural and friendly"),
    ("femme-conteuse", "Conteuse", "femme", "A French woman in her sixties, tender warm slightly husky voice, native French accent, expressive bedtime storyteller, slow pace"),
]
EMOTIONS = {
    "neutre": ("Neutre", ""),
    "chaleureux": ("Chaleureux", "warm, kind tone with a gentle smile"),
    "enthousiaste": ("Enthousiaste", "enthusiastic, lively, bright intonation"),
    "grave": ("Grave", "serious, solemn tone, slower pace"),
    "triste": ("Triste", "sad, subdued, slightly trembling voice"),
    "tendu": ("Tendu", "tense, urgent, suspenseful tone"),
    "mysterieux": ("Mystérieux", "mysterious, low and intriguing tone"),
    "emerveille": ("Émerveillé", "full of wonder, soft and amazed"),
    "colere": ("En colère", "angry, firm and forceful tone"),
    "peur": ("Apeuré", "frightened, breathless, whispering urgency"),
    "ironique": ("Ironique", "playful, ironic tone"),
    "chuchote": ("Chuchoté", "whispering softly"),
}


# Phrases lues une fois pour fixer le ton d'une voix. Ensuite chaque phrase copie cet enregistrement avec sa transcription :
# l'émotion vient du son, et plus d'une consigne en anglais qui abîmait la prononciation du français.
TONE_TEXT = {
    "chaleureux": "Entrez, installez-vous. Ce soir, je vais vous raconter une belle histoire, et elle est vraie.",
    "enthousiaste": "Regardez bien, c'est maintenant que tout commence ! Personne n'avait encore vu une chose pareille.",
    "grave": "Ce jour-là, plus rien ne fut comme avant. Des familles entières ont tout perdu, en une seule nuit.",
    "triste": "Il est resté longtemps devant la porte. Il savait bien que personne ne viendrait plus l'ouvrir.",
    "tendu": "Il ne reste que quelques secondes. Le bruit se rapproche, et la porte ne tiendra plus longtemps.",
    "mysterieux": "Personne n'a jamais su ce qui s'est passé cette nuit-là. Pourtant, quelqu'un a laissé une trace.",
    "emerveille": "Levez les yeux. Au-dessus de nous, des milliers d'étoiles brillent depuis la nuit des temps.",
    "colere": "Vous le saviez depuis le début, et vous n'avez rien dit ! Comment avez-vous pu les laisser partir ?",
    "peur": "Écoute, il y a quelqu'un en bas. Ne bouge pas, ne fais aucun bruit, il monte l'escalier.",
    "ironique": "Quelle merveilleuse idée, vraiment. Construire un château de sable juste avant la marée haute.",
    "chuchote": "Approche, doucement. Il ne faut surtout pas les réveiller, ils viennent à peine de s'endormir.",
}
# Manière de dire selon le genre. pause : longueur des silences ; ton : celui du narrateur quand le plan n'en demande pas.
DELIVERY = {"mystere": (1.45, "mysterieux"), "horreur": (1.5, "mysterieux"), "espace": (1.3, "neutre"), "actualite": (.8, "neutre"), "tiktok": (.6, "enthousiaste"),
            "publicite": (.8, "enthousiaste"), "humour": (.9, "enthousiaste"), "histoire": (1.15, "chaleureux"), "documentaire-animalier": (1.2, "neutre")}


def delivery(kind) -> tuple[float, str]:
    return DELIVERY.get(kind, (1.0, "neutre"))


def _dir(vid):
    if not re.fullmatch(r"[a-z0-9-]{1,40}", vid or ""):
        raise UserError("Identifiant de voix incorrect.")
    return config.VOICES / vid


def _preset(p):
    return {"id": p[0], "name": p[1], "light": p[2], "description": p[3], "kind": "fournie", "ref_text": REF_TEXT}


def get(vid) -> dict:
    d = _dir(vid)
    v = next((_preset(p) for p in PRESETS if p[0] == vid), None)
    if (d / "voix.json").exists():
        v = {**(v or {}), **json.loads((d / "voix.json").read_text("utf-8"))}
    if not v:
        raise UserError("Cette voix n'existe plus.")
    v["ready"] = (d / "reference.wav").exists()
    v["gender"] = "homme" if v.get("light") == "homme" else "femme"
    return v


def write(vid, **changes):
    d = _dir(vid)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "voix.json"
    cur = json.loads(f.read_text("utf-8")) if f.exists() else {}
    f.write_text(json.dumps({**cur, "id": vid, **changes}, ensure_ascii=False, indent=1), "utf-8")


def listing():
    ids = [p[0] for p in PRESETS]
    if config.VOICES.exists():
        ids += sorted(d.name for d in config.VOICES.iterdir() if (d / "voix.json").exists() and d.name not in ids)
    return [get(i) for i in ids]


def ref_path(vid):
    return _dir(vid) / "reference.wav"


def tone_path(vid, emotion):
    return _dir(vid) / f"ton-{emotion}.wav"


def candidate(vid, n):
    return _dir(vid) / f"essai-{int(n)}.wav"


def create_described(name, description, light="homme") -> str:
    """Nouvelle voix imaginée à partir d'une description. Les essais sont produits ensuite par une tâche."""
    if len(description.strip()) < 8:
        raise UserError("Décris la voix en quelques mots : âge, timbre, accent, rythme.")
    vid = "p-" + db.new_id()
    write(vid, name=name.strip() or "Ma voix", description=description.strip(), light=light, kind="créée",
          ref_text=REF_TEXT, created=time.time())
    return vid


def create_cloned(name, src, transcript, owner, consent, light="homme") -> str:
    """Clonage : refusé sans accord explicite du propriétaire. L'accord est daté et gardé avec la voix."""
    if not consent or len((owner or "").strip()) < 2:
        raise UserError("Le clonage demande l'accord de la personne : indique son nom et coche la case d'autorisation.")
    x = audio.trim(audio.decode(src, filters="highpass=f=60"))
    sec = len(x) / audio.SR
    if not 5 <= sec <= 60:
        raise UserError(f"L'enregistrement doit durer entre 5 et 60 secondes de parole (ici {sec:.0f} s).")
    if not (transcript or "").strip():
        from . import ear
        if sec <= 30 and ear.available():
            transcript = ear.transcribe(src)
    if sec > 30:   # au-delà de 30 s, la référence est coupée : la transcription ne correspondrait plus
        x, transcript = x[:30 * audio.SR], ""
    vid = "c-" + db.new_id()
    write(vid, name=name.strip() or owner.strip(), description="", light=light, kind="clonée", ref_text=(transcript or "").strip(),
          created=time.time(), consent={"proprietaire": owner.strip(), "accord": True, "date": time.strftime("%Y-%m-%d %H:%M:%S")})
    audio.save(ref_path(vid), audio.level(x))
    return vid


def choose(vid, n):
    """Retient un essai comme référence définitive de la voix."""
    c = candidate(vid, n)
    if not c.exists():
        raise UserError("Cet essai n'existe plus.")
    shutil.copyfile(c, ref_path(vid))
    for f in _dir(vid).glob("ton-*"):
        f.unlink()                       # les tons imitaient l'ancien timbre
    write(vid, chosen=int(n), version=time.time())


def delete(vid):
    if get(vid)["kind"] == "fournie":
        raise UserError("Les voix fournies ne peuvent pas être supprimées.")
    shutil.rmtree(_dir(vid), ignore_errors=True)

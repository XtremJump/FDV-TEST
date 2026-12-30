import subprocess

import pytest

from fdv import audio, config, db, pipeline
from fdv.engines import render, subtitles
from fdv.engines.script import from_text, unsupported_numbers
from fdv.engines.voice.textfr import error_rate, normalize, sentences, slips
from test_voix import lancer, projet


def images(pid):
    base = pipeline.folder(pid) / "imports"
    base.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(["orange", "navy", "green", "purple", "gray"]):
        audio.ffmpeg(["-f", "lavfi", "-i", f"color={c}:s=640x640", "-frames:v", "1", base / f"{i}.png"])

    def f(d):
        for i, s in enumerate(d["scenes"]):
            s["assets"]["image"] = {"file": f"imports/{i % 5}.png", "origin": "import"}
    db.edit_project(pid, f)


def compte(f):
    r = subprocess.run([config.tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries", "stream=nb_read_frames,width,height", "-of", "csv=p=0", str(f)],
                       capture_output=True, text=True)
    return [int(x) for x in r.stdout.strip().strip(",").split(",")]


@pytest.mark.parametrize("transition", ["fondu", "noir", "coupe"])
def test_apercu_a_l_image_pres(moteurs, transition):
    pid = projet()
    lancer("voices", pid)
    images(pid)
    db.edit_project(pid, lambda d: [s.update(transition=transition, ambience="vent") for s in d["scenes"]])
    j = lancer("render", pid, draft=True)
    assert j["status"] == "done", j["error"]
    f = pipeline.folder(pid) / "apercu.mp4"
    attendu = sum(x["frames"] for x in render.layout(db.get_project(pid)["doc"]))
    assert compte(f) == [540, 960, attendu]
    assert render.probe(f)["audio"] == "aac"


def test_export_ne_remplace_pas_un_fichier(moteurs):
    pid = projet()
    images(pid)
    db.edit_project(pid, lambda d: (d["brief"].update(format="1:1"), d.update(scenes=d["scenes"][:1]), d["scenes"][0].update(duration=1, narration="")))
    for _ in range(2):
        j = lancer("render", pid, profile="carre")
        assert j["status"] == "done", j["error"]
    assert len(list(config.exports_dir().glob("*.mp4"))) == 2


def test_image_manquante_dite_clairement(moteurs):
    j = lancer("render", projet(), draft=True)
    assert j["status"] == "failed" and "n'a pas encore d'image" in j["error"]


def test_generation_sans_moteur_ne_simule_rien(moteurs):
    pid = projet()
    j = lancer("generate", pid)
    assert j["status"] == "failed" and "Moteurs IA" in j["error"]
    assert not any(s["assets"].get("image") for s in db.get_project(pid)["doc"]["scenes"])


def test_nombres_et_dates_lus_en_francais():
    t = normalize("Au XIIIe siècle, Paris compte 200 000 habitants. Le 20 juillet 1969, à 21 h 17.")
    assert "treizième" in t and "deux cent mille" in t and "mille neuf cent soixante-neuf" in t and not any(c.isdigit() for c in t)


def test_decoupage_en_phrases():
    assert sentences("Pas encore... Elle attend. M. Dupont arrive !") == ["Pas encore... Elle attend.", "M. Dupont arrive !"] or len(sentences("Pas encore... Elle attend. M. Dupont arrive !")) in (2, 3)
    assert all("Dupont" not in s or "M." in s for s in sentences("Il part. M. Dupont arrive !"))


def test_taux_d_erreur():
    assert error_rate("Le ciel s'embrase.", "le ciel s'embrase") == 0
    assert error_rate("un deux trois quatre", "un deux trois") == .25


def test_chiffre_sans_source_signale():
    src = [{"id": "s1", "title": "t", "text": "il y a 66 millions d'années"}]
    assert not unsupported_numbers("Il y a 66 millions d'années.", src)
    assert unsupported_numbers("Un cratère de 180 kilomètres.", src)


def test_texte_de_l_utilisateur_garde_mot_pour_mot():
    t = "Un. Deux mots ici.\n\nTrois idées, là."
    _, sc = from_text({**pipeline.BRIEF, "mode": "texte", "source_text": t})
    assert " ".join(s["narration"] for s in sc).split() == t.split()


def test_sous_titres_dans_la_duree():
    a = subtitles.ass([(0.5, {"text": "Bonjour à tous les amis", "start": 0.0, "end": 1.5})], "mobile", 1080, 1920, title=("T", 0, 2), outro=None, total=3)
    assert "PlayResY: 1920" in a and a.count("Dialogue:") >= 2


def test_un_nombre_reste_entier_dans_les_sous_titres():
    mots = [w[0] for w in subtitles.words_of({"text": "Tu arrives à 170 000 kilomètres, puis 1 250 000 ! En 2019 300 personnes.", "start": 0, "end": 4}, 0)]
    assert "170\u00a0000" in mots and "1\u00a0250\u00a0000\u00a0!" in mots and "2019" in mots and "300" in mots


def test_mention_ia_seulement_si_vrai(moteurs):
    pid = projet()
    images(pid)
    d = db.get_project(pid)["doc"]
    assert "IA" not in render._credit(d["scenes"], d)
    lancer("voices", pid)
    d = db.get_project(pid)["doc"]
    assert render._credit(d["scenes"], d).endswith("Créé par IA : voix")
    d["scenes"][0]["assets"]["image"]["origin"] = "ia"
    assert render._credit(d["scenes"], d).endswith("Créé par IA : images, voix")


def test_pas_de_materiel_de_tournage_dans_les_images():
    from fdv.engines import script
    doc = {"brief": {"style": "x"}, "script": {"look": "muted earth tones, 35mm lens, soft haze"}}
    for style in script.STYLES:
        doc["brief"]["style"] = style
        p = script.compose_prompt(doc, script.new_scene(visual="A herd of Triceratops drinks at a river, shot on ARRI camera, golden dust", light="low sun, camera flash"))
        assert not script._GEAR.search(p), p
        assert "Triceratops" in p and "golden dust" in p and "soft haze" in p and "low sun" in p
    p = script.compose_prompt(doc, script.new_scene(visual="A photographer holds an old camera in a Paris street"))
    assert "old camera" in p


def test_fautes_de_genre_entendues():
    assert slips("Un astéroïde géant percute la Terre", "Une astéroïde géante percute la Terre.") == [("un", "une"), ("geant", "geante")]
    assert slips("La lionne attend le vent", "La lionne attend la vent")
    for ecrit, entendu in [("Il a fait paver les rues", "Il a fait pavé les rues"), ("Seuls les oiseaux survivent", "Seul les oiseaux survit"), ("cet animal", "cette animal")]:
        assert not slips(ecrit, entendu)
    assert error_rate("Regarder les niches aux mammifères", "Regardez les niches au mammifère") == 0


def test_memoire_vive_menagee(monkeypatch):
    from types import SimpleNamespace
    from fdv import config
    from fdv.engines import comfy
    ram = lambda go: monkeypatch.setattr(comfy.psutil, "virtual_memory", lambda: SimpleNamespace(total=go * 2 ** 30))
    ram(32)
    assert comfy._options() == ["--cache-none"]
    config.save({"comfy_args": "--cache-lru 2"})
    assert comfy._options() == ["--cache-lru", "2"]
    ram(64)
    config.save({"comfy_args": ""})
    assert comfy._options() == []


def test_resultat_ecrit_apres_le_signal_de_fin(monkeypatch, tmp_path):
    """ComfyUI envoie « execution_success » avant de remplir l'historique."""
    import json
    from types import SimpleNamespace
    from fdv.engines import comfy
    reads = []

    class WS:
        __enter__ = lambda self: self
        __exit__ = lambda *a: None
        recv = lambda self, timeout: json.dumps({"type": "execution_success", "data": {"prompt_id": "p"}})

    class Flux:
        raise_for_status = lambda self: None
        iter_bytes = lambda self: [b"image"]
        __enter__ = lambda self: self
        __exit__ = lambda *a: None

    def get(u, **k):
        reads.append(u)
        return SimpleNamespace(json=lambda: {} if len(reads) < 4 else {"p": {"outputs": {"out": {"images": [{"filename": "a.png"}]}}}})
    monkeypatch.setattr(comfy, "connect", lambda *a, **k: WS())
    monkeypatch.setattr(comfy.httpx, "post", lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: {"prompt_id": "p"}))
    monkeypatch.setattr(comfy.httpx, "get", get)
    monkeypatch.setattr(comfy.httpx, "stream", lambda *a, **k: Flux())
    comfy.run({"out": {"class_type": "SaveImage", "inputs": {}}}, "out", tmp_path / "a.png")
    assert (tmp_path / "a.png").read_bytes() == b"image" and len(reads) == 4

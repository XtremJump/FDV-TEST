import threading
import time

import pytest

from fdv import audio, db, jobs, pipeline
from fdv.engines import render
from fdv.engines.voice import engines, voices
from fdv.engines.voice.narrator import Narrator
from fdv.jobs import UserError

TEXTE = "Le ciel s'embrase\n\nLe ciel s'embrase au-dessus de la forêt. La terre tremble longtemps.\n\nPuis le silence revient. Rien ne bouge."


def projet():
    pid = db.create_project("t", pipeline.new_doc({"mode": "texte", "source_text": TEXTE, "music": "aucune"}))["id"]
    assert lancer("script", pid)["status"] == "done"
    return pid


def lancer(kind, pid=None, **kw):
    j = jobs.submit(kind, pid, **kw)
    jobs.execute(j)
    return jobs.get(j["id"])


def lignes(pid):
    return [l for s in db.get_project(pid)["doc"]["scenes"] for l in s["assets"]["voice"]["lines"]]


def test_meme_reference_pour_toutes_les_phrases(moteurs):
    pid = projet()
    j = lancer("voices", pid)
    assert j["status"] == "done", j["error"]
    dites = [d for d in moteurs.demandes() if d["ref"]]
    assert len(dites) == len(lignes(pid)) >= 4
    assert {d["ref"] for d in dites} == {str(voices.ref_path("homme-documentaire"))}
    assert all(d["ref_text"] == voices.REF_TEXT for d in dites)


def test_refaire_une_phrase_ne_touche_pas_les_autres(moteurs):
    pid = projet()
    lancer("voices", pid)
    avant, n = lignes(pid), len(moteurs.demandes())
    s = db.get_project(pid)["doc"]["scenes"][0]
    db.edit_project(pid, lambda d: d["scenes"][0]["line_opts"].update({avant[1]["text"]: {"take": 1, "emotion": "grave"}}))
    assert lancer("voices", pid, scene=s["id"])["status"] == "done"
    apres = lignes(pid)
    assert [i for i, (a, b) in enumerate(zip(avant, apres)) if a["file"] != b["file"]] == [1]
    nouvelles = moteurs.demandes()[n:]
    assert len(nouvelles) == 1 and "solemn" in nouvelles[0]["style"]


def test_reprise_sans_rien_recalculer(moteurs):
    pid = projet()
    lancer("voices", pid)
    n = len(moteurs.demandes())
    lancer("voices", pid)
    assert len(moteurs.demandes()) == n


@pytest.mark.parametrize("panne", ["oom:3", "mort:3", "muet"])
def test_panne_de_voxcpm_un_seul_narrateur_de_secours(moteurs, panne):
    moteurs.mode(panne)
    pid = projet()
    j = lancer("voices", pid)
    assert j["status"] == "done", j["error"]
    assert {l["engine"] for l in lignes(pid)} == {"legeres"}
    notes = " ".join(db.get_project(pid)["doc"]["warnings"])
    assert "VoxCPM2" in notes and "secours" in notes


def test_voxcpm_revient_apres_la_panne(moteurs):
    moteurs.mode("muet")
    pid = projet()
    lancer("voices", pid)
    moteurs.mode("ok")
    lancer("voices", pid)
    assert {l["engine"] for l in lignes(pid)} == {"voxcpm2"}


def test_arret_immediat(moteurs):
    moteurs.mode("lent")
    pid = projet()
    j = jobs.submit("voices", pid)
    t = threading.Thread(target=jobs.execute, args=(j,))
    t.start()
    time.sleep(1.5)
    jobs.cancel(j["id"])
    t.join(8)
    assert not t.is_alive() and jobs.get(j["id"])["status"] == "cancelled"
    assert engines.VOXCPM.proc is None


def test_wav_narration_cale_sur_la_video(moteurs):
    import soundfile as sf
    pid = projet()
    lancer("voices", pid)
    i = sf.info(pipeline.export_wav(pid))
    assert (i.samplerate, i.subtype) == (48000, "PCM_24")
    assert abs(i.duration - sum(x["duration"] for x in render.layout(db.get_project(pid)["doc"]))) < .01


def test_clonage_refuse_sans_accord(maison):
    import numpy as np
    f = maison / "v.wav"
    audio.save(f, (.3 * np.sin(np.arange(48000 * 8) / 30)).astype("float32"))
    with pytest.raises(UserError, match="accord"):
        voices.create_cloned("X", f, "", "Dana", False)
    with pytest.raises(UserError, match="accord"):
        voices.create_cloned("X", f, "", "", True)
    v = voices.get(voices.create_cloned("X", f, "bonjour", "Dana", True))
    assert v["ready"] and v["consent"]["proprietaire"] == "Dana" and v["consent"]["date"]


def test_enregistrement_trop_court(maison):
    import numpy as np
    f = maison / "v.wav"
    audio.save(f, (.3 * np.sin(np.arange(48000 * 2) / 30)).astype("float32"))
    with pytest.raises(UserError, match="entre 5 et 60"):
        voices.create_cloned("X", f, "", "Dana", True)


def test_trois_essais_puis_choix(moteurs):
    vid = voices.create_described("Conteur", "voix âgée et lente")
    assert lancer("voice_candidates", voice=vid)["status"] == "done"
    assert not voices.get(vid)["ready"]
    voices.choose(vid, 2)
    assert voices.ref_path(vid).read_bytes() == voices.candidate(vid, 2).read_bytes()
    Narrator().line(voices.ref_path(vid).parent, "Il était une fois.", vid)
    assert moteurs.demandes()[-1]["ref"] == str(voices.ref_path(vid))


def test_nouvelle_ecriture_meme_son(moteurs, maison):
    n = Narrator()
    a = n.line(maison / "v", "En 1995, tout change.", "homme-documentaire")
    b = n.line(maison / "v", "En mille neuf cent quatre-vingt-quinze, tout change.", "homme-documentaire")
    assert a["file"] == b["file"] and b["text"].startswith("En mille")


def test_extraits_de_toutes_les_voix(moteurs):
    avant = [v["id"] for v in voices.listing()]
    assert len(avant) == len(set(avant)) >= 15
    lancer("voice_prepare", voice="femme")
    assert [v["id"] for v in voices.listing() if v["ready"]] == ["femme"]
    version = voices.get("femme")["version"]
    assert lancer("voice_prepare")["status"] == "done"
    assert all(v["ready"] for v in voices.listing())
    assert voices.get("femme")["version"] == version          # une voix déjà fixée ne change pas


def test_changer_de_narrateur_demande_une_mise_a_jour(moteurs):
    from fdv.server import project
    pid = projet()
    lancer("voices", pid)
    assert not any(s["stale_voice"] for s in project(pid)["doc"]["scenes"])
    db.edit_project(pid, lambda d: d["brief"].update(voice="femme"))
    assert all(s["stale_voice"] for s in project(pid)["doc"]["scenes"])
    lancer("voices", pid)
    assert not any(s["stale_voice"] for s in project(pid)["doc"]["scenes"])


def test_faute_de_genre_refaite_puis_ton_neutre(moteurs, maison, monkeypatch):
    from fdv.engines.voice import ear
    entendu = iter(["Une astéroïde géante arrive.", "Une astéroïde géante arrive.", "Un astéroïde géant arrive."])
    n = Narrator()
    monkeypatch.setattr(ear, "transcribe", lambda _: next(entendu))
    monkeypatch.setattr(n, "tone", lambda *_: None)          # aucun enregistrement de ce ton n'est assez fidèle
    n.reference("homme-documentaire")
    n.check_ear = True
    r = n.line(maison / "v", "Un astéroïde géant arrive.", "homme-documentaire", emotion="grave")
    assert r["takes"] == 3 and not r["doubt"] and r["wer"] == 0
    styles = [d["style"] for d in moteurs.demandes()[-3:]]
    assert styles[0] and styles[1] and not styles[2]     # deux essais avec l'émotion, puis la diction la plus sûre


def test_voix_d_homme_trop_aigue_ecartee(moteurs, maison, monkeypatch):
    import numpy as np
    from fdv.engines.voice import ear
    t = np.arange(48000 * 2) / 48000
    for hz in (110, 220):
        audio.save(maison / f"{hz}.wav", (.2 * sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 6))).astype("float32"))
        assert abs(ear.pitch(maison / f"{hz}.wav") - hz) < 8
    n = Narrator()
    n.check_ear = True
    monkeypatch.setattr(ear, "transcribe", lambda _: voices.REF_TEXT)
    monkeypatch.setattr(ear, "pitch", lambda f: 120 if "essai-2" in str(f) else 240)
    assert n.reference("homme-jeune")["chosen"] == 2
    assert n.reference("femme")["chosen"] == 1

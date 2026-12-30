"""Moteur de réalisme : compréhension, essais notés, reprises, mixage, carte louée, bibliothèque. Les générateurs sont remplacés par des images et des sons de test."""
import http.server
import json
import subprocess

import numpy as np
import pytest

from fdv import audio, config, db, hardware, library, pipeline, registry, remote
from fdv.engines import cinema, comfy, controle, demande, render, script
from fdv.engines.voice import ear, narrator, voices
from fdv.engines.voice.narrator import Narrator, split_at_pauses
from test_serveur import api, serveur  # noqa: F401
from test_voix import lancer, projet

DINO = ("Crée-moi un documentaire de 5 minutes sur la disparition des dinosaures, avec une narration française masculine très réaliste, des scènes cinématographiques photoréalistes, "
        "des environnements préhistoriques crédibles, une musique immersive et des effets sonores naturels.")


# --- comprendre ---
def test_la_demande_de_nico():
    assert demande.explicit(DINO) == {"duration": 300, "type": "documentaire-histoire", "voice": "homme-documentaire", "style": "photorealiste"}


@pytest.mark.parametrize("texte,attendu", [
    ("Un TikTok de 45 secondes sur le Titanic, voix de femme", {"duration": 45, "format": "9:16", "voice": "femme-documentaire"}),
    ("Un documentaire de 2 minutes 30 sur Jupiter", {"duration": 150, "type": "espace"}),
    ("Raconte les 10 secondes après l'impact de l'astéroïde", {}),
    ("Une vidéo YouTube d'une minute sur l'affaire du triangle des Bermudes, narrateur grave", {"duration": 60, "format": "16:9", "type": "mystere"}),
    ("Un court-métrage en noir et blanc, sans musique", {"type": "court-metrage", "style": "noir-blanc", "music": "aucune"}),
])
def test_reglages_dits_dans_la_demande(texte, attendu):
    r = demande.explicit(texte)
    assert {k: r.get(k) for k in attendu} == attendu
    if not attendu:
        assert "duration" not in r


def test_un_reglage_choisi_a_la_main_gagne(api):
    b = api.post("/api/projects", json={"prompt": DINO, "duration": 60}).json()["doc"]["brief"]
    assert (b["duration"], b["voice"]) == (60, "homme-documentaire")
    assert api.post("/api/projects", json={"prompt": DINO}).json()["doc"]["brief"]["duration"] == 300
    assert api.post("/api/projects", json={"prompt": "x", "quality": "magique"}).status_code == 400


# --- mise en scène ---
def test_cadrages_varies_et_mouvements_possibles():
    sc = [script.new_scene(shot="plan_large", camera="zoom_avant", transition="pixels", place="p") for _ in range(5)] + [script.new_scene(shot="aerien", camera="orbite", place="p")]
    cinema.direct(sc, [{"id": "p", "inside": True}])
    assert all(a["shot"] != b["shot"] for a, b in zip(sc, sc[1:]))
    assert all(s["camera"] in cinema.MOVES[s["shot"]] and s["shot"] != "aerien" for s in sc)
    assert all(s["transition"] == "coupe" for s in sc[:-1])


def test_dialogue_un_plan_par_personnage():
    s = script.new_scene(visual="Two men in a kitchen", dialogue=[{"who": w, "text": t, "emotion": "neutre"} for w, t in (("a", "Tu viens ?"), ("a", "Vite."), ("b", "Non."), ("a", "Alors—"))])
    r = script._one_speaker([s])
    assert [[l["text"] for l in x["dialogue"]] for x in r] == [["Tu viens ?", "Vite."], ["Non."], ["Alors—"]]
    assert all(x["characters"] == [x["dialogue"][0]["who"]] for x in r) and len({x["id"] for x in r}) == 3


# --- images et plans ---
@pytest.fixture
def usine(moteurs, monkeypatch):
    """Générateurs de test. notes : ce que répond le contrôle, dans l'ordre."""
    class U:
        images, plans, finis, notes, prises, absents = [], 0, 0, [], [], set()
    u = U()

    def image(prompt, fmt, seed, dest, ctx=None, refs=()):
        dest.parent.mkdir(parents=True, exist_ok=True)
        audio.ffmpeg(["-f", "lavfi", "-i", f"testsrc2=s=216x384,hue=h={seed % 360}", "-frames:v", 1, dest])
        u.images.append((prompt, seed, len(refs)))
        return {"seconds": .1, "vram_mb": 1, "engine": "z_image"}

    def clip(prompt, fmt, seed, src, dest, ctx=None):
        u.plans += 1
        audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=96x160:r=16", "-frames:v", 81, "-c:v", "libx264", dest])
        return {"seconds": .1, "vram_mb": 1}

    def polish(src, fps, dest, ctx=None):
        u.finis += 1
        audio.ffmpeg(["-i", src, "-vf", f"scale=192:320,framerate={fps * 2}", "-frames:v", 161, "-c:v", "libx264", dest])
        return {"seconds": .1, "vram_mb": 1, "engine": "relayvsr+rife"}

    def son(prompt, seconds, *a, **k):
        dest = a[1]
        dest.parent.mkdir(parents=True, exist_ok=True)
        audio.save(dest.with_suffix(".wav"), .4 * np.random.default_rng(1).normal(size=(int(seconds * 48000), 2)).clip(-1, 1))
        audio.ffmpeg(["-i", dest.with_suffix(".wav"), dest])
        return {"seconds": .1, "vram_mb": 1, "engine": "sfx"}
    note = lambda n: {"score": n, "defects": [] if n >= 7 else [{"kind": "mains", "where": "", "detail": "six doigts", "severity": 3}], "fix": "" if n >= 7 else "hand with five fingers", "tech": [], "seen": "", "realism": 8, "matches": True}
    monkeypatch.setitem(render.FORMATS, "9:16", (270, 480))
    monkeypatch.setattr(comfy, "ready", lambda p: (p not in u.absents, "absent"))
    for k, f in {"image": image, "clip": clip, "polish": polish, "sound": son, "music": son}.items():
        monkeypatch.setattr(comfy, k, f)
    monkeypatch.setattr(controle, "available", lambda: (True, ""))
    monkeypatch.setattr(controle, "review_image", lambda *a, **k: note(u.notes.pop(0) if u.notes else 9))
    monkeypatch.setattr(controle, "prefer", lambda f, *a, **k: 0)
    monkeypatch.setattr(controle, "review_clip", lambda *a, **k: note(u.prises.pop(0) if u.prises else 9))
    return u


def prepare(quality="equilibre", **kw):
    pid = projet()
    db.edit_project(pid, lambda d: d["brief"].update(quality=quality, **kw))
    return pid


def plans(pid):
    return db.get_project(pid)["doc"]["scenes"]


def test_seule_l_image_ratee_est_refaite(usine):
    pid = prepare("cinema")
    n = len(plans(pid))
    usine.notes = [3, 4, 2] + [9, 8, 7] * (n - 1) + [5, 9, 6]
    lancer("generate", pid)
    s = plans(pid)
    assert s[0]["assets"]["image"]["score"] == 9 and len(s[0]["assets"]["image"]["tries"]) == 6
    assert all(len(x["assets"]["image"]["tries"]) == 3 for x in s[1:]) and len(usine.images) == 3 * n + 3
    assert all("five fingers" in p for p, *_ in usine.images[-3:]) and "five fingers" not in usine.images[0][0]
    assert len({seed for _, seed, _ in usine.images[-3:]} | {usine.images[k][1] for k in range(3)}) == 6
    q = db.get_project(pid)["doc"]["quality"]
    assert any("Meilleure image choisie" in x["text"] for x in q["fixed"]) and q["score"] >= 5, q


def test_relancer_ne_refait_rien(usine):
    pid = prepare("cinema")
    assert lancer("generate", pid)["status"] == "done"
    avant = len(usine.images), usine.plans, usine.finis
    j = lancer("generate", pid)
    assert j["status"] == "done", j["error"]
    assert (len(usine.images), usine.plans, usine.finis) == avant


def test_projet_d_avant_reste_valable(usine, api):  # noqa: F811
    pid = prepare("equilibre")
    lancer("generate", pid, export=False)
    clefs = ("tries", "checked", "score", "issues", "engine", "talk", "takes")

    def vieillir(d):
        for s in d["scenes"]:
            for a in ("image", "clip"):
                if s["assets"].get(a):
                    s["assets"][a] = {k: v for k, v in s["assets"][a].items() if k not in clefs} | {"sig": "ancienne"}
            for k in ("dialogue", "sounds", "place", "fix"):
                s.pop(k)
        d["script"].pop("places", None)
        d.pop("quality")
    db.edit_project(pid, vieillir)
    n = len(usine.images), usine.plans
    assert not any(s["stale_image"] for s in api.get(f"/api/projects/{pid}").json()["doc"]["scenes"])
    j = lancer("generate", pid)
    assert j["status"] == "done", j["error"]
    assert (len(usine.images), usine.plans) == n
    r = api.patch(f"/api/projects/{pid}/scenes/{plans(pid)[0]['id']}", json={"visual": "Another view"}).json()
    assert [s["stale_image"] for s in r["doc"]["scenes"]] == [True] + [False] * (len(plans(pid)) - 1)
    lancer("generate", pid, export=False)
    assert len(usine.images) == n[0] + 2 and usine.plans > n[1]


def test_plan_rate_deux_fois_remplace_par_l_image(usine):
    pid = prepare("cinema")
    n = len(plans(pid))
    usine.prises = [2] + [9] * (n - 1) + [3]
    j = lancer("generate", pid)
    assert j["status"] == "done", j["error"]
    a = plans(pid)[0]["assets"]
    assert a["clip"] is None and a["clip_refused"]["score"] == 3
    assert [t["score"] for t in a["clip_tries"]] == [2, 3] and all("six doigts" in t["issues"] for t in a["clip_tries"])
    assert all(s["assets"]["clip"] for s in plans(pid)[1:]) and usine.finis == usine.plans - 2 * (usine.plans // (n + 1))
    fixed = db.get_project(pid)["doc"]["quality"]["items"]
    assert any("remplacé par son image" in x["text"] and x["level"] == "attention" and x["scene"] == 0 for x in fixed)
    fait = usine.plans
    lancer("generate", pid)
    assert usine.plans == fait                       # le plan refusé n'est pas retenté à chaque relance


def test_controle_absent_dit_et_jamais_compte_bon(usine, monkeypatch):
    monkeypatch.setattr(controle, "available", lambda: (False, "Ollama n'est pas démarré."))
    pid = prepare("ultra")
    assert lancer("generate", pid)["status"] == "done"
    d = db.get_project(pid)["doc"]
    assert len(usine.images) == len(d["scenes"])       # sans juge, un seul essai
    assert any("pas été contrôlées" in w for w in d["warnings"])
    assert any(x["level"] == "inconnu" and x["area"] == "Image" for x in d["quality"]["items"])


def test_choisir_un_autre_essai(usine, api):  # noqa: F811
    pid = prepare("equilibre")
    usine.notes = [9, 8]
    lancer("image", pid, scene=plans(pid)[0]["id"])
    im = plans(pid)[0]["assets"]["image"]
    r = api.post(f"/api/projects/{pid}/scenes/{plans(pid)[0]['id']}/try", json={"n": 1}).json()["doc"]["scenes"][0]
    assert r["assets"]["image"]["file"] == im["tries"][1]["file"] != im["file"] and not r["stale_image"]
    assert api.post(f"/api/projects/{pid}/scenes/{plans(pid)[0]['id']}/try", json={"n": 9}).status_code == 400


def test_prolongement_sans_image_en_double(maison):
    f = []
    for k in range(3):
        f.append(maison / f"{k}.mp4")
        audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=64x64:r=16", "-frames:v", 20, "-c:v", "libx264", f[-1]])
    out = pipeline._glue(f, maison / "x.mp4", 1, 16)
    n = subprocess.run([config.tool("ffprobe"), "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
    assert int(n.strip().strip(",")) == 58


@pytest.mark.parametrize("camera", ["travelling_arriere", "travelling_lateral", "orbite", "mise_au_point"])
def test_nouveaux_mouvements(maison, camera):
    src = maison / "a.png"
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=640x360", "-frames:v", 1, src])
    render.render_shot(src, maison / "o.mp4", frames=45, size=(320, 180), camera=camera, grade=None)
    x = controle._frames(maison / "o.mp4", 160)
    assert len(x) == 45 and np.abs(x[0] - x[-1]).mean() > 2


# --- son ---
def test_voix_protegee_du_fond(usine):
    pid = prepare("rapide", ambience_volume=1.0)
    db.edit_project(pid, lambda d: [s.update(ambience="pluie", sounds=[{"what": "thunder", "when": "milieu"}], ambience_volume=3.0) for s in d["scenes"]])
    j = lancer("generate", pid)
    assert j["status"] == "done", j["error"]
    d = db.get_project(pid)["doc"]
    base = pipeline.folder(pid)
    lay, work = render.layout(d), config.HOME / "w"
    work.mkdir()
    ok, mix = render.mix_tracks(d, lay, base, work, sum(x["duration"] for x in lay), [0] * 9)
    assert ok and mix["lowered"] and all(x["margin"] >= render.MARGIN - .6 for x in mix["lines"])
    amb, voix = audio.decode(work / "ambiances.wav"), audio.decode(work / "voix.wav")
    l = d["scenes"][0]["assets"]["voice"]["lines"][0]
    u, v = (int((lay[0]["voice_at"] + l[k]) * audio.SR) for k in ("start", "end"))
    assert 20 * np.log10(render._rms(voix[u:v]) / render._rms(amb[u:v])) > render.MARGIN - 1      # mesuré sur les fichiers, pas sur le calcul
    assert [x["when"] for x in d["scenes"][0]["assets"]["sounds"]] == ["milieu"] and d["scenes"][0]["assets"]["bed"]


def test_bruitages_absents_dits(usine):
    usine.absents = {"sfx"}
    pid = prepare("rapide")
    db.edit_project(pid, lambda d: d["scenes"][0].update(ambience="vent"))
    lancer("generate", pid)
    assert any("Stable Audio" in w for w in db.get_project(pid)["doc"]["warnings"])


# --- voix ---
def parole(mots, silence=.4):
    """Suite de sons séparés par des silences : durées en secondes."""
    x = []
    for m in mots:
        x += [.3 * np.sin(np.arange(int(m * 48000)) / 20), np.zeros(int(silence * 48000))]
    return np.concatenate(x[:-1]).astype("float32")


def test_coupe_dans_les_silences():
    x = parole([2, 1, 3])
    c = split_at_pauses(x, ["a" * 20, "b" * 10, "c" * 30])
    assert len(c) == 3 and c[0][0] == 0 and c[-1][1] == len(x)
    assert 2.0 <= c[1][0] / 48000 <= 2.4 and 3.4 <= c[2][0] / 48000 <= 3.8
    assert split_at_pauses(parole([6]), ["a" * 20, "b" * 20]) is None


def test_paragraphe_d_un_souffle_ou_phrase_par_phrase(moteurs, maison, monkeypatch):
    faux = {"ok": True}
    entendu = {}

    def dire(self, e, text, out, **kw):
        phr = narrator.sentences(text)
        audio.save(out, parole([.05 * len(p) for p in phr]))
        entendu["textes"] = phr
        entendu.setdefault("dits", []).append(text)
        self.stats.append({"engine": e.id, "took": 0, "seconds": 1, "vram_mb": 0})
        return {"rtf": 1}
    monkeypatch.setattr(Narrator, "_speak", dire)
    n = Narrator()
    n.reference("homme-documentaire")
    n.check_ear = True
    phrases = ["La pluie tombe sur la plaine.", "Le troupeau avance lentement.", "Un orage approche."]

    def lire(path):
        k = path.stem.split("-")
        return (phrases[int(k[1])] if len(k) == 2 else entendu["textes"][0]) if faux["ok"] or len(k) == 1 else "rien à voir"
    monkeypatch.setattr(ear, "transcribe", lire)
    entendu["dits"] = []
    r = n.scene(maison / "v", " ".join(phrases), "homme-documentaire")
    assert entendu["dits"] == [" ".join(phrases)] and [l["text"] for l in r["lines"]] == phrases
    assert all(b["start"] - a["end"] > .3 for a, b in zip(r["lines"], r["lines"][1:]))
    faux["ok"], entendu["dits"] = False, []
    r = n.scene(maison / "w", " ".join(phrases), "homme-documentaire")
    assert entendu["dits"][-3:] == phrases and len(r["lines"]) == 3


def test_ton_enregistre_une_fois_et_reste_la_meme_personne(moteurs, maison, monkeypatch):
    n = Narrator()
    n.reference("homme-documentaire")
    n.check_ear = True
    pareil = {"v": .8}
    monkeypatch.setattr(ear, "transcribe", lambda p: voices.TONE_TEXT["grave"])
    monkeypatch.setattr(ear, "fingerprint", lambda p: np.array([1.0, 0]) if "reference" in str(p) else np.array([pareil["v"], 0]))
    e = n.engine()
    f, texte = n.tone(e, "homme-documentaire", "grave")
    fait = len(moteurs.demandes())
    assert f.exists() and texte == voices.TONE_TEXT["grave"] and n.tone(e, "homme-documentaire", "grave")[0] == f and len(moteurs.demandes()) == fait
    pareil["v"] = .1                                # une autre personne : refusé
    monkeypatch.setattr(ear, "transcribe", lambda p: voices.TONE_TEXT["peur"])
    assert n.tone(e, "homme-documentaire", "peur") is None


def test_chaque_personnage_a_sa_voix(moteurs):
    assert len(set(script.cast(["homme", "homme", "homme", "femme"], "homme-documentaire")) | {"homme-documentaire"}) == 5
    pid = projet()

    def f(d):
        d["script"]["characters"] = [{"id": "a", "name": "A", "look": "", "voice": "homme-jeune"}, {"id": "b", "name": "B", "look": "", "voice": "femme"}]
        d["scenes"][0].update(narration="", dialogue=[{"who": "a", "text": "Tu m'écoutes—", "emotion": "neutre"}, {"who": "b", "text": "Non.", "emotion": "colere"}])
    db.edit_project(pid, f)
    assert lancer("voices", pid)["status"] == "done"
    l = plans(pid)[0]["assets"]["voice"]["lines"]
    assert [(x["who"], x["voice"]) for x in l] == [("a", "homme-jeune"), ("b", "femme")]
    assert l[1]["start"] < l[0]["end"] + .05          # la réplique coupe la parole
    from fdv.server import project
    assert not project(pid)["doc"]["scenes"][0]["stale_voice"]


# --- contrôle ---
def test_mesures_sans_ia(maison):
    def image(expr, f):
        audio.ffmpeg(["-f", "lavfi", "-i", expr, "-frames:v", 1, maison / f])
        return controle.measure_image(maison / f)
    assert image("color=black:s=640x360", "n.png") == ["Image noire"]
    assert image("testsrc2=s=640x360", "b.png") == []
    assert "Image floue" in image("testsrc2=s=640x360,gblur=sigma=25", "f.png")
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=160x90:r=16", "-frames:v", 40, maison / "v.mp4"])
    assert controle.measure_clip(maison / "v.mp4") == []
    audio.ffmpeg(["-loop", 1, "-i", maison / "b.png", "-r", 16, "-frames:v", 40, "-pix_fmt", "yuv420p", maison / "g.mp4"])
    assert "Plan figé" in controle.measure_clip(maison / "g.mp4")


def test_note_severe_sur_un_defaut_majeur():
    r = {"defects": [], "matches": True, "realism": 8}
    grave = {**r, "defects": [{"kind": "mains", "severity": 3}]}
    assert controle.score(r) == 10 and controle.score(grave) < controle.PASS and controle.score({**r, "matches": False}) < controle.PASS
    # Cas réel : un tricératops à deux têtes, décrit par Gemma 4 comme « corps fusionnés » et « six au lieu de cinq ».
    assert controle.score({**r, "defects": [{"kind": "sujet", "severity": 2}, {"kind": "anatomie", "severity": 2}]}) < controle.PASS
    dessin = {**r, "realism": 0, "defects": [{"kind": "artificiel", "severity": 3}]}
    assert controle.score(dessin, photo=False) == 10 and controle.score(dessin) < 5


# --- moteurs, carte louée ---
@pytest.fixture
def louee():
    vus = []
    have = {f["dest"] for f in registry.BY_ID["z_image"]["files"] + registry.BY_ID["wan22_14b_hd"]["files"]}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            vus.append((self.path, self.headers.get("Authorization")))
            ok = self.headers.get("Authorization") == "Bearer " + config.load()["comfy_token"] and config.load()["comfy_token"]
            o = ({"devices": [{"type": "cuda", "name": "cuda:0 NVIDIA GeForce RTX 4090 : cudaMallocAsync", "vram_total": 24 * 2 ** 30}]} if self.path.endswith("system_stats")
                 else [d.split("/", 1)[1] for d in have if d.startswith(self.path.split("/")[-1] + "/")])
            self.send_response(200 if ok else 401)
            self.end_headers()
            self.wfile.write(json.dumps(o).encode() if ok else b"")

        def log_message(self, *_):
            pass
    s, url = serveur(H)
    comfy._seen = (0.0, "", None)
    yield url, vus
    s.shutdown()
    comfy._seen = (0.0, "", None)


def test_carte_louee(api, louee, monkeypatch):  # noqa: F811
    url, vus = louee
    monkeypatch.setattr(hardware, "gpu", lambda: {"name": "RTX 3060", "vram_total": 12288, "vram_used": 0, "vram_free": 12288})
    assert not comfy.remote() and api.put("/api/settings", json={"remote": True}).status_code == 400
    s = api.post("/api/remote/script", json={"packs": ["z_image", "wan22_14b_hd"]}).json()["script"]
    jeton = config.load()["comfy_token"]
    assert len(jeton) > 30 and jeton in s
    api.put("/api/settings", json={"comfy_url": url + "/", "comfy_token": "volé"})
    assert not vus and comfy._auth() == {}                             # enregistrée mais pas activée : aucun appel
    r = api.put("/api/settings", json={"remote": True}).json()
    assert r["comfy_token"] is True and jeton not in json.dumps(r) and config.load()["comfy_token"] == jeton
    e = api.get("/api/remote").json()
    assert e["ok"] and "4090" in e["name"] and set(e["packs"]) == {"z_image", "wan22_14b_hd"}
    t = {x["id"]: x for x in api.get("/api/engines").json()["tasks"]}
    hd = next(x for x in t["video"]["engines"] if x["id"] == "wan22_14b_hd")
    assert hd["ok"] and hd["fits"] and hd["where"] == "carte louée"
    api.put("/api/settings", json={"remote": False})
    hd = next(x for x in {x["id"]: x for x in api.get("/api/engines").json()["tasks"]}["video"]["engines"] if x["id"] == "wan22_14b_hd")
    assert not hd["ok"] and not hd["fits"] and "24 Go" in hd["too_big"]
    assert api.put("/api/settings", json={"comfy_url": "ftp://x"}).status_code == 400 and api.put("/api/settings", json={"video_engine": "sora"}).status_code == 400


def test_script_de_location_correct(maison):
    s = remote.script([p["id"] for p in remote.packs()])
    if not config.WINDOWS:      # sous Windows, « bash » n'est qu'un lanceur de WSL ; le script, lui, s'exécute sur une machine Linux
        assert subprocess.run(["bash", "-n"], input=s, text=True, capture_output=True).returncode == 0
    code = s.split("<<'FIN'\n")[1].split("\nFIN")[0]
    compile(code, "garde", "exec")


# --- bibliothèque ---
def test_personnage_reutilise_dans_une_autre_video(api, maison):  # noqa: F811
    a = api.post("/api/projects", json={"prompt": "x"}).json()["id"]
    c = api.patch(f"/api/projects/{a}", json={"script": {"characters": [{"name": "Léa", "look": "red hair", "voice": "femme-jeune"}]}}).json()["doc"]["script"]["characters"][0]
    png = maison / "p.png"
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=64x64", "-frames:v", 1, png])
    envoi = lambda **k: api.post(f"/api/projects/{a}/import", data={"kind": "character", "character": c["id"], **k}, files={"file": ("p.png", png.read_bytes())})
    assert envoi().status_code == 400 and envoi(consent="oui").status_code == 200
    x = api.post("/api/library", json={"project": a, "kind": "personnage", "item": c["id"]}).json()
    api.post("/api/library", json={"project": a, "kind": "personnage", "item": c["id"]})
    assert len(api.get("/api/library").json()) == 1
    x = api.get("/api/library").json()[0]
    p = api.post("/api/projects", json={"prompt": "y", "library": [x["id"]]}).json()
    n = p["doc"]["script"]["characters"][0]
    assert (n["name"], n["voice"], n["consent"]["accord"]) == ("Léa", "femme-jeune", True) and (pipeline.folder(p["id"]) / n["ref"]).exists()
    api.delete(f"/api/library/{x['id']}")
    assert library.listing() == [] and (pipeline.folder(p["id"]) / n["ref"]).exists()
    assert script._merge([n], [{"name": "léa"}, {"name": "Paul"}])[1:] == [{"name": "Paul"}]


def test_deux_tetes_et_preference_stable(monkeypatch, maison):
    from fdv.engines import llm
    rep = {"seen": "", "subjects": [{"what": "Triceratops", "left_end": "head", "right_end": "head", "heads": 2, "limbs": "4"}], "defects": [], "matches": True, "realism": 9, "fix": ""}
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: json.loads(json.dumps(rep)))
    f = maison / "a.png"
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x240", "-frames:v", 1, f])
    r = controle.review_image(f, "a herd")
    assert r["score"] < controle.PASS and "deux" not in r["fix"] and "2 têtes" in controle.words(r)
    choix = iter([1, 2, 1, 1])          # d'abord cohérent dans les deux ordres, puis toujours la première place
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"notes": ["", ""], "best": next(choix)})
    assert controle.prefer([f, f], "x") == 0 and controle.prefer([f, f], "x") is None


def test_cadrage_dit_une_seule_fois():
    for text, shot, rest in (("Close-up on Thomas's face, eyes full of anger", "gros_plan", "Thomas's face, eyes full of anger"),
                             ("Extreme close-up of a hand on a table", "tres_gros_plan", "A hand on a table"),
                             ("A wide shot of a kitchen at night", "plan_large", "A kitchen at night"),
                             ("A long wooden table in a kitchen", "aerien", "A long wooden table in a kitchen")):
        s = script.new_scene(visual=text, shot="aerien")
        script._framing(s)
        assert (s["shot"], s["visual"]) == (shot, rest)


def test_narrateur_se_tait_et_dialogues_relus(monkeypatch):
    a = script.new_scene(visual="x", narration="La nuit tombe.")
    b = script.new_scene(visual="y", narration="Il parle.", dialogue=[{"who": "a", "text": "Tu a tort...", "emotion": "colere"}])
    script._hush([a, b])
    assert (a["narration"], b["narration"]) == ("La nuit tombe.", "")
    monkeypatch.setattr(script.llm, "ask_json", lambda *x, **k: {"texts": ["La nuit tombe.", "PERSONNAGE : Tu as tort..."]})

    class C:
        check = staticmethod(lambda: None)
        progress = staticmethod(lambda *x: None)
    script._polish({}, [a, b], C)
    assert b["dialogue"][0]["text"] == "Tu as tort..." and b["narration"] == ""


def test_un_seul_visage_quand_un_des_deux_parle():
    s = script.new_scene(visual="Two brothers by a stove", characters=["a", "b"], dialogue=[{"who": "b", "text": "Non.", "emotion": "colere"}])
    r = script._one_speaker([s], [{"id": "a", "name": "Thomas"}, {"id": "b", "name": "Léon"}])[0]
    assert r["shot"] == "epaule" and r["visual"].startswith("Léon faces the camera") and "Thomas listens, seen only from behind" in r["visual"]


def test_contrechamp_decrit_celui_qui_repond():
    s = script.new_scene(visual="Thomas leans in close", characters=["a", "b"], dialogue=[{"who": w, "text": "Non.", "emotion": "colere"} for w in "ab"])
    r = script._one_speaker([s], [{"id": "a", "name": "Thomas"}, {"id": "b", "name": "Léon"}])
    assert r[0]["visual"] == "Thomas leans in close" and r[1]["visual"].startswith("Léon speaks, alone") and "Thomas" not in r[1]["visual"]


def test_plan_trop_long_coupe_en_deux_cadrages():
    a = "Le soleil se lève sur la plaine immense et les troupeaux avancent vers le fleuve."
    b = "Personne ne sait encore que le ciel va bientôt changer pour toujours au-dessus d'eux."
    r = script._short([script.new_scene(narration=f"{a} {b}", shot="plan_large", visual="x"), script.new_scene(narration=a, visual="y")])
    assert [s["narration"] for s in r] == [a, b, a]
    assert r[0]["shot"] == "plan_large" and r[1]["shot"] == "plan_moyen" and len({s["id"] for s in r}) == 3


def test_sons_revus_quand_l_image_change(monkeypatch):
    seen = []
    feu, calme = [script.new_scene(visual="Sleeping mammals", ambience="feu", sounds_old=x) for x in (True, False)]
    d = {"scenes": [feu, calme], "brief": {}}
    monkeypatch.setattr(pipeline, "doc_of", lambda pid: d)
    monkeypatch.setattr(pipeline, "patch_scene", lambda pid, sid, f: f(next(s for s in d["scenes"] if s["id"] == sid)))
    monkeypatch.setattr(pipeline.llm, "available", lambda: (True, ""))
    monkeypatch.setattr(script, "sounds_for", lambda sc, brief, check=None: seen.append(len(sc)) or [{"ambience": "nuit", "sounds": []}])

    class C:
        check = staticmethod(lambda: None)
        progress = staticmethod(lambda *x: None)
    pipeline._match_sounds(C, "p")
    assert seen == [1] and (feu["ambience"], feu["sounds_old"]) == ("nuit", False) and calme["ambience"] == "feu"


def test_resultat_ecrit_apres_le_signal_de_fin(monkeypatch, tmp_path):
    """ComfyUI envoie « execution_success » avant de remplir l'historique."""
    reads = []

    class WS:
        __enter__ = lambda self: self
        __exit__ = lambda *a: None
        recv = lambda self, timeout: json.dumps({"type": "execution_success", "data": {"prompt_id": "p"}})

    class R:
        status_code = 200

        def __init__(self, j=None):
            self.j = j
        json = lambda self: self.j
        raise_for_status = lambda self: None
        iter_bytes = lambda self: [b"image"]
        __enter__ = lambda self: self
        __exit__ = lambda *a: None

    def get(path, **k):
        reads.append(path)
        return R({} if len(reads) < 4 else {"p": {"outputs": {"out": {"images": [{"filename": "a.png"}]}}}})
    monkeypatch.setattr(comfy, "connect", lambda *a, **k: WS())
    monkeypatch.setattr(comfy, "_post", lambda *a, **k: R({"prompt_id": "p"}))
    monkeypatch.setattr(comfy, "_get", get)
    monkeypatch.setattr(comfy.httpx, "stream", lambda *a, **k: R())
    comfy.run({"out": {"class_type": "SaveImage", "inputs": {}}}, "out", tmp_path / "a.png")
    assert (tmp_path / "a.png").read_bytes() == b"image" and len(reads) == 4


def test_lieu_et_nombre_de_sujets_compares_dans_le_code(monkeypatch):
    vu = {"trees": "", "ground": "", "walls": "", "climate": "savane", "second": "desert", "people": 4}
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: dict(vu))
    neuf = lambda: {"defects": [], "matches": True, "realism": 8, "fix": "", "subjects": [{}] * 4}
    note = lambda r: controle.score(r, strict=True)
    r = neuf()
    controle._place(r, "", ["tempere"], 0)
    assert note(r) < controle.PASS and "oak" in r["fix"]
    r = neuf()
    controle._place(r, "", ["savane"], 3)
    assert "4 au lieu de 3" in controle.words(r) and note(r) < controle.PASS and r["fix"].startswith("exactly 3")
    r = {**neuf(), "subjects": [{}] * 3}
    controle._place(r, "", ["savane"], 3)            # un des deux comptes est juste : le doute profite à l'image
    assert note(r) == 10
    vu["people"] = 2
    r = neuf()
    controle._place(r, "", [], 1)                    # une silhouette de trop derrière un sujet seul : sans gravité
    assert note(r) >= controle.PASS
    mains = {**neuf(), "defects": [{"kind": "mains", "severity": 2}]}
    assert note(mains) < controle.PASS <= controle.score(mains)


def test_plan_anime_juge_sur_des_defauts_surs(monkeypatch, maison):
    """Cas réels de la RTX 3060 : liquide tombant du ciel et passant en jean refusés, fumée qui bouge et visage vu une seule fois acceptés."""
    f = maison / "p.mp4"
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x240:r=16", "-t", 5, "-pix_fmt", "yuv420p", f])

    def juge(lectures, wanted="a bowl", vrai=False):
        reps = iter(lectures)

        def rep(system, user, schema, **k):
            if "innocent" in schema["properties"]:
                return {"evidence": "", "innocent": "someone off camera", "real": vrai}
            return {"seen": "", "ordinary": [], "pours": "no", "defects": [], "alive": False, "newcomer": "no", "newcomer_fits": True} | next(reps)
        monkeypatch.setattr(controle.llm, "ask_json", rep)
        r = controle.review_clip(f, wanted, until=4)
        assert not (r["alive"] and any(d["kind"] in ("epoque", "apparition") and d["severity"] > 1 for d in r["defects"]))      # des intrus ne sauvent pas un plan
        return r["score"]
    jet = {"pours": "a stream of liquid from the sky"}
    assert juge([jet, jet]) < pipeline.KEEP_CLIP                                  # sans excuse possible
    assert juge([jet, jet], "Rain falls on a bowl") >= controle.PASS              # voulu par la scène
    assert juge([jet, {}]) >= controle.PASS and juge([jet, {}], vrai=True) < pipeline.KEEP_CLIP
    assert juge([{"alive": True}, {"alive": True, "newcomer": "soldiers with modern helmets", "newcomer_fits": False}]) < pipeline.KEEP_CLIP
    assert juge([{"newcomer": "man in a wool cloak"}, {}]) == 10
    grave = lambda kind, detail: {"defects": [{"kind": kind, "detail": detail, "severity": 3}]}
    assert juge([grave("apparition", "La matière tombe du vide"), grave("physique", "Le bol bascule seul")]) < pipeline.KEEP_CLIP      # deux genres, un même raté
    assert juge([grave("physique", "La fumée est parfaitement identique et figée"), grave("fusion", "Image is a static loop with zero movement.")], vrai=True) == 10
    assert juge([{"defects": [{"kind": "identite", "detail": "", "severity": 3}]}, {}]) >= controle.PASS


def test_gens_qui_marchent_jamais_figes(usine, monkeypatch):
    pid = prepare("cinema")
    monkeypatch.setattr(controle, "review_clip", lambda *a, **k: {"score": 4, "defects": [{"kind": "fusion", "detail": "une main", "severity": 2}], "fix": "", "tech": [], "seen": "", "alive": True})
    lancer("generate", pid)
    assert all(s["assets"]["clip"] and s["assets"]["clip"]["score"] == 4 for s in plans(pid))


def test_mains_toujours_ratees_eloignees_du_regard(usine, monkeypatch):
    pid = prepare("equilibre")
    n = len(plans(pid))
    main = {"score": 5, "defects": [{"kind": "mains", "where": "", "detail": "doigts fusionnés", "severity": 2}], "fix": "five fingers", "tech": [], "seen": "", "realism": 8, "matches": True}
    vu = []
    monkeypatch.setattr(controle, "review_image", lambda *a, **k: vu.append(1) or main)
    monkeypatch.setitem(pipeline.EFFORT, "equilibre", (2, 2, 0))
    lancer("generate", pid)
    assert len(usine.images) == 4 * n and "hands small in the frame" in usine.images[-1][0] and "hands small" not in usine.images[0][0]


def test_climat_rappele_au_generateur():
    d = {"brief": {"style": "photorealiste"}, "script": {"characters": [], "places": [{"id": "i", "name": "", "look": "Kitchen", "inside": True}], "intent": {"climats": ["tempere"]}}}
    assert "oak" in script.compose_prompt(d, script.new_scene(visual="A hut")) and "oak" not in script.compose_prompt(d, script.new_scene(visual="A hut", place="i"))


def test_interieur_decide_plan_par_plan():
    """Cas réel : un seul décor mêlant forêt, palissade et foyer, annoncé comme intérieur."""
    lieu = {"id": "v", "inside": True, "look": "Oak forest, wooden palisade. Interior: central hearth"}
    plan = lambda v: script.new_scene(visual=v, place="v")
    assert not cinema.indoors(plan("Mist over the thatched huts"), lieu) and cinema.indoors(plan("Inside a dark hut, a man works"), lieu)
    assert cinema.indoors(plan("Two men talk"), {"inside": True, "look": "Stone kitchen"}) and not cinema.indoors(plan("A ship at sea"), {"inside": True, "look": "Cabin"})
    d = {"script": {"places": [lieu], "intent": {"climats": ["tempere"]}}}
    assert pipeline.climates(d, plan("Mist over the thatched huts")) == ["tempere"] and pipeline.climates(d, plan("Inside a dark hut, a man works")) == []


def test_mouvement_sans_personne_absente_de_l_image():
    """Cas réel : la relecture avait retiré les soldats de l'image, pas du mouvement. Ils sont sortis des huttes, en uniforme moderne."""
    s = script.new_scene(visual="A misty valley with thatched huts", motion_prompt="Soldiers standing still in the mist")
    script._still_empty(s)
    assert "oldier" not in s["motion_prompt"] and not script.peopled(s)
    t = script.new_scene(visual="An old man by the fire", motion_prompt="The man lowers his head")
    script._still_empty(t)
    assert t["motion_prompt"] == "The man lowers his head"


def test_seconde_prise_sans_la_consigne_fautive(usine, monkeypatch):
    pid, vus, vrai = prepare("cinema"), [], comfy.clip
    db.edit_project(pid, lambda d: d["scenes"][0].update(visual="An empty valley", motion_prompt="Soldiers appear", characters=[]))
    monkeypatch.setattr(comfy, "clip", lambda prompt, *a, **k: vus.append(prompt) or vrai(prompt, *a, **k))
    usine.prises = [2] + [9] * len(plans(pid))
    lancer("generate", pid)
    assert "Soldiers appear" in vus[0] and "Soldiers" not in vus[-1] and "deserted" in vus[-1]


def test_prise_ratee_demandee_a_la_main_signalee(usine):
    pid = prepare("cinema")
    lancer("generate", pid)
    usine.prises = [2, 2, 2]
    sid = plans(pid)[1]["id"]
    assert lancer("clip", pid, scene=sid)["status"] == "done"
    assert plans(pid)[1]["assets"]["clip"]["score"] == 2
    assert any("Plan 2" in str(w) and "défaut visible" in str(w) for w in db.get_project(pid)["doc"]["warnings"])


def test_silences_de_jeu_quand_les_voix_sont_courtes():
    def doc(tail=0.0):
        voix = lambda s: {"voice": {"seconds": s, "lines": []}}
        r = [{"who": "a", "text": "Non.", "emotion": "colere"}]
        return {"brief": {**pipeline.BRIEF, "duration": 20, "format": "16:9"},
                "scenes": [script.new_scene(narration="La nuit tombe.", assets=voix(2.5), tail=tail)] + [script.new_scene(dialogue=r, assets=voix(2.5)) for _ in range(4)]}
    total = lambda d: sum(x["duration"] for x in render.layout(d))
    d = doc()
    avant = total(d)
    pipeline.breathe(d)
    assert avant < 16 and total(d) > avant + 4 and total(d) <= 20.2 and all(s["tail"] <= 1.6 for s in d["scenes"])
    d = doc(.3)
    pipeline.breathe(d)
    assert [s["tail"] for s in d["scenes"]] == [.3, 0, 0, 0, 0]                 # réglé à la main : rien n'est touché


def test_personne_n_est_dessine_deux_fois():
    """Cas réel : « Two brothers face each other » gardé à côté du contrechamp donnait 3 à 4 personnes au lieu de 2."""
    chars, d = [{"id": "a", "name": "Thomas"}, {"id": "b", "name": "Gabriel"}], [{"who": "b", "text": "Non.", "emotion": "colere"}]
    v = "Two brothers, Thomas and Gabriel, face each other across a table. An oil lamp burns."
    r = script._one_speaker([script.new_scene(visual=v, characters=["a", "b"], dialogue=d)], chars)[0]["visual"]
    assert "Two brothers" not in r and r.count("Thomas") == 1 and "Exactly two people" in r and "oil lamp" in r
    r = script._one_speaker([script.new_scene(visual="Gabriel leans in, his face inches from Thomas's.", characters=["b"], dialogue=d)], chars)[0]["visual"]
    assert r.startswith("Gabriel speaks") and "Thomas" not in r


def test_dialogue_personnages_lumiere_et_jeu():
    """Défauts vus sur le premier dialogue : inconnu à la place d'un personnage nommé, nuit puis plein jour, sourire sur une phrase dure."""
    chars = [{"id": "a", "name": "Thomas"}, {"id": "b", "name": "Gabriel"}]
    d = [{"who": "a", "text": "Non.", "emotion": "colere"}]
    sc = [script.new_scene(visual="Thomas clenches his teeth", characters=["a"], place="p", light="night, oil lamp"),
          script.new_scene(visual="Thomas, his face inches from Gabriel's", characters=["a"], place="p", light="bright noon", dialogue=d),
          script.new_scene(visual="A field", place="q", light="dawn")]
    script._seen(sc, chars)
    script._same_hour(sc)
    assert sc[1]["characters"] == ["a", "b"] and [s["light"] for s in sc] == ["night, oil lamp", "night, oil lamp", "dawn"]
    assert "no smile" in script.acting(sc[1]) and not script.acting(sc[0])


def test_pas_de_morceau_parle_pour_un_silence():
    assert [pipeline.talk_parts(x) for x in (2.64, 2.7, 5.52, 5.6, 8.4)] == [1, 2, 2, 3, 3]
    r = [{"who": "a", "text": "Non.", "emotion": "colere"}]
    d = {"brief": {**pipeline.BRIEF, "duration": 30, "format": "16:9"}, "scenes": [script.new_scene(dialogue=r, assets={"voice": {"seconds": 3.9, "lines": []}}) for _ in range(4)]}
    pipeline.breathe(d)
    for s, p in zip(d["scenes"][:-1], render.layout(d)):
        assert s["tail"] > .5 and pipeline.talk_parts(p["duration"]) == 2, (s["tail"], p["duration"])


def test_voix_selon_le_portrait_et_paroles_dites_par_le_personnage():
    assert script._gender("homme", "a 40 year old woman, grey eyes") == "femme" and script._gender("jeune femme", "young man, black hair") == "jeune homme"
    assert script._gender("homme âgé", "old man") == "homme âgé" and script._gender("femme", "weathered lighthouse keeper") == "femme"
    c = [{"id": "a", "name": "Sidonie"}]
    sc = [script.new_scene(narration="La tempête secoue la tour."), script.new_scene(narration="La lampe baisse. Elle murmure dans le noir : « Qui es-tu ? »", characters=["a"], emotion="peur"),
          script.new_scene(narration="On lit : « Danger »")]
    script._quotes(sc, c)
    assert sc[0]["narration"] == "La tempête secoue la tour. La lampe baisse." and sc[1]["narration"] == ""
    assert sc[1]["dialogue"] == [{"who": "a", "text": "Qui es-tu ?", "emotion": "peur"}] and not sc[2]["dialogue"]


def test_frere_sans_prenom():
    """Cas réel : « He looks down at his brother » avec un seul personnage déclaré donnait un deuxième homme sans tête."""
    c = [{"id": "a", "name": "Pierre"}, {"id": "b", "name": "Luc"}]
    sc = [script.new_scene(visual="Pierre stands by the sink. He looks down at his brother.", characters=["a"], dialogue=[{"who": "a", "text": "Non.", "emotion": "colere"}])]
    script._seen(sc, c)
    r = script._one_speaker(sc, c)[0]
    assert sc[0]["characters"] == ["a", "b"] and r["shot"] == "epaule" and "his brother" not in r["visual"] and "by the sink" in r["visual"]


def test_conversation_meme_pluie_sans_eclair_ni_slogan(monkeypatch):
    pluie = {"what": "heavy rain on the window", "when": "continu"}
    sc = [script.new_scene(place="p", light="lightning flashes through the window", ambience="pluie", sounds=[pluie], visual="Marc stands. A flash of lightning."),
          script.new_scene(place="p", light="x", dialogue=[{"who": "a", "text": "Non.", "emotion": "colere"}], sounds=[{"what": "hand on wood", "when": "debut"}])]
    script._same_hour(sc)
    sp = {"title": "Le Sang et la Terre", "look": "", "places": [{"name": "La cuisine", "look": "stone kitchen", "light": "bright lightning"}]}
    script._no_bolt({"prompt": "Deux frères se disputent"}, sp, sc)
    assert sc[1]["ambience"] == "pluie" and pluie in sc[1]["sounds"] and "lightning" not in (sc[0]["visual"] + sc[0]["light"] + sp["places"][0]["light"]).lower()
    rep = iter(["Le sol et le sang", "La Lampe de Marc"])
    monkeypatch.setattr(script.llm, "ask_json", lambda *a, **k: {"title": next(rep)})
    ctx = type("C", (), {"check": None})()
    script._title("", sp, sc, ctx)
    assert sp["title"] == "La Lampe de Marc"
    script._title("", sp, sc, ctx)                 # un titre sain n'est pas retouché


def test_exigence_ajoutee_sans_perdre_l_action(monkeypatch):
    sc = [script.new_scene(visual="Pierre slams his fist on the oak table")]
    monkeypatch.setattr(script.llm, "ask_json", lambda *a, **k: {"missing": [{"need": 0, "index": 0, "visual": "The scene takes place in 1920 in a farmhouse"}]})
    script._cover("", {"exigences": ["en 1920"]}, sc, type("C", (), {"check": None, "progress": lambda *a: None})())
    assert "slams his fist" in sc[0]["visual"] and "1920" in sc[0]["visual"]


def test_homme_sans_tete_et_fermeture_eclair(monkeypatch):
    """Vus sur le PC et notés 8,8 puis 10."""
    base = {"trees": "", "ground": "", "walls": "", "climate": "invisible", "second": "invisible", "people": 2, "zip": False, "fittings": ""}

    def kinds(period, **kw):
        monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: {**base, **kw})
        r = {"defects": [], "fix": "", "subjects": []}
        controle._place(r, "", [], 0, period=period)
        return [(d["kind"], d["severity"]) for d in r["defects"]]
    assert kinds(" 1920, France", zip=True) == [("epoque", 3)] and kinds(" 1920, France", fittings="a plastic tap") == [("epoque", 2)]
    assert not kinds(" 1920, France", fittings="no visible buttons, laces, or zippers") and not kinds(" 2020, France", zip=True)
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, images, **k: {"why": "", "covered": int(images == ["droite"])})
    r = {"defects": [], "fix": "", "subjects": []}
    controle._heads(r, ["gauche", "droite"])
    assert controle.score({**r, "matches": True, "realism": 9}, strict=True) < controle.PASS


def test_eclair_retire_avec_sa_lumiere():
    f = script._calm_sky
    assert f("Marc stands by the table. A lightning flash, illuminating the rustic kitchen with a cold, blue light.") == "Marc stands by the table. Heavy rain outside."
    assert f("Marc stands, lightning flashes outside.") == "Marc stands." and f("A quiet room, oil lamp.") == "A quiet room, oil lamp."
    assert "man" in f("Lightning strikes as the man turns.") and "ightning" not in f("Lightning strikes as the man turns.")


def test_etiquette_recopiee_jamais_lue():
    b = script.fiction.bare
    assert b("0. NARRATION: Huguette frotte la lentille.") == b("3. [plan 4] NARRATION : Huguette frotte la lentille.") == "Huguette frotte la lentille."
    assert b("12. [plan 5] Marc : Non.", "Marc") == b("Marc (en colère) : Non.", "Marc") == "Non."
    assert b("1912. Le navire part.") == "1912. Le navire part." and b("Il dit : non.") == "Il dit : non." and b("Marc : Non.") == "Marc : Non."


def test_pas_de_chenes_en_haute_mer():
    from fdv.engines import cinema
    z = lambda v, look="": cinema.zones({"visual": v}, {"look": look}, ["tempere"])
    assert z("A huge ocean liner steams through the night") == ["mer"] and z("Its bow sinks", "Open sea of the North Atlantic, calm water") == ["mer"]
    assert z("Inside the grand first-class dining hall of a 1912 ocean liner") == [] and z("Water bursts inside the hull") == []
    assert z("A lighthouse on a cliff above the sea") == ["mer", "tempere"] and z("A hut near oak trees", "Village by the sea") == ["tempere"] and z("Earth seen from orbit") == ["espace"]
    d = {"brief": {"style": "photorealiste"}, "script": {"characters": [], "places": [], "intent": {"climats": ["tempere"]}}}
    assert "oak" not in script.compose_prompt(d, script.new_scene(visual="An iceberg drifts at night")) and "oak" in script.compose_prompt(d, script.new_scene(visual="A village at dawn"))


def test_paquebot_en_pleine_mer(monkeypatch):
    base = {"trees": "none", "ground": "dark water", "walls": "", "climate": "continental_froid", "second": "polaire", "people": 0, "zip": False, "fittings": ""}
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: dict(base))
    vide = lambda **k: {"defects": [], "fix": "", "subjects": [], **k}
    r = vide()
    controle._place(r, "", ["mer"], 0)
    assert not r["defects"]
    base["trees"] = "oak trees"
    controle._place(r, "", ["mer"], 0)
    assert r["defects"][0]["kind"] == "lieu"
    rep = iter([3, 3, 3, 4, 0])                    # deux lectures fausses, puis une seule, puis illisible
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: {"number": next(rep)})
    r = [vide(things=[{"what": "funnels", "number": 4}]) for _ in range(3)]
    for x in r:
        controle._count(x, ["a", "b", "c"])
    assert [len(x["defects"]) for x in r] == [1, 0, 0] and "3 au lieu de 4" in r[0]["defects"][0]["detail"]


def test_reponse_coupee_sans_recommencer(monkeypatch):
    """Cas réel : devant un pont plein de silhouettes, le modèle écrivait 6 000 jetons, trois fois de suite."""
    from contextlib import contextmanager

    from fdv.engines import llm
    envois = []

    @contextmanager
    def stream(method, url, json, timeout):
        envois.append(json)
        yield type("R", (), {"status_code": 200, "iter_lines": lambda self: iter(['{"message": {"content": "{\\"why\\": \\"un homme, un homme"}}'])})()
    monkeypatch.setattr(llm, "available", lambda: (True, ""))
    monkeypatch.setattr(llm.httpx, "stream", stream)
    assert llm.ask_json("", "", {}, limit=400, silent={"covered": 0}) == {"covered": 0} and len(envois) == 1
    assert 400 in (envois[0].get("max_tokens"), envois[0].get("options", {}).get("num_predict"))


def test_mer_calme_lieu_vide_et_titre_dans_le_ciel(maison):
    from fdv.engines import cinema, subtitles, synth
    s = script.new_scene(visual="Two lifeboats on a flat dark ocean, empty of people", ambience="nuit")
    cinema.at_sea(s)
    assert s["ambience"] == "large" and not script.peopled(s) and synth.ambience("large", 2).any()
    s = script.new_scene(visual="A village at night", ambience="nuit")
    cinema.at_sea(s)
    assert s["ambience"] == "nuit" and script.peopled(script.new_scene(visual="Three men, no women"))
    # ciel uni et sombre au-dessus d'un navire clair et détaillé
    audio.ffmpeg(["-f", "lavfi", "-i", "color=0x101830:s=320x180", "-f", "lavfi", "-i", "testsrc2=s=320x110", "-filter_complex", "overlay=0:65", "-frames:v", 1, maison / "a.png"])
    audio.ffmpeg(["-f", "lavfi", "-i", "color=0x101830:s=320x180", "-frames:v", 1, maison / "b.png"])
    vu = [render._sky({"assets": {"image": {"file": f}}}, maison) for f in ("a.png", "b.png", "absent.png")]
    assert vu == [True, False, False]
    assert "\\an8" in subtitles.ass([], "aucun", 1920, 1080, title=("Titre", 0, 3), high=True) and "\\an8" not in subtitles.ass([], "aucun", 1920, 1080, title=("Titre", 0, 3))


def test_intrus_demande_par_le_mouvement(monkeypatch, maison):
    """Cas réel : le bloc de glace demandé, pris pour un anachronisme, coûtait une prise de six minutes."""
    f = maison / "c.mp4"
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=16:d=2", f])
    rep = {"seen": "", "ordinary": [], "pours": "no", "defects": [], "alive": True, "newcomer": "a large block of ice on the deck", "newcomer_fits": False}
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: {"evidence": "", "innocent": "", "real": False} if "chief inspector" in a[0] else json.loads(json.dumps(rep)))
    note = lambda m: controle.review_clip(f, "The bow grazes an iceberg\nMovement: " + m)["score"]
    assert note("a block of ice falls on the deck") > controle.PASS > note("the sea moves gently")


def test_fantome_dans_un_lieu_vide(monkeypatch, maison):
    """Cas réel : un passant à moitié transparent dans l'escalier vide, noté 0 puis 9,6."""
    from fdv.engines import cinema
    f = maison / "c.mp4"
    audio.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=16:d=2", f])
    lus = iter(["no", "a man in a dark suit"] * 2)
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: {"evidence": "", "innocent": "", "real": False} if "chief inspector" in a[0] else
                        {"seen": "", "ordinary": [], "pours": "no", "defects": [], "alive": False, "newcomer": next(lus), "newcomer_fits": True})
    assert controle.review_clip(f, "An empty staircase\nMovement: light", empty=True)["score"] < 5 < controle.review_clip(f, "A busy staircase\nMovement: light")["score"]
    s = script.new_scene(visual="Odile looks at the lamp inside the room", ambience="ville")
    cinema.at_sea(s, {"look": "Round lighthouse lantern room", "inside": True})
    assert s["ambience"] == "aucune"


def test_une_seule_heure_et_epoque_partout():
    """Phare dessiné en plein jour pour une nuit de tempête ; frère en jean parce que son plan n'avait pas de décor."""
    pl, sc = [{"light": "bright daylight, rain on the glass"}], [script.new_scene(light="warm oil lamp, morning sun"), script.new_scene()]
    script._one_hour("nuit", pl, sc)
    assert pl[0]["light"] == "night, dark outside, rain on the glass" and sc[0]["light"] == "night, dark outside, warm oil lamp" and sc[1]["light"] == "night, dark outside"
    script._one_hour("variable", pl, sc)
    assert sc[1]["light"] == "night, dark outside"
    d = {"brief": {"style": "photorealiste"}, "script": {"characters": [], "places": [], "intent": {"climats": ["tempere"], "epoque": "fin du XIXe siècle"}}}
    p = script.compose_prompt(d, script.new_scene(visual="A man lies on rocks below a lighthouse as waves crash"))
    assert "Period: fin du XIXe siècle" in p and "oak" not in p
    assert [x["what"] for x in script.no_voice([{"what": "soft whispers"}, {"what": "rain on glass"}])] == ["rain on glass"]


def test_replique_en_gros_plan_epoque_et_heroine():
    from fdv.engines import cinema
    r = [{"who": "a", "text": "Où est-il ?", "emotion": "peur"}]
    sc = [script.new_scene(shot="plan_large", place="p"), script.new_scene(shot="gros_plan", place="p", narration="La tempête gronde.", visual="An oil lamp flickers", ambience="feu", sounds=[{"what": "crackling of oil flame", "when": "continu"}]),
          script.new_scene(shot="gros_plan", place="p", characters=["a"], dialogue=r)]
    cinema.direct(sc, [{"id": "p", "look": "stone room", "inside": True}])
    assert not sc[1]["sounds"] and sc[2]["shot"] == "gros_plan" and sc[1]["shot"] == "plan_moyen" and sc[1]["ambience"] == "pluie"
    look = "Round stone room, oak floor, brass lamp. Period: 1890, only objects, windows and fittings of that time"
    d = {"brief": {"style": "photorealiste"}, "script": {"characters": [], "places": [{"id": "p", "look": look}], "intent": {"epoque": "1890"}}}
    for shot in ("gros_plan", "plan_large"):
        assert script.compose_prompt(d, script.new_scene(visual="x", place="p", shot=shot)).count("Period: 1890") == 1
    assert script._era("fin du XIXe siècle, pendant une longue nuit de tempête en Bretagne") == "fin du XIXe siècle"
    c = [{"id": "a", "name": "Huguette", "look": "a woman of fifty"}, {"id": "b", "name": "Malo", "look": "a young man"}]
    sc = [script.new_scene(visual="The woman steps back"), script.new_scene(visual="A crowd of men")]
    script._seen(sc, c)
    assert sc[0]["characters"] == ["a"] and not sc[1]["characters"]


def test_anachronismes_vus_et_consigne_positive(monkeypatch):
    vu = {"trees": "", "ground": "", "walls": "half-timbered walls", "climate": "invisible", "second": "invisible", "people": 1, "zip": False, "garments": "grey hoodie, wool trousers", "glass": True, "fittings": ""}
    monkeypatch.setattr(controle.llm, "ask_json", lambda *a, **k: vu)
    def voir(period):
        r = {"defects": [], "matches": True, "realism": 9, "fix": "", "subjects": [{}]}
        controle._place(r, "", [], 1, period=period)
        return controle.words(r)
    gaule = voir("Gaule, 52 av. J.-C.")
    assert "hoodie" in gaule and "vitres" in gaule
    assert not voir("2024, Paris") and "vitres" not in voir("1789, Paris")
    vu.update(garments="linen tunic, no hoodie", glass=False, walls="earth daub, not half-timbered")
    assert not voir("Gaule, 52 av. J.-C.")
    vu.update(chimney=True)
    assert "cheminée" in voir("Gaule, 52 av. J.-C.") and not voir("1789, Paris")
    assert controle._positive("remove all modern glass bottles") == ""
    assert controle._positive("clay jugs on the table, no glass bottles. exactly 2 people") == "clay jugs on the table. exactly 2 people"


def test_tenues_des_anonymes():
    sc = script.new_scene(visual="A man carries dry wood", shot="plan_moyen")
    doc = {"brief": {"style": "photorealiste"}, "script": {"characters": [{"id": "a", "name": "Ana", "look": "red dress"}], "places": [], "look": "", "intent": {"epoque": "Gaule, 52 av. J.-C.", "tenues": "checked wool cloaks, trousers"}}}
    assert "People wear checked wool cloaks" in script.compose_prompt(doc, sc)
    assert "People wear" not in script.compose_prompt(doc, {**sc, "characters": ["a"]})
    assert "People wear" not in script.compose_prompt(doc, {**sc, "visual": "Smoke over thatched roofs"})
    assert cinema.indoors({"visual": "Interior of a house, a woman in a plain wool dress"})
    assert not cinema.indoors({"visual": "A plain wool dress on an open plain"})


def test_geste_de_pres_jamais_de_dos():
    sc = [script.new_scene(visual="A woman grinds millet, seen from behind, in a mortar", shot="plan_moyen"), script.new_scene(visual="A guard seen from behind looks at the horizon", shot="plan_moyen")]
    cinema.direct(sc)
    assert sc[0]["visual"] == "A woman grinds millet, in a mortar" and "from behind" in sc[1]["visual"]

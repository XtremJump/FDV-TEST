import json
import random
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from fausses_plateformes import Faux

from fdv import audio, config, db, hardware, jobs, pipeline
from fdv.autopilot import accounts, checks, engine, learn, notify, publish, report, secret, seo, startup, store, thumb, topics, viral
from fdv.autopilot.platforms import meta, tiktok, youtube
from fdv.engines import llm, script
from fdv.jobs import UserError
from fdv.server import app


@pytest.fixture
def api():
    return TestClient(app, base_url="http://127.0.0.1:7865", headers={"x-fdv": "1"})


@pytest.fixture
def web(monkeypatch):
    f = Faux()
    for m, v in ((youtube, {"API": "/yt", "UPLOAD": "/ytup", "ANALYTICS": "/yta", "TOKEN": "/g/token", "REVOKE": "/g/revoke"}), (tiktok, {"API": "/tt"}), (meta, {"GRAPH": "/fb", "VIDEO": "/fbv", "RUPLOAD": "/ru"})):
        for k, x in v.items():
            monkeypatch.setattr(m, k, f.url + x)
    yield f
    f.s.shutdown()


class Ctx:
    _lo, _hi, project_id = 0, 1, None
    check = staticmethod(lambda: None)
    span = progress = staticmethod(lambda *a, **k: None)


def film(maison, name="v", seconds=4, size="1080x1920", sound=True):
    f = maison / f"{name}.mp4"
    audio.ffmpeg(["-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={seconds}"] + (["-f", "lavfi", "-i", f"sine=f=300:d={seconds}"] if sound else []) + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-af", "volume=8dB", f] if sound else ["-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={seconds}", "-c:v", "libx264", "-preset", "ultrafast", f])
    f.with_suffix(".srt").write_text("1\n00:00:00,100 --> 00:00:01,500\nBonjour\n\n2\n00:00:01,600 --> 00:00:03,000\nla suite\n", "utf-8-sig")
    return f


TEXT = "Le paquebot quitte le port au matin. Personne ne regarde les canots, il en manque pourtant la moitié. Quatre jours plus tard, la glace déchire la coque."


def projet(maison, text=TEXT, title="Le Titanic", video=True, **kw):
    doc = pipeline.new_doc({"prompt": title, "duration": 4, "truth": "invente", "type": "histoire"})
    doc["script"]["title"] = title
    doc["scenes"] = [script.new_scene(narration=t.strip() + ".", visual="a ship", seed=k + 1) for k, t in enumerate(text.rstrip(".").split("."))]
    if video:
        f = film(maison, "v" + str(random.random())[2:8], **kw)
        doc["render"] = {"file": str(f), "at": time.time() + 5, "duration": 4, "size": [1080, 1920]}
    return db.create_project(title, doc)["id"]


SEO = {"hook": "Il manquait la moitié des canots.", "titles": ["Titanic : la nuit des canots"], "title": "Titanic : la nuit des canots", "texts": {k: "Texte. Une question ?" for k in ("youtube", "tiktok", "instagram", "facebook")},
       "hashtags": [{"tag": "#Titanic", "relevance": 9}, {"tag": "#Naufrage", "relevance": 8}], "thumb_texts": ["20 CANOTS"]}


def compte(platform, **options):
    aid = db.new_id()
    store.add("accounts", id=aid, platform=platform, external={"youtube": "UC1", "tiktok": "o1", "instagram": "IG", "facebook": "PG"}[platform], name=platform, picture="", state="ok", options=options, created=time.time(), checked=time.time())
    secret.put(aid, access="bon", refresh="r", until=time.time() + 9999, user="u", scope="user.info.stats")
    return aid


def pret(maison, *platforms, **kw):
    pid = projet(maison, **kw)
    engine.adopt(pid)
    store.edit("videos", pid, seo=SEO)
    return pid, [compte(p) for p in platforms]


def travaille(lane="pub"):
    for _ in range(9):
        r = db.q("SELECT * FROM jobs WHERE status='queued' AND lane=? ORDER BY created LIMIT 1", lane)
        if not r:
            return
        jobs.execute(jobs.view(r[0]))


# --- mémoire ---
def test_memoire_gardee_apres_redemarrage(maison):
    store.save_settings({"on": True, "per_day": 3, "brand": {"color": "#112233"}})
    store.remember("lecon", "Titre", "corps", x=1)
    db.close()
    s = store.settings()
    assert s["on"] and s["per_day"] == 3 and s["brand"]["color"] == "#112233" and s["brand"]["font"] == "Anton"
    assert store.memory(("lecon",))[0]["data"] == {"x": 1}


def test_cles_jamais_en_clair_ni_dans_l_interface(maison, api):
    api.post("/api/pilote/keys/youtube", json={"client_id": "identifiant", "client_secret": "TRESSECRET"})
    compte("youtube")
    for u in ("/api/pilote/accounts", "/api/pilote/state", "/api/settings", "/api/pilote/history"):
        t = api.get(u).text
        assert "TRESSECRET" not in t and '"bon"' not in t
    for f in maison.rglob("*"):
        if f.is_file():
            assert b"TRESSECRET" not in f.read_bytes(), f
    assert secret.get("app:youtube")["client_secret"] == "TRESSECRET"


# --- connexion ---
def test_connexion_youtube(maison, api, web, monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda u: True)
    assert api.post("/api/pilote/connect/youtube").status_code == 400
    api.post("/api/pilote/keys/youtube", json={"client_id": "i", "client_secret": "s"})
    url = api.post("/api/pilote/connect/youtube").json()["url"]
    from urllib.parse import parse_qs, urlsplit
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert q["redirect_uri"] == "http://127.0.0.1:7865/connexion/youtube/" and q["code_challenge_method"] == "S256"
    assert "impossible" in api.get("/connexion/youtube/", params={"state": "faux", "code": "c"}).text
    assert "Ma chaîne" in api.get("/connexion/youtube/", params={"state": q["state"], "code": "c"}).text
    assert "impossible" in api.get("/connexion/youtube/", params={"state": q["state"], "code": "c"}).text      # un code ne sert qu'une fois
    a = api.get("/api/pilote/accounts").json()["accounts"]
    assert [x["state"] for x in a] == ["ok"] and store.settings()["accounts"] == [a[0]["id"]]
    assert store.q("SELECT followers FROM ap_audience")[0]["followers"] == 120


def test_erreur_de_connexion_sans_code_html(api):
    t = api.get("/connexion/youtube/", params={"error": "x", "error_description": "<script>alert(1)</script>"}).text
    assert "<script>" not in t


def test_connexion_meta_donne_page_et_instagram(maison, api, web):
    api.post("/api/pilote/keys/facebook", json={"app_id": "i", "app_secret": "s"})
    got = api.post("/api/pilote/connect/facebook", json={"token": "court"}).json()["accounts"]
    assert {a["platform"] for a in got} == {"facebook", "instagram"}
    assert secret.get(got[0]["id"])["access"] == "page"


def test_jeton_expire_renouvele_ou_reconnexion_demandee(maison, web):
    a = compte("youtube")
    secret.put(a, until=1)
    assert accounts.check(store.get("accounts", a))["state"] == "ok" and secret.get(a)["access"] == "neuf"
    secret.put(a, until=1)
    web.expire = True
    assert accounts.check(store.get("accounts", a))["state"] == "a_reconnecter"
    assert store.q("SELECT title FROM ap_notes")[0]["title"].startswith("YouTube")


# --- publication ---
def suivre(fid, now=None):
    store.edit("posts", fid, next_try=0)
    publish.tick(now)
    travaille()
    return store.get("posts", fid)


def test_youtube_reprend_apres_une_coupure_et_attend_la_confirmation(maison, web, monkeypatch):
    monkeypatch.setattr(youtube, "PART", 40_000)
    pid, (a,) = pret(maison, "youtube")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    web.coupe = 80_000
    q = suivre(p["id"])
    assert q["status"] == "programmee" and q["tries"] == 1 and len(web.recu["yt"]) >= 80_000
    avant = len(web.recu["yt"])
    q = suivre(p["id"])
    assert web.recu["yt"] == open(p["file"], "rb").read() and avant and q["status"] == "traitement" and q["published"] is None
    assert web.meta["status"]["containsSyntheticMedia"] is True
    suivre(p["id"])
    q = suivre(p["id"])
    assert q["status"] == "publiee" and q["url"] == "https://youtu.be/vid1" and q["published"]
    assert sum(x[1] == "/ytup/videos" for x in web.log) == 1


def test_youtube_garde_l_heure_meme_pc_eteint(maison, web):
    pid, (a,) = pret(maison, "youtube")
    at = time.time() + 7200
    p = publish.prepare(pid, [a], approve=True, at=at)[0]
    q = suivre(p["id"])
    assert web.meta["status"]["privacyStatus"] == "private" and "publishAt" in web.meta["status"]
    q = suivre(p["id"])
    assert q["status"] == "chez_plateforme"
    publish.cancel(p["id"])
    assert web.videos["vid1"]["privacyStatus"] == "private" and "publishAt" not in web.videos["vid1"] and store.get("posts", p["id"])["status"] == "annulee"


def test_youtube_garde_privee_n_est_pas_dite_publiee(maison, web):
    pid, (a,) = pret(maison, "youtube")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    web.prive = True
    for _ in range(3):
        q = suivre(p["id"])
    assert q["status"] == "privee" and "privée" in q["error"]


def test_tiktok_brouillon_puis_publiee_par_l_utilisateur(maison, web):
    pid, (a,) = pret(maison, "tiktok")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    q = suivre(p["id"])
    assert web.recu["tt"] == open(p["file"], "rb").read() and q["status"] == "traitement"
    web.tiktok = "SEND_TO_USER_INBOX"
    assert suivre(p["id"])["status"] == "a_finir"
    web.tiktok, web.prive = "PUBLISH_COMPLETE", True
    assert suivre(p["id"])["status"] == "privee"
    web.prive = False
    q = suivre(p["id"])
    assert q["status"] == "publiee" and q["external"] == "777" and q["url"].endswith("/777")


def test_tiktok_directe_refuse_une_visibilite_non_offerte(maison, web):
    pid, (a,) = pret(maison, "tiktok")
    store.edit("accounts", a, options={"mode": "directe", "visibility": "PUBLIC_TO_EVERYONE"})
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    q = suivre(p["id"])
    assert q["status"] == "echec" and "SELF_ONLY" in q["error"]


def test_gros_fichier_tiktok_en_morceaux(maison, web, monkeypatch):
    monkeypatch.setattr(tiktok, "MB", 1024)
    pid, (a,) = pret(maison, "tiktok")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    suivre(p["id"])
    assert web.tt["total_chunk_count"] > 1 and web.recu["tt"] == open(p["file"], "rb").read()


def test_instagram_en_deux_temps_jamais_deux_fois(maison, web):
    pid, (a,) = pret(maison, "instagram")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    q = suivre(p["id"])
    assert web.recu["ig"] == open(p["file"], "rb").read() and web.igmeta["media_type"] == "REELS"
    assert suivre(p["id"])["status"] == "traitement" and "ig" not in web.videos
    web.ig = "PUBLISHED"          # la mise en ligne avait réussi, mais sa réponse s'était perdue
    q = suivre(p["id"])
    assert q["status"] == "publiee" and "ig" not in web.videos and q["url"].startswith("https://www.instagram.com")


def test_facebook_reel(maison, web):
    pid, (a,) = pret(maison, "facebook")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    suivre(p["id"])
    assert web.recu["fb"] == open(p["file"], "rb").read() and "#Titanic" in web.videos["fb"]["description"]
    q = suivre(p["id"])
    assert q["status"] == "publiee" and q["url"] == "https://www.facebook.com/reel/1/"


def test_coupure_en_plein_envoi_reprise_au_redemarrage(maison, web):
    pid, (a,) = pret(maison, "facebook")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    store.edit("posts", p["id"], status="envoi")          # le PC s'est éteint pendant l'envoi
    assert suivre(p["id"])["status"] in ("traitement", "publiee")


def test_panne_de_la_plateforme_reessayee_puis_abandonnee(maison, web):
    pid, (a,) = pret(maison, "facebook")
    p = publish.prepare(pid, [a], approve=True, now=True)[0]
    web.panne = 99
    for _ in range(12):
        q = suivre(p["id"])
        if q["status"] == "echec":
            break
    assert q["status"] == "echec" and q["tries"] >= 5
    web.panne = 0
    publish.again(p["id"])
    assert suivre(p["id"])["status"] == "traitement"


def test_meme_video_jamais_deux_fois_sur_un_compte(maison, web):
    pid, (a,) = pret(maison, "facebook")
    assert len(publish.prepare(pid, [a], approve=True)) == 1 and publish.prepare(pid, [a], approve=True) == []


def test_rien_ne_part_sans_validation(maison, web):
    pid, (a,) = pret(maison, "facebook")
    p = publish.prepare(pid, [a], at=time.time() + 1)[0]
    publish.tick(time.time() + 9999)
    travaille()
    assert store.get("posts", p["id"])["status"] == "a_valider" and not web.log


# --- calendrier ---
def test_creneaux_respectent_jours_ecart_et_nombre(maison):
    a = compte("youtube")
    store.save_settings({"per_day": 2, "gap": 5, "hours": [9, 12, 18], "days": [0, 2]})
    pris = []
    for k in range(4):
        at, why = publish.slot(a)
        store.add("posts", id=str(k), project_id=str(k), account_id=a, platform="youtube", status="programmee", at=at, title="", created=0)
        pris.append(datetime.fromtimestamp(at))
    assert all(d.weekday() in (0, 2) and d.hour in (9, 18, 12) for d in pris) and why == "heures choisies par toi"
    par_jour = {}
    for d in pris:
        par_jour.setdefault(d.date(), []).append(d)
    assert all(len(v) <= 2 and (len(v) < 2 or abs((v[1] - v[0]).total_seconds()) >= 5 * 3600) for v in par_jour.values())
    assert "moins de" in publish.conflicts(a, pris[0].timestamp() + 60)


def test_publication_manquee_pc_eteint_reprogrammee(maison, web):
    pid, (a,) = pret(maison, "facebook")
    p = publish.prepare(pid, [a], approve=True, at=time.time() + 60)[0]
    publish.tick(time.time() + 6 * 3600)
    q = store.get("posts", p["id"])
    assert q["at"] > time.time() + 6 * 3600 and not web.log


# --- statistiques et apprentissage ---
def test_statistiques_et_retention(maison, web):
    pid, comptes = pret(maison, "youtube", "instagram", "facebook", "tiktok")
    for k, a in enumerate(comptes):
        p = store.get("accounts", a)["platform"]
        store.add("posts", id=p, project_id=pid, account_id=a, platform=p, status="publiee", at=0, title="t", external={"youtube": "vid1", "instagram": "MEDIA", "facebook": "FBV", "tiktok": "777"}[p], options={"seconds": 4}, created=0, published=time.time() - 3700)
    publish.tick()
    travaille()
    s = report.latest()
    assert s["youtube"]["views"] == 1000 and s["youtube"]["completion"] == .71 and s["youtube"]["followers"] == 4 and len(s["youtube"]["raw"]["curve"]) == 3
    assert s["instagram"]["completion"] == .25 and s["facebook"]["likes"] == 7 and s["tiktok"]["completion"] is None
    assert store.one("SELECT count(*) n FROM ap_comments")["n"] == 6 and not publish.due()


def resultats(n, note, compte_="C", debut=0, **features):
    """n publications de 72 heures ; note(k) donne les vues."""
    if not store.get("accounts", compte_):
        store.add("accounts", id=compte_, platform="youtube", external="x", name="Chaîne", state="ok", options={}, created=0, checked=time.time())
    for k in range(debut, debut + n):
        f = {d: v(k) if callable(v) else v for d, v in features.items()}
        i, at = f"{compte_}{k}", time.time() - (60 - k) * 86400
        store.add("videos", project_id=i, origin="autopilot", status="planifiee", features=f, test_id=f.get("essai"), created=at)
        store.add("posts", id=i, project_id=i, account_id=compte_, platform="youtube", status="publiee", at=at, title=i, created=at, published=at, hashtags=[])
        store.add("stats", post_id=i, at=at + 72 * 3600, age=72 * 3600, views=note(k), likes=note(k) * .05, comments=2, shares=1, completion=.5)


def test_apprend_ce_qui_marche_et_le_garde(maison):
    random.seed(1)
    resultats(24, lambda k: 5000 if k % 3 == 0 else 400 + k, hook=lambda k: "chiffre" if k % 3 == 0 else "question")
    db.close()
    b = learn.beliefs(learn.results(), "hook")
    assert b["chiffre"]["mean"] > .1 > b["question"]["mean"] and b["chiffre"]["n"] == 8
    tirages = [learn.choose("hook", ["chiffre", "question"], learn.results(), 0)[0] for _ in range(200)]
    assert tirages.count("chiffre") > 170
    tirages = [learn.choose("hook", ["chiffre", "question", "scene"], learn.results(), .5)[0] for _ in range(300)]
    assert 20 < tirages.count("scene") < 200          # un réglage jamais essayé garde sa chance
    learn.review()
    assert store.value("strategy")["prefer"]["hook"] == ["chiffre"]


def test_peu_de_donnees_ne_donne_pas_de_certitude(maison):
    resultats(5, lambda k: 90000 if k == 4 else 100, theme=lambda k: "espace" if k == 4 else "histoire")
    b = learn.beliefs(learn.results(), "theme")
    assert b["espace"]["level"] == "insuffisant" and b["espace"]["mean"] < .25
    assert "espace" not in str(learn.review()["prefer"])
    assert learn.hours("C")[0] == learn.START_HOURS and "pas encore assez" in learn.hours("C")[1]


def test_video_trop_recente_pas_comparee(maison):
    resultats(6, lambda k: 100)
    store.run("UPDATE ap_stats SET age=3600 WHERE post_id='C1'")
    assert "C1" not in [r["post"] for r in learn.results()]


def test_baisse_detectee_et_strategie_changee(maison):
    resultats(15, lambda k: 2000 if k < 10 else 150, theme="histoire")
    s = learn.review()
    assert s["drops"][0]["ratio"] < .2 and s["explore"] > store.settings()["explore"]
    assert "Baisse" in store.memory(("strategie",))[0]["body"]
    learn.review()
    assert len(store.memory(("strategie",))) == 1          # pas de changement, pas de nouvelle ligne


def test_essai_compare_conclut_ou_avoue_qu_il_ne_sait_pas(maison):
    t = learn.test_start({"hook": ["chiffre", "question"]})
    assert learn.test_start({"hook": ["chiffre", "question"]}) is None
    resultats(12, lambda k: 4000 + 100 * k if k % 2 else 200 + 10 * k, essai=t["id"], hook=lambda k: "question" if k % 2 else "chiffre")
    learn.review()
    r = store.get("tests", t["id"])
    assert r["status"] == "termine" and r["result"]["winner"] == "question"
    t = learn.test_start({"duration": [30, 60]})
    resultats(16, lambda k: 900 + 200 * (k // 2 % 2), debut=20, essai=t["id"], duration=lambda k: 30 if k % 2 else 60)
    learn.review()
    assert store.get("tests", t["id"])["result"]["winner"] is None and "Aucune différence" in store.get("tests", t["id"])["result"]["text"]


def test_score_compare_aux_vrais_resultats(maison):
    resultats(12, lambda k: 100 * 2 ** (k % 6), theme="espace")
    for k in range(12):
        store.edit("videos", f"C{k}", score={"total": 50 + 5 * (k % 6)})
    assert learn.calibration(learn.results())["value"] > .9


# --- contrôle, miniature ---
def test_controle_avant_publication(maison):
    pid = projet(maison)
    assert checks.run(pid)["ok"], checks.run(pid)["rows"]
    muet = projet(maison, "Un phare isolé guide les bateaux perdus dans la tempête. Le gardien écoute la radio toute la nuit.", "Phare", sound=False)
    assert "pas de son" in str(checks.run(muet)["rows"]) and not checks.run(muet)["ok"]
    petit = projet(maison, "Un désert immense cache une ville entière sous le sable.", "Désert", size="540x960")
    assert not checks.run(petit)["ok"]
    f = pipeline.doc_of(pid)["render"]["file"]
    data = open(f, "rb").read()
    open(f, "wb").write(data[:len(data) // 3])
    assert not checks.run(pid)["ok"]


def test_doublon_refuse(maison, web):
    pid, (a,) = pret(maison, "facebook")
    publish.prepare(pid, [a], approve=True)
    copie = projet(maison, title="Autre titre")
    engine.adopt(copie)
    store.edit("videos", copie, seo=SEO)
    with pytest.raises(UserError, match="même chose"):
        publish.prepare(copie, [a])


def test_miniature(maison):
    pid = projet(maison)
    base = pipeline.folder(pid)
    (base / "images").mkdir()
    for k, src in enumerate(("color=gray:s=768x1344", "testsrc2=s=768x1344")):
        audio.ffmpeg(["-f", "lavfi", "-i", src, "-frames:v", 1, base / f"images/{k}.png"])
    db.edit_project(pid, lambda d: [s["assets"].update(image={"file": f"images/{k}.png", "origin": "ia"}) for k, s in enumerate(d["scenes"][:2])])
    for style in learn.THUMBS:
        m = thumb.make(Ctx, pid, ["vingt canots {seulement}"], style)
        p = pipeline.render.probe(base / m["file"])
        assert (p["width"], p["height"]) == (1080, 1920) and m["scene"] == pipeline.doc_of(pid)["scenes"][1]["id"]
    assert thumb.make(Ctx, pid, [], "impact", "x", pipeline.doc_of(pid)["scenes"][0]["id"])["scene"] == pipeline.doc_of(pid)["scenes"][0]["id"]


# --- textes et score, avec un modèle remplacé ---
def ia(monkeypatch, *answers):
    left = list(answers)
    monkeypatch.setattr(llm, "available", lambda: (True, ""))
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: left.pop(0) if len(left) > 1 else left[0])


def test_hashtags_hors_sujet_et_passe_partout_ecartes(maison, monkeypatch):
    pid = projet(maison)
    base = {"accroche": "Il manquait des canots.", "titres": ["Titanic : 9999 morts", "Titanic : la nuit", "Le paquebot perdu"], "youtube": "a", "tiktok": "b", "instagram": "c", "facebook": "d", "mots_cles": ["titanic"], "question": "Et toi ?", "action": "Abonne-toi", "miniature": ["LA GLACE"],
            "hashtags": [{"tag": "#Titanic", "pertinence": 9}, {"tag": "titanic", "pertinence": 9}, {"tag": "#pourtoi", "pertinence": 10}, {"tag": "#cuisine", "pertinence": 2}, {"tag": "Histoire maritime !", "pertinence": 8}]}
    ia(monkeypatch, base)
    db.edit_project(pid, lambda d: d["brief"].update(truth="vrai"))
    s = seo.write(Ctx, pid)
    assert [t["tag"] for t in s["hashtags"]] == ["#Titanic", "#Histoiremaritime"] and len(s["dropped"]) == 2 and s["hashtags"][0]["seen"] is None
    assert not any("9999" in t for t in s["titles"]) and seo.NOTICE in s["texts"]["tiktok"]


def test_correction_qui_n_ameliore_rien_annulee(maison, monkeypatch):
    pid = projet(maison)
    note = lambda n: {"notes": {k: n for k in viral.PARTS}, "faiblesses": [{"plan": 2, "probleme": "mou", "consigne": "plus vif"}]}
    ia(monkeypatch, note(4), {"narration": "Regarde les canots : il en manque la moitié ce matin.", "visual": "v", "motion": "m"}, note(2))
    avant = [s["narration"] for s in pipeline.doc_of(pid)["scenes"]]
    r = viral.improve(Ctx, pid, goal=90)
    assert [s["narration"] for s in pipeline.doc_of(pid)["scenes"]] == avant and r["fixed"] == []
    ia(monkeypatch, note(4), {"narration": "Regarde les canots : il en manque la moitié ce matin.", "visual": "v", "motion": "m"}, note(8), note(8))
    r = viral.improve(Ctx, pid, goal=70)
    assert r["total"] > r["first"] and r["fixed"][0]["scene"] == 1


def test_sujets_mesures_et_sans_doublon(maison, monkeypatch):
    projet(maison, title="Le naufrage du Titanic", video=False)
    monkeypatch.setattr(topics, "gather", lambda s, c: ([{"text": "Une comète visible", "from": "presse", "url": "https://exemple.test/a", "heat": ""}], []))
    monkeypatch.setattr(topics, "popularity", lambda t, c=None: (None, "aucune page Wikipédia trouvée") if "Zorglub" in t else ({"page": t, "views": 90000, "rising": True}, ""))
    x = lambda n, t: {"numero": n, "titre": t, "angle": "surprise", "page": t, "theme": "espace", "type": "espace", "interet": 8, "captivant": 8, "fidelisation": 12, "pertinence": 7}
    ia(monkeypatch, {"sujets": [x(0, "La comète verte de décembre"), x(-1, "Naufrage du Titanic"), x(-1, "La cité de Zorglub"), x(-1, "La comète verte décembre")]})
    got = topics.search(Ctx)
    assert [t["title"] for t in got] == ["La comète verte de décembre"]
    m = got[0]["marks"]
    assert m["popularite"]["note"] > 8 and m["concurrence"]["note"] is None and m["fidelisation"]["note"] == 10 and got[0]["total"] > 70


# --- pilote ---
@pytest.fixture
def pilote(maison, monkeypatch, web):
    """Toute la chaîne, avec les générateurs remplacés : c'est l'enchaînement et les reprises qui sont testés."""
    monkeypatch.setattr(llm, "available", lambda: (True, ""))
    monkeypatch.setattr(hardware, "snapshot", lambda: {"gpu": None, "disk_free": 1e12})
    monkeypatch.setattr(report, "due", lambda: None)
    monkeypatch.setattr(engine, "_busy_since", 0)
    monkeypatch.setitem(engine.store.SETTINGS, "tests", False)
    faits = []

    def generate(ctx, stop_after_script=False, export=True):
        faits.append("script" if stop_after_script else "video")
        if getattr(web, "rate", 0) and not stop_after_script:
            web.rate -= 1
            raise UserError("carte occupée")

        def f(d):
            if stop_after_script:
                d["script"]["title"] = d["brief"]["prompt"].split(".")[0]
                d["scenes"] = [script.new_scene(narration=TEXT, visual="a", seed=1, cleared=pipeline.sentences(TEXT))]      # phrases prouvées
            else:
                v = film(maison, "p" + ctx.project_id)
                d["render"] = {"file": str(v), "at": time.time() + 5, "duration": 4, "size": [1080, 1920]}
        db.edit_project(ctx.project_id, f)

    def improve(ctx, hook=None):
        store.edit("videos", ctx.project_id, score={"total": 80, "first": 60, "fixed": [], "parts": {}, "weak": []})

    def prepare(ctx):
        store.edit("videos", ctx.project_id, seo=SEO, checks=checks.run(ctx.project_id), thumb="")
    for k, fn in (("generate", generate), ("ap_improve", improve), ("ap_prepare", prepare), ("ap_think", lambda ctx: None), ("ap_topics", lambda ctx, count=6: topics.add("Sujet trouvé " + db.new_id(), status="retenu"))):
        monkeypatch.setitem(jobs.HANDLERS, k, (fn, "gpu"))

    def tours(n=14):
        for _ in range(n):
            engine.step()
            travaille("gpu")
    return type("P", (), {"tours": staticmethod(tours), "faits": faits, "web": web})


def video():
    return store.one("SELECT * FROM ap_videos ORDER BY created DESC LIMIT 1")


def test_pilote_coupe_ne_fait_rien(pilote):
    topics.add("Un sujet", status="retenu")
    pilote.tours(4)
    assert not pilote.faits and not db.list_projects()


def test_pilote_du_sujet_a_la_validation(pilote):
    a = compte("facebook")
    store.save_settings({"on": True, "accounts": [a]})
    pilote.tours()
    v = video()
    assert v["status"] == "a_valider" and pilote.faits == ["script", "video"]
    assert [p["status"] for p in store.q("SELECT status FROM ap_posts")] == ["a_valider"] and not pilote.web.log
    assert store.memory(("decision",))


def test_pilote_autonome_publie_seul(pilote, api):
    a = compte("facebook")
    store.save_settings({"on": True, "accounts": [a], "autonomy": "complet"})
    pilote.tours()
    p = store.one("SELECT * FROM ap_posts")
    assert video()["status"] == "planifiee" and p["status"] == "programmee" and p["at"] > time.time()
    store.edit("posts", p["id"], at=time.time())
    publish.tick()
    travaille()
    assert suivre(p["id"])["status"] == "publiee"
    assert api.get("/api/pilote/dashboard").json()["totals"]["published"] == 1


def test_pilote_autonome_garde_pour_toi_une_video_douteuse(pilote, monkeypatch):
    a = compte("facebook")
    store.save_settings({"on": True, "accounts": [a], "autonomy": "complet"})
    monkeypatch.setitem(jobs.HANDLERS, "ap_improve", (lambda ctx, hook=None: store.edit("videos", ctx.project_id, score={"total": 30}), "gpu"))
    pilote.tours()
    assert video()["status"] == "a_valider" and store.one("SELECT status FROM ap_posts")["status"] == "a_valider"


def test_pilote_reprend_apres_un_arret_brutal(pilote):
    store.save_settings({"on": True, "accounts": []})
    topics.add("Sujet", status="retenu")
    store.keep("think", time.time())
    engine.step()
    j = db.q("SELECT * FROM jobs")[0]
    db.run("UPDATE jobs SET status='interrupted' WHERE id=?", j["id"])          # ce que fait le logiciel au démarrage suivant
    db.close()
    pilote.tours()
    assert video()["status"] == "a_valider" and len(db.list_projects()) == 1


def test_pilote_reessaie_puis_abandonne(pilote):
    store.save_settings({"on": True})
    topics.add("Sujet", status="retenu")
    store.keep("think", time.time())
    pilote.web.rate = 1
    for _ in range(20):
        pilote.tours(1)
        store.run("UPDATE ap_videos SET next_try=0")
    assert video()["status"] == "a_valider" and pilote.faits.count("video") == 2
    store.save_settings({"per_day": 5, "stock": 9})
    topics.add("Autre sujet", status="retenu")
    pilote.web.rate = 99
    for _ in range(20):
        pilote.tours(1)
        store.run("UPDATE ap_videos SET next_try=0")
    assert store.one("SELECT count(*) n FROM ap_videos WHERE status='echec'")["n"] >= 1


def test_creation_manuelle_passe_devant(pilote, maison):
    store.save_settings({"on": True})
    topics.add("Sujet", status="retenu")
    store.keep("think", time.time())
    engine.step()
    j = db.q("SELECT * FROM jobs")[0]
    db.run("UPDATE jobs SET status='running' WHERE id=?", j["id"])
    jobs.submit("generate", projet(maison, video=False), stop_after_script=True)
    engine.step()
    assert j["id"] in jobs._cancel
    jobs._cancel.discard(j["id"])
    db.run("UPDATE jobs SET status='cancelled' WHERE id=?", j["id"])
    pilote.tours()
    assert video()["status"] == "a_valider"          # mise en pause, puis reprise


def test_arret_demande_par_l_utilisateur_respecte(pilote):
    store.save_settings({"on": True})
    topics.add("Sujet", status="retenu")
    store.keep("think", time.time())
    engine.step()
    db.run("UPDATE jobs SET status='cancelled'")
    engine.step()
    assert video()["status"] == "refusee"


def test_plage_de_travail_et_disque(pilote, monkeypatch):
    h = datetime.now().hour
    store.save_settings({"on": True, "work_from": (h + 2) % 24, "work_to": (h + 3) % 24})
    pilote.tours(3)
    assert not pilote.faits and "plage" in store.value("blocked")
    store.save_settings({"work_from": 0, "work_to": 24})
    monkeypatch.setattr(hardware, "snapshot", lambda: {"gpu": None, "disk_free": 1e9})
    pilote.tours(3)
    assert not pilote.faits and "disque" in store.value("blocked")


def test_validation_du_scenario(pilote, api):
    store.save_settings({"on": True, "autonomy": "scenario"})
    topics.add("Sujet", status="retenu")
    pilote.tours()
    v = video()
    assert v["status"] == "attente_scenario" and pilote.faits == ["script"]
    assert api.post(f"/api/pilote/videos/{v['project_id']}/approve").status_code == 200
    pilote.tours()
    assert video()["status"] == "a_valider"


# --- interface ---
def test_adresses_de_l_interface(maison, api, web):
    pid, comptes = pret(maison, "youtube", "tiktok")
    publish.prepare(pid, comptes)
    resultats(12, lambda k: 100 * k + 50, theme="espace", hook="question")
    report.write("semaine")
    for u in ("options", "state", "dashboard", "topics", "projects", f"videos/{pid}", "posts", "hours", "accounts", "growth", "analytics", "history", "posts/C3/curve"):
        r = api.get("/api/pilote/" + u)
        assert r.status_code == 200, (u, r.text)
    p = api.get("/api/pilote/posts?status=a_valider").json()[0]
    assert api.patch(f"/api/pilote/posts/{p['id']}", json={"hashtags": ["mer !", "#Mer"], "at": time.time() + 9000}).json()["hashtags"] == ["#mer", "#Mer"]
    assert api.patch(f"/api/pilote/posts/{p['id']}", json={"at": 5}).status_code == 400
    assert api.post(f"/api/pilote/posts/{p['id']}/cancel").json()["status"] == "annulee"
    assert api.put("/api/pilote/settings", json={"per_day": 99}).status_code == 400
    assert api.put("/api/pilote/settings", json={"brand": {"color": "red;x"}}).status_code == 400
    assert api.put("/api/pilote/settings", json={"secret": 1}).status_code == 400
    assert api.put("/api/pilote/settings", json={"on": True, "durations": [45, 30]}).json()["settings"]["durations"] == [30, 45]
    assert TestClient(app, base_url="http://127.0.0.1").put("/api/pilote/settings", json={}).status_code == 403


def test_projet_manuel_inchange_par_le_pilote(maison, api):
    pid = projet(maison)
    avant = json.dumps(pipeline.doc_of(pid))
    api.get(f"/api/pilote/videos/{pid}")
    api.post(f"/api/pilote/videos/{pid}/check")
    engine.step()
    assert json.dumps(pipeline.doc_of(pid)) == avant


def test_fenetre_fermee_continue_seulement_si_utile(maison, monkeypatch):
    monkeypatch.setattr(startup, "touched", 0)
    assert not startup.stay()
    store.save_settings({"on": True})
    assert startup.stay()
    store.save_settings({"background": False})
    assert not startup.stay()


def test_sauvegarde_quotidienne(maison):
    store.remember("lecon", "x")
    engine.backup()
    f = next((config.HOME / "sauvegardes").glob("studio-*.db"))
    import sqlite3
    c = sqlite3.connect(f)
    assert c.execute("SELECT count(*) FROM ap_memory").fetchone()[0] == 1
    c.close()


def test_avis_non_repete(maison):
    notify.send("info", "a", "b")
    notify.send("info", "a", "b")
    assert store.one("SELECT count(*) n FROM ap_notes")["n"] == 1


def test_valider_apres_un_defaut_corrige(pilote, api):
    """Un défaut empêche de préparer les publications ; une fois corrigé, « Valider » les prépare vraiment."""
    a = compte("facebook")
    store.save_settings({"on": True, "accounts": [a]})
    pilote.tours()
    pid = video()["project_id"]
    store.run("DELETE FROM ap_posts")
    proof = db.get_project(pid)["doc"]["scenes"][0]["cleared"]
    db.edit_project(pid, lambda d: d["scenes"][0].update(cleared=[]))
    r = api.post(f"/api/pilote/videos/{pid}/approve")
    assert r.status_code == 400 and "preuve" in r.json()["detail"] and video()["status"] == "a_valider"
    db.edit_project(pid, lambda d: d["scenes"][0].update(cleared=proof))
    assert api.post(f"/api/pilote/videos/{pid}/approve").status_code == 200
    assert [p["status"] for p in store.q("SELECT status FROM ap_posts")] == ["programmee"] and video()["status"] == "planifiee"


def test_texte_modifie_suit_jusqu_a_la_validation(pilote, api):
    a = compte("facebook")
    store.save_settings({"on": True, "accounts": [a]})
    pilote.tours()
    pid = video()["project_id"]
    put = lambda t: api.patch(f"/api/pilote/videos/{pid}/seo", json={"title": t})
    put("Premier titre")
    assert store.one("SELECT title FROM ap_posts")["title"] == "Premier titre"
    api.post(f"/api/pilote/videos/{pid}/approve")
    put("Second titre")
    assert store.one("SELECT title FROM ap_posts")["title"] == "Premier titre"

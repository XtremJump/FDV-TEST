import hashlib
import http.server
import json
import threading

import pytest
from fastapi.testclient import TestClient

from fdv import config, downloads, pipeline
from fdv.engines import llm, script
from fdv.jobs import UserError
from fdv.server import app


@pytest.fixture
def api():
    return TestClient(app, base_url="http://127.0.0.1", headers={"x-fdv": "1"})


def serveur(handler):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}"


def test_site_exterieur_bloque(api):
    assert TestClient(app, base_url="http://127.0.0.1").post("/api/projects", json={}).status_code == 403
    assert TestClient(app, base_url="http://exemple.test").get("/api/options").status_code == 403


def test_fichiers_hors_du_projet_inaccessibles(api, maison):
    p = api.post("/api/projects", json={"prompt": "x"}).json()
    assert api.get(f"/media/{p['id']}/..%2f..%2freglages.json").status_code == 404
    assert api.get("/voix/..%2freglages.json").status_code == 404


def test_edition_d_un_projet(api):
    p = api.post("/api/projects", json={"mode": "texte", "source_text": "a"}).json()["id"]
    for _ in range(3):
        d = api.post(f"/api/projects/{p}/scenes", json={}).json()
    ids = [s["id"] for s in d["doc"]["scenes"]]
    assert [s["id"] for s in api.patch(f"/api/projects/{p}", json={"order": ids[::-1]}).json()["doc"]["scenes"]] == ids[::-1]
    assert api.patch(f"/api/projects/{p}", json={"order": ids[:1]}).status_code == 400
    assert api.patch(f"/api/projects/{p}/scenes/{ids[0]}", json={"inconnu": 1}).status_code == 400
    assert api.patch(f"/api/projects/{p}/scenes/{ids[0]}", json={"ambience": "foret"}).status_code == 400
    assert api.patch(f"/api/projects/{p}/scenes/{ids[0]}", json={"clip_speed": 99}).json()["doc"]["scenes"][-1]["clip_speed"] == 4
    assert len(api.delete(f"/api/projects/{p}/scenes/{ids[1]}").json()["doc"]["scenes"]) == 2


def test_faux_fichier_refuse(api):
    p = api.post("/api/projects", json={"prompt": "x"}).json()["id"]
    s = api.post(f"/api/projects/{p}/scenes", json={}).json()["doc"]["scenes"][0]["id"]
    r = api.post(f"/api/projects/{p}/import", data={"kind": "image", "scene": s}, files={"file": ("a.png", b"pas une image")})
    assert r.status_code == 400 and "illisible" in r.json()["detail"]


def test_clonage_sans_nom_message_clair(api):
    r = api.post("/api/voices/clone", data={"name": "", "consent": "oui"}, files={"file": ("a.wav", b"xx")})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)


def test_telechargement_repris_et_verifie(maison):
    data = bytes(range(256)) * 9000
    vus = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            a = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            vus.append(a)
            self.send_response(206 if a else 200)
            self.send_header("Content-Length", str(len(data) - a))
            self.send_header("X-Linked-Etag", '"' + (hashlib.sha256(data).hexdigest() if "bon" in self.path else "0" * 64) + '"')
            self.end_headers()
            self.wfile.write(data[a:])

        def log_message(self, *_):
            pass
    s, url = serveur(H)
    d = maison / "f.bin"
    d.with_name("f.bin.part").write_bytes(data[:1_000_000])
    downloads.fetch(url + "/bon", d, size=len(data))
    assert d.read_bytes() == data and vus == [1_000_000]
    with pytest.raises(UserError, match="abîmé"):
        downloads.fetch(url + "/mauvais", maison / "g.bin", size=len(data))
    assert not (maison / "g.bin").exists()
    s.shutdown()


def exemple(schema):
    """Plus petite réponse valide pour un schéma JSON."""
    t = schema.get("type")
    if "enum" in schema:
        return schema["enum"][0]
    if t == "object":
        return {k: exemple(v) for k, v in schema["properties"].items()}
    if t == "array":
        return [exemple(schema["items"]) for _ in range(max(1, schema.get("minItems", 1)))]
    if t in ("integer", "number"):
        return max(schema.get("minimum", 1), 20)
    return "La forêt brûle et le ciel devient noir au-dessus des plaines."


@pytest.mark.parametrize("fournisseur", ["ollama", "openai"])
def test_scenario_avec_un_serveur_local(maison, fournisseur):
    """Le protocole et la construction du scénario, avec un faux modèle : la qualité d'écriture se juge avec le vrai."""
    class H(http.server.BaseHTTPRequestHandler):
        def rep(self, o, pre=""):
            b = (pre + json.dumps(o) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self.rep({"models": [{"name": "m"}], "data": [{"id": "m"}]})

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if "format" in b:
                self.rep({"message": {"content": json.dumps(exemple(b["format"]))}})
            elif "response_format" in b:
                self.rep({"choices": [{"delta": {"content": json.dumps(exemple(b["response_format"]["json_schema"]["schema"]))}}]}, "data: ")
            else:
                self.rep({})

        def log_message(self, *_):
            pass
    s, url = serveur(H)
    config.save({"llm_url": url, "llm_model": "m", "llm_provider": fournisseur})
    llm._tags = (0, [])

    class C:
        check = staticmethod(lambda: None)
        progress = staticmethod(lambda *_: None)
    sc, scenes = script.write({**pipeline.BRIEF, "prompt": "La fin des dinosaures", "duration": 30}, [], C)
    assert sc["title"] and scenes and all(x["narration"] and x["visual"] for x in scenes)
    s.shutdown()
    llm._tags = (0, [])


def test_le_modele_d_un_autre_logiciel_reste_charge(maison):
    fermes = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self._r({"models": [{"name": "autre:7b"}, {"name": "m:latest"}]})

        def do_POST(self):
            fermes.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"])
            self._r({})

        def _r(self, o):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(o).encode())

        def log_message(self, *_):
            pass
    s, url = serveur(H)
    config.save({"llm_url": url, "llm_model": "m"})
    llm.release()
    s.shutdown()
    assert fermes == ["m:latest"]


def test_dossier_de_donnees_choisi(monkeypatch, tmp_path):
    monkeypatch.delenv("FDV_HOME")
    (tmp_path / "donnees.txt").write_text("\ufeff" + str(tmp_path / "gros disque") + "\n", "utf-8")
    monkeypatch.setattr(config, "CHOICE", tmp_path / "donnees.txt")
    assert config._default_home() == tmp_path / "gros disque"

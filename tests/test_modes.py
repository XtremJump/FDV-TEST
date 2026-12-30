import http.server
import threading

import pytest

from fdv import db, jobs, pipeline
from fdv.engines import demande, enquete, fiction, llm, script, verite
from fdv.jobs import UserError

SRC = [{"id": "S1", "title": "Titanic", "url": "https://a", "site": "Wikipédia", "date": "", "kind": "encyclopedie",
        "text": "Le Titanic heurte un iceberg le 14 avril 1912 à 23 h 40. Entre 1 490 et 1 520 personnes périssent."}]


class Ctx:
    check = staticmethod(lambda: None)
    progress = staticmethod(lambda *a: None)


def verdict(k, statut, quote="", fix="", source="S1"):
    return {"index": k, "statut": statut, "preuves": [{"source": source, "quote": quote}] if quote else [], "correction": fix}


def test_citation_inventee_refusee():
    assert verite.quoted("heurte un iceberg le 14 avril 1912", SRC[0]["text"])
    assert verite.quoted("« Entre 1 490 et 1 520 personnes périssent »", SRC[0]["text"])
    assert not verite.quoted("le capitaine Smith a pleuré sur la passerelle", SRC[0]["text"])
    assert not verite.quoted("un iceberg", SRC[0]["text"])


def test_phrase_non_prouvee_corrigee_puis_retiree(monkeypatch):
    seen = []

    def ask(system, user, schema, **_):
        if "avis" in schema["properties"]:
            n = schema["properties"]["avis"]["minItems"]
            return {"avis": [{"ok": "oui", "manque": ""}] * n}
        rows = [x.split(". ", 1)[1] for x in user.split("Phrases à vérifier :\n")[1].split("\n\nPour chaque")[0].split("\n")]
        seen.append(rows)
        out = []
        for k, t in enumerate(rows):
            if t == "Le Titanic heurte un iceberg le 14 avril 1912.":
                out.append(verdict(k, "prouve", "Le Titanic heurte un iceberg le 14 avril 1912"))
            elif t.startswith("Le capitaine"):
                out.append(verdict(k, "prouve", "Le capitaine Smith hurle de peur sur la passerelle"))       # citation inventée
            elif t.startswith("Deux mille"):
                out.append(verdict(k, "non_prouve", fix="Près de 1 800 personnes périssent."))
            elif t.startswith("Près de"):
                out.append(verdict(k, "prouve", "Entre 1 490 et 1 520 personnes périssent"))      # 1 800 n'est pas dans la source
            elif t.startswith("Et Napoléon"):
                out.append(verdict(k, "sans_fait"))       # un nom propre affirme toujours quelque chose
            else:
                out.append(verdict(k, "sans_fait"))
        return {"verdicts": out}
    monkeypatch.setattr(llm, "ask_json", ask)
    scenes = [script.new_scene(narration="La nuit est calme. Le Titanic heurte un iceberg le 14 avril 1912."), script.new_scene(narration="Le capitaine Smith hurle."),
              script.new_scene(narration="Deux mille personnes périssent. Et Napoléon regarde.")]
    kept, notes = verite.prove(scenes, SRC, Ctx)
    assert [s["narration"] for s in kept] == ["La nuit est calme. Le Titanic heurte un iceberg le 14 avril 1912."]
    assert kept[0]["proofs"] == [{"text": "Le Titanic heurte un iceberg le 14 avril 1912.", "source": "S1", "quote": "Le Titanic heurte un iceberg le 14 avril 1912"}]
    assert any("Napoléon" in n for n in notes)
    assert len(seen) == 2 and "La nuit est calme." not in seen[1]        # une phrase validée n'est pas redemandée
    kept[0]["narration"] += " Il coule en une heure."
    assert verite.pending(kept[0]) == ["Il coule en une heure."]


def test_second_avis_negatif(monkeypatch):
    monkeypatch.setattr(llm, "ask_json", lambda s, u, schema, **_: {"avis": [{"ok": "non", "manque": "la cause"}]} if "avis" in schema["properties"]
                        else {"verdicts": [verdict(0, "prouve", "Le Titanic heurte un iceberg le 14 avril 1912")]})
    v = verite.verify(["Le Titanic heurte un iceberg par imprudence."], SRC, Ctx)[0]
    assert not v["ok"] and "la cause" in v["why"]
    with pytest.raises(UserError, match="aucune phrase"):
        verite.prove([script.new_scene(narration="Le Titanic heurte un iceberg par imprudence.")], SRC, Ctx)


def test_actualite_une_seule_redaction():
    a = {"id": "S1", "site": "A", "kind": "presse", "text": "Un échange de 1400 prisonniers est annoncé à Kiev."}
    b = {"id": "S2", "site": "B", "kind": "presse", "text": "Un échange de 700 prisonniers est annoncé."}
    p = [{"source": "S1", "quote": "échange de 1400 prisonniers est annoncé à Kiev"}]
    assert verite._alone(p, [a, b])
    assert not verite._alone(p, [a, {**b, "text": "Kiev confirme : 1400 prisonniers rentrent."}])


def test_sans_source_rien_n_est_ecrit(maison, monkeypatch):
    monkeypatch.setattr(verite, "plan", lambda *_: {"fr": ["x"], "en": [], "mots": [], "domaine": "autre", "recent": False})
    monkeypatch.setattr(enquete, "collect", lambda *_: ([], ["Wikipédia ne répond pas."]))
    pid = db.create_project("t", pipeline.new_doc({"prompt": "Une histoire vraie", "truth": "vrai"}))["id"]
    j = jobs.submit("script", pid)
    jobs.execute(j)
    j = jobs.get(j["id"])
    assert j["status"] == "error" or j["status"] == "failed"
    assert "rien n'a été écrit" in j["error"] and not db.get_project(pid)["doc"]["scenes"]


def test_mode_et_type_coherents():
    assert verite.fit({"truth": "invente", "type": "actualite"})["type"] == "histoire"
    assert verite.fit({"truth": "vrai", "type": "histoire"})["type"] == "documentaire-histoire"
    assert verite.fit({"truth": "vrai", "type": "horreur"})["type"] == "horreur"
    assert not script.talks({"truth": "vrai", "type": "film", "prompt": "un dialogue entre deux marins"})
    assert demande.explicit("Raconte-moi une histoire vraie")["truth"] == "vrai"
    assert demande.explicit("Invente une histoire de pirates")["truth"] == "invente"
    assert "truth" not in demande.explicit("Un film de science-fiction") and "truth" not in demande.explicit("Un chat sur un toit")


def test_contradictions_corrigees(monkeypatch):
    replies = [{"erreurs": [{"ligne": 2, "probleme": "Elle est partie au plan 1", "texte": "La lettre de Maud est sur la table."}]}, {"erreurs": []}]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: replies.pop(0))
    b = {"promesse": "p", "regles": ["r"], "personnages": [], "lieux": ["l"], "chronologie": [], "indices": [], "fin": "f"}
    scenes = [script.new_scene(narration="Maud quitte l'île.", visual="A boat"), script.new_scene(narration="Maud est à table.", visual="A table")]
    assert fiction.check("s", b, scenes, [], Ctx) == []
    assert scenes[1]["narration"] == "La lettre de Maud est sur la table." and "Cohérence" in scenes[1]["corrected"] and not replies


@pytest.fixture
def site(monkeypatch):
    pages = {"/robots.txt": "User-agent: *\nDisallow: /prive", "/a": "<html><head><meta property='og:title' content='Un titre'><meta property='og:site_name' content='Le Site'>"
             "<meta property='article:published_time' content='2026-12-28T10:00'></head><body><nav><p>" + "Menu à ignorer entièrement ici " * 5 + "</p></nav><p>"
             + "Le volcan islandais est entré en éruption lundi matin selon les autorités. " * 3 + "</p><p>" + "Les habitants du village voisin ont été évacués dans la nuit. " * 3 + "</p></body></html>"}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path in pages
            self.send_response(302 if self.path == "/vers" else 200 if ok or self.path == "/prive" else 404)
            if self.path == "/vers":
                self.send_header("location", "http://192.168.1.1/")
            self.end_headers()
            self.wfile.write(pages.get(self.path, "").encode())

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    real = enquete.public
    monkeypatch.setattr(enquete, "public", lambda u: u.startswith("http://127.0.0.1:") or real(u))
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_lecture_d_un_article(site):
    w = enquete.Web()
    a = w.article(site + "/a", "lien", {"volcan"})
    assert (a["title"], a["site"], a["date"]) == ("Un titre", "Le Site", "2026-12-28")
    assert "évacués" in a["text"] and "Menu" not in a["text"]
    assert w.article(site + "/prive", "lien", {"volcan"}) is None          # robots.txt respecté
    with pytest.raises(enquete.httpx.UnsupportedProtocol):
        w.get(site + "/vers")                                              # jamais le réseau local


def test_adresses_locales_refusees():
    for u in ("http://127.0.0.1/", "http://192.168.1.1/", "file:///etc/passwd", "http://[::1]/", "http://localhost:7865/", "https://u:p@exemple.fr/"):
        assert not enquete.public(u)


def test_flux_piege_refuse():
    assert enquete.feed(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss><channel><item><title>&a;</title><link>https://a</link></item></channel></rss>') == []
    f = enquete.feed(b"<rss><channel><item><title>T</title><link>https://a</link><description>&lt;p&gt;Bonjour&lt;/p&gt;</description><pubDate>Mon, 28 Dec 2026 10:00:00 +0100</pubDate></item></channel></rss>")
    assert f == [{"title": "T", "text": "Bonjour", "url": "https://a", "date": "2026-12-28"}]


def test_annee_et_siecle_accordes():
    assert verite.period_errors("À la fin du Ier siècle av. J.-C., en 52 av. J.-C., Alésia tombe.")
    assert not verite.period_errors("Au milieu du Ier siècle av. J.-C., en 52 av. J.-C., Alésia tombe.")
    assert verite.period_errors("Au XIXe siècle, en 1912, le Titanic coule.") and not verite.period_errors("Au début du XXe siècle, en 1912, le Titanic coule.")
    assert not verite.period_errors("Au début du vingtième siècle, en 1912, il coule.") and verite.period_errors("À la fin du vingtième siècle, en 1912, il coule.")
    assert not verite.period_errors("En 1912, il coule. En 1985, on retrouve l'épave, à la fin du XXe siècle.")


def test_oeuvre_de_fiction_ecartee():
    from fdv.engines import research
    asterix = "Astérix, aussi connu sous le nom d'Astérix le Gaulois, est une série de bande dessinée française créée en 1959."
    assert research.is_fiction(asterix, "Village gaulois") and not research.is_fiction(asterix, "La bande dessinée Astérix")
    assert not research.is_fiction("Le Titanic est un paquebot transatlantique britannique qui fait naufrage en 1912. Un film en est tiré.", "Titanic")
    assert not research.is_fiction("Les Gaulois sont les peuples protohistoriques de la Gaule.", "Village gaulois")
    assert research.is_fiction("Le Village d'Astérix et Obélix (ou village gaulois) est un village fictif situé en Armorique.", "Village gaulois", "Village d'Astérix et Obélix")
    assert not research.is_fiction("The Colosseum is an ancient Roman amphitheatre in Rome.", "Colisée")
    assert not research.is_fiction(asterix, "Histoire de la création d'Astérix", "Astérix")
    assert research.is_fiction("Titanic est un film dramatique américain sorti en 1997.", "Naufrage du Titanic", "Titanic (film, 1997)")


def test_decor_mal_traduit_corrige(monkeypatch):
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"errors": [{"index": 1, "look": "scattered ceramic kraters and amphorae"}, {"index": 9, "look": "x" * 30}]})
    chars, places = [{"name": "A", "look": "a man in a wool cloak"}], [{"name": "Oppidum", "look": "scattered ceramic craters"}, {"name": "Gardé", "look": "z", "kept": True}]
    script._review_sets("s", {"prompt": "p"}, chars, places, "", Ctx)
    assert places[0]["look"] == "scattered ceramic kraters and amphorae" and chars[0]["look"] == "a man in a wool cloak" and places[1]["look"] == "z"


def test_faits_sans_citation_reelle_ecartes(monkeypatch):
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"faits": [{"fait": "Il heurte un iceberg.", "citation": "heurte un iceberg le 14 avril 1912"}, {"fait": "Il est rose.", "citation": "sa coque est peinte en rose vif"}]})
    f = verite.facts({"prompt": "Titanic"}, SRC, Ctx)
    assert [x["text"] for x in f] == ["Il heurte un iceberg."] and "[S1] Titanic" in verite.sheet(f, SRC)


def test_phrase_recopiee_redite_ou_gardee(monkeypatch):
    phrase = "Le Titanic heurte un iceberg le 14 avril 1912 à 23 h 40."
    assert verite._copied(phrase, SRC) and not verite._copied("Le 14 avril 1912, un iceberg déchire la coque.", SRC)
    for ok, attendu in ((True, "Ce 14 avril 1912, le paquebot percute un iceberg."), (False, phrase)):
        monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"textes": ["Ce 14 avril 1912, le paquebot percute un iceberg."]})
        monkeypatch.setattr(verite, "verify", lambda *a, **k: [{"ok": ok, "proofs": [{"source": "S1", "quote": "q"}], "why": "", "fix": ""}])
        s = script.new_scene(narration=phrase, proofs=[{"text": phrase, "source": "S1", "quote": "q"}], cleared=[phrase])
        verite.own_words([s], SRC, [], Ctx)
        assert s["narration"] == attendu and s["proofs"][0]["text"] == attendu and not verite.pending(s)


def test_recit_trop_court_complete_par_des_faits(monkeypatch):
    found = [{"id": "F1", "text": "a", "quote": "heurte un iceberg le 14 avril 1912", "source": "S1"}, {"id": "F2", "text": "b", "quote": "Entre 1 490 et 1 520 personnes périssent", "source": "S1"}]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"plans": [{"apres": 0, "narration": "Près de 1 500 personnes meurent dans cette nuit glaciale, au milieu de l'Atlantique Nord.", "visual": "Lifeboats", "motion": "m"}]})
    monkeypatch.setattr(verite, "prove", lambda s, *a: ([x.update(proofs=[{"text": "t", "source": "S1", "quote": found[1]["quote"]}]) or x for x in s], []))
    s = [script.new_scene(narration="Le Titanic heurte un iceberg.", proofs=[{"text": "t", "source": "S1", "quote": found[0]["quote"]}]), script.new_scene(narration="Il coule.", proofs=[])]
    out = verite.extend("s", s, SRC, found, 34, Ctx)
    assert [x["narration"].split()[0] for x in out] == ["Le", "Près", "Il"]


def test_histoire_reprise_jusqu_a_etre_comprise(monkeypatch):
    b = {"promesse": "p", "regles": ["r"], "personnages": [], "lieux": ["l"], "chronologie": [{"moment": "m", "evenement": "Odile demande l'heure au phare", "cause": "c"}], "indices": [], "fin": "Le phare s'éteint"}
    manque = [[0, 1, 7], []]

    def ask(system, user, schema, **_):
        p = schema["properties"]
        if "resume" in p:
            assert "Le phare s'éteint" not in user or len(manque) == 1      # le spectateur ne voit pas le projet
            return {"resume": "", "fin": "", "pas_compris": ""}
        if "manque" in p:
            return {"manque": manque.pop(0)}
        return {"plans": [{"narration": "NARRATION : Odile demande l'heure. Le phare s'éteint.", "repliques": [], "image": "A tall dark lighthouse at night", "mouvement": "rain"}]}
    monkeypatch.setattr(llm, "ask_json", ask)
    s = [script.new_scene(narration="Le vent hurle.", visual="A storm")]
    assert fiction.understood("s", b, s, [], Ctx) and not manque
    assert s[0]["narration"].startswith("Odile") and s[0]["visual"] == "A tall dark lighthouse at night" and s[0]["motion_prompt"] == "rain"


def test_prenoms_uses_remplaces():
    b = {"promesse": "Elara et son phare", "regles": [], "personnages": [{"nom": "Elara", "role": "gardienne", "veut": "partir", "cache": ""}, {"nom": "Mehdi", "role": "marin", "veut": "", "cache": ""}], "lieux": [],
         "chronologie": [{"moment": "", "evenement": "Elara parle", "cause": ""}], "indices": [], "fin": "Elara part"}
    r = fiction.rename(b)
    nom = r["personnages"][0]["nom"]
    assert nom in fiction.NAMES[:20] and r["fin"] == f"{nom} part" and r["personnages"][1]["nom"] == "Mehdi"


def test_chaque_evenement_est_confie_a_une_partie():
    b = {"chronologie": [{"evenement": x} for x in "abcde"], "fin": "z"}
    t = [fiction.part(b, k, 3) for k in range(3)]
    assert all(sum(f" {x} " in f" {p} ".replace(";", " ").replace(".", " ") for p in t) == 1 for x in "abcde") and "la fin : z" in t[2] and "la fin" not in t[0]


def test_deroule_sans_fait_repete(monkeypatch):
    found = [{"id": f"F{k}", "text": f"fait {k}", "quote": "q", "source": "S1"} for k in range(1, 5)]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"plans": [{"faits": ["F2", "F9"], "image": "La mer."}, {"faits": ["F2"], "image": "x"}, {"faits": ["F4.", "F1"], "image": ""}]})
    o = verite.outline("s", {"prompt": "p"}, found, 3, Ctx)
    assert [[f["id"] for f in p["faits"]] for p in o] == [["F2"], ["F4", "F1"]] and verite.beats(o).startswith("Plan 1 : fait 2 [S1] À l'image : La mer.")
    assert [f["id"] for f in verite.reserve(found, o, 3)] == ["F1", "F2", "F4"]


def test_meme_phrase_dite_une_seule_fois():
    s = [script.new_scene(narration="Le navire coule dans l'Atlantique Nord en 1912. Il fait froid."), script.new_scene(narration="Le navire Titanic coule dans l'Atlantique Nord en avril 1912. Les canots s'éloignent.")]
    verite._once(s)
    assert s[1]["narration"] == "Les canots s'éloignent." and s[0]["narration"].endswith("Il fait froid.")


def test_la_fin_est_toujours_dite():
    b = {"derniere_phrase": "Le bateau de son frère est rentré au port il y a dix ans."}
    s = [script.new_scene(narration="La lampe s'éteint.")]
    fiction.close(b, s)
    assert s[0]["narration"] == "La lampe s'éteint. " + b["derniere_phrase"]
    fiction.close(b, s)
    assert s[0]["narration"].count("port") == 1
    muet = [script.new_scene(narration="a b c"), script.new_scene()]
    fiction.close(b, muet)
    assert not muet[1]["narration"]


def test_arrondi_annonce_accepte():
    f = lambda t: not script.unsupported_numbers(t, SRC)
    assert f("Près de 1 500 personnes périssent.") and f("Plus de 1 400 morts.")
    assert not f("1 500 personnes périssent.") and not f("Près de 1 800 morts.") and not f("Plus de 1 600 morts.") and not f("Près de 15 iceberg.")


FAITS = [{"id": "F1", "text": "Le navire heurte un iceberg.", "quote": "Le Titanic heurte un iceberg le 14 avril 1912 à 23 h 40", "source": "S1"}]


def test_preuve_par_numero_de_fait_et_fait_de_secours(monkeypatch):
    def ask(system, user, schema, **_):
        if "avis" in schema["properties"]:
            return {"avis": [{"ok": "oui", "manque": ""}] * schema["properties"]["avis"]["minItems"]}
        assert "F1. Le navire" in user
        rows = [x.split(". ", 1)[1] for x in user.split("Phrases à vérifier :\n")[1].split("\n\nPour chaque")[0].split("\n")]
        return {"verdicts": [{"index": k, "statut": "prouve", "preuves": ["F1", "F9"], "correction": ""} if "heurte" in t or "frappe" in t else {"index": k, "statut": "non_prouve", "preuves": [], "correction": ""} for k, t in enumerate(rows)]}
    monkeypatch.setattr(llm, "ask_json", ask)
    a, b = script.new_scene(narration="L'iceberg frappe la coque."), script.new_scene(narration="Le géant chancelle.")
    b["planned"] = ["Le navire heurte un iceberg."]
    kept, cut = verite.prove([a, b], SRC, Ctx, 3, FAITS)
    assert kept[0]["proofs"][0]["quote"] == FAITS[0]["quote"] and not cut
    assert kept[1]["narration"] == "Le navire heurte un iceberg." and kept[1]["proofs"]


def test_plan_long_separe_avec_ses_preuves():
    un, deux = "Le navire heurte un iceberg dans la nuit glaciale du 14 avril.", "Les canots de sauvetage partent à moitié vides dans l'obscurité totale."
    s = script.new_scene(narration=f"{un} {deux}")
    s.update(proofs=[{"text": un, "source": "S1", "quote": "q"}, {"text": deux, "source": "S2", "quote": "r"}], cleared=[un, deux], planned=[])
    a, b = verite.split([s])
    assert [p["text"] for p in a["proofs"]] == [un] and b["sources"] == ["S2"] and a["moved"] and b["moved"] and "planned" not in b


def test_actualite_sans_sujet_part_des_vrais_titres(monkeypatch):
    head = {"title": "Des forêts sous la glace", "text": "Antarctique", "url": "https://x.fr/1", "date": "2026-12-18", "site": "x.fr", "sites": 1}
    asked, seen = [], {}

    def ask(system, user, schema, **_):
        asked.append(user)
        if "numero" in schema["properties"]:
            return {"numero": 0, "sujet": "Des fossiles de forêts sont trouvés sous la glace."}
        return {"fr": ["Antarctique"], "en": ["antarctic forest"], "mots": ["glace"], "domaine": "science", "recent": len(asked) == 1, "ouvert": len(asked) == 1}
    monkeypatch.setattr(llm, "ask_json", ask)
    monkeypatch.setattr(enquete, "headlines", lambda science, check: [head])
    monkeypatch.setattr(enquete, "collect", lambda p, l, c: (seen.update(p) or [{**SRC[0], "text": "t"}], []))
    b = {"prompt": "Une actu science", "type": "actualite"}
    verite.investigate(b, Ctx)
    assert seen["lead"]["url"] == head["url"] and seen["recent"] and "Des fossiles de forêts" in b["prompt"]


def test_conditionnel_de_la_source_respecte(monkeypatch):
    assert all(verite.conditional(t) for t in ("cet écosystème stockerait 50 tonnes", "ils pourraient", "il serait mort", "cela permettrait", "elle aurait", "il viendrait", "researchers say it may help"))
    assert not any(verite.conditional(t) for t in ("il montrait la carte", "un extrait", "le navire se retirait", "il entrait", "elle respirait", "il ouvrait", "le portrait", "ils espéraient"))
    q = [{"source": "S1", "quote": "cet écosystème stockerait environ 50 000 tonnes de carbone chaque année"}]
    assert verite.overstated("Il stocke 50 000 tonnes de carbone.", q) and not verite.overstated("Il stockerait 50 000 tonnes.", q) and not verite.overstated("Il stocke, selon les chercheurs, 50 000 tonnes.", q)
    f = [{"id": "F1", "text": "x", "source": "S1", "quote": q[0]["quote"]}]

    def ask(system, user, schema, **_):
        if "phrase" in schema["properties"]:
            return {"phrase": "Il stockerait 50 000 tonnes de carbone."}
        return {"verdicts": [{"index": 0, "statut": "prouve", "preuves": ["F1"], "correction": ""}]}
    monkeypatch.setattr(llm, "ask_json", ask)
    v = verite.verify(["Il stocke 50 000 tonnes de carbone."], [{**SRC[0], "text": q[0]["quote"]}], Ctx, f)[0]
    assert not v["ok"] and v["fix"].startswith("Il stockerait")


def test_recit_trop_long_raccourci_sans_perdre_l_essentiel(monkeypatch):
    s = [script.new_scene(narration=" ".join([f"mot{k}"] * 20)) for k in range(5)]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"ordre": [4, 2, 1, 3, 0]})
    out = verite.trim(s, 70, {"prompt": "p"}, Ctx)
    assert out == [s[0], s[1], s[3]] or out == [s[0], s[1], s[2], s[3]]
    assert verite.trim(s[:3], 70, {"prompt": "p"}, Ctx) == s[:3]


def test_une_seule_redaction_un_seul_avertissement():
    s = [script.new_scene(narration="a") for _ in range(4)]
    for x in s:
        x["checks"] = ["Rapporté par une seule rédaction : « a »"]
    assert len(verite.lone(s)) == 1 and not any(x["checks"] for x in s)


def test_page_entiere_lue_par_parties(monkeypatch):
    from fdv.engines import research
    page = research.whole("Le Titanic est un paquebot britannique qui coule en 1912.\n== Naufrage ==\n" + "Les canots partent à moitié vides dans la nuit glaciale. " * 90 + "\n== Au cinéma ==\n" + "Un film raconte cette histoire avec beaucoup d'effets. " * 90 + "\n== Notes ==\nUne très longue note de bas de page qui ne sert à rien du tout.")
    assert "note de bas" not in page and [t for t, _ in verite.parts(page)][:2] == ["Début de la page", "Naufrage"]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"lire": [1, 1, 99]})
    t = verite.read({"prompt": "Titanic"}, {"title": "Titanic", "text": page}, 6000, Ctx)
    assert "canots" in t and "paquebot" in t and "film" not in t
    assert all(len(c) <= 9000 for c in verite.chunks("mot " * 10 + "\n" + "\n".join(["x" * 3000] * 9))) and "".join(verite.chunks("a\nb")) == "a\nb"
    n = verite.near([{"id": "S1", "text": "\n".join(["Rien à voir ici."] * 2000 + ["Les canots partent vides."])}], ["Les canots partent."], 500)
    assert n[0]["text"] == "Les canots partent vides."


def test_moins_de_garde():
    q = [{"quote": "il coule en moins de trois heures, à 2 h 20"}]
    assert verite.bounded("Le navire sombre en seulement trois heures.", q) == "Le navire sombre en moins de trois heures."
    assert not verite.bounded("Le navire sombre en moins de trois heures.", q) and not verite.bounded("Il coule à 2 h 20.", q)


def test_sujet_et_annee_nommes_au_debut(monkeypatch):
    f = [{"id": "F1", "text": "Le Titanic heurte un iceberg en 1912.", "quote": "Le Titanic heurte un iceberg le 14 avril 1912 à 23 h 40", "source": "S1"}]

    def ask(system, user, schema, **_):
        if "phrase" in schema["properties"]:
            return {"phrase": "En 1912, le Titanic file dans la nuit."}
        if "avis" in schema["properties"]:
            return {"avis": [{"ok": "oui", "manque": ""}]}
        return {"verdicts": [{"index": 0, "statut": "prouve", "preuves": ["F1"], "correction": ""}]}
    monkeypatch.setattr(llm, "ask_json", ask)
    s = [script.new_scene(narration="Un géant avance. Il fait froid."), script.new_scene(narration="La glace approche.")]
    for x in s:
        x.update(proofs=[], cleared=[])
    verite.opening("s", s, SRC, f, {"_subject": "Titanic", "_year": "1912"}, Ctx)
    assert s[0]["narration"] == "En 1912, le Titanic file dans la nuit. Il fait froid." and s[0]["moved"]


def test_image_et_mouvement_refaits_apres_une_coupe(monkeypatch):
    un, deux = "La tempête secoue la grande tour de pierre blanche.", "Sidonie ajuste lentement la mèche de la vieille lampe à huile."
    s = script._short([script.new_scene(narration=f"{un} {deux}", visual="A woman trims a lamp wick in a tower", motion_prompt="hands move")])
    assert len(s) == 2 and s[1]["twin"]
    seen = []
    monkeypatch.setattr(llm, "ask_json", lambda sy, u, *a, **k: seen.append(u) or {"plans": [{"image": "A stone lighthouse in a violent storm", "mouvement": "waves crash"}, {"image": "A woman trims a lamp wick in a tower", "mouvement": "hands move"}]})
    verite.match_images("s", s, Ctx, "Tempête")
    assert s[0]["visual"].startswith("A stone") and s[0]["motion_prompt"] == "waves crash" and "aucune, à créer" in seen[0] and not s[1].get("twin")


def test_derniere_phrase_raconte_au_lieu_de_philosopher(monkeypatch):
    b = {"fin": "Le corps de son frère est enfermé dans le mur du phare.", "promesse": "Où est son frère ?", "personnages": [{"nom": "Sidonie", "role": "gardienne"}]}
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"phrases": ["Le phare ne guide pas les vivants, il garde les morts.", "Son frère était enfermé dans le mur du phare depuis dix ans.", "La vérité dort dans la pierre.", ""]})
    assert fiction.last_words("s", b, Ctx).startswith("Son frère était enfermé")


def test_un_fait_garde_sa_date(monkeypatch):
    f = [{"id": "F1", "text": "La coque se brise.", "quote": "la coque se brise juste après 2 h 18 du matin", "source": "S1", "when": "15 avril 1912, 2 h 18"},
         {"id": "F2", "text": "César attaque.", "quote": "Jules César entre en Gaule avec ses légions", "source": "S1", "when": "58 avant J.-C."}]
    src = [{**SRC[0], "text": "La coque se brise juste après 2 h 18 du matin, l'arrière sombre à 2 h 20. Jules César entre en Gaule avec ses légions. Alésia tombe en 52."}]

    def ask(system, user, schema, **_):
        if "avis" in schema["properties"]:
            return {"avis": [{"ok": "oui", "manque": ""}] * schema["properties"]["avis"]["minItems"]}
        return {"verdicts": [{"index": k, "statut": "prouve", "preuves": [p], "correction": ""} for k, p in enumerate(["F1", "F1", "F2", "F2"])]}
    monkeypatch.setattr(llm, "ask_json", ask)
    v = verite.verify(["Le navire se brise à 2 h 20.", "La coque se brise après 2 h 18.", "En cinquante-deux avant notre ère, César attaque.", "En cinquante-huit avant notre ère, César attaque."], src, Ctx, f)
    assert [x["ok"] for x in v] == [False, True, False, True] and "52" in v[2]["why"]


def test_citation_d_un_seul_tenant():
    page = "La coque se brise juste après 2 h 18 du matin. " + "Des témoins racontent autre chose sur le pont. " * 12 + "L'arrière du navire sombre enfin à 2 h 20."
    assert verite.solid("La coque se brise juste après [...] sombre à 2 h 20") == "La coque se brise juste après"
    assert not verite.quoted("La coque se brise juste après 2 h 18 du matin. L'arrière du navire sombre enfin à 2 h 20", page)
    assert verite.dated("2 h 18", page) and not verite.dated("1914", page)
    assert verite.digits("En mille neuf cent douze, il fait froid.") == "En 1912, il fait froid."


def test_histoire_resserree_a_la_duree(monkeypatch):
    s = [script.new_scene(narration="mot " * 20, visual="a") for _ in range(6)]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"plans": [{"narration": "NARRATION : Sidonie allume la lampe.", "repliques": [], "image": f"A woman lights lamp number {k}", "mouvement": "m"} for k in range(6)]})
    fiction.condense("s", {}, s, [], 70, Ctx)
    assert all(x["narration"] == "Sidonie allume la lampe." for x in s)


def test_sources_du_lieu_et_du_sujet_gardees(monkeypatch):
    got = [{"title": t, "site": "W", "date": "", "text": "x", "kind": "encyclopedie", "frame": f} for t, f in (("Guerre des Gaules", 0), ("Gaulois (peuples)", 0), ("Gaule romaine", 0), ("Oppidum", 1))]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"keep": [0]})
    assert [s["title"] for s in verite.select({"prompt": "p", "_subject": "Gaulois"}, got, Ctx)] == ["Guerre des Gaules", "Oppidum", "Gaulois (peuples)"]


def test_fin_deja_dite_remplacee_sans_repetition():
    b = {"derniere_phrase": "La lumière dessine sur le mur la silhouette de son frère Loïc, mort en mer."}
    s = [script.new_scene(narration="Garance pleure. L'éclat dessine sur le mur le frère mort en mer.")]
    fiction.close(b, s)
    assert s[0]["narration"] == "Garance pleure. " + b["derniere_phrase"]


def test_une_question_est_dite_a_l_image(monkeypatch):
    chars, b = [{"id": "a", "name": "Garance", "voice": "femme"}], {"promesse": "p", "regles": [], "personnages": [], "lieux": [], "chronologie": [], "indices": [], "fin": "f"}
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"plan": 2, "qui": "Garance", "replique": "« Loïc, où es-tu ? »", "image": "One woman faces the lamp, speaking softly"})
    s = [script.new_scene(narration=f"Phrase {k}.") for k in range(3)]
    fiction.speak("s", {"prompt": "Une gardienne dont la lumière répond à ses questions"}, b, s, chars, Ctx)
    assert s[1]["dialogue"][0]["text"] == "Loïc, où es-tu ?" and not s[1]["narration"] and s[1]["characters"] == ["a"]
    muet = [script.new_scene(narration="x") for _ in range(3)]
    fiction.speak("s", {"prompt": "Un renard traverse la forêt"}, b, muet, chars, Ctx)
    assert not any(x["dialogue"] for x in muet)


def test_catastrophe_cause_et_bilan_obligatoires(monkeypatch):
    f = [{"id": "F1", "text": "Le navire quitte Southampton.", "quote": "q1", "source": "S1", "role": "autre"}, {"id": "F2", "text": "Le navire heurte un iceberg.", "quote": "q2", "source": "S1", "role": "cause"},
         {"id": "F3", "text": "Près de 1 500 personnes périssent.", "quote": "q3", "source": "S1", "role": "bilan"}, {"id": "F4", "text": "Il fait froid.", "quote": "q4", "source": "S1"}]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"plans": [{"faits": ["F1"], "image": ""}, {"faits": ["F4"], "image": ""}]})
    o = verite.outline("s", {"prompt": "p", "_drama": True}, f, 2, Ctx)
    assert {x["id"] for p in o for x in p["faits"]} == {"F1", "F2", "F3", "F4"}
    s = [script.new_scene(narration="Le navire quitte Southampton."), script.new_scene(narration="La nuit tombe.")]
    out = verite.essential(s, f, {"_drama": True})
    assert [x["narration"] for x in out] == ["Le navire quitte Southampton.", "Le navire heurte un iceberg.", "La nuit tombe.", "Près de 1 500 personnes périssent."]
    assert verite.essential(out, f, {"_drama": True}) == out and verite.essential(s, f, {}) == s


def test_wikipedia_attente_respectee(monkeypatch):
    from fdv.engines import research
    waits, answers = [], [(429, {"retry-after": "34"}), (200, {})]

    class R:
        def __init__(self, code, headers):
            self.status_code, self.headers = code, headers

        def raise_for_status(self):
            assert self.status_code == 200

        def json(self):
            return {"ok": 1}

    class Client:
        def get(self, *a, **k):
            return R(*answers.pop(0))
    monkeypatch.setattr(research, "_pause", lambda s, c=None: waits.append(s))
    research._PAGES.clear()
    assert research._call(Client(), "fr", titles="A") == {"ok": 1} and 35 in waits
    assert research._call(Client(), "fr", titles="A") == {"ok": 1} and not answers        # déjà lue : aucune nouvelle demande
    research._PAGES.clear()


def test_bilan_exige_un_nombre_de_morts():
    f = [{"id": "F1", "text": "Le navire coule en moins de 3 heures.", "quote": "q", "source": "S1", "role": "bilan", "force": 3}, {"id": "F2", "text": "Entre 1 490 et 1 520 personnes périssent.", "quote": "q", "source": "S1", "role": "autre", "force": 2}]
    assert verite.key_fact(f, "bilan")["id"] == "F2" and verite.key_fact(f[:1], "bilan") is None


def test_scene_reconstituee_annoncee(monkeypatch):
    demande_ = "La veille d'une bataille, dans un village gaulois en 52 avant J.-C."
    assert not verite.invented("Une femme ranime le feu dans la hutte.", demande_, []) and verite.invented("Une femme attend Brennos.", demande_, []) and verite.invented("Trente cavaliers arrivent.".replace("Trente", "30"), demande_, [])
    monkeypatch.setattr(llm, "ask_json", lambda s, u, schema, **k: {"phrase": "Imaginons un village gaulois, à l'aube, en 52 avant notre ère."} if "phrase" in schema["properties"] else {"instant": "oui", "anachronisme": "non"} if "instant" in schema["properties"] else {"verdicts": [{"index": 0, "statut": "non_prouve", "preuves": [], "correction": ""}]})
    kept, cut = verite.prove([script.new_scene(narration="Une femme ranime le feu.")], SRC, Ctx, 3, FAITS, demande_)
    assert kept[0]["nature"] == "reconstitution" and not cut
    verite.announce("s", kept, {"prompt": demande_}, demande_, Ctx)
    assert kept[0]["narration"] == "Imaginons un village gaulois, à l'aube, en 52 avant notre ère. Une femme ranime le feu."
    long = script.new_scene(narration="Une femme broie du millet.")
    long.update(proofs=[], cleared=[])
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"phrase": "Imaginons un village " + "et un autre village " * 8})
    verite.announce("s", [long], {"prompt": demande_}, demande_, Ctx)
    assert long["narration"].startswith("Imaginons cette scène, reconstituée")


def test_noms_de_la_demande_permis_dans_une_scene():
    d = "La veille d'une bataille contre les Romains, dans un village gaulois, 52 avant J.-C."
    assert not verite.invented("Imaginons un village de la Gaule, en cinquante-deux avant notre ère.", d, []) and not verite.invented("On attend la légion des Romains.", d, [])
    assert verite.invented("Une femme attend Vercingétorix.", d, []) and verite.invented("Imaginons un village, en 58.", d, [])


def test_plans_dates_remis_dans_l_ordre():
    p = lambda t, w: {"faits": [{"text": t, "when": w}], "image": ""}
    o = verite.by_date([p("choc", "14 avril 1912, 23 h 40"), p("froid", ""), p("lancement", "31 mai 1911"), p("naufrage", "15 avril 1912, 2 h 20")])
    assert [x["faits"][0]["text"] for x in o] == ["lancement", "froid", "choc", "naufrage"]
    assert verite.moment("52 avant J.-C.") == (-52, 0, 0, 0) and verite.moment("à l'aube") is None


def test_brouillard_et_lune_dementis():
    s = {"visual": "A steamship glides through thick white fog under a full moon, icebergs ahead", "light": "pale moonlight, cold blue tones"}
    verite.sky([], [{"text": "Une nuit sans lune, une mer d'huile."}], [(s, ("visual", "light"))])
    assert "fog" not in s["visual"] and "moon" not in s["visual"] + s["light"] and "icebergs ahead" in s["visual"] and "cold blue" in s["light"]
    garde = {"visual": "A village in the morning mist"}
    verite.sky([], [{"text": "Un village au bord d'une rivière."}], [(garde, ("visual",))])
    assert garde["visual"].endswith("mist")


def test_page_de_l_evenement_en_premier(monkeypatch):
    from fdv.engines import research
    assert enquete.subject("La vraie histoire du naufrage du Titanic") == "naufrage du Titanic" and not enquete.subject("La veille d'une bataille contre les Romains, à l'aube, dans un village gaulois en 52")
    got = [{"title": t, "site": "W", "date": "", "text": "x", "kind": "encyclopedie"} for t in ("Below Deck", "Époque édouardienne", "Naufrage du Titanic")]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"keep": [0]})
    assert verite.select({"prompt": "La vraie histoire du naufrage du Titanic"}, got, Ctx)[0]["title"] == "Naufrage du Titanic"
    assert research.is_fiction("Below Deck est une émission de télé-réalité américaine diffusée depuis 2013.", "navire")


def test_redite_retiree(monkeypatch):
    s = [script.new_scene(narration=t) for t in ("Le choc survient.", "Les femmes et les enfants embarquent.", "On évacue d'abord les femmes et les enfants.", "Le navire sombre.")]
    for x in s:
        x["proofs"] = []
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"redites": [{"garde": 2, "retire": 1}, {"garde": 9, "retire": 0}]})
    assert [x["narration"] for x in verite.echoes(s, Ctx)] == ["Le choc survient.", "On évacue d'abord les femmes et les enfants.", "Le navire sombre."]


def test_detail_d_une_scene_garde_sa_source():
    s = script.new_scene(narration="Une femme remue un chaudron de bronze.")
    s.update(proofs=[], details=[{"text": "Les Gaulois cuisinent dans des chaudrons.", "quote": "la viande cuit dans un chaudron", "source": "S2"}, {"text": "Le rempart est en bois.", "quote": "rempart de bois", "source": "S1"}])
    verite.sourced([s])
    assert s["sources"] == ["S2"] and s["proofs"][0]["detail"] and "details" not in s


def test_point_ajoute_sans_perdre_la_preuve():
    s = script.new_scene(narration="Il coule. Il fait froid")
    s.update(proofs=[{"text": "Il fait froid", "source": "S1", "quote": "q"}], cleared=["Il coule.", "Il fait froid"])
    verite.dot([s])
    assert s["narration"] == "Il coule. Il fait froid." and s["proofs"][0]["text"] == "Il fait froid." and not verite.pending(s)


def test_maison_ronde_seulement_si_une_source_le_dit():
    a, b = {"visual": "Smoke rises from round thatched huts"}, {"visual": "Smoke rises from round thatched huts"}
    verite.sky([], [{"text": "Les maisons sont en bois."}], [(a, ("visual",))])
    verite.sky([], [{"text": "Des huttes de forme circulaire."}], [(b, ("visual",))])
    assert "round" not in a["visual"] and "thatched huts" in a["visual"] and "round" in b["visual"]


def test_images_identiques_refaites(monkeypatch):
    s = [script.new_scene(narration=f"Phrase {k}.", visual=v) for k, v in enumerate(("A ship at sea at night", "Lifeboats lowered by crew", "Lifeboats lowered by crew"))]
    n = []
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: n.append(1) or {"plans": [{"image": "A tall iceberg in calm dark water", "mouvement": "slow drift"}]})
    verite.match_images("s", s, Ctx)
    assert s[2]["visual"].startswith("A tall iceberg") and len(n) == 1


def test_phrase_raccourcie_a_la_coupe_reste_verifiee():
    long = "Une femme remue un chaudron en métal, tandis que la fumée monte vers le toit."
    s = {"narration": "Une femme remue un chaudron en métal.", "proofs": [], "cleared": [long], "checks": []}
    assert verite.pending(s) == []
    s["narration"] = "Le navire se brise en deux."
    s["cleared"] = ["Le navire se brise en deux, selon plusieurs témoins."]
    assert verite.pending(s) == ["Le navire se brise en deux."]          # la réserve a disparu
    s["cleared"] = ["Le navire se brise en trois."]
    assert verite.pending(s)

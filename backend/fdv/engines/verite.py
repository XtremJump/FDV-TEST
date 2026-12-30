"""Mode « Histoire vraie » : on cherche d'abord, on n'écrit que ce que les sources disent, et chaque phrase doit montrer sa preuve.
Le modèle propose une citation ; le logiciel vérifie lui-même qu'elle existe dans la source, puis un second jugement, sans contexte, dit si elle suffit."""
import re
from datetime import date

from ..jobs import UserError
from . import enquete, llm
from .demande import plain
from .voice.textfr import sentences

NEVER_TRUE = {"film", "court-metrage", "histoire", "publicite", "commercial", "musical", "gaming"}
MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
RULES = """Tout ce qui est dit doit être vrai et se trouver dans les sources. Si une information manque, ne la dis pas : n'invente rien pour combler un vide, ni cause, ni sentiment, ni détail, ni transition trompeuse.
Raconte avec tes propres mots, comme on raconte à voix haute : ne recopie jamais une phrase d'une source, et ne récite pas une fiche. Choisis les faits qui surprennent, touchent ou font voir la scène, et relie-les dans l'ordre où ils se sont passés.
Ne prête aucune parole ni pensée à une personne réelle. Une hypothèse est dite comme une hypothèse, un désaccord entre sources est dit comme un désaccord, et une date remplace « hier » ou « récemment ».
Dans les images, montre des lieux, des objets et des gestes. Une personne réelle et récente n'est jamais nommée ni montrée de face : silhouette, dos ou mains seulement. """


def today() -> str:
    d = date.today()
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def factual(brief) -> bool:
    from .script import TYPES
    t = brief.get("truth")
    return t == "vrai" or t != "invente" and TYPES.get(brief["type"], ("", False))[1]


def fit(brief) -> dict:
    """Le mode choisi passe avant le type : pas de fiction déguisée en actualité, ni de conte présenté comme vrai."""
    from .script import TYPES
    b, t = dict(brief), brief.get("truth")
    if t == "vrai" and b["type"] in NEVER_TRUE:
        b["type"] = "documentaire-histoire"
    if t == "invente" and TYPES.get(b["type"], ("", False))[1]:
        b["type"] = "histoire"
    return b


def plan(brief, ctx) -> dict:
    from .script import S, _arr, _enum, _obj
    r = llm.ask_json(f"Tu es documentaliste. Nous sommes le {today()}. Tu prépares une recherche de sources fiables, sans répondre toi-même au sujet.", f"""Demande : « {brief['prompt']} »

« fr » : 2 à 4 titres d'articles d'encyclopédie probables, en français, du plus précis au plus large. Des noms propres et des noms d'événements, pas des phrases.
« en » : 1 ou 2 recherches en anglais de 2 à 4 mots.
« mots » : 3 à 8 mots isolés qui figurent forcément dans un article sur ce sujet.
« domaine » : « science » si le sujet relève des sciences ou de la médecine, sinon « histoire », « actualite » ou « autre ».
« recent » : vrai seulement si le sujet s'est passé ces trois derniers mois, ou si la demande veut les dernières nouvelles.
« ouvert » : vrai si la demande veut une actualité sans dire laquelle (« une actu du jour », « une découverte récente »), faux si elle nomme un événement, une personne, un lieu ou un objet précis.""",
                     _obj(fr=_arr(S, 1, 4), en=_arr(S, 1, 2), mots=_arr(S, 1, 8), domaine=_enum(["science", "histoire", "actualite", "autre"]), recent={"type": "boolean"}, ouvert={"type": "boolean"}), temperature=.2, check=ctx.check)
    r = {**r, **{k: [x.strip() for x in r[k] if x.strip()] for k in ("fr", "en", "mots")}}
    r["recent"] = r["recent"] or r["domaine"] == "actualite" or brief["type"] == "actualite"
    if brief["type"] == "documentaire-science":
        r["domaine"] = "science"
    return r


def pick(brief, science, ctx) -> dict | None:
    """« Une actualité », sans dire laquelle : le modèle ne connaît pas les nouvelles, il choisit parmi les vrais titres du moment."""
    from .script import I, S, _obj
    heads = enquete.headlines(science, ctx.check)
    if not heads:
        return None
    r = llm.ask_json(f"Tu es rédacteur en chef. Nous sommes le {today()}.", f"""Demande : « {brief['prompt']} »

Titres publiés ces derniers jours :
{chr(10).join(f"{k}. {x['title']} ({x['site']}, {x['date']}{', repris par ' + str(x['sites']) + ' rédactions' if x['sites'] > 1 else ''}) : {x['text'][:140]}" for k, x in enumerate(heads))}

Choisis le titre qui répond le mieux à la demande : un événement ou une découverte précis, marquant pour le grand public, qui se raconte en images, de préférence repris par plusieurs rédactions. Écarte les conseils pratiques, les opinions, les publicités, les tests de produits et les listes.
« numero » : son numéro. « sujet » : ce qui s'est passé, en une phrase, d'après ce titre seulement.""", _obj(numero=I, sujet=S), temperature=.2, check=ctx.check)
    if not 0 <= r["numero"] < len(heads):
        return None
    return {**heads[r["numero"]], "subject": r["sujet"].strip() or heads[r["numero"]]["title"]}


def links(brief) -> list[str]:
    return list(dict.fromkeys(u.rstrip(").,;") for u in re.findall(r"https?://[^\s<>\"]+", (brief.get("links") or "") + " " + brief["prompt"])))[:6]


def investigate(brief, ctx) -> tuple[list[dict], list[str]]:
    """Sources retenues, numérotées. Refuse d'écrire si rien de fiable n'a été trouvé."""
    ctx.progress(.02, "Recherche : quoi chercher et où")
    p, chosen = plan(brief, ctx), None
    if p["recent"] and p.get("ouvert") and not links(brief):
        ctx.progress(.03, "Recherche : choix du sujet parmi les titres du moment")
        chosen = pick(brief, p["domaine"] == "science", ctx)
        if chosen:
            brief["prompt"] += f"\nSujet retenu : {chosen['subject']} (« {chosen['title']} »)"
            p = {**plan(brief, ctx), "recent": True, "domaine": p["domaine"], "lead": chosen}
    ctx.progress(.04, "Recherche : lecture des sources")
    got, notes = enquete.collect(p, links(brief), ctx.check)
    if not got:
        raise UserError("Aucune source fiable trouvée, donc rien n'a été écrit. " + " ".join(notes) + " Précise le sujet, ou colle un ou deux liens d'articles.")
    ctx.progress(.07, "Recherche : tri des sources")
    keep = select(brief, got, ctx)
    if not keep:
        raise UserError("Les pages trouvées ne parlent pas de ton sujet, donc rien n'a été écrit. Précise le sujet, ou colle un ou deux liens d'articles.")
    if len({s["site"] for s in keep}) == 1 and keep[0]["kind"] != "encyclopedie":
        notes.append("Une seule source a été trouvée : recoupe les faits avant de publier.")
    room = max(1800, 15000 // len(keep))
    for k, s in enumerate(keep):
        s["id"] = f"S{k + 1}"
        while len(s["text"]) > room and "\n" in s["text"]:
            s["text"] = s["text"].rsplit("\n", 1)[0]
        s["text"] = s["text"][:room]
    return keep, notes


def select(brief, got, ctx, most=6) -> list[dict]:
    from .script import I, _arr, _obj
    if len(got) < 2:
        return got
    r = llm.ask_json("Tu tries des sources. Tu gardes seulement celles qui parlent vraiment du sujet demandé.",
                     f"Sujet : « {brief['prompt']} »\n\n" + "\n".join(f"{k}. {s['title']} ({s['site']}{', ' + s['date'] if s['date'] else ''}) : {s['text'][:260]}" for k, s in enumerate(got))
                     + f"\n\nDonne les numéros des sources utiles, de la plus utile à la moins utile, {most} au plus. Écarte les homonymes, les sujets voisins, et les pages sur une œuvre de fiction (film, roman, bande dessinée) sauf si le sujet est cette œuvre.", _obj(keep=_arr(I, hi=most)), temperature=0, check=ctx.check)
    ids = list(dict.fromkeys(k for k in r["keep"] if 0 <= k < len(got)))
    ids = [k for k, s in enumerate(got) if s["kind"] == "lien" and k not in ids] + ids     # un lien donné par l'utilisateur est toujours gardé
    return [got[k] for k in ids[:most]]


def text(sources) -> str:
    return "\n\n".join(f"[{s['id']}] {s['title']} ({', '.join(x for x in (s.get('site'), s.get('date')) if x)})\n{s['text']}" for s in sources)


# --- faits ---
def facts(brief, sources, ctx) -> list[dict]:
    """Relevé des faits avant l'écriture, chacun avec sa citation contrôlée. Le scénariste ne voit que cela : il ne peut pas broder sur une page entière."""
    from .script import S, _arr, _obj
    out = []
    for n, s in enumerate(sources):
        ctx.progress(.07 + .03 * n / len(sources), f"Relevé des faits : {s['title'][:50]}")
        r = llm.ask_json("Tu es documentaliste. Tu relèves des faits exacts dans une source, sans rien ajouter de tes connaissances.", f"""Sujet de la vidéo : « {brief['prompt']} »

Source : {s['title']} ({', '.join(x for x in (s.get('site'), s.get('date')) if x)})
{s['text']}

Relève 6 à 14 faits utiles au récit : dates, lieux, chiffres, causes, gestes, matières, conditions, conséquences, détails concrets et étonnants. Un seul fait par ligne.
« fait » : en français, avec tes mots, compréhensible seul. Garde la prudence de la source : ce qui « pourrait », « serait » ou « est estimé » ne devient jamais une certitude. « citation » : le passage exact de la source qui l'établit, recopié mot pour mot, 5 à 40 mots.""",
                         _obj(faits=_arr(_obj(fait=S, citation=S), 1, 14)), temperature=.2, check=ctx.check)
        for f in r["faits"]:
            if quoted(f["citation"], s["text"]) and not any(_flat(f["citation"]) == _flat(o["quote"]) for o in out):
                out.append({"id": f"F{len(out) + 1}", "text": f["fait"].strip(), "quote": f["citation"].strip(" «»\""), "source": s["id"]})
    if not out:
        raise UserError("Aucun fait précis n'a pu être relevé dans les sources, donc rien n'a été écrit. Précise le sujet, ou colle un ou deux liens d'articles.")
    return out


def sheet(found, sources) -> str:
    names = {s["id"]: ", ".join(x for x in (s["title"], s.get("site"), s.get("date")) if x) for s in sources}
    return "\n".join(f"[{k}] {n}\n" + "\n".join(f"  - {f['text']} (« {f['quote']} »)" for f in found if f["source"] == k) for k, n in names.items() if any(f["source"] == k for f in found))


def numbered(found) -> str:
    return "\n".join(f"{f['id']}. {f['text']} (« {f['quote']} »)" for f in found)


# --- preuves ---
def _flat(t):
    return re.sub(r"[^a-z0-9]+", " ", plain(t)).strip()


def quoted(quote, source) -> bool:
    """La citation est-elle vraiment dans la source ? Une coupure ou un mot changé sont tolérés, pas une invention."""
    q, s = _flat(quote).split(), f" {_flat(source)} "
    if len(q) < 4:
        return False
    if f" {' '.join(q)} " in s:
        return True
    grams = [" ".join(q[i:i + 4]) for i in range(len(q) - 3)]
    return len(grams) > 3 and sum(f" {g} " in s for g in grams) / len(grams) >= .8


_AGES = {w: k + 1 for k, w in enumerate("premier deuxieme troisieme quatrieme cinquieme sixieme septieme huitieme neuvieme dixieme onzieme douzieme treizieme quatorzieme quinzieme seizieme dix-septieme "
                                        "dix-huitieme dix-neuvieme vingtieme vingt-et-unieme".split())}


def period_errors(text) -> list[str]:
    """Une année et un siècle cités ensemble doivent s'accorder : 52 av. J.-C. est au milieu du Ier siècle av. J.-C., pas à la fin."""
    from .voice.textfr import roman
    t = plain(text)
    t = re.sub(r"\bav(?:\.|ant)\s*(?:j\.?\s*-?\s*c\.?|jesus[- ]christ|notre ere)", "AVJC", t)
    ages = []
    for m in re.finditer(r"(?:\b(debut|milieu|fin) (?:du|de ce) )?\b([ivx]+)(?:e|er|eme)? siecle(?: (AVJC))?|(?:\b(debut|milieu|fin) (?:du|de ce) )?\b(" + "|".join(sorted(_AGES, key=len, reverse=True)) + r") siecle(?: (AVJC))?", t):
        n = roman(m[2].upper()) if m[2] else _AGES[m[5]]
        ages.append((n, m[1] or m[4], bool(m[3] or m[6]), m[0]))
    years = [(int(y), bool(b)) for y, b in re.findall(r"\b(?:en|an|annee|vers|des) (\d{1,4})(?!\d)(?! ?(?:000|ans|hommes|jours|metres|km))(?: (AVJC))?", t)]
    if len(ages) != 1 or len(years) != 1:
        return []          # plusieurs époques dans le même texte : on ne peut pas savoir laquelle est visée
    (n, part, before, _), (y, y_before) = ages[0], years[0]
    if not y or before != y_before:
        return []
    if (y - 1) // 100 + 1 != n:
        return [f"L'année {y} n'est pas dans ce siècle : date à corriger."]
    at = ((y - 1) % 100) / 100
    at = 1 - at if before else at
    lo, hi = {"debut": (0, .35), "milieu": (.3, .7), "fin": (.65, 1.01)}.get(part, (0, 1.01))
    return [] if lo <= at <= hi else [f"L'année {y} n'est pas {'à la fin' if part == 'fin' else 'au ' + part.replace('debut', 'début')} de ce siècle."]


def claims(sentence) -> bool:
    """Un nombre ou un nom propre : la phrase affirme forcément quelque chose."""
    return bool(re.search(r"\d", sentence) or re.search(r"(?<=[a-zéèàç,;:'’] )(?:l['’]|d['’])?[A-ZÉÈÀ][\w’'-]+|(?<=['’])[A-ZÉÈÀ]\w+", sentence))


def _alone(proof, sources) -> bool:
    """Actualité : le fait est-il aussi rapporté par une autre rédaction ?"""
    by = {s["id"]: s for s in sources}
    press = [p for p in proof if by[p["source"]]["kind"] in ("presse", "lien")]
    if not press or len(press) < len(proof):
        return False
    sites = {by[p["source"]]["site"] for p in press}
    if len(sites) > 1:
        return False
    marks = set(re.findall(r"\d+", press[0]["quote"])) | {_flat(w) for w in re.findall(r"\b[A-ZÉÈ][\w-]{3,}", press[0]["quote"])}
    others = [f" {_flat(s['text'])} " for s in sources if s["site"] not in sites]
    return not any(marks and sum(f" {m} " in o for m in marks) / len(marks) >= .6 for o in others)


def _judge(pairs, by, ctx) -> list[dict]:
    """Second avis : la citation permet-elle d'affirmer la phrase entière ? Il connaît le titre de la page, pour savoir de qui parle « il » ou « le navire »."""
    from .script import S, _arr, _enum, _obj
    r = llm.ask_json("Tu es vérificateur de faits, strict et littéral. Tu juges uniquement d'après la citation fournie, jamais d'après tes connaissances.",
                     "\n\n".join(f"{k}. PHRASE : {t}\nCITATION : " + " / ".join(f"« {p['quote']} » (page « {by[p['source']]['title']} »)" for p in proof) for k, (t, proof) in enumerate(pairs)) + f"""

Pour chacune des {len(pairs)} phrases, dans l'ordre : « oui » si la citation établit tout ce que la phrase affirme (une reformulation ou une traduction fidèle convient, un arrondi annoncé aussi). Dans la citation, « il », « le navire » ou « ce dernier » désignent le sujet de la page ; un titre ou un sigle du même sujet (« RMS ») n'est pas un élément manquant, « non » si un élément n'y est pas.
« manque » : l'élément absent de la citation, vide si « oui ».""", _obj(avis=_arr(_obj(ok=_enum(["oui", "non"]), manque=S), len(pairs), len(pairs))), temperature=0, check=ctx.check)
    return r["avis"]


# Conditionnel seulement : « stockerait » oui, « montrait », « tirait » ou « extrait » (imparfait, nom) non.
_COND = re.compile(r"\b(?!(?:\w*(?:tir|admir|spir|désir|vir))ai)\w*(?:er|ir|[nu]dr|ttr|aîtr|aur|pourr|devr|courr|mourr|verr)(?:ait|aient)\b")
_CAREFUL = re.compile(r"\b(?:peut-être|probable\w*|possible\w*|semble\w*|selon|d'après|estim\w+|supposé\w*|hypothèse\w*|peu(?:t|vent)|pens\w+|suggèr\w+|may|might|could|would|likely|possibly|perhaps|reportedly)\b", re.I)


def conditional(text) -> bool:
    """« stockerait », « pourrait » : la source ne l'affirme pas."""
    return bool(_COND.search(text.lower())) or bool(re.search(r"\b(?:may|might|could|reportedly)\b", text, re.I))


def overstated(sentence, proof) -> bool:
    """Toutes les citations sont au conditionnel, et la phrase affirme."""
    return bool(proof) and all(conditional(p["quote"]) for p in proof) and not conditional(sentence) and not _CAREFUL.search(sentence)


def _ask(rows, src, ctx, story="", found=None):
    from .script import I, S, _arr, _enum, _obj
    return llm.ask_json("Tu es vérificateur de faits. Tu ne te sers que des sources fournies, jamais de tes connaissances.", f"""Sources :
{src}

{f'Récit complet, pour comprendre de qui et de quoi parle chaque phrase : « {story} »{chr(10)}{chr(10)}' if story else ''}Phrases à vérifier :
{chr(10).join(f'{k}. {t}' for k, t in enumerate(rows))}

Pour chaque phrase :
« statut » : « prouve » si les sources disent tout ce qu'elle affirme ; « sans_fait » si elle n'affirme rien de vérifiable (question, transition, pure image) ; « non_prouve » sinon.
{"« preuves » : si « prouve », les numéros des un à trois faits (« F4 ») qui, ensemble, disent tout ce qu'elle affirme." if found else "« preuves » : si « prouve », une ou deux citations recopiées mot pour mot depuis la source, dans la langue d'origine, avec l'identifiant de la source."}
Une phrase qui affirme ce que la source dit au conditionnel est « non_prouve ».
« correction » : si « non_prouve », la phrase réécrite en français pour ne garder que ce que les sources disent, naturelle à l'oral, de longueur proche, sans répéter un fait déjà dit dans une autre phrase ; vide si rien n'est récupérable.""",
                        _obj(verdicts=_arr(_obj(index=I, statut=_enum(["prouve", "sans_fait", "non_prouve"]), preuves=_arr(S, hi=3) if found else _arr(_obj(source=S, quote=S), hi=2), correction=S), len(rows), len(rows))), temperature=.1, check=ctx.check)["verdicts"]


def careful(sentence, proof, ctx) -> str:
    """La même phrase, avec la prudence de la source."""
    from .script import S, _obj
    return llm.ask_json("Tu corriges une phrase de documentaire.", f"""Source : « {' / '.join(p['quote'] for p in proof)} »
Phrase : « {sentence} »
La source emploie le conditionnel, la phrase affirme. Redis la phrase avec la même prudence (« serait », « pourrait », « selon les chercheurs »), sans rien changer d'autre.""", _obj(phrase=S), temperature=0, check=ctx.check)["phrase"].strip()


def verify(rows, sources, ctx, found=None, story="") -> list[dict]:
    """Un verdict par phrase : {ok, proofs, fix, why}."""
    from .script import unsupported_numbers
    by, src, out = {s["id"]: s for s in sources}, numbered(found) if found else text(sources), [{"ok": False, "proofs": [], "fix": "", "why": "Aucune preuve trouvée."} for _ in rows]
    facts_by = {f["id"]: f for f in found or []}
    for v in _ask(rows, src, ctx, story, found):
        k = v["index"]
        if not 0 <= k < len(rows):
            continue
        o = out[k]
        o["fix"] = v["correction"].strip()
        if v["statut"] == "sans_fait" and not claims(rows[k]):
            o.update(ok=True, why="")
            continue
        if found:      # la citation du fait a déjà été contrôlée : rien à recopier, donc rien à perdre
            ids = [m[0] for m in (re.search(r"F\d+", p) for p in v["preuves"]) if m]
            proof = [{"source": f["source"], "quote": f["quote"]} for f in (facts_by[i] for i in dict.fromkeys(ids) if i in facts_by)]
        else:
            proof = [{"source": p["source"].strip("[] "), "quote": p["quote"].strip(" «»\"")} for p in v["preuves"]]
        proof = [p for p in proof if p["source"] in by and quoted(p["quote"], by[p["source"]]["text"])]
        if bad := period_errors(rows[k]):
            o["why"] = bad[0]
        elif overstated(rows[k], proof):
            o.update(why="La source reste prudente (conditionnel), la phrase affirme.", fix=o["fix"] if conditional(o["fix"]) or _CAREFUL.search(o["fix"]) else careful(rows[k], proof, ctx))
        elif v["statut"] == "prouve" and proof and not unsupported_numbers(rows[k], [by[p["source"]] for p in proof]):
            o["proofs"] = proof
    todo = [k for k, o in enumerate(out) if o["proofs"]]
    if todo:
        for k, a in zip(todo, _judge([(rows[k], out[k]["proofs"]) for k in todo], by, ctx)):
            out[k]["ok"] = a["ok"] == "oui"
            out[k]["why"] = "" if out[k]["ok"] else f"Non établi par la source : {a['manque']}"
    return out


def prove(scenes, sources, ctx, rounds=3, found=None) -> tuple[list, list[str]]:
    """Vérifie, corrige puis retire. Rend les plans dont chaque phrase est prouvée ou n'affirme rien, et les remarques."""
    done, cut = {}, []
    for tour in range(rounds + 1):       # la dernière relit les faits remis en secours
        rows = list(dict.fromkeys(t for s in scenes for t in sentences(s["narration"]) if t not in done))
        if not rows:
            break
        change = {}
        for i in range(0, len(rows), 8):
            ctx.progress(.84 + .12 * (tour + i / len(rows)) / rounds, f"Preuves : phrase {i + 1} sur {len(rows)}" + (", après correction" if tour else ""))
            for t, v in zip(rows[i:i + 8], verify(rows[i:i + 8], sources, ctx, found, " ".join(s["narration"] for s in scenes))):
                if v["ok"]:
                    done[t] = v["proofs"]
                elif tour < rounds - 1 and v["fix"] and v["fix"] != t:
                    change[t] = v["fix"]
                elif (own := next((s for s in scenes if s.get("planned") and t in sentences(s["narration"])), None)) and tour < rounds:
                    change[t] = own["planned"].pop(0)          # le fait prévu pour ce plan, dit simplement
                else:
                    change[t] = ""
                    cut.append(t)
        for s in scenes:
            parts = sentences(s["narration"])
            new = " ".join(x for x in (change.get(t, t) for t in parts) if x)
            if new != " ".join(parts):
                s["corrected"], s["moved"] = "Narration ramenée à ce que disent les sources.", True
                s["narration"] = new
    _once(scenes)
    kept = []
    for s in scenes:
        if not s["narration"].strip():
            continue
        s["proofs"] = [{"text": t, **p} for t in sentences(s["narration"]) for p in done.get(t, [])]
        s["cleared"] = [t for t in sentences(s["narration"]) if t in done]
        s["sources"] = list(dict.fromkeys(p["source"] for p in s["proofs"]))
        s["nature"] = "source" if s["proofs"] else "reconstitution"
        s["checks"] = period_errors(s["narration"]) + [f"Rapporté par une seule rédaction : « {t} »" for t in sentences(s["narration"]) if done.get(t) and _alone(done[t], sources)]
        kept.append(s)
    if not any(s["proofs"] for s in kept):
        raise UserError("Les sources trouvées ne permettent de prouver aucune phrase, donc rien n'a été gardé. Précise le sujet, ou colle un ou deux liens d'articles.")
    return kept, [f"Phrase retirée, faute de preuve : « {t} »" for t in cut]


def _once(scenes):
    """Un fait n'est raconté qu'une fois : une phrase qui en redit une autre disparaît."""
    told = []
    for s in scenes:
        new = []
        for t in sentences(s["narration"]):
            w = set(_flat(t).split())
            if w and not any(len(w & o) / min(len(w), len(o)) > .75 for o in told if min(len(w), len(o)) > 3 or w == o):
                new.append(t)
                told.append(w)
        s["narration"] = " ".join(new)


def outline(system, brief, found, count, ctx) -> list[list[dict]]:
    """Avant d'écrire : quels faits raconter, et dans quel ordre. Un plan, un ou deux faits, jamais deux fois le même."""
    from .script import S, _arr, _obj
    by = {f["id"]: f for f in found}
    count = min(count, len(found))
    r = llm.ask_json(system, f"""Demande : « {brief['prompt']} »

Faits prouvés :
{chr(10).join(f"{f['id']}. {f['text']}" for f in found)}

Choisis de quoi raconter une histoire en {count} plans, comme un grand documentaire : un premier plan qui accroche par un fait étonnant ou une menace, puis les événements dans l'ordre où ils sont arrivés, puis une conséquence forte pour finir.
Garde les faits qui répondent à la demande, se voient et touchent. Laisse de côté les anecdotes hors sujet : films, chansons, autres événements. Pour chaque plan, dans l'ordre du récit : les numéros d'un ou deux faits. Un fait ne sert qu'une fois.""",
                     _obj(plans=_arr(_obj(faits=_arr(S, 1, 2)), count, count)), temperature=.3, check=ctx.check)
    seen, out = set(), []
    for p in r["plans"]:
        ids = [k for k in dict.fromkeys(x.strip(" .[]") for x in p["faits"]) if k in by and k not in seen]
        seen |= set(ids)
        out += [[by[k] for k in ids]] if ids else []
    return out


def beats(plans) -> str:
    """Le déroulé, tel qu'il est donné au scénariste."""
    return "\n".join(f"Plan {k + 1} : " + " ".join(f"{f['text']} [{f['source']}]" for f in p) for k, p in enumerate(plans))


def _copied(sentence, sources, run=9) -> bool:
    """Phrase reprise telle quelle : neuf mots de suite identiques à une source."""
    w = _flat(sentence).split()
    return any(f" {' '.join(w[i:i + run])} " in f" {_flat(s['text'])} " for s in sources for i in range(len(w) - run + 1))


def own_words(scenes, sources, found, ctx):
    """Une phrase recopiée d'une source est redite autrement. Si la nouvelle phrase n'est plus prouvée, l'ancienne reste."""
    from .script import S, _arr, _obj
    rows = [t for s in scenes for t in sentences(s["narration"]) if _copied(t, sources)][:12]
    if not rows:
        return
    r = llm.ask_json("Tu es narrateur de documentaires. Tu redis un fait à voix haute, avec des mots simples, sans rien ajouter ni perdre d'important.",
                     chr(10).join(f"{k}. {t}" for k, t in enumerate(rows)) + f"\n\nRedis ces {len(rows)} phrases dans l'ordre, avec une autre construction. Une seule idée forte par phrase, 8 à 20 mots.", _obj(textes=_arr(S, len(rows), len(rows))), temperature=.5, check=ctx.check)["textes"]
    got = verify([x.strip() for x in r], sources, ctx, found)
    for old, new, v in zip(rows, r, got):
        if v["ok"] and v["proofs"] and not _copied(new, sources):
            for s in scenes:
                if old in sentences(s["narration"]):
                    s["narration"] = s["narration"].replace(old, new.strip())
                    s["proofs"] = [p for p in s["proofs"] if p["text"] != old] + [{"text": t, **p} for t in sentences(new) for p in v["proofs"]]
                    s["cleared"] = [t for t in s["cleared"] if t != old] + sentences(new)


def extend(system, scenes, sources, found, want, ctx):
    """Trop court après vérification : d'autres faits relevés, pas encore racontés, deviennent des plans. Jamais de remplissage."""
    from .script import I, S, _arr, _obj, new_scene
    for _ in range(2):
        told = sum(len(s["narration"].split()) for s in scenes)
        used = " ".join(_flat(p["quote"]) for s in scenes for p in s["proofs"])
        left = [f for f in found if _flat(f["quote"]) not in used]
        need = min(8, round((want - told) / 14), len(left))
        if told > want * .8 or need < 1:
            return scenes
        r = llm.ask_json(system, f"""Récit actuel, plan par plan :
{chr(10).join(f"{k}. {s['narration']}" for k, s in enumerate(scenes))}

Faits prouvés, pas encore racontés :
{sheet(left, sources)}

Ajoute {need} plans qui enrichissent ce récit avec ces faits seulement. « apres » : le numéro du plan qui précède (-1 pour ouvrir le récit), pour garder l'ordre des événements.
« narration » : 10 à 18 mots, qui s'enchaînent avec le plan d'avant. « visual » : ce que l'on voit, en anglais, qui montre exactement ce que dit la narration. « motion » : un mouvement simple, en anglais.""",
                         _obj(plans=_arr(_obj(apres=I, narration=S, visual=S, motion=S), need, need)), temperature=.5, check=ctx.check)
        new = []
        for p in r["plans"]:
            k = max(0, min(len(scenes) - 1, p["apres"]))
            base = scenes[k]
            new.append((p["apres"], new_scene(chapter=base["chapter"], narration=p["narration"].strip(), visual=p["visual"].strip(), motion_prompt=p["motion"].strip(), light=base["light"], place="",
                                              shot="plan_moyen" if base["shot"] == "plan_large" else "plan_large", ambience=base["ambience"], sounds_old=True)))
        try:
            good, _ = prove([s for _, s in new], sources, ctx, 2, found)
        except UserError:
            return scenes
        at = {id(s): a for a, s in new}
        out = [s for s in good if at[id(s)] < 0]
        for k, s in enumerate(scenes):
            out += [s] + [g for g in good if at[id(g)] == k or k == len(scenes) - 1 and at[id(g)] >= len(scenes)]
        scenes = out
    return scenes


def match_images(system, scenes, ctx):
    """Une narration corrigée peut ne plus parler de ce que montre l'image : on la redessine d'après le nouveau texte."""
    from .script import S, _arr, _obj
    moved = [s for s in scenes if s.pop("moved", False)]
    for i in range(0, len(moved), 8):
        part = moved[i:i + 8]
        r = llm.ask_json(system, "Plans dont la narration vient de changer :\n" + "\n".join(f"{k}. NARRATION : {s['narration']} | IMAGE ACTUELLE : {'aucune, à créer : un autre sujet, nettement différent de celui du plan précédent' if s.get('twin') else s['visual']}" for k, s in enumerate(part)) + f"""

Pour chacun des {len(part)} plans, dans l'ordre : l'image en anglais qui montre exactement ce que dit la narration : le sujet dont elle parle, son action, son lieu et son moment. Si l'image actuelle convient déjà, recopie-la.""",
                         _obj(images=_arr(S, len(part), len(part))), temperature=.4, check=ctx.check)
        for s, v in zip(part, r["images"]):
            s.pop("twin", None)
            if len(v.strip()) > 20 and v.strip() != s["visual"]:
                s["visual"], s["sounds_old"] = v.strip(), True


def split(scenes):
    """Deux phrases dans un plan long deviennent deux plans, chacun avec sa propre image et ses propres preuves."""
    from .script import _short
    before, out = {s["id"]: s["narration"] for s in scenes}, _short(scenes)
    for s in out:
        s.pop("planned", None)
        if before.get(s["id"]) != s["narration"]:
            mine = sentences(s["narration"])
            s["proofs"] = [p for p in s["proofs"] if p["text"] in mine]
            s["twin"] = s["id"] not in before
            s["cleared"], s["sources"], s["moved"] = [t for t in s["cleared"] if t in mine], list(dict.fromkeys(p["source"] for p in s["proofs"])), True
    return out


def trim(scenes, want, brief, ctx):
    """Trop long pour la durée demandée : les plans les moins utiles au récit partent."""
    from .script import I, _arr, _obj
    size = lambda x: sum(len(s["narration"].split()) for s in x)
    if len(scenes) < 3 or size(scenes) <= want * 1.2:
        return scenes
    r = llm.ask_json("Tu es monteur de documentaires. Tu raccourcis sans casser le récit.", f"""Sujet : « {brief['prompt']} »

{chr(10).join(f"{k}. {s['narration']}" for k, s in enumerate(scenes))}

Classe TOUS les numéros, du plan le moins utile au plus utile. D'abord ce qui sort du sujet ou répète, ensuite les détails. L'accroche, l'événement principal et la conclusion viennent en dernier.""",
                     _obj(ordre=_arr(I, len(scenes), len(scenes))), temperature=0, check=ctx.check)
    out = list(scenes)
    for k in dict.fromkeys(r["ordre"]):
        if size(out) <= want * 1.15:
            break
        if 0 <= k < len(scenes) and size([s for s in out if s is not scenes[k]]) >= want * .8 and len(out) > 2:
            out = [s for s in out if s is not scenes[k]]
    return out


def lone(scenes) -> list[str]:
    """Si presque tout vient d'une seule rédaction, un seul avertissement suffit, pas un par plan."""
    said = [s for s in scenes if any(c.startswith("Rapporté par une seule") for c in s["checks"])]
    if len(said) < 3 or len(said) < len(scenes) * .6:
        return []
    for s in said:
        s["checks"] = [c for c in s["checks"] if not c.startswith("Rapporté par une seule")]
    return ["Cette actualité vient surtout d'une seule rédaction : recoupe-la avec un autre article avant de publier."]


def finish(system, script, scenes, sources, found, brief, ctx) -> tuple[list, list[str]]:
    """Dernière étape du mode vrai : prouver, compléter, redire avec ses mots, accorder les images."""
    from .script import WORDS_PER_SECOND
    want = int(brief["duration"]) * WORDS_PER_SECOND * .92
    scenes, notes = prove(scenes, sources, ctx, 3, found)
    scenes = extend(system, scenes, sources, found, want, ctx)
    scenes = trim(scenes, want, brief, ctx)
    own_words(scenes, sources, found, ctx)
    scenes = split(scenes)
    match_images(system, scenes, ctx)
    prove_title(script, found, brief, ctx)
    notes += lone(scenes)
    if sum(len(s["narration"].split()) for s in scenes) < want * .7:
        notes.insert(0, "La vidéo est plus courte que demandé : les sources ne permettent pas d'en dire plus sans inventer. Ajoute des liens pour l'allonger.")
    return scenes, notes


def prove_title(script, found, brief, ctx):
    """Le titre s'affiche à l'écran : un mot faux (« abysses » pour un haut-fond) suffit à tromper."""
    from .script import S, _enum, _obj
    r = llm.ask_json("Tu es vérificateur de faits, strict et littéral. Tu ne te sers que des faits fournis.", f"""Faits prouvés :
{numbered(found)}

Titre de la vidéo : « {script['title']} »
« avis » : « faux » si un mot du titre contredit ces faits, exagère, ou situe le sujet là où il n'est pas ; « juste » sinon. Une image poétique claire est permise.
« titre » : le titre, ou s'il est faux un nouveau titre exact et accrocheur, 3 à 7 mots, sans point.""", _obj(avis=_enum(["juste", "faux"]), titre=S), temperature=.2, check=ctx.check)
    new = r["titre"].strip(" «».\"")
    if r["avis"] == "faux" and 0 < len(new.split()) <= 9:
        script["title"] = new


def recheck(doc, narration, ctx) -> dict:
    """Plan réécrit par une consigne : même exigence. Les textes des sources sont gardés avec le projet pour cela."""
    kept, _ = prove([{"narration": narration}], doc["sources"], ctx)
    return {k: v for k, v in kept[0].items() if k != "corrected"}


def pending(scene) -> list[str]:
    """Phrases changées depuis la dernière vérification."""
    known = {p["text"] for p in scene.get("proofs", [])} | set(scene.get("cleared", []))
    noted = " ".join(scene.get("checks", []))
    return [t for t in sentences(scene["narration"]) if t not in known and t not in noted]

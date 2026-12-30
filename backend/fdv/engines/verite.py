"""Mode « Histoire vraie » : on cherche d'abord, on n'écrit que ce que les sources disent, et chaque phrase doit montrer sa preuve.
Le modèle propose une citation ; le logiciel vérifie lui-même qu'elle existe dans la source, puis un second jugement, sans contexte, dit si elle suffit."""
import functools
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
Si la demande montre un lieu ou un moment de la vie (« un matin dans un village »), cherche les articles qui décrivent ce lieu et cette vie : habitat, maisons, vêtements, alimentation, métiers. Pas seulement la guerre ou le grand personnage de l'époque.
« en » : 1 ou 2 recherches en anglais de 2 à 4 mots.
« mots » : 3 à 8 mots isolés qui figurent forcément dans un article sur ce sujet.
« domaine » : « science » si le sujet relève des sciences ou de la médecine, sinon « histoire », « actualite » ou « autre ».
« recent » : vrai seulement si le sujet s'est passé ces trois derniers mois, ou si la demande veut les dernières nouvelles.
« sujet » : le nom que le spectateur doit entendre dès le début (« Titanic », « Gaulois »), 1 à 3 mots. « annee » : l'année ou l'époque de l'événement en chiffres, vide si tu n'es pas sûr.
« cadre » : si la vidéo se passe dans un lieu ou un milieu de vie (village, navire, atelier, tranchée), 2 à 4 recherches courtes sur la vie qu'on y menait À CETTE ÉPOQUE : une chose de tous les jours, puis le peuple ou l'époque (« maison gauloise », « cuisine gauloise », « vêtement gaulois », « outils gaulois »). Ni la religion, ni une époque entière. Liste vide sinon.
« drame » : vrai si le sujet est une catastrophe, un accident, une guerre, un crime ou une épidémie réels.
« scene » : vrai si la demande décrit une scène à vivre, avec des gens anonymes dans un lieu à un moment (« la veille d'une bataille dans un village »), au lieu de demander l'histoire d'un événement, d'une personne ou d'une chose.
« ouvert » : vrai si la demande veut une actualité sans dire laquelle (« une actu du jour », « une découverte récente »), faux si elle nomme un événement, une personne, un lieu ou un objet précis.""",
                     _obj(fr=_arr(S, 1, 4), en=_arr(S, 1, 2), mots=_arr(S, 1, 8), domaine=_enum(["science", "histoire", "actualite", "autre"]), recent={"type": "boolean"}, ouvert={"type": "boolean"}, sujet=S, annee=S, cadre=_arr(S, hi=4), drame={"type": "boolean"}, scene={"type": "boolean"}), temperature=.2, check=ctx.check)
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
    brief["_scene"] = bool(p.get("scene"))
    brief["_drama"] = bool(p.get("drame")) and not brief["_scene"]
    brief["_subject"], brief["_year"] = (p.get("sujet") or "").strip(), (re.findall(r"\d{2,4}", p.get("annee") or "") or [""])[0]
    ctx.progress(.04, "Recherche : lecture des sources")
    got, notes = enquete.collect({**p, "prompt": "" if chosen else brief["prompt"]}, links(brief), ctx.check)
    if not got:
        raise UserError("Aucune source fiable trouvée, donc rien n'a été écrit. " + " ".join(notes) + " Précise le sujet, ou colle un ou deux liens d'articles.")
    ctx.progress(.07, "Recherche : tri des sources")
    keep = select(brief, got, ctx)
    if not keep:
        raise UserError("Les pages trouvées ne parlent pas de ton sujet, donc rien n'a été écrit. " + (" ".join(notes) or "Précise le sujet, ou colle un ou deux liens d'articles."))
    if len({s["site"] for s in keep}) == 1 and keep[0]["kind"] != "encyclopedie":
        notes.append("Une seule source a été trouvée : recoupe les faits avant de publier.")
    for k, s in enumerate(keep):
        s["id"] = f"S{k + 1}"
        s["text"] = read(brief, s, ((10_000, 8000, 6000) if brief.get("_scene") else (24_000, 12_000, 7000))[min(k, 2)], ctx)
    return keep, notes


def parts(text, size=5000) -> list[tuple[str, str]]:
    """Une page longue découpée par ses propres titres, puis par paragraphes."""
    out, title, buf = [], "Début de la page", ""
    for line in text.split("\n"):
        m = re.fullmatch(r"== (.+) ==", line)
        if m or len(buf) + len(line) > size:
            if buf:
                out.append((title, buf))
            buf = ""
        if m:
            title = m[1]
        else:
            buf += ("\n" if buf else "") + line
    return out + ([(title, buf)] if buf else [])


def read(brief, s, room, ctx) -> str:
    """Une longue page n'est pas lue au hasard : le modèle voit toutes ses parties et ouvre celles qui racontent."""
    from .script import I, _arr, _obj
    ps = parts(s["text"])
    if len(s["text"]) <= room or len(ps) < 2:
        return s["text"][:room]
    r = llm.ask_json("Tu es documentaliste. Tu choisis quoi lire dans une longue page.", f"""Vidéo à écrire : « {brief['prompt'][:600]} »

Parties de la page « {s['title']} » :
{chr(10).join(f"{k}. {t} ({len(b)} caractères) : {b[:150]}" for k, (t, b) in enumerate(ps))}

Donne les numéros des parties à lire, de la plus utile à la moins utile, 12 au plus. {'D’abord celles qui décrivent la vie des gens : maisons, repas, vêtements, métiers, outils, animaux, armes, défenses, puis ce qui les menace. Laisse les origines, la langue et les historiens.' if brief.get('_scene') else 'D’abord celles qui racontent le sujet lui-même : ce qui s’est passé, minute par minute ou étape par étape, les gens, leurs gestes et leurs paroles, le lieu, le temps qu’il faisait, les conséquences.'} En dernier : presse, films, hommages, polémiques.""",
                     _obj(lire=_arr(I, 1, 12)), temperature=0, check=ctx.check)
    size, keep = len(ps[0][1]), {0}
    for k in dict.fromkeys(r["lire"]):
        if 0 <= k < len(ps) and k not in keep and size + len(ps[k][1]) <= room:
            keep.add(k)
            size += len(ps[k][1])
    return "\n".join(f"== {ps[k][0]} ==\n{ps[k][1]}" for k in sorted(keep))


def near(sources, rows, budget=14_000) -> list[dict]:
    """Les passages proches des phrases à vérifier : une page entière ne tient pas dans la mémoire du modèle."""
    if sum(len(s["text"]) for s in sources) <= budget:
        return sources
    want = enquete.words(*rows)
    pars = [(len(enquete.words(p) & want) / (1 + len(p) / 900), k, n, p) for k, s in enumerate(sources) for n, p in enumerate(s["text"].split("\n")) if not p.startswith("== ")]
    size, keep = 0, []
    for x in sorted(pars, key=lambda x: -x[0]):
        if size + len(x[3]) <= budget and x[0] > 0:
            keep.append(x)
            size += len(x[3])
    return [{**s, "text": "\n".join(p for _, k2, n, p in sorted(keep, key=lambda x: (x[1], x[2])) if k2 == k)} for k, s in enumerate(sources) if any(x[1] == k for x in keep)] or sources[:1]


def select(brief, got, ctx, most=6) -> list[dict]:
    """Les sources utiles, au moins deux si elles existent, dont une sur le lieu et la vie quand la vidéo s'y passe."""
    from .script import I, _arr, _obj
    if len(got) < 2:
        return got
    r = llm.ask_json("Tu tries des sources. Tu gardes seulement celles qui parlent vraiment du sujet demandé.",
                     f"Sujet : « {brief['prompt']} »\n\n" + "\n".join(f"{k}. {s['title']} ({s['site']}{', ' + s['date'] if s['date'] else ''}) : {s['text'][:260]}" for k, s in enumerate(got))
                     + f"\n\nDonne les numéros des sources utiles, de la plus utile à la moins utile, {most} au plus. Regarde la période de chaque page : écarte celle qui porte surtout sur une autre période que la vidéo, même voisine (la Gaule romaine, pour un village d'avant la conquête). Garde au moins une page qui décrit le lieu et la vie montrés, s'il y en a une. Deux pages valent mieux qu'une. Écarte les homonymes, les sujets voisins, et les pages sur une œuvre de fiction (film, roman, bande dessinée) sauf si le sujet est cette œuvre.", _obj(keep=_arr(I, hi=most)), temperature=0, check=ctx.check)
    ids = list(dict.fromkeys(k for k in r["keep"] if 0 <= k < len(got)))
    ids = [k for k, s in enumerate(got) if s["kind"] == "lien" and k not in ids] + ids     # un lien donné par l'utilisateur est toujours gardé
    name = _flat(brief.get("_subject", ""))
    ids += [k for k, s in enumerate(got) if name and k not in ids and name in _flat(s["title"]).split(" ")][:1]      # la page qui porte le nom du sujet
    if ids and not any(got[k].get("frame") for k in ids):        # le lieu montré ne doit pas être inventé, faute de source
        ids[1:1] = [k for k, s in enumerate(got) if s.get("frame")][:1]
    event = [k for k, s in enumerate(got) if enquete.titled(s, brief["prompt"]) and s["kind"] == "encyclopedie"]       # la page de l'événement demandé passe toujours en premier
    ids = event[:1] + [k for k in ids if k not in event[:1]]
    return [got[k] for k in ids[:most]]


def text(sources) -> str:
    return "\n\n".join(f"[{s['id']}] {s['title']} ({', '.join(x for x in (s.get('site'), s.get('date')) if x)})\n{s['text']}" for s in sources)


# --- faits ---
def facts(brief, sources, ctx) -> list[dict]:
    """Relevé des faits avant l'écriture, chacun avec sa citation contrôlée. Le scénariste ne voit que cela : il ne peut pas broder sur une page entière."""
    from .script import I, S, _arr, _enum, _obj
    out = []
    jobs = [(s, t) for s in sources for t in chunks(s["text"])]
    for n, (s, page) in enumerate(jobs):
        ctx.progress(.07 + .03 * n / len(jobs), f"Relevé des faits, lecture {n + 1} sur {len(jobs)} : {s['title'][:50]}")
        r = llm.ask_json("Tu es documentaliste. Tu relèves des faits exacts dans une source, sans rien ajouter de tes connaissances.", f"""Sujet de la vidéo : « {brief['prompt']} »

Source : {s['title']} ({', '.join(x for x in (s.get('site'), s.get('date')) if x)})
{page}

Relève 4 à 12 faits utiles au récit : ce qui arrive et dans quel ordre, gestes et paroles des gens, dates, heures, lieux, chiffres, causes, conséquences, détails concrets et étonnants. Relève aussi les conditions visibles si la source les dit : temps, lune, lumière, mer, matières, vêtements, objets. Un seul fait par ligne. Laisse les films, les livres et les hommages, sauf si la vidéo porte dessus.{" La vidéo est une scène de vie : relève surtout ce que l’on peut voir ou toucher (murs, toits, foyer, plats, outils, tissus, bêtes, armes, remparts)." if brief.get("_scene") else ""}
« fait » : en français, avec tes mots, compréhensible seul. Garde la prudence de la source : ce qui « pourrait », « serait » ou « est estimé » ne devient jamais une certitude. Un fait ne réunit jamais deux événements qui n'arrivent pas au même moment. Écarte ce qui concerne une autre période que celle de la vidéo, sauf une cause ou une conséquence directe.
« quand » : la date, l'heure ou l'époque de ce fait selon la source, au besoin d'après le titre de la partie ou les phrases voisines, avec ses chiffres, année comprise si la page la donne (« 14 avril 1912, 23 h 40 », « avant la conquête romaine ») ; vide si la source ne la donne pas. Après minuit, c'est le lendemain.
« ou » : le lieu de ce fait selon la source (« Belfast », « Hallstatt, en Autriche ») ; vide si elle ne le dit pas. Écarte ce qui a été trouvé ou s'est passé dans un autre pays ou une autre région que la vidéo.
« role » : « cause » si ce fait explique pourquoi l'événement principal est arrivé, « bilan » s'il donne le nombre de morts ou de victimes de l'événement entier (relève-le toujours quand la page le donne), « autre » sinon.
« force » : 3 pour ce qu'un spectateur n'oubliera pas (chiffre qui choque, contraste, moment décisif, geste humain), 2 pour une étape nécessaire du récit, 1 pour un détail.
« citation » : un passage de la source d'un seul tenant, recopié mot pour mot, sans « [...] » ni coupure, 5 à 40 mots.""",
                         _obj(faits=_arr(_obj(fait=S, quand=S, ou=S, role=_enum(["cause", "bilan", "autre"]), force=I, citation=S), 0, 12)), temperature=.2, check=ctx.check)
        for f in r["faits"]:
            f["citation"] = solid(f["citation"])
            if quoted(f["citation"], s["text"]) and not any(_flat(f["citation"]) == _flat(o["quote"]) for o in out):
                out.append({"id": f"F{len(out) + 1}", "text": f["fait"].strip(), "quote": f["citation"].strip(" «»\""), "source": s["id"], "when": dated(f.get("quand", ""), page), "where": f.get("ou", "").strip(" ."), "role": f.get("role", "autre"), "force": max(1, min(3, f.get("force") or 1))})
    if not out:
        raise UserError("Aucun fait précis n'a pu être relevé dans les sources, donc rien n'a été écrit. Précise le sujet, ou colle un ou deux liens d'articles.")
    return out


def solid(quote) -> str:
    """Deux passages collés par « [...] » peuvent faire dire à une source ce qu'elle ne dit pas : seul le plus long est gardé."""
    return max(re.split(r"\s*(?:\[\s*(?:\.{3}|…)\s*\]|\(\s*(?:\.{3}|…)\s*\)|…|\.{3})\s*", quote), key=len)


def dated(when, page) -> str:
    """La date d'un fait, si tous ses chiffres sont vraiment dans la page."""
    seen = set(re.findall(r"\d+", page))
    return when.strip(" .") if all(n in seen for n in re.findall(r"\d+", when)) else ""


def _line(f) -> str:
    at = " ; ".join(x for x in (f.get("when") and f"quand : {f['when']}", f.get("where") and f"où : {f['where']}") if x)
    return f["text"] + (f" [{at}]" if at else "")


@functools.cache
def _spelled() -> dict:
    from num2words import num2words
    return {num2words(n, lang="fr"): n for n in range(20, 2101)}


def digits(text) -> str:
    """« cinquante-deux » devient « 52 » : un nombre écrit en lettres se contrôle comme les autres."""
    ws, out, k = re.findall(r"\w+(?:-\w+)*|\W+", text), [], 0
    while k < len(ws):
        for n in (11, 9, 7, 5, 3, 1):
            t = "".join(ws[k:k + n]).lower()
            if t in _spelled():
                out.append(str(_spelled()[t]))
                k += n
                break
        else:
            out.append(ws[k])
            k += 1
    return "".join(out)


def chunks(text, size=8500) -> list[str]:
    out = [""]
    for p in text.split("\n"):
        if out[-1] and len(out[-1]) + len(p) > size:
            out.append("")
        out[-1] += ("\n" if out[-1] else "") + p
    return out


_SEEN = re.compile(r"\b(?:lune|brume|brouillard|vent|froid\w*|pluie|neige|nuit|aube|soleil|calme|temp[ée]rature|bois|torchis|chaume|pierre|v[êe]t\w*|laine|lampe|feu)\b", re.I)


_DEAD = re.compile(r"\b(?:morts?|victimes?|p[ée]ri\w*|tu[ée]e?s?|meurent|décès|perd\w* la vie|trouv\w* la mort|rescapés|survivants)\b", re.I)


def key_fact(found, role):
    """Le fait qui dit la cause, ou celui qui compte les morts. « Il coule en trois heures » n'est pas un bilan."""
    if role == "bilan":
        got = [f for f in found if _DEAD.search(f["text"]) and re.search(r"\d", f["text"])]
        return max(got, key=lambda f: (f.get("role") == "bilan", bool(re.search(r"\bmorts?\b|p[ée]ri|la mort|victimes|la vie", f["text"], re.I)), f.get("force", 1)), default=None)
    return max((f for f in found if f.get("role") == role), key=lambda f: f.get("force", 1), default=None)


def reserve(found, plans, most=32) -> list[dict]:
    """Ce que gardent les étapes suivantes : les faits choisis, ceux qui décrivent les lieux, puis les autres."""
    first = [f for p in plans for f in p["faits"]]
    rest = [f for f in found if f not in first]
    keep = (first + sorted(rest, key=lambda f: (f.get("force", 1) < 3, not _SEEN.search(f["text"]))))[:max(most, len(first))]
    return [f for f in found if f in keep]


def sheet(found, sources) -> str:
    names = {s["id"]: ", ".join(x for x in (s["title"], s.get("site"), s.get("date")) if x) for s in sources}
    return "\n".join(f"[{k}] {n}\n" + "\n".join(f"  - {_line(f)} (« {f['quote']} »)" for f in found if f["source"] == k) for k, n in names.items() if any(f["source"] == k for f in found))


def numbered(found) -> str:
    return "\n".join(f"{f['id']}. {_line(f)} (« {f['quote']} »)" for f in found)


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
    at = [s.find(f" {g} ") for g in grams]
    hits = [p for p in at if p >= 0]
    # d'un seul tenant : les morceaux retrouvés doivent se suivre dans la page
    return len(grams) > 3 and len(hits) / len(grams) >= .8 and max(hits) - min(hits) <= 1.5 * len(" ".join(q)) + 40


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
                     "\n\n".join(f"{k}. PHRASE : {t}\nCITATION : " + " / ".join(f"« {p['quote']} » (page « {by[p['source']]['title']} »{', date du fait : ' + p['when'] if p.get('when') else ''}{', lieu : ' + p['where'] if p.get('where') else ''})" for p in proof) for k, (t, proof) in enumerate(pairs)) + f"""

Pour chacune des {len(pairs)} phrases, dans l'ordre : « oui » si la citation établit tout ce que la phrase affirme, nuances comprises (« moins de », « presque », « peut-être ») (une reformulation ou une traduction fidèle convient, un arrondi annoncé aussi). Un fait placé à un autre moment, dans un autre ordre, à une autre époque ou dans un autre lieu que la citation : « non ». Une image plus forte que la source (« la coque se déchire » quand elle dit que des rivets sautent) : « non ». Dans la citation, « il », « le navire » ou « ce dernier » désignent le sujet de la page ; un titre ou un sigle du même sujet (« RMS ») n'est pas un élément manquant, « non » si un élément n'y est pas.
« manque » : l'élément absent de la citation, vide si « oui ».""", _obj(avis=_arr(_obj(ok=_enum(["oui", "non"]), manque=S), len(pairs), len(pairs))), temperature=0, check=ctx.check)
    return r["avis"]


# Conditionnel seulement : « stockerait » oui, « montrait », « tirait » ou « extrait » (imparfait, nom) non.
_COND = re.compile(r"\b(?!(?:\w*(?:tir|admir|spir|désir|vir))ai)\w*(?:er|ir|[nu]dr|ttr|aîtr|aur|pourr|devr|courr|mourr|verr)(?:ait|aient)\b")
_CAREFUL = re.compile(r"\b(?:peut-être|probable\w*|possible\w*|semble\w*|selon|d'après|estim\w+|supposé\w*|hypothèse\w*|peu(?:t|vent)|pens\w+|suggèr\w+|may|might|could|would|likely|possibly|perhaps|reportedly)\b", re.I)


def conditional(text) -> bool:
    """« stockerait », « pourrait » : la source ne l'affirme pas."""
    return bool(_COND.search(text.lower())) or bool(re.search(r"\b(?:a|ont) pu\b", text, re.I)) or bool(re.search(r"\b(?:may|might|could|reportedly)\b", text, re.I))


def bounded(sentence, proof) -> str:
    """« moins de trois heures » n'est pas « trois heures ». Rend la phrase corrigée, ou rien."""
    for p in proof:
        for m in re.finditer(r"\b(moins|plus) (d['’e]) ?(\w+ \w+)", p["quote"], re.I):
            hit = re.search(rf"(?:\b(?:seulement|à peine|exactement|tout juste) )?\b{re.escape(m[3])}\b", sentence, re.I)
            if hit and not re.search(r"\b(?:moins|plus|près|presque|environ)\b[^.]{0,12}$", sentence[:hit.start()], re.I):
                return sentence[:hit.start()] + f"{m[1].lower()} de {m[3]}" + sentence[hit.end():]
    return ""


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
Une phrase qui affirme ce que la source dit au conditionnel est « non_prouve ». Une phrase qui donne à un fait la date, l'heure ou l'époque d'un autre l'est aussi, même si les deux faits sont vrais.
« correction » : si « non_prouve », la phrase réécrite en français pour ne garder que ce que les sources disent, naturelle à l'oral, de longueur proche, sans répéter un fait déjà dit dans une autre phrase ; vide si rien n'est récupérable.""",
                        _obj(verdicts=_arr(_obj(index=I, statut=_enum(["prouve", "sans_fait", "non_prouve"]), preuves=_arr(S, hi=3) if found else _arr(_obj(source=S, quote=S), hi=2), correction=S), len(rows), len(rows))), temperature=.1, check=ctx.check)["verdicts"]


def invented(sentence, scene, found) -> bool:
    """Dans une reconstitution : la phrase nomme-t-elle quelqu'un ou un chiffre qui ne vient ni de la demande ni des faits ?"""
    known = _flat(digits(scene) + " " + " ".join(digits(f["text"] + " " + f["quote"]) for f in found or [])).split()
    stems = {w[:4] for w in known}           # « Gaule » et « gaulois », « Romains » et « romaine »
    t = digits(sentence)
    names = re.findall(r"(?<=[a-zéèàç,;:'’] )(?:[ldLD]['’])?([A-ZÉÈÀ]\w+)", t)
    return any(n not in known for n in re.findall(r"\d+", t)) or any(_flat(m)[:4] not in stems for m in names if len(_flat(m)) > 1 and _flat(m) not in ("jc", "av"))


def gestures(rows, scene, found, ctx) -> set[int]:
    """Reconstitution : les phrases qui ne montrent que des gens anonymes à cet instant. Une question fermée par phrase : la réponse ne change pas d'un passage à l'autre."""
    from .script import _enum, _obj
    out = set()
    for k, t in enumerate(rows):
        if len(t.split()) > 32 or invented(t, scene, found):
            continue
        r = llm.ask_json("Tu réponds par oui ou par non.", f"""Scène reconstituée : « {scene[:300]} »
Phrase : « {t} »

« instant » : la phrase montre-t-elle un moment précis de cette scène (ce que quelqu'un d'anonyme fait, voit, entend, attend ou ressent, ou un bruit, une lumière, une odeur), et non une coutume, une définition, une explication ou un événement historique ?
« anachronisme » : la phrase contient-elle un objet, un matériau ou un usage qui n'existait pas dans ce lieu à cette époque ?""", _obj(instant=_enum(["oui", "non"]), anachronisme=_enum(["oui", "non"])), temperature=0, check=ctx.check)
        if r["instant"] == "oui" and r["anachronisme"] == "non":
            out.add(k)
    return out


def as_gesture(sentence, scene, ctx) -> str:
    """Une phrase de cours redevient un instant vécu."""
    from .script import S, _obj
    return llm.ask_json("Tu écris la narration d'un film.", f"""Scène reconstituée : « {scene[:300]} »
Phrase refusée, parce qu'elle explique au lieu de montrer : « {sentence} »
Remplace-la par un instant de cette scène : quelqu'un d'anonyme fait un geste avec un objet de ce lieu et de cette époque. Au présent, 9 à 15 mots, sans chiffre, sans nom propre, sans explication.""", _obj(phrase=S), temperature=.4, check=ctx.check)["phrase"].strip()


def careful(sentence, proof, ctx) -> str:
    """La même phrase, avec la prudence de la source."""
    from .script import S, _obj
    return llm.ask_json("Tu corriges une phrase de documentaire.", f"""Source : « {' / '.join(p['quote'] for p in proof)} »
Phrase : « {sentence} »
La source emploie le conditionnel, la phrase affirme. Redis la phrase avec la même prudence (« serait », « pourrait », « selon les chercheurs »), sans rien changer d'autre.""", _obj(phrase=S), temperature=0, check=ctx.check)["phrase"].strip()


def verify(rows, sources, ctx, found=None, story="", scene="") -> list[dict]:
    """Un verdict par phrase : {ok, proofs, fix, why}."""
    from .script import unsupported_numbers
    by, src, out = {s["id"]: s for s in sources}, numbered(found) if found else text(near(sources, rows)), [{"ok": False, "proofs": [], "fix": "", "why": "Aucune preuve trouvée."} for _ in rows]
    facts_by = {f["id"]: f for f in found or []}
    acts = gestures(rows, scene, found, ctx) if scene else set()
    for v in _ask(rows, src, ctx, story, found):
        k = v["index"]
        if not 0 <= k < len(rows):
            continue
        o = out[k]
        o["fix"] = v["correction"].strip()
        if v["statut"] == "sans_fait" and not (invented(rows[k], scene, found) if scene else claims(rows[k])):
            o.update(ok=True, why="")
            continue
        if found:      # la citation du fait a déjà été contrôlée : rien à recopier, donc rien à perdre
            ids = [m[0] for m in (re.search(r"F\d+", p) for p in v["preuves"]) if m]
            proof = [{"source": f["source"], "quote": f["quote"], **({"when": f["when"]} if f.get("when") else {}), **({"where": f["where"]} if f.get("where") else {})} for f in (facts_by[i] for i in dict.fromkeys(ids) if i in facts_by)]
        else:
            proof = [{"source": p["source"].strip("[] "), "quote": p["quote"].strip(" «»\"")} for p in v["preuves"]]
        proof = [p for p in proof if p["source"] in by and quoted(p["quote"], by[p["source"]]["text"])]
        if bad := period_errors(rows[k]):
            o["why"] = bad[0]
        elif k in acts:
            o.update(ok=True, why="")        # imaginé, et annoncé comme tel : aucune preuve n'est affichée
        elif fixed := bounded(rows[k], proof):
            o.update(why="La source dit « moins de » ou « plus de ».", fix=fixed)
        elif overstated(rows[k], proof):
            o.update(why="La source reste prudente (conditionnel), la phrase affirme.", fix=o["fix"] if conditional(o["fix"]) or _CAREFUL.search(o["fix"]) else careful(rows[k], proof, ctx))
        elif v["statut"] == "prouve" and proof and not (off := unsupported_numbers(digits(rows[k]), [{"text": p["quote"] + " " + p.get("when", "")} for p in proof] if found else [by[p["source"]] for p in proof])):
            o["proofs"] = proof
        elif v["statut"] == "prouve" and proof:
            o["why"] = "Date, heure ou chiffre qui n'est pas celui de ce fait : " + " ".join(off)
    todo = [k for k, o in enumerate(out) if o["proofs"]]
    if todo:
        for k, a in zip(todo, _judge([(rows[k], out[k]["proofs"]) for k in todo], by, ctx)):
            out[k]["ok"] = a["ok"] == "oui"
            out[k]["why"] = "" if out[k]["ok"] else f"Non établi par la source : {a['manque']}"
    for k, o in enumerate(out):
        if scene and not o["ok"]:
            o["fix"] = as_gesture(rows[k], scene, ctx)
    return out


def dot(scenes):
    """Une phrase finit par un point, et ses preuves suivent."""
    for s in scenes:
        t = s["narration"].strip()
        if re.search(r"[\w»)]$", t) and not t.endswith((". »", "! »", "? »")):
            last = (sentences(t) or [t])[-1]
            s["narration"] = t + "."
            for p in s.get("proofs", []):
                p["text"] += "." if p["text"] == last else ""
            if s.get("cleared"):
                s["cleared"] = [x + "." if x == last else x for x in s["cleared"]]


def echoes(scenes, ctx) -> list:
    """« Les femmes et les enfants embarquent » puis « On évacue d'abord les femmes et les enfants » : le même fait, dit deux fois, ne reste qu'une fois."""
    from .script import I, _arr, _obj
    rows = [(s, t) for s in scenes for t in sentences(s["narration"])]
    if len(rows) < 3:
        return scenes
    r = llm.ask_json("Tu es relecteur. Tu repères les redites.", "Récit, phrase par phrase :\n" + "\n".join(f"{k}. {t}" for k, (_, t) in enumerate(rows))
                     + "\n\n« redites » : les paires de phrases qui racontent le MÊME fait ou la même étape avec d'autres mots. « garde » : la plus précise ; « retire » : l'autre. Deux étapes différentes d'un même événement ne sont pas une redite. Liste vide si rien ne se répète.",
                     _obj(redites=_arr(_obj(garde=I, retire=I), hi=4)), temperature=0, check=ctx.check)
    gone = set()
    for x in r["redites"]:
        if 0 <= x["retire"] < len(rows) and 0 <= x["garde"] < len(rows) and x["garde"] != x["retire"] and x["garde"] not in gone and len(gone) < len(rows) // 3:
            gone.add(x["retire"])
    for k in gone:
        s, t = rows[k]
        s["narration"] = " ".join(x for x in sentences(s["narration"]) if x != t)
        s["proofs"], s["moved"] = [p for p in s["proofs"] if p["text"] != t], True
    return [s for s in scenes if s["narration"].strip()]


def sourced(scenes):
    """Reconstitution : le geste est imaginé, mais le chaudron ou le bouclier vient d'une page lue. Ce lien reste visible."""
    stem = lambda t: {w[:5] for w in _flat(t).split() if len(w) > 4}
    for s in scenes:
        for f in s.pop("details", []):
            for t in sentences(s["narration"]):
                if stem(t) & stem(f["text"] + " " + f["quote"]) and not any(p["quote"] == f["quote"] for p in s["proofs"]):
                    s["proofs"].append({"text": t, "source": f["source"], "quote": f["quote"], "detail": True})
        s["sources"] = list(dict.fromkeys(p["source"] for p in s["proofs"]))


def prove(scenes, sources, ctx, rounds=3, found=None, scene="") -> tuple[list, list[str]]:
    """Vérifie, corrige puis retire. Rend les plans dont chaque phrase est prouvée ou n'affirme rien, et les remarques."""
    done, cut = {}, []
    dot(scenes)
    for tour in range(rounds + 1):       # la dernière relit les faits remis en secours
        rows = list(dict.fromkeys(t for s in scenes for t in sentences(s["narration"]) if t not in done))
        if not rows:
            break
        change = {}
        for i in range(0, len(rows), 8):
            ctx.progress(.84 + .12 * (tour + i / len(rows)) / rounds, f"Preuves : phrase {i + 1} sur {len(rows)}" + (", après correction" if tour else ""))
            for t, v in zip(rows[i:i + 8], verify(rows[i:i + 8], sources, ctx, found, " ".join(s["narration"] for s in scenes), scene)):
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
    if not kept or not scene and not any(s["proofs"] for s in kept):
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


_MONTHS = {m: k + 1 for k, m in enumerate("janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split())}


def moment(when) -> tuple | None:
    """« 14 avril 1912, 23 h 40 » devient une date que l'on peut comparer. Rien sans année."""
    t = plain(when or "")
    y = re.search(r"\b(\d{1,4}) (?:av|avant)\b", t)
    year = -int(y[1]) if y else int(m[1]) if (m := re.search(r"\b(1\d{3}|20\d\d)\b", t)) else None
    if year is None:
        return None
    d = re.search(rf"\b(?:(\d{{1,2}})(?:er)? )?({'|'.join(_MONTHS)})\b", t)
    h = re.search(r"\b(\d{1,2}) ?h(?:eures?)?(?: ?(\d{2}))?", t)
    return year, _MONTHS[d[2]] if d else 0, int(d[1] or 0) if d else 0, int(h[1]) + int(h[2] or 0) / 60 if h else 0


def by_date(plans) -> list[dict]:
    """Les plans datés sont remis dans l'ordre. Ceux sans date gardent leur place."""
    dated_ = [(k, min(x for f in p["faits"] if (x := moment(f.get("when"))))) for k, p in enumerate(plans) if any(moment(f.get("when")) for f in p["faits"])]
    out = list(plans)
    for (k, _), (n, _) in zip(dated_, sorted(dated_, key=lambda x: x[1])):
        out[k] = plans[n]
    return out


_FOG = r"(?:fog(?:gy)?|mist(?:y)?|haz[ey])"
_MOON = r"(?:moonlight|moonlit|moon(?:beams?)?)"


def sky(found, sources, rows):
    """Brouillard et lune partent des images dès qu'une page les dément : le modèle les remet par habitude."""
    said = " ".join(s["text"] for s in sources) + " ".join(f["text"] + " " + f["quote"] for f in found)
    bad = [p for p, no in ((_FOG, r"mer d['’]huile|sans (?:brume|brouillard)|(?:nuit|temps|ciel) (?:tr[èe]s |parfaitement |particulièrement )?(?:clair|dégagé|étoilé)e?|sans nuages?|clear (?:night|sky)|flat calm"),
                           (r"(?:round(?:ed)?|circular)(?=\s+(?:\w+\s+){0,3}(?:hut|house|dwelling|home|cottage|roundhouse)s?\b)", r"\A(?!.*(?:maisons?|huttes?|habitations?|cabanes?|plan)[^.]{0,40}(?:rond|circulaire))"),
                           (_MOON, r"(?:sans|pas de|absence de) (?:clair de )?lune|nouvelle lune|moonless|no moon")) if re.search(no, said, re.I | re.S)]
    for x, keys in rows:
        for k in keys:
            t = x.get(k) or ""
            for p in bad:
                around = r"(?:\b(?:in|through|under|with|by|and|of|from|into|a|an|the|thick|dense|heavy|light|pale|cold|full|bright|faint|soft|swirling|rolling|low|sea|white|gr[ea]y|silver\w*|dim|partially|obscured|shrouded|surrounded|lit|bathed)\s+)*"
                t = re.sub(rf"{around}\b{p}\b(?:\s+banks?)?", " ", t, flags=re.I)
            if t != (x.get(k) or ""):
                t = re.sub(r"\s+([,.;])", r"\1", re.sub(r"\s{2,}", " ", t))
                x[k] = re.sub(r"([,;])(?:\s*[,;])+|^[\s,;.]+", r"\1", t).strip(" ,;") or "clear dark night, stars"


ORDER = """- Le premier ou le deuxième plan dit de quoi l'on parle, par son nom, et quand.
- Les faits marqués ★ passent avant les autres : ce sont eux que l'on retient. Un contraste entre deux chiffres vaut mieux qu'une description. Un moment décisif est donné avec son heure ou sa date.
- Ensuite, l'événement lui-même, dans l'ordre exact où les choses sont arrivées : ses moments forts, ce que font les gens. Une phrase ne parle jamais d'un moment d'avant celui du plan précédent.
- Le dernier plan conclut par une conséquence forte. Si la demande fixe un lieu ou un moment, il y revient : ce qui attend ces gens, avec un fait daté de ce moment-là ou juste après.
- Un fait dont le lieu n'est pas celui de la vidéo reste de côté.
- Si la demande fixe un lieu ou un moment (« la veille », « à l'aube », « dans un village »), le récit y reste : au moins la moitié des plans s'y passent, avec les faits sur la vie, les maisons, les vêtements et les gestes de ce lieu. Le contexte général tient en un ou deux plans.
- Laisse de côté les anecdotes hors sujet : films, chansons, livres, autres événements."""
SCENE = """C'est une RECONSTITUTION, annoncée comme telle, et pas un cours : le spectateur vit ce moment avec des gens anonymes de ce lieu.
- Tous les plans se passent dans le lieu et au moment demandés, sur une seule durée courte et continue, dans l'ordre.
- « phrase » : la narration du plan, au présent, 9 à 15 mots. Elle commence par quelqu'un et dit ce qu'il fait (« Une femme ranime le feu sous le chaudron de bronze. », « Le garde touche les pierres calées entre les poutres du rempart. »). Le fait prouvé n'est qu'un détail dans la phrase : une matière, un outil, un plat, une arme.
- Au moins un plan sur deux contient un tel détail. Jamais de définition, d'explication, de « les Gaulois faisaient », de chiffre, de fouilles, de musée ni de mot savant.
- Des gens différents d'un plan à l'autre : homme, femme, enfant, vieillard, garde.
- La tension de la demande monte à chaque plan : un bruit, un regard, un silence. Le dernier plan la montre arriver."""


def outline(system, brief, found, count, ctx, frame="") -> list[dict]:
    """Avant d'écrire : quels faits raconter, dans quel ordre, et ce que l'on voit. Un plan, un ou deux faits, jamais deux fois le même."""
    from .script import S, _arr, _obj
    by = {f["id"]: f for f in found}
    scene = brief.get("_scene")
    count = count if scene else min(count, len(found))
    rules = SCENE if scene else ORDER
    r = llm.ask_json(system, f"""Demande : « {brief['prompt']} »
{frame}

Faits prouvés :
{chr(10).join(f"{f['id']}. {_line(f)}{' ★' if f.get('force') == 3 else ''}" for f in found)}

Choisis de quoi raconter une histoire en {count} plans, comme un grand documentaire :
{rules}
Pour chaque plan : « faits », les numéros d'un ou deux faits, chacun utilisé une seule fois ; « image », ce que l'on voit pendant ce temps, en une phrase, dans le lieu et au moment du fait.{" Numéros de faits facultatifs." if scene else ""}""",
                     _obj(plans=_arr(_obj(faits=_arr(S, 0 if scene else 1, 2), image=S, **({"phrase": S} if scene else {})), count, count)), temperature=.3, check=ctx.check)
    seen, out = set(), []
    for p in r["plans"]:
        ids = [k for k in dict.fromkeys(x.strip(" .[]") for x in p["faits"]) if k in by and k not in seen]
        seen |= set(ids)
        out += [{"faits": [by[k] for k in ids], "image": p["image"].strip(), "phrase": (sentences(p.get("phrase", "")) or [""])[0]}] if ids or scene and p["image"].strip() else []
    if not scene:
        out = by_date(out)
    if out and brief.get("_drama"):       # une catastrophe sans sa cause ni son bilan n'est pas racontée
        for role, at in (("cause", min(1, len(out) - 1)), ("bilan", len(out) - 1)):
            best = key_fact(found, role)
            if best and not key_fact([f for p in out for f in p["faits"]], role):
                out[at]["faits"].append(best)
    return out


def essential(scenes, found, brief):
    """Dans une catastrophe, la cause et le nombre de morts sont dits, même si le scénariste les a oubliés."""
    from .script import new_scene
    if not brief.get("_drama") or not scenes:
        return scenes
    said = digits(" ".join(s["narration"] for s in scenes))
    key = lambda t: {w[:6] for w in _flat(t).split() if len(w) > 4}
    out = list(scenes)
    for role in ("cause", "bilan"):
        best = key_fact(found, role)
        if not best:
            continue
        told = any(_DEAD.search(t) and re.search(r"\d", t) for t in sentences(said)) if role == "bilan" else len(key(best["text"]) & key(said)) >= .5 * len(key(best["text"]))
        if told:
            continue
        s = new_scene(chapter=out[-1]["chapter"], narration=best["text"], visual=best["text"], motion_prompt="", shot="plan_large", light=out[-1]["light"], ambience=out[-1]["ambience"], sounds_old=True)
        s.update(proofs=[{"text": t, "source": best["source"], "quote": best["quote"]} for t in sentences(best["text"])], cleared=sentences(best["text"]), sources=[best["source"]], nature="source", moved=True, twin=True, must=True)
        out.insert(min(1, len(out)) if role == "cause" else len(out), s)
    return out


def beats(plans) -> str:
    """Le déroulé, tel qu'il est donné au scénariste. Une scène reconstituée est donnée en gestes, sans les faits : le scénariste les réciterait."""
    if any(p.get("phrase") for p in plans):
        return "\n".join(f"Plan {k + 1} : narration « {p['phrase']} » À l'image : {p['image']}" for k, p in enumerate(plans))
    return "\n".join(f"Plan {k + 1} : " + " ".join(f"{_line(f)} [{f['source']}]" for f in p["faits"]) + (f" À l'image : {p['image']}" if p["image"] else "") for k, p in enumerate(plans))


def opening(system, scenes, sources, found, brief, ctx):
    """Le sujet et l'année sont dits dans les deux premières phrases : sinon le spectateur ne sait pas de quoi on parle."""
    from .script import S, _obj
    name, year = brief.get("_subject", ""), brief.get("_year", "")
    said = " ".join(sentences(" ".join(s["narration"] for s in scenes))[:2])
    marks = [w for w in _flat(name).split() if len(w) > 3]
    year = year if any(year in f["text"] or year in f["quote"] for f in found) else ""
    head = (sentences(said) or [""])[0]          # le nom dès la première phrase, l'année dans les deux premières
    miss = [x for x in (name if marks and not any(w[:6] in _flat(head) for w in marks) else "", year if year and year not in said else "") if x]
    first = next((s for s in scenes if s["narration"].strip()), None)
    if not miss or not first:
        return
    old = sentences(first["narration"])[0]
    for _ in range(2):
        new = llm.ask_json(system, f"""Faits prouvés :
{numbered(found)}

Première phrase du récit : « {old} »
La suite : « {' '.join(s['narration'] for s in scenes)[len(old):][:500]} »
Le spectateur doit comprendre tout de suite de quoi l'on parle : récris cette première phrase pour qu'elle dise aussi {' et '.join(f'« {x} »' for x in miss)}, avec un verbe d'action, 10 à 20 mots, sans rien ajouter que les faits ne disent pas et sans répéter la suite.""", _obj(phrase=S), temperature=.5, check=ctx.check)["phrase"].strip()
        v = verify([new], sources, ctx, found)[0]
        if v["ok"] and v["proofs"] and all(_flat(x)[:6] in _flat(new) for x in miss):
            first["narration"] = first["narration"].replace(old, new, 1)
            first["proofs"] = [{"text": t, **p} for t in sentences(new) for p in v["proofs"]] + [p for p in first["proofs"] if p["text"] != old]
            first["cleared"] = sentences(new) + [t for t in first["cleared"] if t != old]
            first["sources"], first["nature"], first["moved"] = list(dict.fromkeys(p["source"] for p in first["proofs"])), "source", True
            return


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


def match_images(system, scenes, ctx, known=""):
    """Un texte coupé ou corrigé peut ne plus parler de ce que montre le plan : image et mouvement sont refaits d'après la phrase."""
    _redraw(system, scenes, ctx, known)
    if _twins(scenes):          # deux plans ont reçu la même image : le second est refait
        _redraw(system, scenes, ctx, known)
    for s in scenes:
        s.pop("twin", None)


def _twins(scenes) -> bool:
    seen, found = [], False
    for s in scenes:
        w = set(_flat(s["visual"]).split())
        if w and any(len(w & o) / len(w | o) > .8 for o in seen):
            s["moved"] = s["twin"] = found = True
        seen.append(w)
    return found


def _redraw(system, scenes, ctx, known):
    from .script import S, _arr, _obj
    _twins(scenes)
    at = {id(s): k for k, s in enumerate(scenes)}
    moved = [s for s in scenes if s.pop("moved", False) and not s["dialogue"]]
    for i in range(0, len(moved), 8):
        part = moved[i:i + 8]
        rows = "\n".join(f"{k}. " + (f"NARRATION : {s['narration']}" if s["narration"].strip() else "SANS PAROLES") + " | IMAGE : " + ("aucune, à créer : un autre sujet que le plan d'avant, « " + (scenes[at[id(s)] - 1]["visual"][:160] if at[id(s)] else "") + " »" if s.get("twin") else s["visual"]) + f" | MOUVEMENT : {'à créer' if s.get('twin') else s['motion_prompt']}" for k, s in enumerate(part))
        r = llm.ask_json(system, f"""Plans dont le texte vient de changer :
{rows}
{(chr(10) + 'Ce que l’on sait des lieux et des conditions, à ne pas contredire :' + chr(10) + known) if known else ''}

Pour chacun des {len(part)} plans, dans l'ordre :
« image » : en anglais, ce qui montre exactement ce que dit sa narration : le sujet dont elle parle, son action, son lieu, son moment, avec le nombre exact de sujets. Le sujet de la phrase se voit nettement et il est nommé en clair (« the RMS Titanic, a huge ocean liner with four funnels », pas seulement la mer autour). Deux plans voisins montrent des sujets différents. Un personnage porte la tenue de sa fiche, sans manteau ni chapeau ajouté. Une image qui convient déjà est recopiée.
« mouvement » : en anglais, un seul mouvement simple de ce qui est VISIBLE dans cette image. Personne ne bouge dans une image sans personne.""",
                         _obj(plans=_arr(_obj(image=S, mouvement=S), len(part), len(part))), temperature=.4, check=ctx.check)
        for s, v in zip(part, r["plans"]):
            if len(v["image"].strip()) > 20:
                if v["image"].strip() != s["visual"]:
                    s["visual"], s["sounds_old"] = v["image"].strip(), True
                if len(v["mouvement"].strip()) > 5:
                    s["motion_prompt"] = v["mouvement"].strip()


def shortened(t, known) -> str:
    """La phrase déjà vérifiée dont celle-ci est le début, coupé à une virgule. Une réserve retirée (« selon… », « peut-être ») change le sens : la phrase est alors à revoir."""
    a = _flat(t)
    for k in known:
        cut = _flat(k)
        rest = k[len(t.rstrip(" .!?…,;:")):]
        if a == cut:
            return k
        if len(a.split()) >= 4 and k.startswith(t.rstrip(" .!?…,;:")) and re.match(r"\s*[,;:]", rest) and not _CAREFUL.search(rest) and not conditional(rest) and not re.search(r"\b(?:mais|sauf|sans|ne|pas|si|moins|plus)\b", rest, re.I):
            return k
    return ""


def split(scenes):
    """Deux phrases dans un plan long deviennent deux plans, chacun avec sa propre image et ses propres preuves."""
    from .script import _short
    before, out = {s["id"]: s["narration"] for s in scenes}, _short(scenes)
    for s in out:
        s.pop("planned", None)
        if before.get(s["id"]) != s["narration"]:
            mine = sentences(s["narration"])
            old = {t: shortened(t, s["cleared"]) for t in mine}
            s["proofs"] = [{**p, "text": t} for t in mine for p in s["proofs"] if p["text"] in (t, old[t])]
            s["cleared"], s["sources"] = [t for t in mine if old[t]], list(dict.fromkeys(p["source"] for p in s["proofs"]))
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
        if 0 <= k < len(scenes) and not scenes[k].get("must") and size([s for s in out if s is not scenes[k]]) >= want * .8 and len(out) > 2:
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


def announce(system, scenes, brief, scene, ctx):
    """Une reconstitution se dit dès la première phrase : le spectateur sait que les gestes sont imaginés."""
    from .script import S, _obj
    first = scenes[0]
    old = sentences(first["narration"])[0]
    if re.search(r"\b(?:imagin(?:ons|ez)|reconstitu\w+)\b", first["narration"], re.I):
        return
    new = llm.ask_json(system, f"""Demande : « {brief['prompt'][:400]} »
Première phrase du récit : « {old} »
Écris la phrase d'ouverture qui vient juste AVANT elle : elle commence par « Imaginons » et dit seulement le lieu, l'époque et le moment de la demande, 6 à 14 mots (« Imaginons un village gaulois, à l'aube, en 52 avant notre ère. »). Ni personne, ni geste, ni autre fait.""", _obj(phrase=S), temperature=.4, check=ctx.check)["phrase"].strip()
    if not re.match(r"imaginons\b", new, re.I) or invented(new, scene, None) or len(new.split()) > 17 or len(sentences(new)) > 1:
        new = "Imaginons cette scène, reconstituée d'après les sources."
    new = new if re.search(r"[.!?…]$", new) else new + "."
    first["narration"] = f"{new} {first['narration']}"          # deux phrases : un plan trop long sera coupé entre elles
    first["cleared"], first["moved"] = sentences(new) + first["cleared"], True


def finish(system, script, scenes, sources, found, brief, ctx) -> tuple[list, list[str]]:
    """Dernière étape du mode vrai : prouver, compléter, redire avec ses mots, accorder les images."""
    from .script import WORDS_PER_SECOND
    want = int(brief["duration"]) * WORDS_PER_SECOND * .92
    intent = script.get("intent") or {}
    scene = " ".join([brief["prompt"], intent.get("epoque", ""), intent.get("lieu", ""), brief.get("_subject", ""), brief.get("_year", "")]) if brief.get("_scene") else ""
    scenes, notes = prove(scenes, sources, ctx, 3, found, scene)
    scenes = echoes(scenes, ctx)
    scenes = scenes if scene else extend(system, scenes, sources, found, want, ctx)
    scenes = trim(essential(scenes, found, brief), want, brief, ctx)
    own_words(scenes, sources, found, ctx)
    if scene:
        script["scene"] = scene
        notes.append("Scène reconstituée : les gestes des gens anonymes sont imaginés, le cadre et les faits viennent des sources.")
        announce(system, scenes, brief, scene, ctx)
        dot(scenes)
        sourced(scenes)
    else:
        opening(system, scenes, sources, found, brief, ctx)
    scenes = split(scenes)
    prove_title(script, found, brief, ctx, " ".join(s["narration"] for s in scenes))
    notes += lone(scenes)
    if sum(len(s["narration"].split()) for s in scenes) < want * .7:
        notes.insert(0, "La vidéo est plus courte que demandé : les sources ne permettent pas d'en dire plus sans inventer. Ajoute des liens pour l'allonger.")
    return scenes, notes


def prove_title(script, found, brief, ctx, told=""):
    """Le titre s'affiche à l'écran : un mot faux (« abysses » pour un haut-fond) suffit à tromper."""
    from .script import S, _enum, _obj
    r = llm.ask_json("Tu es vérificateur de faits, strict et littéral. Tu ne te sers que des faits fournis.", f"""Faits prouvés :
{numbered(found)}

Ce que raconte la vidéo : « {told} »
Titre de la vidéo : « {script['title']} »
« avis » : « faux » si un mot du titre contredit ces faits, s'il dit autre chose ou le contraire de ce que raconte la vidéo (« L'essor » pour une veille de bataille), exagère, ou situe le sujet là où il n'est pas ; « juste » sinon. Une image poétique claire est permise.
« titre » : le titre, ou s'il est faux un nouveau titre exact et accrocheur, 3 à 7 mots, sans point.""", _obj(avis=_enum(["juste", "faux"]), titre=S), temperature=.2, check=ctx.check)
    new = r["titre"].strip(" «».\"")
    if r["avis"] == "faux" and 0 < len(new.split()) <= 9:
        script["title"] = new


def recheck(doc, narration, ctx) -> dict:
    """Plan réécrit par une consigne : même exigence. Les textes des sources sont gardés avec le projet pour cela."""
    kept, _ = prove([{"narration": narration}], doc["sources"], ctx, scene=doc["script"].get("scene", ""))
    return {k: v for k, v in kept[0].items() if k != "corrected"}


def pending(scene) -> list[str]:
    """Phrases changées depuis la dernière vérification."""
    known = {p["text"] for p in scene.get("proofs", [])} | set(scene.get("cleared", []))
    noted, bare = " ".join(scene.get("checks", [])), {t.rstrip(" .!?…") for t in known}
    return [t for t in sentences(scene["narration"]) if t.rstrip(" .!?…") not in bare and t not in noted and not shortened(t, known)]

"""Recherche de sujets : tendances réelles, titres du jour, sujets intemporels, questions du public. Chaque idée est ensuite mesurée, puis notée."""
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from urllib.parse import quote

import httpx

from .. import db
from ..engines import enquete, llm, research
from ..engines.demande import plain
from ..engines.script import I, S, _arr, _enum, _obj
from ..jobs import UserError
from . import learn, store
from .platforms import ALL, Later, Reconnect, Refused

TRENDS = "https://trends.google.com/trending/rss?geo=FR"
TOP = "https://wikimedia.org/api/rest_v1/metrics/pageviews/top/fr.wikipedia/all-access/{}"
VIEWS = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/fr.wikipedia/all-access/user/{}/daily/{}/{}"
SOURCES = {"tendances": "Tendances du moment (Google Tendances, pages Wikipédia les plus lues)", "actualite": "Actualités de la presse et de la science", "intemporel": "Sujets intemporels", "questions": "Questions de tes spectateurs"}
WEIGHTS = {"interet": .22, "popularite": .16, "concurrence": .1, "pertinence": .2, "captivant": .2, "fidelisation": .12}
MARKS = {"interet": "Intérêt", "popularite": "Popularité", "concurrence": "Place laissée par la concurrence", "pertinence": "Pertinence pour ton public", "captivant": "Vidéo captivante", "fidelisation": "Fidélisation"}
TRUE_TYPES = ["documentaire-histoire", "documentaire-science", "documentaire-animalier", "espace", "mystere", "actualite", "explicatif"]
FALSE_TYPES = ["histoire", "storytelling", "horreur"]
LIMITS = """Refuse : une personne privée, une accusation non jugée, un drame de moins d'un mois raconté pour le spectacle, un conseil médical, financier ou politique, la haine, les armes, le contenu sexuel, et toute marque mise en avant."""


def words(t) -> set:
    return {w for w in re.findall(r"[a-z0-9]{3,}", plain(t)) if w not in enquete.STOP and w not in ("les", "des", "une", "qui", "que", "est", "son", "ses", "sur", "aux", "par", "pas", "pourquoi", "comment")}


def key(t) -> str:
    return " ".join(sorted(words(t)))


def same(a: set, b: set) -> bool:
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= .7 and len(a & b) >= min(2, len(a), len(b))


def used() -> list[set]:
    """Sujets déjà traités ou proposés, vidéos faites à la main comprises."""
    t = [r["title"] for r in store.q("SELECT title FROM ap_topics WHERE status!='rejete' OR created>?", time.time() - 90 * 86400)] + [r["title"] for r in db.q("SELECT title FROM projects")]
    return [words(x) for x in t]


def trending(check) -> list[dict]:
    out = []
    try:
        r = httpx.get(TRENDS, timeout=15, headers=research.UA)
        ns = "{https://trends.google.com/trending/rss}"
        for it in ET.fromstring(r.content).iter("item") if r.status_code == 200 and b"<!ENTITY" not in r.content[:3000] else []:
            news = [x.findtext(ns + "news_item_title", "") for x in it.iter(ns + "news_item")][:2]
            out.append({"text": f"{it.findtext('title', '')} : {' / '.join(news)}", "from": "Google Tendances", "url": next((x.findtext(ns + "news_item_url", "") for x in it.iter(ns + "news_item")), ""), "heat": it.findtext(ns + "approx_traffic", "")})
    except (httpx.HTTPError, ET.ParseError):
        pass
    check()
    for back in (1, 2):
        try:
            r = httpx.get(TOP.format((date.today() - timedelta(days=back)).strftime("%Y/%m/%d")), timeout=15, headers=research.UA)
            if r.status_code != 200:
                continue
            for a in r.json()["items"][0]["articles"][:60]:
                if ":" not in a["article"] and not a["article"].startswith("Cookie"):
                    t = a["article"].replace("_", " ")
                    out.append({"text": t, "from": "Wikipédia, pages les plus lues", "url": "https://fr.wikipedia.org/wiki/" + quote(a["article"]), "heat": f"{a['views']} lectures"})
            break
        except (httpx.HTTPError, KeyError, ValueError, IndexError):
            continue
    return out


def gather(s, check) -> tuple[list[dict], list[str]]:
    got, notes = [], []
    if "tendances" in s["sources"]:
        t = trending(check)
        got += t[:14] + [x for x in t if "Wikipédia" in x["from"]][:26]
        t or notes.append("Tendances inaccessibles pour le moment")
    if "actualite" in s["sources"]:
        science = bool(set(s["themes"]) & {"espace", "science", "technologie", "nature"}) or not s["themes"]
        h = enquete.headlines(False, check, 22) + (enquete.headlines(True, check, 22) if science else [])
        got += [{"text": x["title"], "from": x["site"], "url": x["url"], "heat": f"repris par {x['sites']} rédactions" if x["sites"] > 1 else ""} for x in h]
        h or notes.append("Presse inaccessible pour le moment")
    if "questions" in s["sources"]:
        got += [{"text": c["text"][:200], "from": "question d'un spectateur", "url": "", "heat": f"{c['likes']:.0f} mentions j'aime"} for c in store.q("SELECT * FROM ap_comments WHERE text LIKE '%?%' ORDER BY likes DESC, at DESC LIMIT 15")]
    seen, uniq = set(), []
    for x in got:
        if x["text"] not in seen:
            seen.add(x["text"])
            uniq.append(x)
    return uniq, notes


def popularity(title, check=None) -> tuple[dict | None, str]:
    """Lectures de la page Wikipédia correspondante sur 30 jours. Une page introuvable est dite, pas devinée."""
    try:
        with httpx.Client(timeout=15, headers=research.UA, follow_redirects=True) as c:
            hits = research._call(c, "fr", check, action="query", list="search", srsearch=title, srlimit=1)["query"]["search"]
        if not hits:
            return None, "aucune page Wikipédia trouvée"
        page = hits[0]["title"]
        f = lambda d: d.strftime("%Y%m%d")
        r = httpx.get(VIEWS.format(quote(page.replace(" ", "_"), safe=""), f(date.today() - timedelta(days=31)), f(date.today() - timedelta(days=1))), timeout=15, headers=research.UA)
        if r.status_code != 200:
            return {"page": page, "views": None}, "lectures non mesurées"
        v = [x["views"] for x in r.json()["items"]]
        return {"page": page, "views": sum(v), "rising": len(v) > 13 and sum(v[-7:]) > 1.5 * sum(v[-14:-7])}, ""
    except (httpx.HTTPError, KeyError, ValueError):
        return None, "Wikipédia ne répond pas"


def rivals(title) -> dict | None:
    """Vidéos récentes sur le même sujet, si une chaîne YouTube est connectée."""
    a = store.one("SELECT * FROM ap_accounts WHERE platform='youtube' AND state='ok'")
    if not a:
        return None
    try:
        return ALL["youtube"].search(a, title)
    except (Later, Reconnect, Refused, KeyError):
        return None


def total(marks) -> float:
    """Une note inconnue ne compte pas : elle n'est remplacée par aucune supposition."""
    k = {m: x["note"] for m, x in marks.items() if x.get("note") is not None}
    return round(10 * sum(WEIGHTS[m] * n for m, n in k.items()) / sum(WEIGHTS[m] for m in k), 1) if k else 0


def search(ctx, count=6) -> list[dict]:
    """Cherche, écarte les doublons, mesure et note. Les sujets gardés sont proposés, du plus prometteur au moins prometteur."""
    s = store.settings()
    if not llm.available()[0]:
        raise UserError(llm.available()[1])
    ctx.progress(.03, "Sujets : lecture des tendances et de la presse")
    mat, notes = gather(s, ctx.check)
    rows, done = learn.results(), used()
    themes = learn.allowed("theme", s["themes"] or [t for t in learn.THEMES if t != "perso"])
    liked = learn.beliefs(rows, "theme")
    known = "\n".join(f"- {learn.label('theme', t)} : {'réussit mieux que la moyenne' if x['mean'] > .05 else 'réussit moins bien' if x['mean'] < -.05 else 'dans la moyenne'} ({x['n']} vidéos)" for t, x in liked.items() if x["n"] >= 3)
    interests = [i for a in store.q("SELECT id FROM ap_accounts") for i in (store.value(f"interests:{a['id']}") or {}).get("aime", [])]
    recent = [r["title"] for r in store.q("SELECT title FROM ap_topics ORDER BY created DESC LIMIT 40")]
    types = (TRUE_TYPES if s["truth"] != "invente" else []) + (FALSE_TYPES if s["truth"] != "vrai" else [])
    ctx.progress(.2, "Sujets : choix des meilleures idées")
    r = llm.ask_json(f"Tu es rédacteur en chef d'une chaîne de vidéos courtes en français. Nous sommes le {date.today():%d/%m/%Y}. Tu choisis des sujets vrais, vérifiables et racontables en images.", f"""Thèmes permis : {', '.join(f'{t} ({learn.THEMES[t]})' for t in themes)}.
{f"Thèmes propres à la chaîne : {s['own_themes']}" if s['own_themes'].strip() else ''}
{f"À éviter absolument : {s['avoid']}" if s['avoid'].strip() else ''}
{LIMITS}

Matière du moment, numérotée :
{chr(10).join(f"{k}. {x['text'][:170]} ({x['from']}{', ' + x['heat'] if x['heat'] else ''})" for k, x in enumerate(mat)) or 'aucune'}

{f"Ce que l'on a mesuré sur cette chaîne :{chr(10)}{known}" if known else "Aucun résultat mesuré pour l'instant."}
{f"Le public dit aimer : {', '.join(interests[:10])}" if interests else ''}
Déjà traités, à ne pas reprendre : {' ; '.join(recent) or 'rien'}

Propose {count + 4} sujets différents. {'Mélange les sujets tirés de la matière et des sujets intemporels, connus et documentés.' if 'intemporel' in s['sources'] else 'Pars seulement de la matière numérotée.'}
« numero » : la matière utilisée, ou -1 pour un sujet intemporel. « titre » : le sujet en 3 à 9 mots, avec le nom propre exact. « angle » : une phrase, le point précis qui surprend. « page » : le titre probable de l'article d'encyclopédie.
« type » : {'documentaire ou style vrai si le sujet est réel' if FALSE_TYPES[0] in types else 'le style qui sert le mieux le sujet'}.
Notes de 0 à 10, sévères, 5 = ordinaire : « interet » pour le grand public ; « captivant » : y a-t-il une vraie surprise et des images fortes ; « fidelisation » : donne-t-il envie d'une suite ; « pertinence » : proche des thèmes et du public de la chaîne.""",
                     _obj(sujets=_arr(_obj(numero=I, titre=S, angle=S, page=S, theme=_enum(themes), type=_enum(types), interet=I, captivant=I, fidelisation=I, pertinence=I), 1, count + 4)), temperature=.7, check=ctx.check)
    out, ten = [], lambda x: max(0, min(10, x))
    for k, x in enumerate(r["sujets"]):
        ctx.progress(.45 + .5 * k / len(r["sujets"]), f"Sujets : mesure de « {x['titre'][:50]} »")
        w = words(x["titre"])
        if len(w) < 1 or any(same(w, o) for o in done):
            continue
        done.append(w)
        src = mat[x["numero"]] if 0 <= x["numero"] < len(mat) else None
        true = x["type"] in TRUE_TYPES
        pop, why = popularity(x["page"] or x["titre"], ctx.check) if true else (None, "histoire inventée")
        if true and pop is None and not src and "aucune page" in why:
            continue          # sujet « vrai » sans aucune trace : le modèle l'a peut-être inventé
        comp = rivals(x["titre"]) if len(out) < 4 else None
        note = ten(2 * math.log10(pop["views"] + 1) - (0 if pop.get("rising") else .5)) if pop and pop["views"] is not None else None
        b = liked.get(x["theme"])
        fit = ten(x["pertinence"] + (5 * b["mean"] if b and b["n"] >= 3 else 0))
        marks = {"interet": {"note": ten(x["interet"]), "why": "avis de l'IA"}, "captivant": {"note": ten(x["captivant"]), "why": "avis de l'IA"}, "fidelisation": {"note": ten(x["fidelisation"]), "why": "avis de l'IA"},
                 "pertinence": {"note": round(fit, 1), "why": f"corrigé par {b['n']} vidéos mesurées" if b and b["n"] >= 3 else "avis de l'IA, pas encore de résultats"},
                 "popularite": {"note": None if note is None else round(note, 1), "why": why or f"{pop['views']:,} lectures de « {pop['page']} » en 30 jours".replace(",", " ") + (", en hausse" if pop.get("rising") else "")},
                 "concurrence": {"note": round(ten(10 - 1.6 * math.log10(1 + sum(comp["views"]) / max(1, len(comp["views"])))), 1), "why": f"les {len(comp['views'])} vidéos récentes les plus vues font {sum(comp['views']) / max(1, len(comp['views'])):,.0f} vues en moyenne".replace(",", " ")} if comp else {"note": None, "why": "inconnue sans chaîne YouTube connectée"}}
        out.append(add(x["titre"], x["angle"], theme=x["theme"], truth="vrai" if true else "invente", type=x["type"], marks=marks, origin=src["from"] if src else "sujet intemporel", url=(src or {}).get("url", "")))
    if not out and notes:
        raise UserError("Aucun nouveau sujet trouvé. " + ". ".join(notes) + ".")
    store.remember("decision", f"{len(out)} sujet(s) proposé(s)", " ; ".join(f"{t['title']} ({t['total']:.0f}/100)" for t in sorted(out, key=lambda t: -t["total"])) + (f". {'. '.join(notes)}." if notes else ""))
    return out


def add(title, angle="", *, theme="perso", truth="vrai", type="documentaire-histoire", marks=None, origin="ajouté par toi", url="", status="propose", series=None, episode=None) -> dict:
    title = title.strip().rstrip(".")[:140]
    if not title:
        raise UserError("Écris un sujet.")
    tid = db.new_id()
    prompt = title + (f". {angle.strip()}" if angle.strip() else "")
    store.add("topics", id=tid, title=title, key=key(title), theme=theme, prompt=prompt, truth=truth, type=type, origin=origin, url=url if url.startswith("https://") else "", marks=marks or {}, total=total(marks or {}) * 1.0,
              status=status, series_id=series, episode=episode, why=angle.strip(), created=time.time())
    return store.get("topics", tid)


def expire():
    """Une tendance de la semaine dernière n'en est plus une."""
    store.run("UPDATE ap_topics SET status='perime' WHERE status='propose' AND origin NOT IN('sujet intemporel','ajouté par toi') AND series_id IS NULL AND created<?", time.time() - 5 * 86400)

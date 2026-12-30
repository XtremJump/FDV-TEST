"""Mode « Histoire inventée » : le monde, les personnages, la suite des causes et la fin sont décidés avant d'écrire le premier plan.
Une fois l'histoire écrite, on cherche les contradictions et on les corrige, jusqu'à ce qu'il n'en reste plus."""
import random
import re

from . import llm
from .demande import plain

ROUNDS = 3
# Les modèles de langage redonnent toujours les mêmes prénoms : on les écarte et on en propose d'autres, tirés au sort.
WORN = {"elara", "elias", "lyra", "aria", "kael", "luna", "aurora", "orion", "elena", "leo", "maya", "clara", "lena", "sarah", "marcus", "liam", "seraphina", "thorne", "zephyr", "nova", "eliott"}
NAMES = ("Mahaut Perrine Solveig Odile Capucine Yvonne Nadège Bérénice Fanta Inès Rozenn Colombe Sidonie Leïla Garance Huguette Maïwenn Joséphine Awa Constance "
         "Anselme Gaspard Yann Baptiste Issa Firmin Corentin Octave Mehdi Lazare Ronan Hippolyte Achille Bastien Tiago Ambroise Loïc Séverin Malo Félicien").split()


def _schema():
    from .script import S, _arr, _obj
    return _obj(promesse=S, regles=_arr(S, 1, 6), personnages=_arr(_obj(nom=S, role=S, veut=S, cache=S), hi=5), lieux=_arr(S, 1, 5),
                chronologie=_arr(_obj(moment=S, evenement=S, cause=S), 3, 12), indices=_arr(_obj(pose=S, resolution=S), hi=4), fin=S, derniere_phrase=S)


def bible(system, brief, sheet, ctx, shots=6) -> dict:
    ctx.progress(.1, "Histoire : personnages, causes et fin")
    first = llm.ask_json(system, f"""Demande : « {brief['prompt']} »
Durée : {brief['duration']} secondes.
{sheet}

Invente l'histoire AVANT de l'écrire, à la taille de cette durée : un seul fil principal, peu de personnages, une fin qui répond au début.
« promesse » : la vraie question, avec un point d'interrogation, que se pose le spectateur dès les premières secondes.
« regles » : ce qui est possible et impossible dans ce monde (époque, techniques, magie, distances). Tout le récit s'y tient.
« personnages » : toute personne qui compte, même absente ou morte (un frère disparu), avec un prénom ; rôle, ce qu'il veut, ce qu'il cache ou ignore (vide si rien).
« chronologie » : {max(3, min(12, shots))} événements au plus, dans l'ordre où ils arrivent, chacun causé par un précédent. Aucun hasard ne sauve un personnage.
« indices » : ce qui est posé tôt et sa résolution plus tard.
« fin » : un seul fait précis, sous les yeux du spectateur, en une phrase simple. Il répond à la question du début et découle du dernier événement. Pas de morale, pas de « prouvant que », pas de deuxième révélation. Ce qui était inconnu (une ombre, une voix, un objet) est identifié : on sait qui c'est, ou ce que c'est.
« derniere_phrase » : la phrase exacte que dira le narrateur à la fin, 8 à 18 mots. Elle dit ce fait clairement, pour quelqu'un qui n'a rien lu d'autre, et donne envie de revoir le début. Elle nomme une personne ou une chose et ce qui lui est arrivé, comme « Le gardien qui lui répond est mort depuis dix ans. » Jamais une formule sur la lumière, le monde, le temps ou le destin.
Chaque événement se voit ou s'entend : un geste, une parole précise, un objet, un fait. Interdits : « elle comprend que », « une certitude », « son destin », les symboles et les états d'âme à la place d'une action.
Écris mot pour mot les paroles, les questions et les messages importants : si un message apparaît, on sait ce qu'il dit. La fin apporte une information nouvelle qui change le sens du début.
Prénoms possibles, si l'époque et le pays le permettent : {', '.join(random.sample(NAMES, 8))}. N'utilise aucune personne réelle.""", _schema(), temperature=.9, check=ctx.check)
    b = rename(llm.ask_json(system, f"""Voici le projet d'une histoire de {brief['duration']} secondes pour la demande « {brief['prompt']} » :

{text(first)}

Relis-le en scripte sévère : effet sans cause, personnage qui sait ce qu'il ne peut pas savoir, règle violée, horaire ou lieu impossible, indice sans résolution, fin qui ne répond pas à la promesse, fin qui demande une explication, dernière phrase qui ne dit pas la fin ou qui n'est qu'une formule, mystère jamais identifié, trop d'événements pour la durée, événement abstrait que l'on ne peut ni filmer ni raconter en une phrase.
Rends le projet entier, corrigé. Ce qui tient déjà reste identique.""", _schema(), temperature=.3, check=ctx.check))
    b["derniere_phrase"] = last_words(system, b, ctx) or b["derniere_phrase"]
    return b


_FORMULA = re.compile(r"\b(?:destin|vivants?|les morts|disparus|l'oubli|éternel\w*|le monde|l'âme|le silence|seulement|la vérité|à jamais)\b", re.I)


def last_words(system, b, ctx) -> str:
    """La phrase de fin, écrite à part : seule, elle doit dire qui, et ce qui lui est arrivé. Une belle formule ne raconte rien."""
    from .script import S, _arr, _obj
    from .verite import _flat
    names = {_flat(p["nom"]).split()[0] for p in b["personnages"] if _flat(p["nom"])}
    end = {w for w in _flat(b["fin"]).split() if len(w) > 3}
    got = llm.ask_json(system, f"""Fin de l'histoire, telle qu'elle arrive : « {b['fin']} »
Question du début : « {b['promesse']} »
Personnages : {' ; '.join(p['nom'] + ', ' + p['role'] for p in b['personnages'])}

Écris 4 façons différentes de dire cette fin, pour la voix du narrateur, 8 à 18 mots chacune. Chaque phrase raconte un fait à quelqu'un qui n'a rien lu : QUI (le prénom écrit dans « Personnages » ci-dessus, avec le lien si besoin), CE QUI LUI EST ARRIVÉ, avec un détail précis (un lieu, un objet, une durée). Verbe d'action, mots de tous les jours. Récit au présent : le présent pour ce qui se passe, le passé composé pour ce qui est arrivé avant, jamais l'imparfait.
Bon : « Le fils du boulanger est enfermé derrière ce mur depuis dix ans. » Mauvais : « Le phare ne guide pas les vivants, il garde les morts. »""", _obj(phrases=_arr(S, 4, 4)), temperature=.7, check=ctx.check)["phrases"]

    def worth(t):
        w = set(_flat(t).split())
        return len(w & end) + 3 * bool(w & names) + 2 * bool(re.search(r"\b(?:son|sa|ses) \w+", t, re.I)) - 4 * len(_FORMULA.findall(t)) - 3 * (not 6 <= len(t.split()) <= 22)
    return max((t.strip(" «»\"") for t in got if t.strip()), key=worth, default="")


def text(b) -> str:
    """Le projet tel qu'il est rappelé au scénariste à chaque étape."""
    if not b:
        return ""
    return "\n".join([f"Question du spectateur : {b['promesse']}", "Règles du monde : " + " ; ".join(b["regles"]),
                      "Personnages : " + " ; ".join(f"{p['nom']}, {p['role']}, veut {p['veut']}" + (f", cache ou ignore {p['cache']}" if p["cache"] else "") for p in b["personnages"]),
                      "Lieux : " + " ; ".join(b["lieux"]), "Chronologie :"] + [f"  {k + 1}. {e['moment']} : {e['evenement']} (parce que {e['cause']})" for k, e in enumerate(b["chronologie"])]
                     + [f"Indice : {i['pose']}. Résolution : {i['resolution']}" for i in b["indices"]] + [f"Fin : {b['fin']}"] + ([f"Dernière phrase du narrateur : « {b['derniere_phrase']} »"] if b.get("derniere_phrase") else []))


def part(b, k, n) -> str:
    """Les événements que la partie k sur n doit raconter."""
    ev = b["chronologie"]
    mine = ev[k * len(ev) // n:(k + 1) * len(ev) // n]
    t = "Cette partie raconte, dans l'ordre et clairement : " + " ; ".join(e["evenement"] for e in mine) + "." if mine else ""
    if k == n - 1:
        t += f" Le dernier plan montre et raconte la fin : {b['fin']}" + (f" Sa narration se termine par cette phrase exacte : « {b['derniere_phrase']} »" if b.get("derniere_phrase") else "")
    return t + " Le spectateur ne connaît pas le projet : ce qui n'est ni dit ni montré n'existe pas pour lui. Dis qui fait quoi, et ce que cela provoque."


def rename(b) -> dict:
    """Remplace un prénom usé dans tout le projet."""
    import json
    t = json.dumps(b, ensure_ascii=False)
    free = [n for n in random.sample(NAMES, len(NAMES)) if n not in t]
    for p in b["personnages"]:
        first = p["nom"].split()[0] if p["nom"].split() else ""
        if plain(first) in WORN:
            woman = bool(re.search(r"\b(?:elle|gardienne|fille|femme|mere|soeur|reine|une)\b|(?:euse|trice|ienne|iere)\b", plain(p["role"] + " " + p["veut"] + " " + p["cache"])))
            new = next(n for n in free if (NAMES.index(n) < 20) == woman)
            free.remove(new)
            t = re.sub(rf"\b{re.escape(first)}\b", new, t)
    return json.loads(t)


def close(b, scenes):
    """La dernière phrase prévue est toujours dite : c'est elle qui donne la fin."""
    from .verite import _flat
    end, last = (b.get("derniere_phrase") or "").strip(" «»"), next((s for s in reversed(scenes) if s["narration"].strip()), None)
    if not end or not last or last is not scenes[-1]:
        return
    from .voice.textfr import sentences
    key = lambda t: {w[:6] for w in _flat(t).split() if len(w) > 3 or w in ("mer", "mur")}
    parts, want = sentences(last["narration"]), key(end)
    while parts and want and len(want & key(parts[-1])) >= .4 * min(len(want), max(1, len(key(parts[-1])))):
        parts.pop()          # déjà dit autrement : la phrase prévue le remplace, sans le répéter
    last["narration"] = " ".join(parts + [end])


def understood(system, b, scenes, chars, ctx, words=0) -> bool:
    """Un lecteur qui ne connaît pas le projet raconte ce qu'il a compris. Si un événement ou la fin lui échappe, tout le texte est repris. Rend vrai quand l'histoire est claire."""
    from .script import I, S, _arr, _obj
    for tour in range(3):
        rows = [r for r in _rows(scenes, chars) if r[1][r[2]].strip()]
        told = "\n".join(f"[plan {k + 1}] {who} : {x[key]}" for k, x, key, who in rows)
        ctx.progress(.78 + .02 * tour, "Histoire : est-elle claire pour quelqu'un qui la découvre ?")
        seen = llm.ask_json("Tu es un spectateur ordinaire. Tu ne supposes rien : tu racontes seulement ce qui est dit ou montré.", f"{told}\n\nRaconte ce qui se passe, dans l'ordre, avec les causes. Puis dis comment cela finit. Dis franchement ce que tu n'as pas compris.",
                            _obj(resume=S, fin=S, pas_compris=S), temperature=.2, check=ctx.check)
        ev = b["chronologie"]
        r = llm.ask_json("Tu compares deux textes avec rigueur.", "Événements prévus :\n" + "\n".join(f"{k}. {e['evenement']}" for k, e in enumerate(ev)) + f"""
{len(ev)}. FIN : {b['fin']}

Ce que le spectateur a compris :
{seen['resume']} Fin : {seen['fin']} Pas compris : {seen['pas_compris']}

« manque » : les numéros des événements qu'il n'a pas compris ou dont il ne parle pas. Un détail secondaire oublié ne compte pas. Liste vide si l'histoire et sa fin sont passées.""", _obj(manque=_arr(I, hi=len(ev) + 1)), temperature=0, check=ctx.check)
        miss = [k for k in dict.fromkeys(r["manque"]) if 0 <= k <= len(ev)]
        if not miss:
            return True
        if tour == 2:
            b["flou"] = [ev[k]["evenement"] if k < len(ev) else f"la fin : {b['fin']}" for k in miss][:3]
            return False
        put(scenes, chars, llm.ask_json(system, f"""Projet de l'histoire :
{text(b)}

Texte actuel, plan par plan :
{shots(scenes, chars)}

Un spectateur n'a pas compris : {' ; '.join(ev[k]['evenement'] if k < len(ev) else 'la fin, ' + b['fin'] for k in miss)}
Réécris les {len(scenes)} plans, dans le même ordre, pour que toute l'histoire soit claire : chaque plan raconte un fait précis, le dernier raconte la fin. Remplace les phrases d'atmosphère par ce qui arrive.
{f"Narration et répliques : environ {words} mots en tout." if words else "Longueur proche de l'actuelle."} {FIELDS}""", _plans(len(scenes)), temperature=.5, check=ctx.check)["plans"])


FIELDS = """Pour chaque plan : « narration », en français, une ou deux phrases, ce que dit le narrateur (vide si le plan est dialogué) ; « repliques », en français, ce que dit le personnage à l'image, sans guillemets, autant de répliques qu'avant ; s'il appelle un absent par son nom, il lui dit « tu » ; « image », en anglais, ce que l'on voit pendant CES paroles-là, et rien d'un autre plan ; « mouvement », en anglais, un seul mouvement simple visible dans cette image."""


def _plans(n):
    from .script import S, _arr, _obj
    return _obj(plans=_arr(_obj(narration=S, repliques=_arr(S, hi=4), image=S, mouvement=S), n, n))


def shots(scenes, chars) -> str:
    """Chaque plan d'un bloc, paroles et image ensemble : séparées, elles se décalent."""
    names = {c["id"]: c["name"] for c in chars}
    return "\n".join(f"Plan {k + 1}. narration : {s['narration'] or '(vide)'} | repliques : {' / '.join(names.get(l['who'], '?') + ' dit « ' + l['text'] + ' »' for l in s['dialogue']) or '(aucune)'} | image : {s['visual']}" for k, s in enumerate(scenes))


def put(scenes, chars, plans, images=True):
    names = [c["name"] for c in chars]
    for s, p in zip(scenes, plans):
        told, said = bare(p["narration"], *names).strip("() "), [bare(t, *names).strip(" «»") for t in p["repliques"]]
        told = "" if told.lower() in ("vide", "aucune") else told
        said = [t for t in said if t]
        if s["dialogue"]:
            for l, t in zip(s["dialogue"], said):
                l["text"] = t
            if s["narration"] and told:
                s["narration"] = told
        elif told:
            s["narration"] = told
        if images and len(p["image"].strip()) > 20:
            s["sounds_old"] = s.get("sounds_old") or p["image"].strip() != s["visual"]
            s["visual"] = bare(p["image"], *names)
            s["motion_prompt"] = p["mouvement"].strip() or s["motion_prompt"]


SPEECH = re.compile(r"\b(?:question\w*|repon\w+|demand\w+|parl\w+|di(?:t|sent|re)|dialog\w*|murmur\w*|appel\w*|crie\w*|voix|conversation|discut\w*|avou\w*|racont\w*)\b")


def speak(system, brief, b, scenes, chars, ctx):
    """La demande parle de questions ou de paroles : au moins une est dite à l'image, par le personnage, avec sa voix."""
    from .script import I, S, _enum, _obj
    if not chars or len(scenes) < 3 or not SPEECH.search(plain(brief["prompt"])) or any(s["dialogue"] or re.search(r":\s*«[^»]+»\s*$", s["narration"]) for s in scenes):
        return
    names = {c["name"]: c["id"] for c in chars}
    r = llm.ask_json(system, f"""Demande : « {brief['prompt']} »
Projet de l'histoire :
{text(b)}

Plans :
{shots(scenes, chars)}

Personne ne parle à l'image, alors que la demande parle de paroles. Choisis le plan où un personnage visible dit la question ou la phrase la plus importante. Elle remplace la narration de ce plan : l'histoire doit rester claire. Jamais le dernier plan.
« plan » : son numéro. « qui » : le personnage. « replique » : ses mots exacts, 3 à 12 mots, naturels, sans guillemets. À une personne absente, il parle directement (« Malo, où es-tu ? »), jamais à la troisième personne avec son nom (« Où est-il, Malo ? »). « image » : en anglais, ce personnage visible de face ou de trois quarts, dans le décor du plan.""",
                     _obj(plan=I, qui=_enum(list(names)), replique=S, image=S), temperature=.4, check=ctx.check)
    k, line = r["plan"] - 1, r["replique"].strip(" «»")
    if 0 <= k < len(scenes) - 1 and line and r["qui"] in names:
        s = scenes[k]
        s.update(dialogue=[{"who": names[r["qui"]], "text": line, "emotion": s["emotion"]}], narration="", characters=[names[r["qui"]]])
        if len(r["image"].strip()) > 20:
            s.update(visual=r["image"].strip(), motion_prompt="the person speaks quietly, small head movement", sounds_old=True)


def condense(system, b, scenes, chars, words, ctx):
    """Trop de mots pour la durée : le texte est resserré, sinon chaque plan serait coupé en deux et l'histoire hachée."""
    size = sum(len(s["narration"].split()) + sum(len(l["text"].split()) for l in s["dialogue"]) for s in scenes)
    if not words or size <= words * 1.15:
        return
    r = llm.ask_json(system, f"""Histoire, plan par plan ({size} mots de paroles) :
{shots(scenes, chars)}

Resserre les paroles à {words} mots en tout, soit {max(5, words // len(scenes))} mots par plan environ. Garde chaque événement et ce qui le cause, les prénoms, les paroles citées et la fin. Retire les adjectifs, les répétitions et les phrases d'atmosphère. Les {len(scenes)} plans restent dans le même ordre, et chaque narration reste avec SON image.
{FIELDS}""", _plans(len(scenes)), temperature=.3, check=ctx.check)["plans"]
    if sum(len(p["narration"].split()) + sum(len(t.split()) for t in p["repliques"]) for p in r) < size:
        put(scenes, chars, r)


def bare(text, *names) -> str:
    """Retire l'étiquette que le modèle recopie devant sa ligne (« 0. [plan 1] NARRATION : ») : la voix la lirait."""
    tags = "|".join(re.escape(n) for n in ("NARRATION", "NARRATEUR", "PERSONNAGE", "IMAGE", "VISUAL", "MOUVEMENT", *names) if n)
    out = re.sub(r"^\s*\d+\s*[.)]\s+(?=\S)", "", text) if re.match(rf"\s*\d+\s*[.)]\s*(?:\[plan|(?:{tags})\s*:)", text) else text
    out = re.sub(r"^\s*\[plan \d+\]\s*", "", out, flags=re.I)
    return re.sub(rf"^\s*(?:{tags})(?:\s*\([^)]*\))?\s*:\s*", "", out).strip()


def _rows(scenes, chars):
    """Tout ce qui se lit ou se voit, dans l'ordre : (plan, objet, clé, étiquette)."""
    names = {c["id"]: c["name"] for c in chars}
    for k, s in enumerate(scenes):
        yield k, s, "narration", "NARRATION"
        for l in s["dialogue"]:
            yield k, l, "text", names.get(l["who"], "PERSONNAGE")
        yield k, s, "visual", "IMAGE"


def check(system, b, scenes, chars, ctx) -> list[str]:
    """Cherche les contradictions et les corrige sur place. Rend celles qui restent après la dernière relecture."""
    from .script import I, S, _arr, _obj
    left = []
    for tour in range(ROUNDS):
        rows = [r for r in _rows(scenes, chars) if r[1][r[2]].strip()]
        ctx.progress(.84 + .12 * tour / ROUNDS, "Histoire : recherche des contradictions" + (f", relecture {tour + 1}" if tour else ""))
        r = llm.ask_json(system, f"""Projet de l'histoire :
{text(b)}

Histoire écrite, ligne par ligne :
{chr(10).join(f'{n}. [plan {k + 1}] {who} : {x[key]}' for n, (k, x, key, who) in enumerate(rows))}

Tu es scripte. Cherche seulement les vraies contradictions : un fait qui en dément un autre, un nom, un âge, un objet, un lieu ou une heure qui change sans raison, un personnage qui sait trop tôt, un effet sans cause, une règle violée, une ambiance qui en dément une autre (« dans le silence » en pleine tempête),
un événement important du projet que le spectateur ne peut pas comprendre, une fin absente. Un mystère voulu ou un non-dit n'est pas une erreur. Le style ne te concerne pas.
Pour chacune : le numéro de la ligne à corriger, le problème en une phrase, et la ligne corrigée seule, sans étiquette, de longueur proche (français pour les paroles, anglais pour IMAGE). Liste vide si tout se tient.""",
                         _obj(erreurs=_arr(_obj(ligne=I, probleme=S, texte=S), hi=10)), temperature=.2, check=ctx.check)
        left = []
        for e in r["erreurs"]:
            if not 0 <= e["ligne"] < len(rows):
                continue
            k, x, key, who = rows[e["ligne"]]
            new = bare(e["texte"], who)
            left.append(f"Plan {k + 1} : {e['probleme']}")
            if new and new != x[key] and len(new) < 2.5 * len(x[key]) + 60:
                if key == "visual":
                    scenes[k]["sounds_old"] = True
                x[key], scenes[k]["moved"] = new, True
                scenes[k]["corrected"] = f"Cohérence : {e['probleme']}"
        if not left:
            break
    return left

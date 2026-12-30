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
« derniere_phrase » : la phrase exacte que dira le narrateur à la fin, 8 à 18 mots. Elle dit ce fait clairement, pour quelqu'un qui n'a rien lu d'autre, et donne envie de revoir le début. Elle nomme une personne ou une chose et ce qui lui est arrivé, comme « Le gardien qui lui répondait était mort depuis dix ans. » Jamais une formule sur la lumière, le monde, le temps ou le destin.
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

Écris 4 façons différentes de dire cette fin, pour la voix du narrateur, 8 à 18 mots chacune. Chaque phrase raconte un fait à quelqu'un qui n'a rien lu : QUI (son prénom, avec le lien si besoin : « son frère Yann »), CE QUI LUI EST ARRIVÉ, avec un détail précis (un lieu, un objet, une durée). Verbe d'action, mots de tous les jours.
Bon : « Son frère Yann était là depuis dix ans, enfermé derrière le mur de la lanterne. » Mauvais : « Le phare ne guide pas les vivants, il garde les morts. »""", _obj(phrases=_arr(S, 4, 4)), temperature=.7, check=ctx.check)["phrases"]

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
    have, want = set(_flat(last["narration"]).split()), set(_flat(end).split())
    if want and len(want & have) / len(want) < .7:
        last["narration"] = last["narration"].strip() + " " + end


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
        fix = llm.ask_json(system, f"""Projet de l'histoire :
{text(b)}

Texte actuel, ligne par ligne :
{chr(10).join(f'{n}. [plan {k + 1}] {who} : {x[key]}' for n, (k, x, key, who) in enumerate(rows))}

Un spectateur n'a pas compris : {' ; '.join(ev[k]['evenement'] if k < len(ev) else 'la fin, ' + b['fin'] for k in miss)}
Réécris les {len(rows)} lignes, dans le même ordre, pour que toute l'histoire soit claire : chaque plan raconte un fait précis, le dernier raconte la fin. Remplace les phrases d'atmosphère par ce qui arrive.
{f"Narration et dialogues : environ {words} mots en tout, une ou deux phrases par ligne." if words else "Longueur proche de l'actuelle, une ou deux phrases courtes par ligne."} Français pour les paroles, anglais pour IMAGE, sans étiquette. L'image montre l'action racontée.""", _obj(lignes=_arr(S, len(rows), len(rows))), temperature=.5, check=ctx.check)["lignes"]
        for (k, x, key, who), new in zip(rows, fix):
            new = bare(new, who)
            if new.strip():
                scenes[k]["moved"] = scenes[k].get("moved") or new.strip() != x[key]
                scenes[k]["sounds_old"] = scenes[k].get("sounds_old") or key == "visual" and new.strip() != x[key]
                x[key] = new.strip()


def condense(system, b, scenes, chars, words, ctx):
    """Trop de mots pour la durée : le texte est resserré, sinon chaque plan serait coupé en deux et l'histoire hachée."""
    from .script import S, _arr, _obj
    rows = [r for r in _rows(scenes, chars) if r[2] != "visual" and r[1][r[2]].strip()]
    size = sum(len(x[key].split()) for _, x, key, _ in rows)
    if not words or not rows or size <= words * 1.15:
        return
    r = llm.ask_json(system, f"""Paroles d'une histoire, ligne par ligne ({size} mots) :
{chr(10).join(f'{n}. {who} : {x[key]}' for n, (k, x, key, who) in enumerate(rows))}

Resserre l'ensemble à {words} mots, soit {max(5, words // len(rows))} mots par ligne environ. Garde chaque événement et ce qui le cause, les prénoms et la fin. Retire les adjectifs, les répétitions et les phrases d'atmosphère. Une seule phrase par ligne, {len(rows)} lignes, dans le même ordre, sans étiquette.""",
                     _obj(lignes=_arr(S, len(rows), len(rows))), temperature=.3, check=ctx.check)["lignes"]
    new = [bare(t, who) for t, (_, _, _, who) in zip(r, rows)]
    if all(new) and sum(len(t.split()) for t in new) < size:
        for t, (k, x, key, _) in zip(new, rows):
            scenes[k]["moved"] = scenes[k].get("moved") or t != x[key]
            x[key] = t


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

Tu es scripte. Cherche seulement les vraies contradictions : un fait qui en dément un autre, un nom, un âge, un objet, un lieu ou une heure qui change sans raison, un personnage qui sait trop tôt, un effet sans cause, une règle violée,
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

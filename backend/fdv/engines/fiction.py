"""Mode « Histoire inventée » : le monde, les personnages, la suite des causes et la fin sont décidés avant d'écrire le premier plan.
Une fois l'histoire écrite, on cherche les contradictions et on les corrige, jusqu'à ce qu'il n'en reste plus."""
from . import llm

ROUNDS = 3


def _schema():
    from .script import S, _arr, _obj
    return _obj(promesse=S, regles=_arr(S, 1, 6), personnages=_arr(_obj(nom=S, role=S, veut=S, cache=S), hi=5), lieux=_arr(S, 1, 5),
                chronologie=_arr(_obj(moment=S, evenement=S, cause=S), 3, 12), indices=_arr(_obj(pose=S, resolution=S), hi=4), fin=S)


def bible(system, brief, sheet, ctx) -> dict:
    ctx.progress(.1, "Histoire : personnages, causes et fin")
    first = llm.ask_json(system, f"""Demande : « {brief['prompt']} »
Durée : {brief['duration']} secondes.
{sheet}

Invente l'histoire AVANT de l'écrire, à la taille de cette durée : un seul fil principal, peu de personnages, une fin qui répond au début.
« promesse » : la question que se pose le spectateur dès les premières secondes.
« regles » : ce qui est possible et impossible dans ce monde (époque, techniques, magie, distances). Tout le récit s'y tient.
« personnages » : nom, rôle, ce qu'il veut, ce qu'il cache ou ignore (vide si rien).
« chronologie » : les événements dans l'ordre où ils arrivent, chacun causé par un précédent. Aucun hasard ne sauve un personnage.
« indices » : ce qui est posé tôt et sa résolution plus tard.
« fin » : ce qui arrive exactement et pourquoi c'était inévitable.
Des noms et des idées qui surprennent : évite les prénoms, les retournements et les phrases que tout le monde attend. N'utilise aucune personne réelle.""", _schema(), temperature=.9, check=ctx.check)
    return llm.ask_json(system, f"""Voici le projet d'une histoire de {brief['duration']} secondes pour la demande « {brief['prompt']} » :

{text(first)}

Relis-le en scripte sévère : effet sans cause, personnage qui sait ce qu'il ne peut pas savoir, règle violée, horaire ou lieu impossible, indice sans résolution, fin qui ne répond pas à la promesse, trop d'événements pour la durée.
Rends le projet entier, corrigé. Ce qui tient déjà reste identique.""", _schema(), temperature=.3, check=ctx.check)


def text(b) -> str:
    """Le projet tel qu'il est rappelé au scénariste à chaque étape."""
    if not b:
        return ""
    return "\n".join([f"Question du spectateur : {b['promesse']}", "Règles du monde : " + " ; ".join(b["regles"]),
                      "Personnages : " + " ; ".join(f"{p['nom']}, {p['role']}, veut {p['veut']}" + (f", cache ou ignore {p['cache']}" if p["cache"] else "") for p in b["personnages"]),
                      "Lieux : " + " ; ".join(b["lieux"]), "Chronologie :"] + [f"  {k + 1}. {e['moment']} : {e['evenement']} (parce que {e['cause']})" for k, e in enumerate(b["chronologie"])]
                     + [f"Indice : {i['pose']}. Résolution : {i['resolution']}" for i in b["indices"]] + [f"Fin : {b['fin']}"])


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
            k, x, key, _ = rows[e["ligne"]]
            new = e["texte"].strip()
            left.append(f"Plan {k + 1} : {e['probleme']}")
            if new and new != x[key] and len(new) < 2.5 * len(x[key]) + 60:
                if key == "visual":
                    scenes[k]["sounds_old"] = True
                x[key] = new
                scenes[k]["corrected"] = f"Cohérence : {e['probleme']}"
        if not left:
            break
    return left

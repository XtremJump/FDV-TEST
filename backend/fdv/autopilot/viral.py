"""Note de potentiel sur 100 : une estimation interne, jamais une promesse. Ce qui se mesure est mesuré, le reste est jugé par le modèle local.
Sous la note voulue, le scénario est corrigé plan par plan ; une correction qui perdrait une preuve est refusée."""
import re
import time

from .. import db, pipeline
from ..engines import llm, script, verite
from ..engines.script import I, S, _arr, _obj
from ..engines.voice.textfr import sentences
from ..jobs import UserError
from . import learn, store

PARTS = {"accroche": ("Accroche", 18), "retention": ("Rétention potentielle", 16), "sujet": ("Intérêt du sujet", 12), "scenario": ("Qualité du scénario", 12), "rythme": ("Rythme", 10),
         "comprehension": ("Compréhension", 8), "partage": ("Potentiel de partage", 8), "commentaires": ("Potentiel de commentaires", 6), "miniature": ("Qualité de la miniature", 5), "plateforme": ("Adaptation à la plateforme", 5)}
SOFT = re.compile(r"^(?:bonjour|salut|bienvenue|aujourd'hui,? (?:nous|on|je)|dans cette vid[ée]o|savez-vous que|depuis (?:toujours|la nuit des temps)|il [ée]tait une fois)", re.I)


def spoken(s) -> str:
    return " ".join([s["narration"]] + [x["text"] for x in s.get("dialogue") or []]).strip()


def measured(doc) -> dict:
    """Ce qui se compte : (note sur 10, constat)."""
    sc, b = doc["scenes"], doc["brief"]
    texts = [spoken(s) for s in sc]
    full = " ".join(texts)
    rows = sentences(full)
    first = rows[0] if rows else ""
    n1, n = len(first.split()), len(full.split())
    long = [t for t in rows if len(t.split()) > 24]
    secs = max(1, sum(x["duration"] for x in pipeline.render.layout(doc)))
    shot = secs / max(1, len(sc))
    out = {}
    h = 10 - max(0, n1 - 12) * .5 - (4 if SOFT.search(first) else 0)
    out["accroche"] = (max(0, h), f"première phrase de {n1} mots" + (", ouverture trop classique" if SOFT.search(first) else ""))
    tall = b["format"] in ("9:16", "4:5")
    out["rythme"] = (max(0, min(10, 10 - max(0, shot - (6 if tall else 8)) * 1.2 - 8 * len(long) / max(1, len(rows)))), f"un plan toutes les {shot:.1f} s".replace(".", ",") + (f", {len(long)} phrase(s) de plus de 24 mots" if long else ""))
    fit = 10 - (0 if tall else 4) * (secs <= 90) - (3 if tall and b["subtitles"] == "aucun" else 0) - (2 if tall and secs > 180 else 0)
    out["plateforme"] = (fit, f"{b['format']}, {secs:.0f} s, sous-titres {'absents' if b['subtitles'] == 'aucun' else 'présents'}")
    out["_mots"] = n
    return out


def judge(ctx, doc, thumb=None) -> dict:
    m = measured(doc)
    if not m.pop("_mots"):
        raise UserError("Cette vidéo n'a pas encore de texte à noter.")
    plans = "\n".join(f"{k + 1}. {spoken(s)} [image : {s['visual'][:110]}]" for k, s in enumerate(doc["scenes"]))
    ask = [k for k in PARTS if k not in ("miniature", "plateforme")]
    r = llm.ask_json("Tu es un spectateur pressé qui fait défiler des vidéos courtes, puis un monteur exigeant. Tu notes sans complaisance : 5 est ordinaire, 8 est rare.", f"""Titre : {doc['script']['title']}
Plans, dans l'ordre :
{plans}

Note de 0 à 10 chacun de ces points : {', '.join(f'« {k} » ({PARTS[k][0].lower()})' for k in ask)}.
« accroche » ne juge que le premier plan : donne-t-il envie de rester dès la première phrase ? « retention » : chaque plan ouvre-t-il une question ou apporte-t-il du neuf ? « comprehension » : un enfant de 12 ans suit-il ?
« faiblesses » : les 1 à 4 défauts les plus graves. « plan » : numéro du plan à corriger. « probleme » : en une phrase. « consigne » : comment réécrire ce plan, sans ajouter aucun fait nouveau.""",
                     _obj(notes=_obj(**{k: I for k in ask}), faiblesses=_arr(_obj(plan=I, probleme=S, consigne=S), 0, 4)), temperature=.2, check=ctx.check)
    parts = {}
    for k, (name, w) in PARTS.items():
        seen, note, why = r["notes"].get(k), None, "jugé par le modèle local"
        if seen is not None:
            note = max(0, min(10, seen))
        if k in m:
            note, why = m[k][0] if note is None else (note + m[k][0]) / 2, m[k][1]
        if k == "miniature":
            note, why = (thumb["note"], thumb["why"]) if thumb and thumb.get("note") is not None else (None, "pas encore créée")
        parts[k] = {"name": name, "weight": w, "note": None if note is None else round(note, 1), "why": why}
    known = [p for p in parts.values() if p["note"] is not None]
    return {"total": round(10 * sum(p["note"] * p["weight"] for p in known) / sum(p["weight"] for p in known)), "parts": parts, "at": time.time(),
            "weak": [{"scene": x["plan"] - 1, "text": x["probleme"], "fix": x["consigne"]} for x in r["faiblesses"] if 1 <= x["plan"] <= len(doc["scenes"])]}


def rewrite(ctx, pid, sid, order) -> bool:
    """Réécrit un plan. En « histoire vraie », le nouveau texte doit être prouvé en entier, sinon l'ancien reste."""
    d = pipeline.doc_of(pid)
    s = db.scene_of(d, sid)
    if s.get("dialogue") or not s["narration"].strip():
        return False
    new = script.rewrite(d, s, order + " Même longueur, phrases courtes, français parlé simple. N'ajoute aucun fait.", ctx)
    old, got = s["narration"], new["narration"]
    if not got or got == old or not .5 <= len(got.split()) / max(1, len(old.split())) <= 1.5:
        return False
    if d["brief"].get("truth") == "vrai":
        new.update(verite.recheck(d, got, ctx))
        kept = new["narration"]
        if len(kept.split()) < .6 * len(got.split()) or new.get("checks") or verite.pending({**s, "cleared": [], **new}):
            return False
    pipeline.patch_scene(pid, sid, lambda x: x.update(new, corrected=None) or x.pop("corrected", None))
    return True


def improve(ctx, pid, hook=None, goal=None, rounds=2) -> dict:
    """Note, corrige les plans faibles, note de nouveau. La version la mieux notée est gardée."""
    goal = goal or store.settings()["min_score"]
    ctx.progress(.05, "Score : lecture du scénario")
    done, score = [], judge(ctx, pipeline.doc_of(pid))
    first = score["total"]
    for turn in range(rounds):
        if score["total"] >= goal and not (turn == 0 and hook):
            break
        d = pipeline.doc_of(pid)
        before = [dict(s) for s in d["scenes"]]
        todo = {x["scene"]: (x["text"], x["fix"]) for x in score["weak"]}
        if turn == 0 and hook and learn.HOOKS.get(hook):
            why, order = todo.get(0, (f"accroche demandée : {learn.HOOKS[hook][0].lower()}", ""))
            todo = {0: (why, f"Ouvre la vidéo par {learn.HOOKS[hook][1]}, en moins de 14 mots pour la première phrase. {order}"), **{k: v for k, v in todo.items() if k}}
        changed = []
        for j, (k, (why, order)) in enumerate(list(todo.items())[:4]):
            ctx.progress((turn + (j + 1) / 5) / rounds, f"Score : plan {k + 1} réécrit")
            if rewrite(ctx, pid, d["scenes"][k]["id"], order):
                changed.append({"scene": k, "text": why})
        if not changed:
            break
        new = judge(ctx, pipeline.doc_of(pid))
        if new["total"] < score["total"] - (2 if turn == 0 and hook else 0):
            db.edit_project(pid, lambda x: x.update(scenes=before))       # la correction n'a rien amélioré : retour au texte d'avant
            break
        score, done = new, done + changed
    score |= {"first": first, "fixed": done}
    return score

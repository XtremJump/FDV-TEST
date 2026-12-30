"""Titres, descriptions et hashtags, plateforme par plateforme. Un hashtag n'est gardé que s'il parle du sujet ; sa popularité n'est affichée que si elle a été observée."""
import re
import time

from .. import pipeline
from ..engines import llm, script
from ..engines.demande import plain
from ..engines.script import I, S, _arr, _obj
from ..jobs import UserError
from . import learn, store, topics, viral
from .platforms import ALL

BANNED = {"fyp", "foryou", "foryoupage", "pourtoi", "viral", "viralvideo", "trending", "tendance", "tiktok", "tiktokfrance", "reels", "instagram", "youtube", "explore", "follow", "abonnetoi", "likes"}
NOTICE = "Images et voix créées avec l'IA."


def tag(t) -> str:
    t = re.sub(r"[^\w]", "", t.strip().lstrip("#"), flags=re.UNICODE).replace("_", "")
    return "#" + t[:30] if t and not t.isdigit() else ""


def observed(tags, title) -> dict:
    """Présence des hashtags dans les vidéos YouTube récentes les plus vues sur ce sujet, et résultats sur tes propres vidéos."""
    comp, out = topics.rivals(title), {}
    pool = [plain(t).replace(" ", "") for t in comp["tags"]] if comp else []
    own = {}
    for r in learn.results():
        for t in r["tags"]:
            if r["note"] is not None:
                own.setdefault(plain(t), []).append(r["note"])
    for t in tags:
        k = plain(t).lstrip("#")
        mine = own.get("#" + k) or own.get(k)
        out[t] = {"seen": pool.count(k) if comp else None, "mine": {"n": len(mine), "mean": round(sum(mine) / len(mine), 2)} if mine else None}
    return out


def write(ctx, pid, series=None) -> dict:
    d = pipeline.doc_of(pid)
    text = " ".join(viral.spoken(s) for s in d["scenes"]).strip()
    if not text:
        raise UserError("Écris d'abord le scénario de cette vidéo.")
    true = d["brief"].get("truth") == "vrai"
    s = store.settings()
    ctx.progress(.1, "Titres, descriptions et hashtags")
    r = llm.ask_json("Tu écris les textes de publication d'une chaîne vidéo française. Précis, vivant, jamais mensonger, sans majuscules partout ni emoji en série.", f"""Vidéo : {d['script']['title']}
Ce qui est dit : {text[:3500]}
{f"Épisode {series['episode']} de la série « {series['name']} »." if series else ''}

« accroche » : une phrase de 6 à 12 mots. « titres » : 3 titres différents de 25 à 70 caractères, avec le mot que les gens cherchent au début ; chacun doit être tenu par la vidéo.
« youtube » : 2 ou 3 phrases, les mots cherchés dans la première. « tiktok » : 1 phrase courte. « instagram » : 2 phrases, plus chaleureuses. « facebook » : 2 phrases, plus explicatives.
« hashtags » : 8 hashtags sans espace, du plus précis au plus large, chacun directement lié au sujet ; « pertinence » de 0 à 10. Jamais de hashtag passe-partout.
« mots_cles » : 5 à 8 expressions que l'on taperait pour trouver cette vidéo. « question » : une vraie question ouverte sur le sujet, à laquelle chacun peut répondre en commentaire. « action » : une invitation naturelle à s'abonner, liée au sujet, en moins de 12 mots.
« miniature » : 3 textes de 1 à 4 mots, très forts, qui complètent l'image au lieu de répéter le titre.
N'ajoute aucun fait, chiffre ou nom absent de la vidéo.""",
                     _obj(accroche=S, titres=_arr(S, 3, 3), youtube=S, tiktok=S, instagram=S, facebook=S, hashtags=_arr(_obj(tag=S, pertinence=I), 5, 10), mots_cles=_arr(S, 3, 8), question=S, action=S, miniature=_arr(S, 1, 3)), temperature=.6, check=ctx.check)
    base = [{"id": "x", "text": text + " " + d["script"]["title"]}]
    safe = lambda t: not true or not script.unsupported_numbers(t, base)       # un chiffre jamais dit dans la vidéo ne passe pas
    titles = [t.strip().strip("«»\" ") for t in r["titres"] if t.strip() and safe(t)]
    titles = list(dict.fromkeys([t[:95] for t in titles] + [d["script"]["title"][:95]]))
    seen, tags, dropped = set(), [], []
    for h in sorted(r["hashtags"], key=lambda h: -h["pertinence"]):
        t = tag(h["tag"])
        k = plain(t).lstrip("#")
        if not t or k in seen:
            continue
        seen.add(k)
        if k in BANNED or h["pertinence"] < 6:
            dropped.append({"tag": t, "why": "passe-partout" if k in BANNED else "trop loin du sujet"})
        else:
            tags.append({"tag": t, "relevance": min(10, h["pertinence"])})
    look = observed([t["tag"] for t in tags], d["script"]["title"])
    tags = [{**t, **look[t["tag"]]} for t in tags]
    tags.sort(key=lambda t: -(t["relevance"] + min(3, t["seen"] or 0) + 2 * ((t["mine"] or {}).get("mean", 0) if (t["mine"] or {}).get("n", 0) >= 3 else 0)))
    src = [f"{x['title']} : {x['url']}" for x in d["sources"] if x.get("url")][:4] if true else []
    texts = {}
    for p in ALL:
        t = r[p].strip()
        t = t if safe(t) else r["accroche"].strip() if safe(r["accroche"]) else d["script"]["title"]
        body = [t, r["question"].strip()]
        if p in ("youtube", "facebook"):
            body.append(r["action"].strip())
        if p == "youtube" and src:
            body.append("Sources :\n" + "\n".join(src))
        if s["ai_notice"]:
            body.append(NOTICE)
        texts[p] = "\n\n".join(x for x in body if x)
    return {"hook": r["accroche"].strip(), "titles": titles, "title": titles[0], "texts": texts, "hashtags": tags, "dropped": dropped, "keywords": [k.strip() for k in r["mots_cles"] if k.strip()], "question": r["question"].strip(), "action": r["action"].strip(),
            "thumb_texts": [t.strip(" .«»\"") for t in r["miniature"] if t.strip() and safe(t) and len(t.split()) <= 5] or [" ".join(titles[0].split()[:3])], "at": time.time()}


def for_platform(seo, pid) -> dict:
    """Texte et nombre de hashtags adaptés à une plateforme."""
    p = ALL[pid]
    return {"title": seo["title"], "text": seo["texts"].get(pid) or seo["hook"], "hashtags": [t["tag"] for t in seo["hashtags"]][:p.limits["tags"]]}

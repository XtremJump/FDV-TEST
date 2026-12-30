"""Recherche documentaire sur Wikipédia (gratuit, sans compte). Les textes servent de sources au scénario."""
import re
import time

import httpx

UA = {"User-Agent": "FDVStudio/0.1 (local video tool)"}


def _score(par, words):
    low = par.lower()
    return sum(low.count(w) for w in words) / (1 + len(par) / 900)


def _call(c, lang, **p):
    for wait in (2, 5, 12, 0):
        r = c.get(f"https://{lang}.wikipedia.org/w/api.php", params={"format": "json", "formatversion": 2, **p})
        if r.status_code not in (429, 503) or not wait:
            break
        time.sleep(min(20, float(r.headers["retry-after"]) if r.headers.get("retry-after", "").isdigit() else wait))   # Wikipédia demande de ralentir
    r.raise_for_status()
    return r.json()


_WORK = r"bande dessinee|bd |films?\b|romans? (?:de|d'|du|ecrit|publie|par|graphique|policier|historique|fantastique|epistolaire|autobiographique|feuilleton|francais|britannique|americain|anglais|allemand|russe)\b|jeu video|serie televisee|serie d'animation|dessin anime|album|manga|comics?|personnages? (?:de fiction|fictifs?|imaginaires?|principa)|novel|video game|television series|comic|fictional|fictif|fictive|imaginaires?\b|imaginary|parc (?:a theme|d'attractions)|theme park"


def is_fiction(text, asked="", title="") -> bool:
    """L'article décrit-il une œuvre ou un être imaginaire ? « Astérix » n'est pas une source sur les Gaulois. Sauf si la demande porte sur l'œuvre."""
    from .demande import plain
    named = plain(title).strip()
    if re.search(rf"\b(?:{_WORK})", plain(asked)) or named and re.search(rf"\b{re.escape(named)}\b", plain(asked)):
        return False
    return bool(re.search(rf"\b(?:est|sont|was|is|are) (?:un|une|le|la|les|l'|des|a|an|the)\b[^.]{{0,70}}?\b(?:{_WORK})", plain(text[:400])))


_TAIL = r"notes?\b|references?|bibliographie|voir aussi|annexes?|liens externes|articles connexes|filmographie|bibliography|see also|external links|further reading|sources"


def whole(extract, limit=120_000) -> str:
    """La page entière, titres de parties compris, sans les listes de fin."""
    from .demande import plain
    out, skip = [], False
    for line in extract.split("\n"):
        line = line.strip()
        if m := re.fullmatch(r"(=+) *(.+?) *=+", line):
            if len(m[1]) == 2:
                skip = bool(re.match(_TAIL, plain(m[2])))
            if not skip:
                out.append(f"== {m[2]} ==")
        elif len(line) > 40 and not skip:
            out.append(line)
    return "\n".join(out)[:limit]


def search(queries, *, per_query=2, total=5, budget=1700, check=None, full=False) -> list[dict]:
    """Renvoie [{id, title, url, text}]. Liste vide si Internet est absent : l'appelant le signale."""
    out, seen = [], set()
    with httpx.Client(timeout=15, headers=UA, follow_redirects=True) as c:
        for lang in ("fr", "en"):
            for q in queries:
                if check:
                    check()
                if len(out) >= total:
                    return out
                if out:
                    time.sleep(.3)        # sans pause, Wikipédia ferme la porte pour une minute
                hits = _call(c, lang, action="query", list="search", srsearch=q, srlimit=per_query)["query"]["search"]
                for h in hits:
                    if h["title"] in seen or len(out) >= total:
                        continue
                    seen.add(h["title"])
                    try:
                        pg = _call(c, lang, action="query", prop="extracts|info", explaintext=1, inprop="url", redirects=1, titles=h["title"])["query"]["pages"][0]
                    except httpx.HTTPStatusError:
                        if out:
                            return out        # une page refusée ne fait pas perdre celles déjà lues
                        raise
                    pars = [p.strip() for p in pg.get("extract", "").split("\n") if len(p.strip()) > 80 and not p.startswith("=")]
                    if not pars or is_fiction(pars[0], " ".join(queries), h["title"]):
                        continue
                    if full:
                        out.append({"id": f"S{len(out) + 1}", "title": pg["title"], "url": pg["fullurl"], "lang": lang, "text": whole(pg["extract"])})
                        continue
                    words = {w for w in re.findall(r"\w{4,}", " ".join(queries).lower())}
                    best = sorted(range(1, len(pars)), key=lambda i: -_score(pars[i], words))
                    keep, size = [0], len(pars[0])
                    for i in best:
                        if size + len(pars[i]) > budget:
                            continue
                        keep.append(i)
                        size += len(pars[i])
                    out.append({"id": f"S{len(out) + 1}", "title": pg["title"], "url": pg["fullurl"], "lang": lang,
                                "text": "\n".join(pars[i] for i in sorted(keep))[:budget + 600]})
            if len(out) >= 2:
                break
    return out

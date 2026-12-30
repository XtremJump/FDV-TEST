"""Recherche documentaire sur Wikipédia (gratuit, sans compte). Les textes servent de sources au scénario."""
import re
import time

import httpx

UA = {"User-Agent": "FDVStudio/0.1 (local video tool)"}


def _score(par, words):
    low = par.lower()
    return sum(low.count(w) for w in words) / (1 + len(par) / 900)


_LAST, _PAGES = [0.0], {}          # heure de la dernière demande, pages déjà lues depuis le démarrage


def _pause(seconds, check=None):
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        if check:
            check()          # une attente s'annule comme le reste
        time.sleep(min(.5, left))


def _call(c, lang, check=None, **p):
    """Une demande par seconde au plus. Si Wikipédia demande d'attendre, on attend tout ce temps, deux fois au plus."""
    key = (lang, tuple(sorted(p.items())))
    if key in _PAGES:
        return _PAGES[key]
    for turn in range(3):
        _pause(_LAST[0] + 1 - time.monotonic(), check)
        r = c.get(f"https://{lang}.wikipedia.org/w/api.php", params={"format": "json", "formatversion": 2, **p})
        _LAST[0] = time.monotonic()
        if r.status_code not in (429, 503) or turn == 2:
            break
        asked = r.headers.get("retry-after", "")
        _pause(min(90, int(asked) + 1 if asked.isdigit() else 5 * (turn + 1)), check)
    r.raise_for_status()
    if len(_PAGES) > 60:
        _PAGES.clear()
    _PAGES[key] = r.json()
    return _PAGES[key]


_WORK = r"emission (?:de|d'|televisee)|tele-?realite|reality (?:show|television|tv)|bande dessinee|bd |films?\b|romans? (?:de|d'|du|ecrit|publie|par|graphique|policier|historique|fantastique|epistolaire|autobiographique|feuilleton|francais|britannique|americain|anglais|allemand|russe)\b|jeu video|serie televisee|serie d'animation|dessin anime|album|manga|comics?|personnages? (?:de fiction|fictifs?|imaginaires?|principa)|novel|video game|television series|comic|fictional|fictif|fictive|imaginaires?\b|imaginary|parc (?:a theme|d'attractions)|theme park"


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
                page = {"prop": "extracts|info", "explaintext": 1, "inprop": "url", "redirects": 1}
                try:
                    if per_query == 1:           # recherche et page en une seule demande
                        hits = _call(c, lang, check, action="query", generator="search", gsrsearch=q, gsrlimit=1, **page).get("query", {}).get("pages", [])
                    else:
                        hits = _call(c, lang, check, action="query", list="search", srsearch=q, srlimit=per_query)["query"]["search"]
                except httpx.HTTPStatusError:
                    if out:
                        return out        # une page refusée ne fait pas perdre celles déjà lues
                    raise
                for h in hits:
                    if h["title"] in seen or len(out) >= total:
                        continue
                    seen.add(h["title"])
                    try:
                        pg = h if per_query == 1 else _call(c, lang, check, action="query", titles=h["title"], **page)["query"]["pages"][0]
                    except httpx.HTTPStatusError:
                        if out:
                            return out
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

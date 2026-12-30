"""Enquête avant écriture : réunit des sources consultables, sans compte ni clé. Wikipédia, presse en accès libre, articles scientifiques et liens de l'utilisateur.
Chaque source : {id, title, url, text, lang, kind, date, site}. Les textes servent d'appui au scénario et de preuve ; ils ne sont jamais recopiés dans la vidéo."""
import html
import ipaddress
import re
import socket
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from . import research
from .demande import plain

KINDS = {"encyclopedie": "Encyclopédie", "presse": "Presse", "science": "Article scientifique", "lien": "Ton lien"}
FEEDS = {"presse": ["https://www.francetvinfo.fr/titres.rss", "https://www.rfi.fr/fr/rss", "https://www.france24.com/fr/rss", "https://www.20minutes.fr/feeds/rss-une.xml",
                    "https://fr.euronews.com/rss", "https://feeds.bbci.co.uk/news/world/rss.xml"],
         "science": ["https://www.futura-sciences.com/rss/actualites.xml", "https://www.sciencesetavenir.fr/rss.xml", "https://lejournal.cnrs.fr/rss",
                     "https://theconversation.com/fr/articles.atom"]}
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
ARXIV = "https://export.arxiv.org/api/query"
STOP = set("avec dans pour plus cette cela sont leur leurs elle elles nous vous mais comme tout tous toute toutes faire fait etre avoir quel quelle quoi dont depuis entre apres avant "
           "histoire video documentaire raconte actualite actualites science sciences recent recente dernier derniere derniers dernieres nouvelle nouvelles from with that this what about news".split())


def words(*texts) -> set[str]:
    return {w for t in texts for w in re.findall(r"[a-z0-9]{4,}", plain(t)) if w not in STOP}


class _Page(HTMLParser):
    """Titre, date et paragraphes d'un article, sans menus ni publicités."""
    SKIP = {"script", "style", "nav", "aside", "footer", "header", "form", "figure", "noscript", "button", "svg", "template"}
    VOID = {"br", "img", "meta", "link", "input", "hr", "source", "wbr", "area", "base", "col", "embed", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.cur, self.pars, self.title, self.date, self.site, self.in_title = [], None, [], "", "", "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k, v = (a.get("property") or a.get("name") or "").lower(), a.get("content") or ""
            if k == "og:title":
                self.title = v
            elif k == "og:site_name":
                self.site = v
            elif k in ("article:published_time", "date", "dc.date") and not self.date:
                self.date = v[:10]
        elif tag == "title":
            self.in_title = True
        elif tag in self.SKIP:
            self.skip.append(tag)
        elif tag in ("p", "h2") and not self.skip:
            self._end()
            self.cur = []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif self.skip and tag == self.skip[-1]:
            self.skip.pop()
        elif tag in ("p", "h2"):
            self._end()

    def handle_data(self, data):
        if self.in_title and not self.title:
            self.title = data.strip()
        if self.cur is not None and not self.skip:
            self.cur.append(data)

    def _end(self):
        if self.cur is not None:
            t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
            if len(t) > 60 and t not in self.pars:
                self.pars.append(t)
        self.cur = None


def public(url) -> bool:
    """Seulement des adresses web publiques : jamais le réseau local de l'utilisateur."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username:
        return False
    try:
        return all(ipaddress.ip_address(i[4][0]).is_global for i in socket.getaddrinfo(u.hostname, None))
    except (OSError, ValueError):
        return False


class Web:
    """Accès poli au web : robots.txt respecté, pages limitées en taille, redirections contrôlées."""

    def __init__(self, check=None):
        self.c = httpx.Client(timeout=15, headers=research.UA, follow_redirects=False)
        self.robots, self.check = {}, check or (lambda: None)

    def get(self, url, limit=3_000_000, **kw):
        for _ in range(5):
            self.check()
            if not public(url):
                raise httpx.UnsupportedProtocol("Adresse refusée")
            with self.c.stream("GET", url, **kw) as r:
                if r.is_redirect:
                    url, kw = urljoin(url, r.headers.get("location", "")), {}
                    continue
                r.raise_for_status()
                body = b""
                for part in r.iter_bytes():
                    body += part
                    if len(body) > limit:
                        break
                return url, body, r.encoding or "utf-8"
        raise httpx.TooManyRedirects("Trop de redirections")

    def allowed(self, url) -> bool:
        u = urlsplit(url)
        root = f"{u.scheme}://{u.netloc}"
        if root not in self.robots:
            rp = RobotFileParser()
            try:
                rp.parse(self.get(root + "/robots.txt", 500_000)[1].decode("utf-8", "replace").splitlines())
            except httpx.HTTPStatusError as e:
                rp.allow_all = e.response.status_code < 500
                rp.disallow_all = not rp.allow_all
            except httpx.HTTPError:
                rp.disallow_all = True
            self.robots[root] = rp
        return self.robots[root].can_fetch("FDVStudio", url)

    def article(self, url, kind, focus, budget=1900) -> dict | None:
        if not self.allowed(url):
            return None
        url, body, enc = self.get(url)
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:3000], re.I)
        try:
            text = body.decode(m[1].decode() if m else enc, "replace")
        except LookupError:
            text = body.decode("utf-8", "replace")
        p = _Page()
        p.feed(text)
        p._end()
        keep = best(p.pars, focus, budget)
        if len(" ".join(keep)) < 250:
            return None
        site = p.site or (urlsplit(url).hostname or "").removeprefix("www.")
        return {"title": html.unescape(p.title)[:180] or site, "url": url, "text": "\n".join(keep), "lang": "", "kind": kind, "date": p.date, "site": site}


def best(pars, focus, budget) -> list[str]:
    """Début de l'article puis paragraphes les plus proches du sujet, dans l'ordre d'origine."""
    if not pars:
        return []
    score = lambda t: len(words(t) & focus) / (1 + len(t) / 600)
    keep, size = {0}, len(pars[0])
    for i in sorted(range(1, len(pars)), key=lambda i: -score(pars[i])):
        if size + len(pars[i]) <= budget:
            keep.add(i)
            size += len(pars[i])
    return [pars[i][:budget] for i in sorted(keep)]


def _strip(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(t or "")))).strip()


def feed(body: bytes) -> list[dict]:
    """Entrées d'un flux RSS ou Atom : titre, résumé, lien, date."""
    if b"<!DOCTYPE" in body[:2000] or b"<!ENTITY" in body[:5000]:
        return []
    out = []
    for it in ET.fromstring(body).iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        d = {}
        for x in it:
            k = x.tag.split("}")[-1]
            if k == "link" and (x.text or "").strip() == "" and x.get("rel", "alternate") == "alternate":
                d.setdefault("link", x.get("href", ""))
            elif k in ("title", "description", "summary", "link", "pubDate", "published", "updated"):
                d.setdefault(k, _strip(x.text))
        when = d.get("pubDate") or d.get("published") or d.get("updated") or ""
        try:
            dt = parsedate_to_datetime(when) if "," in when else datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            dt = None
        out.append({"title": d.get("title", ""), "text": d.get("description") or d.get("summary", ""), "url": d.get("link", ""), "date": dt.astimezone(timezone.utc).strftime("%Y-%m-%d") if dt else ""})
    return [x for x in out if x["title"] and x["url"]]


def headlines(science=False, check=None, most=60) -> list[dict]:
    """Titres des derniers jours, les plus repris d'abord. Sert quand la demande est « une actualité », sans dire laquelle."""
    web, got = Web(check), []
    oldest = (datetime.now(timezone.utc) - timedelta(days=31 if science else 7)).strftime("%Y-%m-%d")
    for u in FEEDS["science"] if science else FEEDS["presse"]:
        try:
            for x in feed(web.get(u)[1])[:25]:
                if x["date"] >= oldest:
                    got.append({**x, "site": (urlsplit(x["url"]).hostname or "").removeprefix("www.")})
        except (httpx.HTTPError, ET.ParseError):
            continue
    marks = [words(x["title"]) for x in got]
    for x, m in zip(got, marks):
        x["sites"] = 1 + len({o["site"] for o, n in zip(got, marks) if o["site"] != x["site"] and len(m & n) >= min(3, max(2, len(m) // 2))})
    # une entrée par site à tour de rôle, sinon le premier flux remplit la liste
    turn = {}
    for x in got:
        x["turn"] = turn[x["site"]] = turn.get(x["site"], 0) + 1
    return sorted(got, key=lambda x: (-x["sites"], x["turn"]))[:most]


def news(web, plan, focus, want=4) -> list[dict]:
    """Presse : flux du jour, puis archives des trois derniers mois. Une seule page par site, pour recouper des rédactions différentes."""
    found = []
    for u in FEEDS["presse"] + (FEEDS["science"] if plan["domaine"] == "science" else []):
        try:
            found += feed(web.get(u)[1])
        except (httpx.HTTPError, ET.ParseError):
            continue
    need = 2 if len(focus) > 2 else 1
    found = [(len(words(x["title"]) & focus) * 2 + len(words(x["text"]) & focus), x) for x in found]
    found = [(n, x) for n, x in found if n > need]
    for q in ([" ".join(plan["en"][:1])] if plan["en"] else []) + plan["fr"][:1]:
        if len(found) >= want * 2:
            break
        try:
            r = httpx.get(GDELT, params={"query": q + (" sourcelang:french" if q in plan["fr"] else " sourcelang:english"), "mode": "artlist", "format": "json", "maxrecords": 15, "timespan": "3m", "sort": "hybridrel"},
                          timeout=20, headers=research.UA)
            for a in r.json().get("articles", []) if r.status_code == 200 else []:
                found.append((len(words(a["title"]) & focus) * 2, {"title": a["title"], "url": a["url"], "date": ""}))
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        web.check()
        time.sleep(5.5)      # ce service gratuit demande une recherche toutes les cinq secondes au plus
    if plan.get("lead"):       # l'article choisi passe en premier
        found = [(99, plan["lead"])] + [t for t in found if t[1]["url"] != plan["lead"]["url"]]
    out, sites = [], set()
    for _, x in sorted(found, key=lambda t: -t[0]):
        site = (urlsplit(x["url"]).hostname or "").removeprefix("www.")
        if len(out) >= want or site in sites:
            continue
        try:
            a = web.article(x["url"], "presse", focus, 6000)
        except httpx.HTTPError:
            continue
        if a and len(words(a["title"], a["text"]) & focus) >= need:
            a["date"] = a["date"] or x["date"]
            out.append(a)
            sites.add(site)
    return out


def papers(web, plan, want=3) -> list[dict]:
    """Résumés d'articles scientifiques. Une prépublication, pas encore relue par d'autres chercheurs, est signalée comme telle."""
    out, q = [], " ".join(plan["en"][:1])
    if not q:
        return out
    try:
        _, body, _ = web.get(EPMC, params={"query": f"({q}) AND HAS_ABSTRACT:y NOT SRC:PPR", "format": "json", "pageSize": want, "resultType": "core"})
        import json
        for r in json.loads(body)["resultList"]["result"]:
            j = r.get("journalInfo", {}).get("journal", {}).get("title", "")
            out.append({"title": _strip(r["title"]), "url": f"https://doi.org/{r['doi']}" if r.get("doi") else f"https://europepmc.org/article/{r['source']}/{r['id']}", "text": _strip(r["abstractText"])[:1900],
                        "lang": "en", "kind": "science", "date": str(r.get("pubYear", "")), "site": j or "Europe PMC"})
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    if len(out) < want:
        try:
            ns = {"a": "http://www.w3.org/2005/Atom"}
            _, body, _ = web.get(ARXIV, params={"search_query": " AND ".join(f"all:{w}" for w in re.findall(r"[\w-]{3,}", q)[:4]), "max_results": want - len(out), "sortBy": "relevance"})
            for e in ET.fromstring(body).findall("a:entry", ns):
                g = lambda k: _strip(e.findtext(f"a:{k}", "", ns))
                if g("summary"):
                    out.append({"title": g("title"), "url": g("id").replace("http://", "https://"), "text": g("summary")[:1900], "lang": "en", "kind": "science", "date": g("published")[:10], "site": "arXiv, prépublication"})
        except (httpx.HTTPError, ET.ParseError):
            pass
    return out


def subject(prompt) -> str:
    """« La vraie histoire du naufrage du Titanic » : on cherche « naufrage du Titanic ». Rien si la demande est longue."""
    t = re.sub(r"(?i)^\s*(?:raconte(?:-moi)?|fais(?:-moi)?|cr[ée]e|une?|la|l['’]|le|vid[ée]o|documentaire|reportage|vraie?|v[ée]ritable|histoire|sur|de|du|des|d['’]|\s|:|,)+(?=\S)", "", prompt.split("\n")[0].split(".")[0]).strip(" .!?")
    return t if 0 < len(t.split()) <= 7 else ""


def titled(source, prompt) -> bool:
    """Le titre de la page est-il contenu mot pour mot dans la demande ?"""
    t = [w for w in re.findall(r"\w+", plain(source["title"])) if len(w) > 3]
    asked = set(re.findall(r"\w+", plain(prompt)))
    return len(t) >= 2 and all(w in asked for w in t)


def collect(plan, links=(), check=None) -> tuple[list[dict], list[str]]:
    """Toutes les sources candidates, et ce qui n'a pas pu être lu. plan : {fr, en, domaine, recent}."""
    web, out, notes = Web(check), [], []
    focus = words(*plan["fr"], *plan["en"], *plan.get("mots", []))
    for u in links:
        try:
            a = web.article(u, "lien", focus, 24_000)
        except httpx.HTTPError:
            a = None
        out += [a] if a else []
        if not a:
            notes.append(f"Ce lien n'a pas pu être lu (page protégée, payante ou absente) : {u[:120]}")
    online = bool(out)
    try:
        ask = list(dict.fromkeys([q for q in [subject(plan.get("prompt", ""))] if q] + plan["fr"]))       # la demande elle-même d'abord : c'est souvent le titre de la page
        wiki = research.search(ask, per_query=1, total=3 if plan["recent"] else 5, full=True, check=check)
        if len(wiki) < 2:
            wiki = research.search(plan["fr"], total=4, full=True, check=check) or wiki
        out += [{**s, "kind": "encyclopedie", "date": "", "site": "Wikipédia"} for s in wiki]
        if plan.get("cadre"):
            have = {s["url"] for s in out}
            out += [{**s, "kind": "encyclopedie", "date": "", "site": "Wikipédia", "frame": True} for s in research.search(plan["cadre"], per_query=1, total=3, full=True, check=check) if s["url"] not in have]
        online = True
    except httpx.HTTPStatusError as e:
        online = True
        notes.append("Wikipédia limite le nombre de pages lues d'affilée : attends deux ou trois minutes, puis relance." if e.response.status_code == 429 else "Wikipédia ne répond pas.")
    except (httpx.HTTPError, KeyError, ValueError):
        notes.append("Wikipédia ne répond pas.")
    if plan["recent"]:
        got = news(web, plan, focus)
        out, online = out + got, online or bool(got)
    if plan["domaine"] == "science" and not plan.get("lead"):       # sujet d'actualité : une étude au nom voisin parlerait d'autre chose
        got = papers(web, plan, 2 if plan["recent"] else 3)
        out, online = out + got, online or bool(got)
    if not online:
        notes.append("Internet semble coupé.")
    seen, uniq = set(), []
    for s in out:
        if s["url"] not in seen:
            seen.add(s["url"])
            uniq.append(s)
    return uniq, notes

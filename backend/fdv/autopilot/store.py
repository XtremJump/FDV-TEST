"""Mémoire permanente de l'Autopilot, dans la même base SQLite que les projets. Rien n'est gardé seulement en mémoire vive :
après un arrêt, le travail et les apprentissages reprennent où ils en étaient."""
import json
import time

from .. import db

# Chaque étape n'est jouée qu'une fois ; une version suivante ajoute une entrée, elle ne modifie jamais les anciennes.
MIGRATIONS = ["""
CREATE TABLE ap_kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE ap_topics(id TEXT PRIMARY KEY, title TEXT, key TEXT, theme TEXT, prompt TEXT, truth TEXT, type TEXT, origin TEXT, url TEXT,
    marks TEXT, total REAL, status TEXT, series_id TEXT, episode INTEGER, why TEXT, created REAL);
CREATE TABLE ap_series(id TEXT PRIMARY KEY, name TEXT, concept TEXT, theme TEXT, truth TEXT, type TEXT, status TEXT, weekday INTEGER, why TEXT, created REAL);
CREATE TABLE ap_videos(project_id TEXT PRIMARY KEY, origin TEXT, topic_id TEXT, series_id TEXT, status TEXT, job_id TEXT, tries INTEGER DEFAULT 0, next_try REAL DEFAULT 0,
    error TEXT DEFAULT '', features TEXT, score TEXT, seo TEXT, thumb TEXT, checks TEXT, why TEXT, targets TEXT, test_id TEXT, created REAL, updated REAL);
CREATE TABLE ap_accounts(id TEXT PRIMARY KEY, platform TEXT, external TEXT, name TEXT, picture TEXT, state TEXT, error TEXT DEFAULT '', options TEXT, created REAL, checked REAL);
CREATE TABLE ap_posts(id TEXT PRIMARY KEY, project_id TEXT, account_id TEXT, platform TEXT, status TEXT, at REAL, title TEXT, text TEXT, hashtags TEXT, thumb TEXT, file TEXT,
    external TEXT, url TEXT, error TEXT DEFAULT '', tries INTEGER DEFAULT 0, next_try REAL DEFAULT 0, progress TEXT, options TEXT, created REAL, published REAL, stats_at REAL DEFAULT 0);
CREATE TABLE ap_stats(id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT, at REAL, age REAL, views REAL, likes REAL, comments REAL, shares REAL, saves REAL,
    watch REAL, completion REAL, followers REAL, raw TEXT);
CREATE TABLE ap_audience(account_id TEXT, day TEXT, followers REAL, PRIMARY KEY(account_id, day));
CREATE TABLE ap_comments(id TEXT PRIMARY KEY, post_id TEXT, text TEXT, likes REAL, at REAL);
CREATE TABLE ap_memory(id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, kind TEXT, account_id TEXT, project_id TEXT, title TEXT, body TEXT, data TEXT);
CREATE TABLE ap_tests(id TEXT PRIMARY KEY, dimension TEXT, arms TEXT, status TEXT, result TEXT, why TEXT, created REAL, closed REAL);
CREATE TABLE ap_notes(id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, level TEXT, title TEXT, body TEXT, link TEXT, seen INTEGER DEFAULT 0);
CREATE INDEX ap_stats_post ON ap_stats(post_id, at);
CREATE INDEX ap_posts_due ON ap_posts(status, at);
CREATE INDEX ap_memory_kind ON ap_memory(kind, at);
"""]
JSON = {"marks", "features", "score", "seo", "checks", "targets", "options", "hashtags", "progress", "raw", "data", "arms", "result", "vscore"}
_ready = None


def ready():
    global _ready
    with db._lock:
        c = db.conn()
        if _ready is c:
            return
        c.execute("CREATE TABLE IF NOT EXISTS ap_version(n INTEGER)")
        n = (c.execute("SELECT max(n) FROM ap_version").fetchone()[0]) or 0
        for k, step in enumerate(MIGRATIONS[n:], n + 1):
            c.executescript(f"BEGIN; {step} INSERT INTO ap_version VALUES({k}); COMMIT;")
        _ready = c


def _out(r):
    for k in JSON & r.keys():
        r[k] = json.loads(r[k]) if r[k] else None
    return r


def q(sql, *args) -> list[dict]:
    ready()
    return [_out(r) for r in db.q(sql, *args)]


def one(sql, *args) -> dict | None:
    r = q(sql, *args)
    return r[0] if r else None


def run(sql, *args):
    ready()
    db.run(sql, *args)


def _in(k, v):
    return json.dumps(v, ensure_ascii=False) if k in JSON and v is not None else v


def add(table, **v):
    run(f"INSERT INTO ap_{table}({','.join(v)}) VALUES({','.join('?' * len(v))})", *(_in(k, x) for k, x in v.items()))


def edit(table, key, **v):
    name = "project_id" if table == "videos" else "id"
    run(f"UPDATE ap_{table} SET {','.join(k + '=?' for k in v)} WHERE {name}=?", *(_in(k, x) for k, x in v.items()), key)


def get(table, key) -> dict | None:
    return one(f"SELECT * FROM ap_{table} WHERE {'project_id' if table == 'videos' else 'id'}=?", key)


# --- valeurs simples ---
def value(key, default=None):
    r = one("SELECT value FROM ap_kv WHERE key=?", key)
    return json.loads(r["value"]) if r else default


def keep(key, v):
    run("INSERT INTO ap_kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(v, ensure_ascii=False))


# --- journal et avis ---
def remember(kind, title, body="", account=None, project=None, **data):
    """kind : decision | lecon | strategie | test | bilan | operation. C'est l'historique d'apprentissage, jamais effacé."""
    add("memory", at=time.time(), kind=kind, account_id=account, project_id=project, title=title, body=body, data=data or None)


def memory(kinds=(), limit=100, account=None) -> list[dict]:
    w, a = [], []
    if kinds:
        w.append(f"kind IN({','.join('?' * len(kinds))})")
        a += kinds
    if account:
        w.append("account_id=?")
        a.append(account)
    return q(f"SELECT * FROM ap_memory {'WHERE ' + ' AND '.join(w) if w else ''} ORDER BY id DESC LIMIT ?", *a, limit)


# --- réglages ---
SETTINGS = {
    "on": False,                    # Autopilot en marche
    "autonomy": "validation",       # scenario | validation | complet
    "per_day": 1, "themes": [], "own_themes": "", "avoid": "", "sources": ["tendances", "actualite", "intemporel"], "truth": "vrai",
    "durations": [30, 45, 60], "formats": ["9:16"], "quality": "cinema", "voices": ["homme-documentaire"], "styles": ["photorealiste"], "music": "ia",
    "accounts": [],                 # comptes où publier ; vide = les vidéos sont préparées, pas publiées
    "hours": [], "days": [0, 1, 2, 3, 4, 5, 6], "gap": 4,         # heures imposées ; vide = choisies d'après les résultats
    "work_from": 0, "work_to": 24,  # plage pendant laquelle la carte graphique peut être occupée
    "goal": "abonnes",              # abonnes | vues | echanges
    "goal_followers": 0, "min_score": 65, "explore": .3, "series": True, "tests": True, "ai_notice": True,
    "budget": 0.0, "rent_price": 0.0,       # carte louée : euros par mois au plus, et prix de l'heure
    "background": True, "autostart": False, "notify": True, "stock": 3, "disk_free": 25,
    "brand": {"color": "#f0743e", "text": "#ffffff", "font": "Anton", "place": "bas", "signature": "", "frame": False},
}


def settings() -> dict:
    s = value("settings", {})
    return {**SETTINGS, **s, "brand": {**SETTINGS["brand"], **s.get("brand", {})}}


def save_settings(changes):
    s = value("settings", {})
    brand = {**s.get("brand", {}), **changes.get("brand", {})}
    keep("settings", {**s, **{k: v for k, v in changes.items() if k in SETTINGS}, **({"brand": brand} if brand else {})})
    return settings()

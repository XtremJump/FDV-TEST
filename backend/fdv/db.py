"""Stockage SQLite : projets, tâches et historique des générations."""
import json
import sqlite3
import threading
import time
import uuid

from . import config

_lock = threading.RLock()
_conn = None


def conn():
    global _conn
    if _conn is None:
        config.HOME.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(config.HOME / "studio.db", check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript("""
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, title TEXT, created REAL, updated REAL, doc TEXT);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, lane TEXT, kind TEXT, project_id TEXT, params TEXT,
            status TEXT, progress REAL DEFAULT 0, message TEXT DEFAULT '', error TEXT DEFAULT '',
            created REAL, started REAL, finished REAL);
        CREATE TABLE IF NOT EXISTS generations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, scene_id TEXT,
            kind TEXT, engine TEXT, seconds REAL, vram_mb INTEGER, detail TEXT, created REAL);
        """)
    return _conn


def close():
    global _conn
    with _lock:
        if _conn:
            _conn.close()
        _conn = None


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def q(sql, *args):
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def run(sql, *args):
    with _lock:
        conn().execute(sql, args)
        conn().commit()


# --- projets ---
def create_project(title: str, doc: dict) -> dict:
    pid, now = new_id(), time.time()
    run("INSERT INTO projects VALUES(?,?,?,?,?)", pid, title, now, now, json.dumps(doc, ensure_ascii=False))
    (config.PROJECTS / pid).mkdir(parents=True, exist_ok=True)
    return get_project(pid)


def get_project(pid: str) -> dict | None:
    r = q("SELECT * FROM projects WHERE id=?", pid)
    if not r:
        return None
    p = r[0]
    p["doc"] = json.loads(p["doc"])
    return p


def list_projects() -> list:
    out = []
    for r in q("SELECT * FROM projects ORDER BY updated DESC"):
        d = json.loads(r["doc"])
        out.append({"id": r["id"], "title": r["title"], "updated": r["updated"], "created": r["created"],
                    "scenes": len(d.get("scenes", [])), "type": d["brief"].get("type"),
                    "format": d["brief"].get("format"), "poster": d.get("poster"), "render": d.get("render")})
    return out


def edit_project(pid: str, fn):
    """Lit, modifie et réécrit un projet de façon atomique : fn(doc) modifie le document sur place."""
    with _lock:
        p = get_project(pid)
        if not p:
            raise KeyError("Projet introuvable")
        res = fn(p["doc"])
        title = (p["doc"].get("script") or {}).get("title") or p["title"]
        run("UPDATE projects SET doc=?, title=?, updated=? WHERE id=?",
            json.dumps(p["doc"], ensure_ascii=False), title, time.time(), pid)
        return res


def scene_of(doc: dict, sid: str) -> dict:
    for s in doc["scenes"]:
        if s["id"] == sid:
            return s
    raise KeyError("Plan introuvable")


def log_generation(pid, sid, kind, engine, seconds, vram_mb=None, detail=""):
    run("INSERT INTO generations(project_id,scene_id,kind,engine,seconds,vram_mb,detail,created) VALUES(?,?,?,?,?,?,?,?)",
        pid, sid, kind, engine, round(seconds, 2), vram_mb, detail, time.time())

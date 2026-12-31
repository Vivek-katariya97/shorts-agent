"""SQLite storage. Every report is generated from these tables, never typed by hand."""
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
  audience INTEGER NOT NULL DEFAULT 1, channel_id TEXT, title TEXT, url TEXT, created_at TEXT, first_upload_at TEXT,
  subscribers INTEGER, video_count INTEGER, total_views INTEGER, first3 TEXT,
  first3_median INTEGER, first3_min INTEGER, like_rate REAL, relevance INTEGER, reason TEXT,
  qualified INTEGER, note TEXT, researched_at TEXT, PRIMARY KEY(audience, channel_id));
CREATE TABLE IF NOT EXISTS insights(id INTEGER PRIMARY KEY, created_at TEXT, stats TEXT, playbook TEXT, audience INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS videos(
  id INTEGER PRIMARY KEY, created_at TEXT, source TEXT, topic TEXT, hook_style TEXT, title TEXT,
  script TEXT, critique TEXT, decision TEXT, path TEXT, duration REAL, status TEXT,
  youtube_id TEXT, published_at TEXT, privacy TEXT, audience INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS metrics(
  id INTEGER PRIMARY KEY, video_id INTEGER, taken_at TEXT, views INTEGER, likes INTEGER, comments INTEGER);
CREATE TABLE IF NOT EXISTS steps(
  id INTEGER PRIMARY KEY, at TEXT, video_id INTEGER, step TEXT, actor TEXT, seconds REAL, detail TEXT);
CREATE TABLE IF NOT EXISTS llm_calls(
  id INTEGER PRIMARY KEY, at TEXT, purpose TEXT, model TEXT, tokens_in INTEGER, tokens_out INTEGER,
  seconds REAL, ok INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS topics(
  key TEXT PRIMARY KEY, name TEXT, title TEXT, facts TEXT, source TEXT, heat TEXT, why TEXT, score INTEGER, found_at TEXT, audience INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS audiences(id INTEGER PRIMARY KEY, name TEXT, created_at TEXT, profile TEXT);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY, video_id INTEGER, at TEXT, passed INTEGER, problems TEXT, seen TEXT);
CREATE TABLE IF NOT EXISTS predictions(
  video_id INTEGER PRIMARY KEY, at TEXT, low INTEGER, mid INTEGER, high INTEGER, why TEXT, doubt TEXT, factor REAL,
  baseline INTEGER, actual INTEGER, judged_at TEXT);
CREATE TABLE IF NOT EXISTS approvals(video_id INTEGER PRIMARY KEY, at TEXT, failed INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, value TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


# Left out of the automation rate, because counting them would inflate it.
NOT_COUNTED = ("measure views", "autopilot slot failed", "review video", "predict views")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_audience(con: sqlite3.Connection) -> None:
    """Older databases have no audience. Everything in them belongs to the first one. All of it happens, or nothing."""
    con.isolation_level = None
    con.execute("BEGIN IMMEDIATE")
    try:
        for name in ("insights", "videos", "topics", "accounts"):
            if "audience" in [c["name"] for c in con.execute(f"PRAGMA table_info({name})")]:
                continue  # another process was faster
            if name != "accounts":
                con.execute(f"ALTER TABLE {name} ADD COLUMN audience INTEGER NOT NULL DEFAULT 1")
                continue
            # A channel may now be listed once for each audience, and SQLite cannot change a key in place.
            old = ",".join(c["name"] for c in con.execute("PRAGMA table_info(accounts)"))
            con.execute("ALTER TABLE accounts RENAME TO accounts_old")
            con.execute(re.search(r"CREATE TABLE IF NOT EXISTS accounts\(.*?\);", SCHEMA, re.S)[0])
            con.execute(f"INSERT INTO accounts({old}) SELECT {old} FROM accounts_old")
            con.execute("DROP TABLE accounts_old")
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    finally:
        con.isolation_level = ""


def connect() -> sqlite3.Connection:
    config.DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    if "audience" not in [c["name"] for c in con.execute("PRAGMA table_info(accounts)")]:
        add_audience(con)
    return con


def query(sql: str, *args) -> list[dict]:
    con = connect()
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def execute(sql: str, *args) -> int:
    con = connect()
    try:
        with con:
            return con.execute(sql, args).lastrowid
    finally:
        con.close()


def insert(table: str, **row) -> int:
    row = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in row.items()}
    marks = ",".join("?" * len(row))
    return execute(f"INSERT OR REPLACE INTO {table}({','.join(row)}) VALUES({marks})", *row.values())


def update(table: str, row_id: int, **row) -> None:
    row = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in row.items()}
    execute(f"UPDATE {table} SET {','.join(k + '=?' for k in row)} WHERE id=?", *row.values(), row_id)


def step(name: str, actor: str = "agent", video_id: int | None = None, seconds: float = 0, detail: str = "") -> None:
    """actor is 'agent' or 'human'. The automation percentage is counted from these rows."""
    insert("steps", at=now(), video_id=video_id, step=name, actor=actor, seconds=round(seconds, 1), detail=detail)


def automation_rate() -> float | None:
    rows = query(f"SELECT actor, COUNT(*) n FROM steps WHERE step NOT IN ({','.join('?' * len(NOT_COUNTED))}) GROUP BY actor", *NOT_COUNTED)
    total = sum(r["n"] for r in rows)
    return None if not total else 100 * sum(r["n"] for r in rows if r["actor"] == "agent") / total


def jobs(v: dict) -> dict[str, str]:
    """Who did each of the 5 jobs of one video. Each job counts once, so retries cannot raise the rate."""
    human = {s["step"] for s in query("SELECT step FROM steps WHERE video_id=? AND actor='human'", v["id"])}
    checked = query("SELECT passed FROM reviews WHERE video_id=? ORDER BY id DESC LIMIT 1", v["id"])
    own, approved = v["source"] == "agent", "approve video" in human
    return {"choose topic": "agent" if own else "human",
            "write script": "agent" if own and "change title" not in human else "human",
            "make video": "human" if "record voice" in human else "agent",
            "check result": "agent" if checked and checked[0]["passed"] else "human",
            "decide to publish": "human" if approved else "agent"}


def automation_per_video(only_agent: bool = False) -> float | None:
    rows = [j for v in query("SELECT id, source FROM videos WHERE youtube_id IS NOT NULL") if v["source"] == "agent" or not only_agent
            for j in jobs(v).values()]
    return 100 * rows.count("agent") / len(rows) if rows else None


def get_setting(key: str) -> str | None:
    rows = query("SELECT value FROM settings WHERE key=?", key)
    return rows[0]["value"] if rows else None


def set_setting(key: str, value: str) -> None:
    insert("settings", key=key, value=value)


def get_cache(key: str, hours: float):
    """A saved research result that is younger than this many hours, or None."""
    rows = query("SELECT value, at FROM cache WHERE key=?", key)
    if not rows or datetime.now(timezone.utc) - datetime.fromisoformat(rows[0]["at"]) > timedelta(hours=hours):
        return None
    return json.loads(rows[0]["value"])


def set_cache(key: str, value) -> None:
    insert("cache", key=key, value=json.dumps(value), at=now())

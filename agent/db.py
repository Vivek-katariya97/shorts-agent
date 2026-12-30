"""SQLite storage. Every report is generated from these tables, never typed by hand."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
  channel_id TEXT PRIMARY KEY, title TEXT, url TEXT, created_at TEXT, first_upload_at TEXT,
  subscribers INTEGER, video_count INTEGER, total_views INTEGER, first3 TEXT,
  first3_median INTEGER, first3_min INTEGER, like_rate REAL, relevance INTEGER, reason TEXT,
  qualified INTEGER, note TEXT, researched_at TEXT);
CREATE TABLE IF NOT EXISTS insights(id INTEGER PRIMARY KEY, created_at TEXT, stats TEXT, playbook TEXT);
CREATE TABLE IF NOT EXISTS videos(
  id INTEGER PRIMARY KEY, created_at TEXT, source TEXT, topic TEXT, hook_style TEXT, title TEXT,
  script TEXT, critique TEXT, decision TEXT, path TEXT, duration REAL, status TEXT,
  youtube_id TEXT, published_at TEXT, privacy TEXT);
CREATE TABLE IF NOT EXISTS metrics(
  id INTEGER PRIMARY KEY, video_id INTEGER, taken_at TEXT, views INTEGER, likes INTEGER, comments INTEGER);
CREATE TABLE IF NOT EXISTS steps(
  id INTEGER PRIMARY KEY, at TEXT, video_id INTEGER, step TEXT, actor TEXT, seconds REAL, detail TEXT);
CREATE TABLE IF NOT EXISTS llm_calls(
  id INTEGER PRIMARY KEY, at TEXT, purpose TEXT, model TEXT, tokens_in INTEGER, tokens_out INTEGER,
  seconds REAL, ok INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, value TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    config.DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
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
    # Hourly measuring is left out, because counting it would inflate the rate.
    rows = query("SELECT actor, COUNT(*) n FROM steps WHERE step NOT IN ('measure views', 'autopilot slot failed') GROUP BY actor")
    total = sum(r["n"] for r in rows)
    return None if not total else 100 * sum(r["n"] for r in rows if r["actor"] == "agent") / total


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

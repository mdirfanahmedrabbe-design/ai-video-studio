"""Small database layer.

Default: SQLite file (free, local mode).
Optional: PostgreSQL when STUDIO_DATABASE_URL starts with postgres:// or
postgresql:// and `psycopg` is installed (docker-compose provides Postgres).
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from .config import settings

_local = threading.local()
_pg_pool = None
_pg_lock = threading.Lock()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_postgres() -> bool:
    return settings.database_url.startswith(("postgres://", "postgresql://"))


def _sqlite_path() -> str:
    url = settings.database_url
    if url.startswith("sqlite:///"):
        return url[len("sqlite:///"):]
    return url


def _pg_conn():
    global _pg_pool
    try:
        import psycopg  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError(
            "PostgreSQL was selected but psycopg is not installed. "
            "Run: pip install 'psycopg[binary]'"
        ) from exc
    with _pg_lock:
        if _pg_pool is None:
            _pg_pool = psycopg.connect(settings.database_url, autocommit=True)
    return _pg_pool


def _raw_conn():
    if is_postgres():
        return _pg_conn()
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(_sqlite_path(), check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return conn


def _adapt(sql: str) -> str:
    if is_postgres():
        return sql.replace("?", "%s")
    return sql


def execute(sql: str, params: tuple | list = ()) -> None:
    conn = _raw_conn()
    cur = conn.cursor()
    cur.execute(_adapt(sql), tuple(params))
    if not is_postgres():
        conn.commit()
    cur.close()


def query(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    conn = _raw_conn()
    cur = conn.cursor()
    cur.execute(_adapt(sql), tuple(params))
    rows = cur.fetchall()
    cur.close()
    if is_postgres():
        cols = [d[0] for d in cur.description] if cur.description else []
        return [dict(zip(cols, r)) for r in rows]
    return [dict(r) for r in rows]


def query_one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    rows = query(sql, params)
    return rows[0] if rows else None


@contextmanager
def transaction() -> Iterator[None]:
    if is_postgres():
        yield
        return
    conn = _raw_conn()
    try:
        yield
        conn.commit()
    except Exception:
        conn.rollback()
        raise


_SCHEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  display_name TEXT,
  password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  user_id TEXT NOT NULL,
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS gemini_keys (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  label TEXT NOT NULL,
  encrypted_key TEXT NOT NULL,
  key_last4 TEXT NOT NULL,
  tier TEXT NOT NULL DEFAULT 'free',
  status TEXT NOT NULL DEFAULT 'READY',
  cooldown_until TEXT,
  models_json TEXT NOT NULL DEFAULT '[]',
  last_error TEXT,
  last_tested_at TEXT,
  usage_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS presenter (
  user_id TEXT PRIMARY KEY,
  profile_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  title TEXT NOT NULL,
  prompt TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'bn',
  length_minutes INTEGER NOT NULL DEFAULT 5,
  aspect_ratio TEXT NOT NULL DEFAULT '16:9',
  presenter_json TEXT,
  voice_override_json TEXT,
  data_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  state TEXT NOT NULL,
  current_step TEXT,
  error TEXT,
  checkpoint_json TEXT NOT NULL DEFAULT '{}',
  steps_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS step_results (
  job_id TEXT NOT NULL,
  step TEXT NOT NULL,
  data_json TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (job_id, step)
);
CREATE TABLE IF NOT EXISTS assets (
  id TEXT PRIMARY KEY,
  project_id TEXT,
  user_id TEXT,
  kind TEXT NOT NULL,
  url TEXT,
  local_path TEXT,
  width INTEGER,
  height INTEGER,
  duration_ms INTEGER,
  meta_json TEXT NOT NULL DEFAULT '{}',
  license_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS custom_skills (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  manifest_json TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skill_state (
  user_id TEXT NOT NULL,
  skill_id TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (user_id, skill_id)
);
CREATE TABLE IF NOT EXISTS chat_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL,
  action TEXT NOT NULL,
  created_at TEXT NOT NULL,
  picked_at TEXT
);
"""

_SCHEMA_PG = _SCHEMA_SQLITE.replace("CREATE TABLE IF NOT EXISTS chat_messages (\n  id INTEGER PRIMARY KEY AUTOINCREMENT,", "CREATE TABLE IF NOT EXISTS chat_messages (\n  id SERIAL PRIMARY KEY,").replace(
    "CREATE TABLE IF NOT EXISTS queue (\n  id INTEGER PRIMARY KEY AUTOINCREMENT,", "CREATE TABLE IF NOT EXISTS queue (\n  id SERIAL PRIMARY KEY,"
)


def init_db() -> None:
    conn = _raw_conn()
    cur = conn.cursor()
    schema = _SCHEMA_PG if is_postgres() else _SCHEMA_SQLITE
    if is_postgres():
        cur.execute(schema)
    else:
        cur.executescript(schema)
        conn.commit()
    cur.close()


def get_setting(user_id: str, key: str, default: Any = None) -> Any:
    row = query_one("SELECT value FROM settings WHERE user_id=? AND key=?", (user_id, key))
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return default


def set_setting(user_id: str, key: str, value: Any) -> None:
    payload = json.dumps(value, ensure_ascii=False)
    if is_postgres():
        execute(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT (user_id, key) DO UPDATE SET value=EXCLUDED.value",
            (user_id, key, payload),
        )
    else:
        execute(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
            (user_id, key, payload),
        )


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def safe_ident(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", value)

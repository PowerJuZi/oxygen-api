"""SQLite 数据访问层：每个操作独立连接，WAL 模式，简单直接。"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  username      TEXT NOT NULL UNIQUE,
  pwd_hash      TEXT NOT NULL,
  role          TEXT NOT NULL DEFAULT 'user',
  enabled       INTEGER NOT NULL DEFAULT 1,
  quota_credit  REAL NOT NULL DEFAULT 0,
  quota_tokens  INTEGER NOT NULL DEFAULT 0,
  daily_quota   INTEGER NOT NULL DEFAULT 0,
  sv            INTEGER NOT NULL DEFAULT 1,
  invite_code   TEXT NOT NULL DEFAULT '',
  note          TEXT NOT NULL DEFAULT '',
  created_at    INTEGER NOT NULL,
  last_login_at INTEGER
);

CREATE TABLE IF NOT EXISTS invites (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  code         TEXT NOT NULL UNIQUE,
  max_uses     INTEGER NOT NULL DEFAULT 1,
  used_count   INTEGER NOT NULL DEFAULT 0,
  expires_at   INTEGER,
  grant_credit REAL NOT NULL DEFAULT 0,
  grant_tokens INTEGER NOT NULL DEFAULT 0,
  daily_quota  INTEGER NOT NULL DEFAULT 0,
  note         TEXT NOT NULL DEFAULT '',
  enabled      INTEGER NOT NULL DEFAULT 1,
  created_by   INTEGER,
  created_at   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name              TEXT NOT NULL,
  token             TEXT NOT NULL UNIQUE,
  prefix            TEXT NOT NULL,
  enabled           INTEGER NOT NULL DEFAULT 1,
  expires_at        INTEGER,
  quota_credit      REAL NOT NULL DEFAULT 0,
  quota_tokens      INTEGER NOT NULL DEFAULT 0,
  daily_quota       INTEGER NOT NULL DEFAULT 0,
  models            TEXT NOT NULL DEFAULT '[]',
  manager_key_id    INTEGER,
  manager_key_plain TEXT,
  used_credit       REAL NOT NULL DEFAULT 0,
  used_tokens       INTEGER NOT NULL DEFAULT 0,
  daily_used_tokens INTEGER NOT NULL DEFAULT 0,
  daily_day         TEXT NOT NULL DEFAULT '',
  request_count     INTEGER NOT NULL DEFAULT 0,
  last_used_at      INTEGER,
  created_at        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tokens_user ON tokens(user_id);

CREATE TABLE IF NOT EXISTS usage_logs (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  ts                INTEGER NOT NULL,
  user_id           INTEGER,
  token_id          INTEGER,
  model             TEXT NOT NULL DEFAULT '',
  endpoint          TEXT NOT NULL DEFAULT '',
  method            TEXT NOT NULL DEFAULT 'POST',
  prompt_tokens     INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  total_tokens      INTEGER NOT NULL DEFAULT 0,
  credit            REAL NOT NULL DEFAULT 0,
  status            INTEGER NOT NULL DEFAULT 0,
  latency_ms        INTEGER NOT NULL DEFAULT 0,
  first_token_ms    INTEGER,
  stream            INTEGER NOT NULL DEFAULT 0,
  ip                TEXT NOT NULL DEFAULT '',
  error             TEXT NOT NULL DEFAULT '',
  request_id        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_logs_ts ON usage_logs(ts);
CREATE INDEX IF NOT EXISTS idx_logs_user ON usage_logs(user_id, ts);
CREATE INDEX IF NOT EXISTS idx_logs_token ON usage_logs(token_id, ts);

CREATE TABLE IF NOT EXISTS audit_logs (
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  ts     INTEGER NOT NULL,
  actor  TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL DEFAULT '',
  target TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  ip     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(ts);
"""

DEFAULT_SETTINGS: dict[str, str] = {
    "site_name": "Oxygen Api",
    "announcement": "",
    "registration_open": "1",
    "manager_base_url": config.DEFAULT_MANAGER_URL,
    "manager_admin_username": config.MANAGER_ADMIN_USER,
    "manager_admin_password": "",
    "relay_public_url": config.PUBLIC_BASE_URL,
    "models_cache": "[]",
    "models_cache_at": "0",
    "models_mode": "all",
    "models_whitelist": "[]",
}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 20000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
        conn.commit()
    finally:
        conn.close()


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql: str, params: tuple | list = ()) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def query_one(sql: str, params: tuple | list = ()) -> dict | None:
    conn = connect()
    try:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def scalar(sql: str, params: tuple | list = (), default: Any = None) -> Any:
    conn = connect()
    try:
        row = conn.execute(sql, params).fetchone()
        if row is None or row[0] is None:
            return default
        return row[0]
    finally:
        conn.close()


def execute(sql: str, params: tuple | list = ()) -> int:
    with tx() as conn:
        cur = conn.execute(sql, params)
        return int(cur.lastrowid or 0)


def get_setting(key: str, default: str = "") -> str:
    v = scalar("SELECT value FROM settings WHERE key = ?", (key,), None)
    return default if v is None else str(v)


def set_setting(key: str, value: str) -> None:
    execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def get_json(key: str, default: Any = None) -> Any:
    raw = scalar("SELECT value FROM settings WHERE key = ?", (key,), None)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def set_json(key: str, value: Any) -> None:
    set_setting(key, json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def now_ts() -> int:
    return int(time.time())

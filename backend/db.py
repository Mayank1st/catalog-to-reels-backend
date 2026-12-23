"""SQLite: schema, connections and the write transaction every rule relies on."""
import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS brands (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  brand_id INTEGER NOT NULL REFERENCES brands);
CREATE TABLE IF NOT EXISTS imports (
  id INTEGER PRIMARY KEY AUTOINCREMENT, brand_id INTEGER NOT NULL UNIQUE REFERENCES brands, source TEXT NOT NULL,
  state TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
  errors TEXT NOT NULL DEFAULT '[]', finished_at TEXT);
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY, brand_id INTEGER NOT NULL REFERENCES brands, source_id TEXT NOT NULL,
  title TEXT NOT NULL, description TEXT NOT NULL, price TEXT NOT NULL, currency TEXT NOT NULL, tags TEXT NOT NULL,
  published_at TEXT NOT NULL, available INTEGER NOT NULL, photo_path TEXT NOT NULL, photo_hash TEXT NOT NULL,
  photo_size TEXT NOT NULL, cutout_path TEXT, import_id INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (brand_id, source_id));
CREATE TABLE IF NOT EXISTS batches (
  id INTEGER PRIMARY KEY, brand_id INTEGER NOT NULL REFERENCES brands, idem_key TEXT NOT NULL, mode TEXT NOT NULL,
  run INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL, error TEXT, started_at TEXT NOT NULL, finished_at TEXT,
  UNIQUE (brand_id, idem_key));
CREATE UNIQUE INDEX IF NOT EXISTS one_running_batch ON batches (brand_id) WHERE state NOT IN ('review', 'failed');
CREATE TABLE IF NOT EXISTS reels (
  id INTEGER PRIMARY KEY, brand_id INTEGER NOT NULL, batch_id INTEGER NOT NULL REFERENCES batches,
  product_id INTEGER NOT NULL REFERENCES products, rank INTEGER NOT NULL, reason TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'queued', error TEXT, redoing INTEGER NOT NULL DEFAULT 0,
  file_path TEXT, file_version INTEGER NOT NULL DEFAULT 0, UNIQUE (batch_id, product_id));
CREATE TABLE IF NOT EXISTS shots (
  id INTEGER PRIMARY KEY, brand_id INTEGER NOT NULL, reel_id INTEGER NOT NULL REFERENCES reels,
  position INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1, role TEXT NOT NULL, seconds REAL NOT NULL,
  on_screen_text TEXT NOT NULL, voice_over TEXT NOT NULL, motion_prompt TEXT NOT NULL, cheap_motion TEXT NOT NULL,
  motion_value INTEGER, drift_risk INTEGER, want TEXT, decision TEXT, decision_reason TEXT,
  state TEXT NOT NULL DEFAULT 'planned', attempt INTEGER NOT NULL DEFAULT 1, retry_at TEXT, note TEXT, comment TEXT,
  clip_no INTEGER NOT NULL DEFAULT 1, clip_path TEXT, voice_path TEXT, words TEXT,
  UNIQUE (reel_id, position, version));
CREATE TABLE IF NOT EXISTS critic_results (
  id INTEGER PRIMARY KEY, brand_id INTEGER NOT NULL, shot_id INTEGER NOT NULL REFERENCES shots,
  attempt INTEGER NOT NULL, clip_kind TEXT NOT NULL, verdict TEXT, shape_ok INTEGER, colour_ok INTEGER,
  logo_text_ok INTEGER, added_objects TEXT NOT NULL DEFAULT '[]', issue TEXT, frames TEXT NOT NULL,
  checked_at TEXT NOT NULL, UNIQUE (shot_id, attempt));
-- One table for the call log (R7), duplicate protection (R2) and the budget (R3)
CREATE TABLE IF NOT EXISTS ai_calls (
  id INTEGER PRIMARY KEY, idem_key TEXT NOT NULL UNIQUE, brand_id INTEGER NOT NULL, batch_id INTEGER, shot_id INTEGER,
  purpose TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, attempt INTEGER NOT NULL, state TEXT NOT NULL,
  provider_job_id TEXT, result_url TEXT, unit TEXT NOT NULL, units REAL NOT NULL, tokens INTEGER,
  cost_usd REAL NOT NULL DEFAULT 0, started_at TEXT NOT NULL, ended_at TEXT, result TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS calls_by_model ON ai_calls (model, started_at);
"""

DEMO_USERS = [("Pinecrate", "pinecrate", "pinecrate-demo"), ("Lowtide", "lowtide", "lowtide-demo")]


def now() -> str:
    """UTC, always the same width, so text comparison is time comparison."""
    return stamp(datetime.now(timezone.utc))


def stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@contextmanager
def connect():
    """A short-lived connection. Threads never share one."""
    con = sqlite3.connect(config.DATA / "app.db", timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA synchronous = NORMAL")
    try:
        yield con
    finally:
        con.close()


@contextmanager
def write():
    """BEGIN IMMEDIATE takes the write lock first, so check-then-insert cannot race another thread."""
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise


def one(sql: str, *args) -> sqlite3.Row | None:
    with connect() as con:
        return con.execute(sql, args).fetchone()


def rows(sql: str, *args) -> list[sqlite3.Row]:
    with connect() as con:
        return con.execute(sql, args).fetchall()


def run(sql: str, *args) -> int:
    """One write statement. Returns the number of rows changed."""
    with write() as con:
        return con.execute(sql, args).rowcount


def update(table: str, row_id: int, **values) -> None:
    """Table and column names come from our own code, never from a request."""
    run(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", *values.values(), row_id)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def password_ok(password: str, stored: str) -> bool:
    return secrets.compare_digest(hash_password(password, stored.split("$")[0]), stored)


def init() -> None:
    config.DATA.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
    with write() as con:
        if con.execute("SELECT 1 FROM users").fetchone():
            return
        for brand, username, password in DEMO_USERS:
            brand_id = con.execute("INSERT INTO brands (name) VALUES (?)", (brand,)).lastrowid
            con.execute("INSERT INTO users (username, password_hash, brand_id) VALUES (?, ?, ?)",
                        (username, hash_password(password), brand_id))

"""SQLite cache for price history and the symbol list."""

import sqlite3
import threading
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    symbol   TEXT NOT NULL,
    d        TEXT NOT NULL,
    close    REAL NOT NULL,
    dividend REAL NOT NULL DEFAULT 0,
    split    REAL NOT NULL DEFAULT 1,
    PRIMARY KEY (symbol, d)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS price_meta (
    symbol     TEXT PRIMARY KEY,
    fetched_at REAL NOT NULL,
    rows       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS symbols (
    symbol   TEXT PRIMARY KEY,
    code     TEXT NOT NULL,
    name     TEXT NOT NULL,
    market   TEXT NOT NULL,
    currency TEXT NOT NULL,
    type     TEXT NOT NULL,
    alias    TEXT NOT NULL DEFAULT '',
    cap      REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
"""

_init_lock = threading.Lock()
_initialized = False


def _init() -> None:
    global _initialized
    with _init_lock:
        if _initialized:
            return
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(config.DB_PATH)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(symbols)")}
            for col, ddl in (("alias", "TEXT NOT NULL DEFAULT ''"), ("cap", "REAL NOT NULL DEFAULT 0")):
                if col not in cols:  # migrate caches created by older versions
                    conn.execute(f"ALTER TABLE symbols ADD COLUMN {col} {ddl}")
            conn.commit()
        finally:
            conn.close()
        _initialized = True


@contextmanager
def connect():
    """Yield a connection; commits on success, rolls back on error."""
    _init()
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def kv_get(key: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT v FROM kv WHERE k = ?", (key,)).fetchone()
    return row[0] if row else None


def kv_set(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (key, value),
        )

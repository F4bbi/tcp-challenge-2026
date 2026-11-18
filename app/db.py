"""Connessioni SQLite e transazioni."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Nuova connessione in autocommit (le transazioni si aprono esplicitamente)."""
    conn = sqlite3.connect(
        str(db_path),
        isolation_level=None,      # niente BEGIN impliciti: li gestiamo noi
        check_same_thread=False,   # FastAPI può usare la connessione da thread diversi
        timeout=5.0,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | Path) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        _migrate(conn)
    finally:
        conn.close()


# Colonne aggiunte dopo la prima versione: ai DB esistenti vengono aggiunte all'avvio (valore 0,
# quindi un torneo già iniziato non cambia).
_NUOVE_COLONNE = {
    "players": {
        "presente": "INTEGER NOT NULL DEFAULT 0 CHECK (presente IN (0, 1))",
        "escluso": "INTEGER NOT NULL DEFAULT 0 CHECK (escluso IN (0, 1))",
    },
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, cols in _NUOVE_COLONNE.items():
        esistenti = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, ddl in cols.items():
            if name not in esistenti:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


@contextmanager
def immediate(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transazione `BEGIN IMMEDIATE`: prende subito il lock di scrittura."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")

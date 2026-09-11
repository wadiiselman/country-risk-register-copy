"""
Shared fixtures for tests that need a real database.

A temporary SQLite file built from db/schema.sql (+ db/seed.sql on request) -
the same two files that build the live database, so a test that passes here
is a statement about the real schema, not about a hand-written fixture that
has quietly drifted from it.

This kind of test was impractical against Supabase: it needed a network round
trip and a shared project that tests would have to write into. It is the main
thing the SQLite migration bought back, so it is worth using.
"""
import sqlite3
from pathlib import Path

import pytest

from backend.db import connect

DB_DIR = Path(__file__).resolve().parents[2] / "db"
SCHEMA_SQL = (DB_DIR / "schema.sql").read_text(encoding="utf-8")
SEED_SQL = (DB_DIR / "seed.sql").read_text(encoding="utf-8")


def _build(path: Path, seed: bool) -> sqlite3.Connection:
    conn = connect(str(path))
    conn.executescript(SCHEMA_SQL)
    if seed:
        conn.executescript(SEED_SQL)
    conn.commit()
    return conn


@pytest.fixture
def empty_db(tmp_path):
    """Schema only - no rows."""
    conn = _build(tmp_path / "empty.db", seed=False)
    yield conn
    conn.close()


@pytest.fixture
def seeded_db(tmp_path):
    """Schema + the real seed: every registered country, bands, weights, tiers."""
    conn = _build(tmp_path / "seeded.db", seed=True)
    yield conn
    conn.close()

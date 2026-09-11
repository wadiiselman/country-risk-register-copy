"""
SQLite connection layer.

Replaces psycopg2 + the Supabase client. Every caller in this repo already
went through get_db_connection() and raw SQL, so the swap is a driver and a
dialect, not a rewrite - but three details are load-bearing and are handled
here, once, rather than at each call site:

  1. FOREIGN KEYS. SQLite ignores every REFERENCES clause unless
     "PRAGMA foreign_keys = ON" is issued per connection. Postgres enforced
     them for free; without this pragma db/schema.sql's referential integrity
     is decoration.
  2. CURSORS AS CONTEXT MANAGERS. sqlite3.Cursor has no __enter__, and the
     codebase uses "with conn.cursor() as cur:" in a dozen places. _Cursor
     supplies it with psycopg2's semantics (the cursor is closed on exit).
     Note that "with sqlite3.Connection" means something entirely different
     from "with psycopg2 connection" - it commits - which is exactly why this
     module exposes the cursor form and not the connection form.
  3. DATE / DATETIME ADAPTERS. Python 3.12 deprecated the implicit ones, and
     they are removed in 3.14. Registered explicitly below, writing the ISO
     strings db/schema.sql's TEXT date columns expect.

Values come back as str for dates (SQLite has no date type), float for REAL,
and 0/1 for booleans - callers that need a real datetime.date parse it, and
the scoring engine already float()s everything it reads.
"""
import datetime
import sqlite3
from pathlib import Path
from typing import Any, Optional

from backend.config import settings

# Written as ISO-8601; UTC with an explicit Z for datetimes, matching the
# strftime default in db/schema.sql.
sqlite3.register_adapter(datetime.date, lambda d: d.isoformat())
sqlite3.register_adapter(
    datetime.datetime,
    lambda d: d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    if d.tzinfo
    else d.isoformat(sep="T", timespec="milliseconds") + "Z",
)


class _Cursor(sqlite3.Cursor):
    """A cursor usable as a context manager, closed on exit (psycopg2's behaviour)."""

    def __enter__(self) -> "_Cursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False


class _Connection(sqlite3.Connection):
    def cursor(self, factory=_Cursor) -> _Cursor:
        return super().cursor(factory)


def connect(db_path: Optional[str] = None) -> _Connection:
    """
    Open a connection with the pragmas this schema requires. Caller closes it.

    Connections are deliberately short-lived and NOT pooled or cached: a
    SQLite connection is a file handle, opened in microseconds, with no
    server-side pool to exhaust. (The Supabase free-tier pool is what made
    caching mandatory before; that constraint is gone.)
    """
    path = Path(db_path) if db_path else settings.database_path
    conn = sqlite3.connect(path, factory=_Connection)
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL lets the dashboard keep reading while an ingestion run writes;
    # busy_timeout makes a concurrent writer wait rather than raise
    # "database is locked" immediately.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def get_db_connection() -> _Connection:
    """
    Returns a new SQLite connection. Caller is responsible for closing it.
    """
    return connect()


def execute_query(query: str, params: tuple = None, fetch: bool = True) -> Optional[list[dict[str, Any]]]:
    """
    Utility helper to run SQL commands and return results as dictionaries.
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, params or ())
            if fetch:
                columns = [desc[0] for desc in cur.description] if cur.description else []
                results = [dict(zip(columns, row)) for row in cur.fetchall()]
                conn.commit()
                return results
            conn.commit()
            return None
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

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
    # Thirty seconds [2026-12-15]: the background refresh now writes while an
    # analyst works, so a save must wait its turn rather than be refused.
    conn.execute("PRAGMA busy_timeout = 30000")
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

# ---- Reading the latest observations many times over -----------------------
#
# v_latest_quantitative_observations ranks EVERY row in an append-only table -
# 356,000 of them and growing by a full set per ingestion run - before any
# filter in the calling query can apply. SQLite cannot push a predicate into a
# windowed CTE, so one narrow lookup costs the same full ranking as a whole
# scan: about 1.3 seconds each. Gathering the register's four dimensions makes
# eight such calls and the by-source comparison seventeen, which is where the
# dashboard's 55-second pauses came from.
#
# This materialises that view ONCE per connection into a TEMP table of the same
# name. A temp table shadows a main-schema view, so every existing query reads
# the materialised rows without being rewritten - the SQL, and the answers, are
# untouched (verified row for row).
#
# THE ONE RULE: never call this on a connection that also WRITES observations.
# The snapshot is taken at that moment and does not see later inserts, so an
# ingestion run reading its own writes back would read the world as it was
# before the run. Ingestion opens its own connections and never calls this.
_SNAPSHOT_VIEW = "v_latest_quantitative_observations"


def use_latest_snapshot(conn) -> bool:
    """Materialise the latest-observations view for this connection.

    Idempotent: the second call on the same connection does nothing. Returns
    True if it built the snapshot, False if one was already there.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM temp.sqlite_master WHERE type = 'table' "
                    "AND name = ?;", (_SNAPSHOT_VIEW,))
        if cur.fetchone():
            return False
        cur.execute(f"CREATE TEMP TABLE {_SNAPSHOT_VIEW} AS "
                    f"SELECT * FROM main.{_SNAPSHOT_VIEW};")
        # The two shapes every caller reads by: one indicator's series for every
        # market, and one market's whole record.
        cur.execute(f"CREATE INDEX temp.idx_snapshot_mapping ON {_SNAPSHOT_VIEW} "
                    f"(source_indicator_mapping_id, country_code, as_of_date);")
        cur.execute(f"CREATE INDEX temp.idx_snapshot_country ON {_SNAPSHOT_VIEW} "
                    f"(country_code, as_of_date);")
    return True


def drop_latest_snapshot(conn) -> None:
    """Forget the snapshot, so the next read sees the live view again."""
    with conn.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS temp.{_SNAPSHOT_VIEW};")

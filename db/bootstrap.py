"""
Create (or update) the SQLite database file from db/schema.sql + db/seed.sql.

Idempotent, and safe to re-run against a database that already holds real
work. It creates any table/view/index in schema.sql that the database does
not have yet and leaves existing ones untouched; seed.sql's ON CONFLICT
clauses distinguish configuration that should self-correct (countries,
weights, bands, tiers) from officer-entered-style rows that must never be
clobbered by a reseed (assessments, FX regimes, expropriation flags).

That additive step is what stands in for a migration chain. schema.sql is the
single source of truth for the shape of the database (SPEC.md, "Where the
schema lives"), so adding a table there and re-running this is the whole
procedure - no numbered migration files, and no rebuilding a database that
holds ingested data to pick up one new table.

Beyond creating missing objects it reconciles two kinds of drift, both
ADDITIVE and neither able to destroy a row:

  * A COLUMN in schema.sql that the table does not have is added with
    ALTER TABLE ADD COLUMN. SQLite itself refuses the unsafe forms (NOT NULL
    without a default, UNIQUE, PRIMARY KEY), and a refusal is reported rather
    than swallowed. Existing rows take the column's DEFAULT.
  * A VIEW whose definition no longer matches schema.sql is dropped and
    recreated. A view holds no rows, so this costs nothing.

Everything else is reported, not applied. A DROPPED or RETYPED column, a
changed constraint, or any change needing existing rows to be rewritten
needs a deliberate decision about those rows; doing it silently here would
be exactly the kind of invisible drift this project exists to prevent.

    python db/bootstrap.py                  # default path from DATABASE_PATH
    python db/bootstrap.py --path other.db
    python db/bootstrap.py --schema-only    # skip the seed
"""
import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import settings  # noqa: E402
from backend.db import connect  # noqa: E402

DB_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = DB_DIR / "schema.sql"
SEED_PATH = DB_DIR / "seed.sql"


# CREATE TABLE / CREATE VIEW / CREATE UNIQUE INDEX, capturing the object name.
_CREATE = re.compile(
    r"^\s*CREATE\s+(?:UNIQUE\s+)?(TABLE|VIEW|INDEX)\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"'`\[]?(\w+)",
    re.IGNORECASE,
)


def _code_of(statement: str) -> str:
    """The statement with leading blank and '--' comment lines removed.

    Needed because sqlite3.complete_statement counts a ';' inside a '--'
    comment as a terminator, which splits a commented CREATE into a
    comment-only fragment followed by one that *starts* with the rest of the
    comment. SQLite executes such a fragment happily; it is only matching the
    object name that needs the comments stripped first.
    """
    lines = statement.splitlines()
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith("--")):
        lines.pop(0)
    return "\n".join(lines)


def _statements(sql: str):
    """Split a script into complete SQL statements.

    Uses sqlite3.complete_statement rather than splitting on ';' so a
    semicolon inside a string literal cannot cut a statement in half.
    """
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                yield statement
            buffer = ""
    if buffer.strip():
        yield buffer.strip()


def apply_schema(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """Create every schema.sql object the database is missing.

    Returns (created, already_present) as "KIND name" labels. Existing
    objects are never dropped, altered or re-created.
    """
    existing = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master").fetchall()
    }
    created, present = [], []

    for statement in _statements(SCHEMA_PATH.read_text(encoding="utf-8")):
        match = _CREATE.match(_code_of(statement))
        if not match:
            # PRAGMA lines and bare comments. connect() already sets the
            # pragmas this schema needs, per connection, where they belong.
            continue
        kind, name = match.group(1).upper(), match.group(2)
        if name in existing:
            present.append(f"{kind} {name}")
            continue
        conn.execute(statement)
        created.append(f"{kind} {name}")

    return created, present


def _column_defs(statement: str) -> dict[str, str]:
    """Column name -> its definition line, for one CREATE TABLE statement.

    Relies on schema.sql writing one column per line, which it does. Lines
    that are comments, constraints (UNIQUE/CHECK/FOREIGN KEY/PRIMARY KEY) or
    the closing paren are skipped, so only real columns come back.
    """
    body = statement[statement.index("(") + 1:statement.rindex(")")]
    _NOT_A_COLUMN = ("unique", "check", "foreign", "primary", "constraint")
    defs = {}
    for line in body.splitlines():
        line = line.strip().rstrip(",").strip()
        if not line or line.startswith("--"):
            continue
        first = line.split()[0].strip('"[]`')
        if first.lower() in _NOT_A_COLUMN:
            continue
        defs[first] = line
    return defs


def reconcile_columns(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """Add columns schema.sql declares that the database's tables lack.

    Returns (added, reported). "reported" carries drift that is NOT applied:
    a column SQLite refused to add, or one present in the database but no
    longer in schema.sql (never dropped here - that would destroy data).
    """
    added, reported = [], []

    for statement in _statements(SCHEMA_PATH.read_text(encoding="utf-8")):
        code = _code_of(statement)
        match = _CREATE.match(code)
        if not match or match.group(1).upper() != "TABLE":
            continue
        table = match.group(2)

        live = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if not live:
            continue                      # table absent; apply_schema made it

        wanted = _column_defs(code)
        for name, definition in wanted.items():
            if name in live:
                continue
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")
                added.append(f"{table}.{name}")
            except sqlite3.OperationalError as exc:
                # NOT NULL without a default, UNIQUE, PRIMARY KEY: SQLite
                # cannot add these to a populated table. Say so; do not
                # rebuild the table behind the operator's back.
                reported.append(f"{table}.{name} NOT ADDED ({exc})")

        for orphan in live - set(wanted):
            reported.append(f"{table}.{orphan} present in database, absent from schema.sql")

    return added, reported


def _normalize(sql: str) -> str:
    """Collapse whitespace so a reformatted view is not read as a changed one."""
    return " ".join(sql.split())


def reconcile_views(conn: sqlite3.Connection) -> list[str]:
    """Recreate any view whose definition drifted from schema.sql.

    Safe unconditionally: a view stores no rows. Without this, adding a
    column to a table leaves every view still projecting the old column
    list, which is drift that reads as a working database.
    """
    rebuilt = []
    for statement in _statements(SCHEMA_PATH.read_text(encoding="utf-8")):
        code = _code_of(statement)
        match = _CREATE.match(code)
        if not match or match.group(1).upper() != "VIEW":
            continue
        name = match.group(2)

        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'view' AND name = ?", (name,)
        ).fetchone()
        if row is None:
            continue                      # view absent; apply_schema made it

        if _normalize(row[0]) != _normalize(code.rstrip().rstrip(";")):
            conn.execute(f"DROP VIEW {name}")
            conn.execute(code)
            rebuilt.append(name)

    return rebuilt


def bootstrap(db_path, seed: bool = True) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    fresh = not Path(db_path).exists()

    conn = connect(db_path)
    try:
        created, present = apply_schema(conn)
        if fresh:
            print(f"Created {len(created)} schema objects in {db_path} (new file).")
        elif created:
            print(f"Added {len(created)} missing schema object(s): {', '.join(created)}")
            print(f"({len(present)} already present, left untouched.)")
        else:
            print(f"Schema up to date in {db_path} ({len(present)} objects).")

        # Order matters: columns before views, since a view may project a
        # column the table has only just gained.
        added, reported = reconcile_columns(conn)
        if added:
            print(f"Added {len(added)} missing column(s): {', '.join(added)}")
        rebuilt = reconcile_views(conn)
        if rebuilt:
            print(f"Rebuilt {len(rebuilt)} drifted view(s): {', '.join(rebuilt)}")
        for note in reported:
            print(f"  NOT APPLIED: {note}")

        if seed:
            conn.executescript(SEED_PATH.read_text(encoding="utf-8"))
            print("Applied seed.sql.")

        conn.commit()

        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise SystemExit(f"Foreign key violations after bootstrap: {violations}")

        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("countries", "indicator_definitions", "methodology_indicator_configs",
                      "methodology_indicator_bands", "tier_thresholds", "analyst_assessments",
                      "fx_convertibility_regimes", "expropriation_flags",
                      "quantitative_observations", "composite_scores")
        }
        width = max(len(t) for t in counts)
        print("\nRow counts:")
        for table, n in counts.items():
            print(f"  {table.ljust(width)}  {n}")
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", default=None, help="SQLite file to create (default: DATABASE_PATH)")
    parser.add_argument("--schema-only", action="store_true", help="apply schema.sql but not seed.sql")
    args = parser.parse_args()

    bootstrap(args.path or settings.database_path, seed=not args.schema_only)

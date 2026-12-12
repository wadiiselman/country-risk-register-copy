"""Scoring configurations: stored, assigned, read back. The I/O side.

The arithmetic is backend/scoring/configured.py; the design and its rules are
docs/configuration_panel.md. What lives here:

  * the CATALOGUE of indicators an analyst may weight (seed: scoring_indicators);
  * CONFIGURATIONS - immutable named weight sets, so every score ever produced
    can name exactly what made it;
  * ASSIGNMENTS - which configuration scores which market from which date,
    append-only with undo by voiding, like every analyst entry. A NULL
    configuration is the DEFAULT (the Operating Reference formula), which is how
    "reset to default" is recorded - and undone.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, Iterable, List, Optional

from backend.scoring.configured import validate_weights

DEFAULT_NAME = "Operating Reference (default)"


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def catalogue(conn) -> List[Dict[str, Any]]:
    return _rows(conn, "SELECT * FROM scoring_indicators ORDER BY sort_order, score_key;")


def weights_of(conn, configuration_id: Optional[str]) -> Dict[str, int]:
    if configuration_id is None:
        return {}
    return {r["score_key"]: int(r["weight_bp"]) for r in _rows(
        conn, "SELECT score_key, weight_bp FROM scoring_configuration_weights "
              "WHERE configuration_id = ?;", (configuration_id,))}


def names(conn) -> Dict[Optional[str], str]:
    out: Dict[Optional[str], str] = {None: DEFAULT_NAME}
    for r in _rows(conn, "SELECT id, name FROM scoring_configurations;"):
        out[r["id"]] = r["name"]
    return out


def assignments_at(conn, day: datetime.date) -> Dict[str, Optional[str]]:
    """{iso: configuration id or None} in force on `day`.

    The newest non-voided assignment dated on or before the day; ties by
    creation time, then rowid. A market with none is on the default.
    """
    return {r["country_code"]: r["configuration_id"] for r in _rows(conn, """
        SELECT country_code, configuration_id FROM (
            SELECT country_code, configuration_id,
                   ROW_NUMBER() OVER (PARTITION BY country_code
                                      ORDER BY as_of_date DESC, created_at DESC,
                                               rowid DESC) AS rn
            FROM configuration_assignments
            WHERE voided_at IS NULL AND as_of_date <= ?)
        WHERE rn = 1;""", (day.isoformat(),))}


def create_configuration(conn, name: str, weights_bp: Dict[str, int], reason: str,
                         analyst_id: str) -> str:
    """Store a new, immutable configuration. Raises ValueError if it cannot score."""
    errors = validate_weights(weights_bp, catalogue(conn))
    if errors:
        raise ValueError(" ".join(errors))
    if not (reason or "").strip():
        raise ValueError("A reason is required.")
    cid = conn.execute(
        "INSERT INTO scoring_configurations (name, created_by, reason) VALUES (?, ?, ?) "
        "RETURNING id;", (name.strip() or "Custom configuration", analyst_id,
                          reason.strip())).fetchone()[0]
    for key, w in weights_bp.items():
        if int(w) > 0:
            conn.execute("INSERT INTO scoring_configuration_weights "
                         "(configuration_id, score_key, weight_bp) VALUES (?, ?, ?);",
                         (cid, key, int(w)))
    return cid


def assign(conn, isos: Iterable[str], configuration_id: Optional[str], reason: str,
           analyst_id: str, as_of: Optional[datetime.date] = None) -> int:
    """Put `isos` on a configuration (None = back to the default). Not committed:
    the caller commits it with whatever else belongs to the same decision."""
    if not (reason or "").strip():
        raise ValueError("A reason is required.")
    day = (as_of or datetime.date.today()).isoformat()
    n = 0
    for iso in isos:
        conn.execute("INSERT INTO configuration_assignments "
                     "(country_code, configuration_id, as_of_date, created_by, reason) "
                     "VALUES (?, ?, ?, ?, ?);",
                     (iso, configuration_id, day, analyst_id, reason.strip()))
        n += 1
    return n

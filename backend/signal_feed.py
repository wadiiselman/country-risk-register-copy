"""Build one market's signals from what the register holds.

The detection is in backend/signals.py and is pure; this is the I/O around it:
read the seeded rules, read each indicator's series, read its band table, and
say which source and which ingestion run the newest value arrived on - because
the question is "what changed in the data we just pulled", and an alert that
cannot say when its value landed cannot answer it.

Agency rating actions are handled separately from the quantitative series. They
are events, not a series: an upgrade or a downgrade IS the signal, and the
notch scale in sovereign_rating_scale is what says which it was.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from backend.signals import GREEN, RED, describe, is_current, signal_for

__all__ = ["NEW_WITHIN_DAYS", "load_rules", "signals_for", "summary"]

# A value counts as NEW - "this arrived in the latest extraction" - when it was
# retrieved within this many days. It is deliberately generous: an analyst
# coming back on Monday should still see what Friday's run brought.
NEW_WITHIN_DAYS = 7


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def load_rules(conn) -> Dict[str, Dict[str, Any]]:
    """{indicator_code: rule} from the seed."""
    return {r["indicator_code"]: r
            for r in _rows(conn, "SELECT * FROM signal_rules;")}


def _bands(conn, indicator_code: str) -> List[Dict[str, Any]]:
    return _rows(conn, """
        SELECT b.lower_bound, b.upper_bound, b.input_value_exact, b.score
        FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
        WHERE c.indicator_code = ?;""", (indicator_code,))


def _series(conn, iso: str) -> Dict[str, List[Dict[str, Any]]]:
    """Every measured observation for one market, by indicator, oldest first.

    MEASURED only: a projection is not something that happened, and an alert
    saying reserves fell next year would be noise of the worst kind.
    """
    out: Dict[str, List[Dict[str, Any]]] = {}
    for row in _rows(conn, """
            SELECT sim.indicator_code, sim.source_code, qo.as_of_date, qo.value,
                   qo.retrieved_at
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
            WHERE qo.country_code = ? AND qo.is_forecast = 0
            ORDER BY sim.indicator_code, qo.as_of_date;""", (iso,)):
        out.setdefault(row["indicator_code"], []).append(row)
    # An indicator with two sources is two series; the one with the newest
    # value is the one on screen, and splicing them would invent a move at the
    # join - the same defect the FX series guards against.
    for code, rows in list(out.items()):
        by_source: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            by_source.setdefault(row["source_code"], []).append(row)
        if len(by_source) > 1:
            out[code] = max(by_source.values(),
                            key=lambda rs: str(rs[-1]["as_of_date"]))
    return out


def _assessments(conn, iso: str) -> Dict[str, List[Dict[str, Any]]]:
    """Analyst-entered values, which move the same way source values do."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for row in _rows(conn, """
            SELECT indicator_code, as_of_date, value, created_at AS retrieved_at
            FROM analyst_assessments
            WHERE country_code = ? AND voided_at IS NULL
            ORDER BY indicator_code, as_of_date;""", (iso,)):
        out.setdefault(row["indicator_code"], []).append(row)
    return out


def _category_points(rows: List[Dict[str, Any]],
                     bands: List[Dict[str, Any]]) -> List[tuple]:
    """Categorical values (Low / Moderate / High) as their band scores.

    Compared through the score the register gives each class, so "moved to a
    worse class" is arithmetic rather than a second ordering to maintain.
    """
    lookup = {str(b["input_value_exact"]).strip().lower(): b["score"]
              for b in bands if b.get("input_value_exact") is not None}
    points = []
    for row in rows:
        score = lookup.get(str(row["value"]).strip().lower())
        if score is not None:
            points.append((row["as_of_date"], score, row))
    return points


def _rating_signals(conn, iso: str, as_of: datetime.date,
                    window_days: int = 400) -> List[Dict[str, Any]]:
    """Upgrades and downgrades, per agency, from the action history."""
    scale = {(r["agency_scale"], r["rating"]): r["notch"]
             for r in _rows(conn, "SELECT agency_scale, rating, notch FROM "
                                  "sovereign_rating_scale;")}

    def notch(agency: str, rating: str) -> Optional[int]:
        return (scale.get((agency, rating))
                or scale.get(("S&P", rating)))       # Fitch shares S&P's scale

    actions: Dict[str, List[Dict[str, Any]]] = {}
    # The action carries no retrieval time of its own; the run that brought it
    # does, which is what "arrived in the latest extraction" means here.
    for row in _rows(conn, """
            SELECT sro.agency, sro.rating, sro.outlook, sro.as_of_date,
                   ir.retrieved_at
            FROM sovereign_rating_observations sro
            LEFT JOIN ingestion_runs ir ON ir.id = sro.ingestion_run_id
            WHERE sro.country_code = ? ORDER BY sro.agency, sro.as_of_date;""", (iso,)):
        actions.setdefault(row["agency"], []).append(row)

    out = []
    floor = as_of - datetime.timedelta(days=window_days)
    for agency, rows in actions.items():
        graded = [r for r in rows if notch(agency, r["rating"]) is not None]
        if len(graded) < 2:
            continue
        latest, previous = graded[-1], graded[-2]
        if datetime.date.fromisoformat(str(latest["as_of_date"])[:10]) < floor:
            continue                       # not a present-tense event
        now, before = notch(agency, latest["rating"]), notch(agency, previous["rating"])
        if now == before:
            continue
        out.append({
            "indicator_code": "SOVEREIGN_RATING_ACTION",
            "name": f"{agency} rating action",
            "verdict": GREEN if now > before else RED,
            "headline": (f"{previous['rating']} → {latest['rating']}"
                         f" ({'upgrade' if now > before else 'downgrade'}"
                         f", {abs(now - before)} notch"
                         f"{'es' if abs(now - before) > 1 else ''})"),
            "latest_date": str(latest["as_of_date"])[:10],
            "previous_date": str(previous["as_of_date"])[:10],
            "retrieved_at": latest.get("retrieved_at"),
            "role": "scored",
            "source": agency,
            "note": "The weakest current agency rating is what dimension I is "
                    "scored on, so an action by any agency can move the composite.",
        })
    return out


def signals_for(conn, iso: str, as_of: Optional[datetime.date] = None,
                ) -> List[Dict[str, Any]]:
    """Every signal for one market, worst news first.

    Red before green, scored before context, biggest move first inside that -
    the order an analyst reads in.
    """
    as_of = as_of or datetime.date.today()
    rules = load_rules(conn)
    names = {r["code"]: r["name"] for r in
             _rows(conn, "SELECT code, name FROM indicator_definitions;")}
    series = _series(conn, iso)
    entries = _assessments(conn, iso)

    out: List[Dict[str, Any]] = []
    for code, rule in rules.items():
        rows = series.get(code) or entries.get(code) or []
        if len(rows) < 2:
            continue
        # Which band table decides a band change: the indicator's own unless
        # the rule names another, as the three WGI scores do - they share one
        # governance table so that governance is banded the same way wherever
        # the register reads it.
        band_code = rule.get("band_indicator") or code
        bands = (_bands(conn, band_code)
                 if rule["watch_bands"] or rule["measure"] == "CATEGORY" else [])
        if rule["measure"] == "CATEGORY":
            graded = _category_points(rows, _bands(conn, band_code))
            points = [(d, v) for d, v, _ in graded]
            rows = [r for _, _, r in graded]
            bands = []
        else:
            points = [(r["as_of_date"], r["value"]) for r in rows]
        signal = signal_for(rule, points, bands)
        if signal is None:
            continue
        # Present tense only: a series that stopped publishing years ago has a
        # "move" between its last two points forever, and it is not news.
        if not is_current(signal["latest_date"], as_of, int(rule["window_days"]),
                          int(rule["tolerance_days"])):
            continue
        latest_row = rows[-1]
        unit = "" if rule["measure"] == "PCT" else ""
        signal.update({
            "name": names.get(code, code),
            "headline": describe(signal, unit),
            "source": latest_row.get("source_code", "Analyst entry"),
            "retrieved_at": latest_row.get("retrieved_at"),
        })
        out.append(signal)

    out.extend(_rating_signals(conn, iso, as_of))

    for signal in out:
        retrieved = str(signal.get("retrieved_at") or "")[:10]
        signal["new"] = bool(retrieved) and (
            as_of - datetime.date.fromisoformat(retrieved)).days <= NEW_WITHIN_DAYS

    def order(signal: Dict[str, Any]):
        return (0 if signal["verdict"] == RED else 1,
                0 if signal.get("role") == "scored" else 1,
                -abs(signal.get("change") or 0))

    return sorted(out, key=order)


def summary(signals: List[Dict[str, Any]]) -> Dict[str, int]:
    """Counts the page's header strip reads."""
    return {
        "red": sum(1 for s in signals if s["verdict"] == RED),
        "green": sum(1 for s in signals if s["verdict"] == GREEN),
        "scored": sum(1 for s in signals if s.get("role") == "scored"),
        "new": sum(1 for s in signals if s.get("new")),
    }

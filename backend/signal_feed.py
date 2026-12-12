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
from backend.severity import (
    CRITICAL, ORDER as SEVERITY_ORDER, currency_crash, group_by_concept, indicator_tier,
    past_changes, rating_tier,
)

__all__ = ["NEW_WITHIN_DAYS", "load_rules", "signals_all", "signals_for", "summary"]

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
                   qo.retrieved_at, qo.source_indicator_mapping_id AS mapping_id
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
                    window_days: int = 400,
                    params: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
    """Upgrades and downgrades, per agency, from the action history."""
    scale = {(r["agency_scale"], r["rating"]): r["notch"]
             for r in _rows(conn, "SELECT agency_scale, rating, notch FROM "
                                  "sovereign_rating_scale;")}

    def notch(agency: str, rating: str) -> Optional[int]:
        return (scale.get((agency, rating))
                or scale.get(("S&P", rating)))       # Fitch shares S&P's scale

    actions: Dict[str, List[Dict[str, Any]]] = {}
    # The action carries no retrieval time of its own; the FIRST run that
    # brought it does - "arrived in the latest extraction" means first seen,
    # not re-read. One row per (agency, date, rating): every run, and every
    # source, stores the same action again, and two copies of one action as
    # the last two rows would compare it with itself and miss a real move.
    for row in _rows(conn, """
            SELECT sro.agency, sro.rating, sro.as_of_date,
                   MAX(sro.outlook) AS outlook, MIN(ir.retrieved_at) AS retrieved_at
            FROM sovereign_rating_observations sro
            LEFT JOIN ingestion_runs ir ON ir.id = sro.ingestion_run_id
            WHERE sro.country_code = ?
            GROUP BY sro.agency, sro.as_of_date, sro.rating
            ORDER BY sro.agency, sro.as_of_date;""", (iso,)):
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
        tier, tier_reasons = rating_tier(before, now, params or {})
        out.append({
            "severity": tier,
            "severity_reasons": tier_reasons,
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


def _params(conn) -> Dict[str, float]:
    """The seeded severity thresholds (methodology_parameters, newest version)."""
    out: Dict[str, float] = {}
    for r in _rows(conn, "SELECT name, value FROM methodology_parameters "
                         "ORDER BY methodology_version;"):
        out[r["name"]] = r["value"]
    return out


def _wgi_significance(conn, iso: str) -> Dict[str, Optional[str]]:
    from backend.governance import dimensions, wgi_rows
    return {d["code"]: d["significance"] for d in dimensions(wgi_rows(conn, iso))}


def _first_seen(conn, iso: str, row: Dict[str, Any]) -> Optional[str]:
    """When this exact value (same series, date and figure) was FIRST retrieved."""
    if not row.get("mapping_id"):
        return row.get("retrieved_at")
    found = _rows(conn, """
        SELECT MIN(ir.retrieved_at) AS t
        FROM quantitative_observations q
        JOIN ingestion_runs ir ON ir.id = q.ingestion_run_id
        WHERE q.source_indicator_mapping_id = ? AND q.country_code = ?
          AND q.as_of_date = ? AND q.value = ?;""",
        (row["mapping_id"], iso, row["as_of_date"], row["value"]))
    return (found[0]["t"] if found and found[0]["t"] else row.get("retrieved_at"))


def _month_ends(rows: List[Dict[str, Any]]) -> List[tuple]:
    """The last observation of each calendar month."""
    last: Dict[str, tuple] = {}
    for r in rows:
        last[str(r["as_of_date"])[:7]] = (r["as_of_date"], r["value"])
    return [last[k] for k in sorted(last)]


def signals_for(conn, iso: str, as_of: Optional[datetime.date] = None,
                params: Optional[Dict[str, float]] = None,
                ) -> List[Dict[str, Any]]:
    """Every signal for one market, most serious first.

    Each carries `severity` (CRITICAL / MATERIAL / MINOR, backend/severity.py)
    and the reasons for it. Critical before Material before Minor, red before
    green inside a tier, scored before context, biggest move first - the order
    an analyst reads in.
    """
    as_of = as_of or datetime.date.today()
    params = params if params is not None else _params(conn)
    rules = load_rules(conn)
    names = {r["code"]: r["name"] for r in
             _rows(conn, "SELECT code, name FROM indicator_definitions;")}
    series = _series(conn, iso)
    entries = _assessments(conn, iso)
    wgi: Optional[Dict[str, Optional[str]]] = None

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
        if rule.get("significance_test") == "WGI_INTERVAL" and wgi is None:
            wgi = _wgi_significance(conn, iso)
        tier, tier_reasons, z = indicator_tier(
            signal, rule,
            past_changes(points, int(rule["window_days"]), int(rule["tolerance_days"]),
                         rule["measure"]),
            params, (wgi or {}).get(code))
        signal.update({
            "name": names.get(code, code),
            "headline": describe(signal, unit),
            "source": latest_row.get("source_code", "Analyst entry"),
            "retrieved_at": latest_row.get("retrieved_at"),
            "severity": tier,
            "severity_reasons": tier_reasons,
            "robust_z": z,
            "first_seen": _first_seen(conn, iso, latest_row),
        })
        out.append(signal)

    out.extend(_rating_signals(conn, iso, as_of, params=params))

    # A currency crash (Frankel & Rose) on the month-end rate: not a threshold
    # on one window's move but a definition over two years, so it is its own
    # signal, always Critical, and only while the series is current.
    fx = series.get("FX_RATE_USD") or []
    if fx and is_current(fx[-1]["as_of_date"], as_of, 31, 31):
        crash = currency_crash(_month_ends(fx), params)
        if crash:
            out.append({
                "indicator_code": "FX_CURRENCY_CRASH",
                "name": "Currency crash (Frankel & Rose definition)",
                "verdict": RED,
                "severity": CRITICAL,
                "severity_reasons": [
                    f"{crash['depreciation_pct']:.0f}% depreciation against the USD over "
                    f"twelve months, {crash['depreciation_pct'] - crash['previous_pct']:.0f} "
                    f"points faster than the twelve months before"],
                "headline": f"{crash['previous_pct']:+.0f}% → "
                            f"{crash['depreciation_pct']:+.0f}% a year, "
                            f"{crash['from']} → {crash['to']}",
                "latest_date": crash["to"], "previous_date": crash["from"],
                "retrieved_at": fx[-1].get("retrieved_at"),
                "source": fx[-1].get("source_code"),
                "role": "scored",
                "note": "Depreciation feeds the currency score of dimension J.",
            })

    for signal in out:
        # FIRST seen, not last read: every refresh re-reads every value, so the
        # latest retrieval made every alert "new" after any refresh.
        first = signal.get("first_seen") or signal.get("retrieved_at")
        retrieved = str(first or "")[:10]
        signal["new"] = bool(retrieved) and (
            as_of - datetime.date.fromisoformat(retrieved)).days <= NEW_WITHIN_DAYS

    # One row per concept per market (signal_rules.concept): the scored figure
    # leads, other sources of the same idea are listed under it.
    out = group_by_concept(out, {code: r.get("concept") for code, r in rules.items()})

    def order(signal: Dict[str, Any]):
        return (SEVERITY_ORDER.get(signal.get("severity"), 9),
                0 if signal["verdict"] == RED else 1,
                0 if signal.get("role") == "scored" else 1,
                -abs(signal.get("change") or 0))

    return sorted(out, key=order)


def signals_all(conn, as_of: Optional[datetime.date] = None,
                isos: Optional[List[str]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """{iso: signals} for every market, in one pass.

    Reads the latest-observations snapshot once (backend/db.py) - this connection
    must not also write observations.
    """
    from backend.db import use_latest_snapshot
    use_latest_snapshot(conn)
    params = _params(conn)
    isos = isos or [r["iso_code"] for r in _rows(
        conn, "SELECT iso_code FROM countries ORDER BY name;")]
    return {iso: signals_for(conn, iso, as_of, params) for iso in isos}


def summary(signals: List[Dict[str, Any]]) -> Dict[str, int]:
    """Counts the page's header strip reads."""
    return {
        "critical": sum(1 for s in signals if s.get("severity") == CRITICAL),
        "red": sum(1 for s in signals if s["verdict"] == RED),
        "green": sum(1 for s in signals if s["verdict"] == GREEN),
        "scored": sum(1 for s in signals if s.get("role") == "scored"),
        "new": sum(1 for s in signals if s.get("new")),
    }

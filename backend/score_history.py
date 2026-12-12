"""The register's quarterly history: compute a quarter, store it, read it back.

The observations are append-only and carry as-of dates, so the score at a past
quarter-end is not a matter of memory: it is the same calculation run against
the data that had been published by then. `gather_all(conn, as_of)` does that
reconstruction for every input it reads from observations - ratings, reserve
cover, depreciation, governance.

TWO INPUTS CARRY NO HISTORY OF THEIR OWN, and this is the one assumption here:
the convertibility assessment (one judgement, dated when it was made) and the
expropriation flag (an assertion about a 25-year window). Rebuilt honestly they
are absent at every past date, which would leave every market with no composite
before the assessment was imported and therefore no history at all. They are
instead HELD at their current value [user: "for the expropriation and
repatriation use the same data"], which is neutral for a comparison between
quarters - the composite is a mean, so a constant shifts every quarter by the
same amount and the DIFFERENCE between them is untouched - and each stored row
records that it was done.

A CLOSED QUARTER IS NEVER RECOMPUTED. Only the quarter running now is rewritten,
by whatever calculation happens last inside it.

I/O only. The arithmetic is backend/scoring/operating_reference.py and the
quarter maths is backend/scoring/quarter_history.py.
"""
from __future__ import annotations

import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

from backend.operating_reference_inputs import gather_all
from backend.scoring.operating_reference import composite
from backend.scoring.quarter_history import (
    QUARTERS,
    quarter_key,
    quarter_label,
    recent_quarters,
    trend_from_history,
)
from backend.scoring.trend import appetite_tier
from backend.scoring.configured import indicator_scores

__all__ = ["CARRIED", "CARRIED_WORDS", "COLUMNS", "all_points", "carried_note",
           "ensure_history", "read_market", "read_points", "read_quarter",
           "record_quarter", "stored_quarters", "trend_for_all"]

# What is held at today's value when rebuilding a past quarter, recorded on
# every stored row so the caveat travels with the number.
CARRIED = "K,flag"

# Stored column -> how to read it out of one gathered record. Kept as data so
# the History page can render every column without naming any of them twice.
COLUMNS: List[Tuple[str, str]] = [
    ("composite", "Composite"),
    ("i_score", "Sovereign"),
    ("j_score", "External & currency"),
    ("k_score", "Convertibility & transfer"),
    ("l_score", "Regulatory"),
    ("rating", "Rating"),
    ("rating_score", "Rating score"),
    ("rating_basis", "Rating basis"),
    ("political_stability", "Political stability"),
    ("reserves_months", "Reserve cover (months)"),
    ("reserves_score", "Reserve cover score"),
    ("reserves_source", "Reserve cover source"),
    ("reserves_status", "Reserve cover basis"),
    ("depreciation_3m", "Worst 3m depreciation %"),
    ("depreciation_36m", "Cumulative 36m depreciation %"),
    ("currency_score", "Currency score"),
    ("regulatory_quality", "Regulatory quality"),
    ("rule_of_law", "Rule of law"),
    ("expropriation_flag", "Expropriation flag"),
    ("flag_validity", "Flag validity"),
    ("k_source", "Convertibility source"),
]


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def _snapshot(iso: str, quarter: Dict[str, Any], version: str,
              then: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """One stored row: the score, and the inputs it was built from."""
    c = then.get("components") or {}
    current_components = current.get("components") or {}
    rating = c.get("rating") or {}
    reserves = c.get("reserves") or {}
    if then.get("configuration") is not None:
        # A custom configuration's composite, as the gatherer computed it for
        # that day (docs/configuration_panel.md). Its K is the day's own.
        result = then["composite"]
    else:
        result = composite(then.get("I"), then.get("J"), current.get("K"),
                           then.get("L"),
                           flag_validity=current_components.get("flag_validity"))
    # Every indicator's band score, so this quarter can be re-scored under a
    # configuration assigned later - with K carried at today's value, exactly
    # as the default composite above carries it.
    scores = indicator_scores(then)
    scores["repatriation"] = indicator_scores(current)["repatriation"]
    inputs = json.dumps({"scores": scores,
                         "flag_validity": current_components.get("flag_validity")})
    return {
        "country_code": iso,
        "quarter": quarter["key"],
        "quarter_end": quarter["end"].isoformat(),
        "methodology_version": version,
        "as_of_date": quarter["as_of"].isoformat(),
        "composite": result["value"],
        "uncapped": result["uncapped"],
        "capped": int(bool(result["capped"])),
        "missing": ",".join(result["missing"]) or None,
        "i_score": then.get("I"),
        "j_score": then.get("J"),
        "k_score": current.get("K"),
        "l_score": then.get("L"),
        "rating": rating.get("value"),
        "rating_score": rating.get("score"),
        "rating_basis": rating.get("basis"),
        "political_stability": (c.get("political_stability") or {}).get("value"),
        "reserves_months": reserves.get("value"),
        "reserves_score": reserves.get("score"),
        "reserves_source": reserves.get("source"),
        "reserves_status": reserves.get("status"),
        "depreciation_3m": (c.get("depreciation") or {}).get("value"),
        "depreciation_36m": (c.get("depreciation_36m") or {}).get("value"),
        "currency_score": c.get("currency"),
        "regulatory_quality": (c.get("regulatory_quality") or {}).get("value"),
        "rule_of_law": (c.get("rule_of_law") or {}).get("value"),
        "expropriation_flag": (None if current_components.get("flag") is None
                               else int(bool(current_components.get("flag")))),
        "flag_validity": current_components.get("flag_validity"),
        "k_source": current_components.get("k_source"),
        "carried": CARRIED,
        "inputs": inputs,
    }


def _write(conn, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    names = list(rows[0])
    updates = ", ".join(f"{n} = excluded.{n}" for n in names
                        if n not in ("country_code", "quarter",
                                     "methodology_version"))
    sql = (f"INSERT INTO quarterly_scores ({', '.join(names)}) "
           f"VALUES ({', '.join('?' for _ in names)}) "
           f"ON CONFLICT (country_code, quarter, methodology_version) DO UPDATE SET "
           f"{updates}, calculated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now');")
    with conn.cursor() as cur:
        cur.executemany(sql, [tuple(r[n] for n in names) for r in rows])
    conn.commit()


def stored_quarters(conn, version: str) -> List[str]:
    """Every quarter key held, newest first."""
    return [r["quarter"] for r in _rows(
        conn, "SELECT DISTINCT quarter FROM quarterly_scores "
              "WHERE methodology_version = ? ORDER BY quarter DESC;", (version,))]


def record_quarter(conn, version: str, gathered: Dict[str, Dict[str, Any]],
                   today: Optional[datetime.date] = None) -> str:
    """Write the CURRENT quarter from a calculation just performed.

    The last calculation inside a quarter is the one that stands [user], so this
    overwrites that quarter's rows and leaves every closed quarter alone.
    """
    today = today or datetime.date.today()
    quarter = recent_quarters(today, 1)[0]
    _write(conn, [_snapshot(iso, quarter, version, record, record)
                  for iso, record in gathered.items()])
    return quarter["key"]


def ensure_history(conn, version: str, today: Optional[datetime.date] = None,
                   quarters: int = QUARTERS, rebuild: bool = False) -> List[str]:
    """Compute and store the recent quarters, by default only the missing ones.

    Returns the quarter keys it computed - empty when everything was already
    stored, which is the usual case.

    `rebuild=True` recomputes every quarter in the window, and INGESTION MUST
    ASK FOR IT [2026-09-28]. A closed quarter is normally left alone because the
    observations behind it are append-only and dated, so recomputing would give
    the same number. That stops being true when a source starts publishing a
    FINER SERIES and backfills it: Oxford's move from annual to quarterly added
    points dated 2025-12, 2026-03 and 2026-06 that the register did not hold
    when those quarters were first computed, and seven to eight markets' scores
    for those quarters changed as a result. The history is a reconstruction from
    dated data, so when the dated data for a past quarter improves, the
    reconstruction has to follow it.
    """
    today = today or datetime.date.today()
    wanted = recent_quarters(today, quarters)
    held = set(stored_quarters(conn, version))
    missing = wanted if rebuild else [q for q in wanted if q["key"] not in held]
    if not missing:
        return []

    # The current gather supplies the two carried inputs, and is the whole
    # calculation for the quarter running now.
    now = gather_all(conn, today)
    for quarter in missing:
        past = now if quarter["current"] else gather_all(conn, quarter["as_of"])
        _write(conn, [_snapshot(iso, quarter, version, record,
                                now.get(iso) or {})
                      for iso, record in past.items()])
    return [q["key"] for q in missing]


def read_quarter(conn, version: str, quarter: str) -> List[Dict[str, Any]]:
    """Every market's stored row for one quarter, with the country name."""
    return _rows(conn, """
        SELECT c.name AS country, q.* FROM quarterly_scores q
        JOIN countries c ON c.iso_code = q.country_code
        WHERE q.methodology_version = ? AND q.quarter = ?
        ORDER BY c.name;""", (version, quarter))


def read_points(conn, version: str, today: Optional[datetime.date] = None,
                quarters: int = QUARTERS,
                ) -> Dict[str, List[Tuple[str, Optional[float]]]]:
    """{iso: [(quarter label, composite), ...]} oldest first, for the window."""
    today = today or datetime.date.today()
    order = {q["key"]: (n, q["label"])
             for n, q in enumerate(recent_quarters(today, quarters))}
    out: Dict[str, List[Tuple[int, str, Optional[float]]]] = {}
    for row in _rows(conn, "SELECT country_code, quarter, composite FROM "
                           "quarterly_scores WHERE methodology_version = ?;",
                     (version,)):
        if row["quarter"] in order:
            rank, label = order[row["quarter"]]
            out.setdefault(row["country_code"], []).append(
                (rank, label, row["composite"]))
    return {iso: [(label, value) for _rank, label, value in sorted(points)]
            for iso, points in out.items()}


def _restated_points(conn, version: str, gathered: Dict[str, Dict[str, Any]],
                     today: Optional[datetime.date], quarters: int,
                     ) -> Dict[str, List[Tuple[str, Optional[float]]]]:
    """{iso: points} re-scored under each custom market's current configuration.

    Only markets on a custom configuration; the stored rows are read, never
    rewritten - they record what the register said at the time.
    """
    custom = {iso: r["configuration"] for iso, r in gathered.items()
              if r.get("configuration") is not None}
    if not custom:
        return {}
    from backend.configurations import weights_of
    from backend.scoring.configured import weighted_composite
    min_cov = _rows(conn, "SELECT value FROM methodology_parameters "
                          "WHERE name = 'CONFIG_MIN_COVERAGE' "
                          "ORDER BY methodology_version DESC LIMIT 1;")
    min_cov = float(min_cov[0]["value"]) if min_cov else 0.8
    today = today or datetime.date.today()
    order = {q["key"]: (n, q["label"])
             for n, q in enumerate(recent_quarters(today, quarters))}
    weights = {cid: weights_of(conn, cid) for cid in set(custom.values())}
    out: Dict[str, List[Tuple[int, str, Optional[float]]]] = {}
    for row in _rows(conn, "SELECT country_code, quarter, inputs FROM quarterly_scores "
                           "WHERE methodology_version = ?;", (version,)):
        iso = row["country_code"]
        if iso not in custom or row["quarter"] not in order:
            continue
        try:
            held = json.loads(row["inputs"]) if row["inputs"] else None
        except ValueError:
            held = None
        value = None
        if held:
            value = weighted_composite(held.get("scores") or {}, weights[custom[iso]],
                                       min_cov, held.get("flag_validity"))["value"]
        rank, label = order[row["quarter"]]
        out.setdefault(iso, []).append((rank, label, value))
    return {iso: [(label, value) for _r, label, value in sorted(points)]
            for iso, points in out.items()}


def trend_for_all(conn, version: str, gathered: Dict[str, Dict[str, Any]],
                  today: Optional[datetime.date] = None,
                  quarters: int = QUARTERS) -> Dict[str, Dict[str, Any]]:
    """{iso: {points, trend, from, to, change, compared_with, appetite_tier}}.

    The last point is the CURRENT quarter as stored. `gathered` supplies the
    composite on screen, which is the same calculation the current quarter's row
    was written from - so the card and the header cannot disagree about today.
    """
    stored = read_points(conn, version, today, quarters)
    restated = _restated_points(conn, version, gathered, today, quarters)
    # The appetite tier reads the trend, so it is recomputed here from the same
    # verdict. Left to the gatherer it would still answer from the retired
    # three-marker trend, and the register would carry two different answers to
    # "is this market deteriorating?".
    tiers = _rows(conn, "SELECT tier_name, sort_order, max_composite, requires_trend "
                        "FROM appetite_tiers WHERE methodology_version = ?;", (version,))
    out: Dict[str, Dict[str, Any]] = {}
    for iso, record in gathered.items():
        composite_now = (record.get("composite") or {}).get("value")
        # A market on a custom configuration is compared with its own past
        # quarters RE-SCORED under that configuration - never a custom
        # latest quarter against default history (a fake trend).
        points = list(restated.get(iso) or stored.get(iso, []))
        if points:
            # The current quarter's row is rewritten by every calculation; the
            # screen's own number is the newest of them.
            points[-1] = (points[-1][0], composite_now)
        verdict = dict(trend_from_history(points))
        verdict["points"] = points
        verdict["appetite_tier"] = appetite_tier(composite_now, verdict["trend"],
                                                 tiers)
        out[iso] = verdict
    return out

# What a carried code means, for the note the pages print. The note is BUILT
# from the rows on screen rather than typed, so if a future revision stops
# carrying the flag - or starts carrying something else - the sentence changes
# with the data instead of going quietly out of date.
CARRIED_WORDS = {"K": "the convertibility assessment",
                 "flag": "the expropriation flag"}


def read_market(conn, version: str, iso: str) -> List[Dict[str, Any]]:
    """EVERY quarter stored for one market, oldest first.

    Not the trend's four-quarter window: the chart shows the whole history the
    register holds, which grows by one quarter every three months.
    """
    return _rows(conn, "SELECT * FROM quarterly_scores WHERE methodology_version = ? "
                       "AND country_code = ? ORDER BY quarter;", (version, iso))


def carried_note(rows: List[Dict[str, Any]]) -> str:
    """One sentence naming what was held constant, read from the rows.

    Empty where nothing was carried, so the sentence never claims an assumption
    the stored history did not make.
    """
    codes = []
    for row in rows or []:
        for code in str(row.get("carried") or "").split(","):
            code = code.strip()
            if code and code not in codes:
                codes.append(code)
    if not codes:
        return ""
    names = [CARRIED_WORDS.get(code, code) for code in codes]
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    verb = "is" if len(names) == 1 else "are"
    return (f"In every quarter {listed} {verb} held at the current value: "
            f"{'it has' if len(names) == 1 else 'they have'} no quarterly history "
            f"of {'its' if len(names) == 1 else 'their'} own, and a constant shifts "
            f"every quarter equally, leaving the comparison between them untouched.")

def all_points(conn, version: str) -> Dict[str, List[Tuple[str, Optional[float]]]]:
    """{iso: [(quarter label, composite), ...]} for EVERY quarter stored.

    The trend reads a four-quarter window; the History page reads this, because
    "what has this register scored since it started" is a different question
    from "which way is it going now", and the answer to the first one only ever
    grows.
    """
    out: Dict[str, List[Tuple[str, str, Optional[float]]]] = {}
    for row in _rows(conn, "SELECT country_code, quarter, quarter_end, composite "
                           "FROM quarterly_scores WHERE methodology_version = ? "
                           "ORDER BY quarter;", (version,)):
        label = quarter_label(datetime.date.fromisoformat(row["quarter_end"]))
        out.setdefault(row["country_code"], []).append(
            (row["quarter"], label, row["composite"]))
    return {iso: [(label, value) for _key, label, value in sorted(points)]
            for iso, points in out.items()}

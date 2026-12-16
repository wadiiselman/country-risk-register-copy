"""Every market's scores at every recalculation, and what to compare them with.

[user, 2026-12-12] The Signals page answers "after the refresh, what got worse
and what got better?" That needs the PREVIOUS calculation's dimension scores,
which nothing kept: quarterly_scores overwrites the current quarter and
composite_scores holds only the composite. `record_snapshot` appends one row
per market per calculation (score_snapshots, append-only) and is called
wherever composites are recalculated - the refresh button and run_setup.

Comparison points:
  * the previous calculation (the default);
  * the end of a closed quarter, from quarterly_scores - available at once,
    without waiting for two refreshes. A quarterly row carries no appetite
    tier, so a tier change is not judged against a quarter.

backend/severity.py does the judging; this is the I/O around it.
"""
from __future__ import annotations

import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

from backend.score_history import _snapshot, trend_for_all
from backend.scoring.configured import indicator_scores, weighted_composite
from backend.scoring.quarter_history import recent_quarters

DEFAULT_CONFIGURATION = "operating-reference"
SNAPSHOT_FIELDS = (
    "composite", "i_score", "j_score", "k_score", "l_score", "rating", "rating_score",
    "political_stability", "reserves_months", "reserves_score", "reserves_source",
    "depreciation_3m", "depreciation_36m", "currency_score", "regulatory_quality",
    "rule_of_law", "expropriation_flag", "flag_validity", "k_source")


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def band_for(conn, version: str, composite: Optional[float]) -> Optional[str]:
    """The composite's band name, from tier_thresholds - the page's own lookup."""
    if composite is None:
        return None
    for t in _rows(conn, "SELECT tier_name, lower_bound, upper_bound FROM tier_thresholds "
                         "WHERE methodology_version = ?;", (version,)):
        if t["lower_bound"] <= composite <= t["upper_bound"]:
            return t["tier_name"]
    return None


def _inputs_json(record: Dict[str, Any]) -> str:
    """Every component's value and score - enough to re-score under another
    configuration (step 5) without the data of that day."""
    out: Dict[str, Any] = {}
    for key, comp in (record.get("components") or {}).items():
        if isinstance(comp, dict):
            out[key] = {k: comp.get(k) for k in ("value", "score", "as_of_date", "source")
                        if k in comp}
        elif isinstance(comp, (int, float, str)) or comp is None:
            out[key] = comp
    for letter in ("I", "J", "K", "L"):
        out[letter] = record.get(letter)
    # What a configuration scores - the key a restatement reads.
    out["scores"] = indicator_scores(record)
    out["flag_validity"] = (record.get("components") or {}).get("flag_validity")
    return json.dumps(out, default=str)


def record_snapshot(conn, version: str, gathered: Dict[str, Dict[str, Any]],
                    today: Optional[datetime.date] = None,
                    configuration: str = DEFAULT_CONFIGURATION,
                    only_if_changed: bool = False) -> Optional[str]:
    """Append one row per market for a calculation just made. Returns its stamp.

    `only_if_changed` is what a refresh passes [2026-12-15]: refreshes now happen
    every day, and Signals compares the newest snapshot with the one before it.
    Recording a calculation identical to the last one would replace a real
    "before" with a copy of "after" and the alert would vanish overnight.
    Returns None when nothing was recorded.
    """
    today = today or datetime.date.today()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    quarter = recent_quarters(today, 1)[0]
    trends = trend_for_all(conn, version, gathered, today)
    new: List[Dict[str, Any]] = []
    for iso, record in gathered.items():
        row = _snapshot(iso, quarter, version, record, record)
        trend = trends.get(iso) or {}
        new.append({**{f: row.get(f) for f in SNAPSHOT_FIELDS},
                    "country_code": iso,
                    "band": band_for(conn, version, row["composite"]),
                    "appetite_tier": trend.get("appetite_tier"),
                    "trend": trend.get("trend"),
                    "configuration": record.get("configuration") or configuration,
                    "inputs": _inputs_json(record)})
    if only_if_changed:
        stamps = snapshot_stamps(conn, version)
        if stamps and not _differs(read_snapshot(conn, version, stamps[0]), new):
            return None
    for row in new:
        conn.execute(
            f"""INSERT INTO score_snapshots
                (snapshot_at, methodology_version, country_code, band, appetite_tier,
                 trend, configuration, inputs, {", ".join(SNAPSHOT_FIELDS)})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, {", ".join("?" for _ in SNAPSHOT_FIELDS)});""",
            (stamp, version, row["country_code"], row["band"], row["appetite_tier"],
             row["trend"], row["configuration"], row["inputs"],
             *[row[f] for f in SNAPSHOT_FIELDS]))
    conn.commit()
    return stamp


def _differs(before: Dict[str, Dict[str, Any]], after: List[Dict[str, Any]]) -> bool:
    """Did any market's score, or anything a score is read from, move?

    `inputs` is compared on its SCORES only: it also carries each figure's date
    and figures that score nothing, which move daily without meaning anything.
    The two depreciations count through their scores too. Frankfurter restates the
    latest weeks' rates by a hair every few days (checked 2026-12-15: 30 markets,
    almost all in the second decimal), which is not a development in any country.
    """
    def scores(text):
        return (json.loads(text) if text else {}).get("scores")

    def same(a, b):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) < 1e-9
        return a == b

    if set(before) != {r["country_code"] for r in after}:
        return True
    for row in after:
        old = before[row["country_code"]]
        if any(not same(old.get(k), row[k]) for k in
               (*SNAPSHOT_FIELDS, "band", "appetite_tier", "trend", "configuration")
               if k not in ("depreciation_3m", "depreciation_36m")):
            return True
        if scores(old.get("inputs")) != json.loads(json.dumps(scores(row["inputs"]))):
            return True
    return False


def snapshot_stamps(conn, version: str) -> List[str]:
    """Every calculation recorded, newest first."""
    return [r["snapshot_at"] for r in _rows(
        conn, "SELECT DISTINCT snapshot_at FROM score_snapshots "
              "WHERE methodology_version = ? ORDER BY snapshot_at DESC;", (version,))]


def read_snapshot(conn, version: str, stamp: str) -> Dict[str, Dict[str, Any]]:
    return {r["country_code"]: r for r in _rows(
        conn, "SELECT * FROM score_snapshots WHERE methodology_version = ? "
              "AND snapshot_at = ?;", (version, stamp))}


def read_quarter_as_snapshot(conn, version: str, quarter: str) -> Dict[str, Dict[str, Any]]:
    """A stored quarter in snapshot shape: band derived, tier unknown."""
    out = {}
    for r in _rows(conn, "SELECT * FROM quarterly_scores WHERE methodology_version = ? "
                         "AND quarter = ?;", (version, quarter)):
        row = {f: r.get(f) for f in SNAPSHOT_FIELDS}
        row.update(country_code=r["country_code"],
                   band=band_for(conn, version, r.get("composite")),
                   appetite_tier=None, configuration=DEFAULT_CONFIGURATION)
        out[r["country_code"]] = row
    return out


def severity_params(conn, version: str) -> Dict[str, float]:
    """The seeded thresholds the grading reads, one dict."""
    params = {r["name"]: r["value"] for r in _rows(
        conn, "SELECT name, value FROM methodology_parameters WHERE methodology_version = ?;",
        (version,))}
    level = _rows(conn, "SELECT critical_level FROM signal_rules "
                        "WHERE indicator_code = 'RESERVES_MONTHS_IMPORT';")
    if level and level[0]["critical_level"] is not None:
        params["RESERVES_CRITICAL_MONTHS"] = level[0]["critical_level"]
    return params


def notch_map(conn) -> Dict[str, int]:
    """{rating: notch} across the S&P (and so Fitch) and Moody's notations."""
    return {r["rating"]: r["notch"] for r in _rows(
        conn, "SELECT rating, notch FROM sovereign_rating_scale;")}


def restate(conn, version: str, before: Dict[str, Dict[str, Any]],
            after: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]],
                                                       List[Dict[str, Any]]]:
    """Split a comparison that spans a configuration change.

    Returns (before, method_effects). Where a market's two rows were produced
    by different configurations, its earlier INPUTS are re-scored under the
    later configuration: that restated row replaces `before`, so what is graded
    is the data effect - what moved in the country. The method effect - what
    the configuration change alone moved - is returned apart, never graded.
    A row without stored inputs cannot be restated and is left for
    severity.compare_snapshots to set aside as a method change.
    """
    from backend.configurations import names as config_names, weights_of
    params = severity_params(conn, version)
    min_cov = float(params.get("CONFIG_MIN_COVERAGE", 0.8))
    labels = config_names(conn)
    out = dict(before)
    effects: List[Dict[str, Any]] = []
    for iso, a in after.items():
        b = before.get(iso)
        if b is None or (b.get("configuration") or "") == (a.get("configuration") or ""):
            continue
        try:
            held = json.loads(b.get("inputs") or "null")
        except ValueError:
            held = None
        if not held or "scores" not in held:
            continue
        cfg = a.get("configuration")
        if cfg in (None, DEFAULT_CONFIGURATION):
            continue          # back to the default formula: no weights to apply
        restated = weighted_composite(held["scores"], weights_of(conn, cfg), min_cov,
                                      held.get("flag_validity"))["value"]
        row = dict(b)
        row.update(composite=restated, band=band_for(conn, version, restated),
                   appetite_tier=None, configuration=cfg)
        out[iso] = row
        effects.append({"iso": iso, "configuration_before": labels.get(
                            None if b.get("configuration") == DEFAULT_CONFIGURATION
                            else b.get("configuration"), b.get("configuration")),
                        "configuration_after": labels.get(cfg, cfg),
                        "composite_before": b.get("composite"), "restated": restated,
                        "band_before": b.get("band"),
                        "band_restated": row["band"]})
    return out, effects


def agency_ratings_at(conn, day: str) -> Dict[str, Dict[str, Tuple[str, str]]]:
    """{iso: {agency: (rating, as_of_date)}} - each agency's own newest action on
    or before `day` (YYYY-MM-DD), whoever published it."""
    out: Dict[str, Dict[str, Tuple[str, str]]] = {}
    for r in _rows(conn, """
        SELECT country_code, agency, rating, as_of_date FROM (
            SELECT country_code, agency, rating, as_of_date,
                   ROW_NUMBER() OVER (PARTITION BY country_code, agency
                                      ORDER BY as_of_date DESC) AS rn
            FROM sovereign_rating_observations WHERE as_of_date <= ?)
        WHERE rn = 1;""", (day[:10],)):
        out.setdefault(r["country_code"], {})[r["agency"]] = (r["rating"], str(r["as_of_date"])[:10])
    return out


def rating_actions(conn, before_day: str, after_day: str) -> Dict[str, List[Dict[str, Any]]]:
    """{iso: [actions]} - every agency whose OWN rating changed between the two
    days. What severity grades ratings on: an agency acting, never the
    selection rule switching which agency's rating counts."""
    before, after = agency_ratings_at(conn, before_day), agency_ratings_at(conn, after_day)
    out: Dict[str, List[Dict[str, Any]]] = {}
    for iso, agencies in after.items():
        for agency, (rating, day) in agencies.items():
            was = (before.get(iso) or {}).get(agency)
            if was is not None and was[0] != rating:
                out.setdefault(iso, []).append({"agency": agency, "before": was[0],
                                                "after": rating, "date": day})
    return out

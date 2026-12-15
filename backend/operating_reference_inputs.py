"""Every market's Operating Reference inputs, gathered in one pass.

The scoring engine (which stores the composite) and the dashboard (which shows
the dimensions beside the evidence) both call `gather_all`. Before this module
each section of the profile computed its own score and nothing assembled them,
so a stored composite and the scores on screen could only agree by accident.

Bulk queries, one per kind of input, never one per market: the dashboard calls
this on every rerun, for 54 markets.

What each input is, and where it comes from:

  I  rating band      rule 2 as written: the weakest CURRENT agency rating
                      (acted within RATING_CURRENT_MONTHS); else the IMF LIC-DSA
                      risk of debt distress; else none, and I rests on political
                      stability alone. An analyst rating dated on or after the
                      selected one stands. Oxford CREDR is shown, never scored.
     political stab.  WGI absolute score, banded (WGI_GOVERNANCE_SCORE).
  J  reserve cover    resolve_reserves_cover, banded (RESERVES_MONTHS_IMPORT).
     currency         ROUNDDOWN(AVERAGE(worst rolling 3-month depreciation,
                      36-month depreciation)), one source's series (Frankfurter,
                      else IMF), banded (FX_DEPRECIATION_3M / _36M).
  K                   the repatriation assessment's score; a later rubric
                      judgement replaces it.
  L  RQ, RL           WGI absolute scores, banded like political stability.
  M  flag             the confirmed flag and its validity under rule 5 - a cap.

  CONFIGURATION [2026-12-12]: a market assigned a custom configuration
  (backend/configurations.py) has `composite` computed by
  backend/scoring/configured.py instead; `default_composite` always carries the
  formula's, and `configuration` names which one `composite` is. Gathered for
  that purpose but not scored by default: the three other WGI dimensions and FX
  volatility over CONFIG_VOLATILITY_WINDOW_DAYS.

  K  since 2026-09-17 the repatriation risk assessment's score
     (REPATRIATION_RISK_SCORE) stands for K; a rubric judgement dated later
     replaces it - the most recent as-of date wins.

  Trend (section 6): three markers comparing today with TREND_WINDOW_DAYS ago -
  the rating band and outlook, the resolved reserve cover, the worst rolling
  depreciation - plus a named-event override (TREND_OVERRIDE). Appetite tier
  (section 7) from the composite and the trend.

Every band table and window is read from seed data. A missing table leaves the
input missing - never a default.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from backend.db import use_latest_snapshot
from backend.expropriation import flag_validity, precedent_window_start
from backend.imports.repatriation_sheet import FLOOR_MARKER
from backend.scoring.band_score import score_from_bands
from backend.scoring.convertibility import k_score, rubric_level
from backend.scoring.depreciation import current_unit, month_end_rates, worst_depreciation
from backend.scoring.fx_volatility import (
    annualised_volatility, choose_series, infer_frequency, window_for_period)
from backend.scoring.te_cover import calculate_te_cover, plausibility
from backend.scoring.depreciation import depreciation as depreciation_between
from backend.scoring.operating_reference import (
    composite, currency_score, dimension_i, dimension_j, dimension_l)
from backend.scoring.reserves_resolver import resolve_reserves_cover
from backend.configurations import assignments_at, weights_of
from backend.scoring.administered import (
    ANALYST_SCORE, WITHHELD, decide as administered_decision, monthly_averages, stabilised)
from backend.scoring.configured import indicator_scores, weighted_composite
from backend.scoring.sovereign_selection import (
    AgencyRating, select_sovereign_rating)
from backend.scoring.trend import (
    appetite_tier, marker_currency, marker_rating, marker_reserves,
    normalise_outlook, trend)

__all__ = ["DEPRECIATION_WINDOW_MONTHS", "FX_SOURCE_PRIORITY", "INPUT_INDICATORS",
           "RESERVES_CANDIDATE_ORDER", "RESERVES_PRIMARY", "gather_all",
           "reserves_resolutions"]

# The measure's own definition - "worst rolling THREE-month depreciation" -
# not a tunable band value.
DEPRECIATION_WINDOW_MONTHS = 3
FX_SOURCE_PRIORITY = ["FRANKFURTER", "IMF_ER"]

# (indicator, source, basis). Oxford is the primary; among the rest the NEWEST
# fresh figure wins and this order only breaks a tie on date [2026-09-17].
RESERVES_CANDIDATE_ORDER = [
    ("RESERVES_MONTHS_IMPORT", "OXFORD_ECONOMICS", "goods"),
    ("RESERVES_MONTHS_IMPORT_GS", "FRED", "goods and services"),
    ("RESERVES_MONTHS_IMPORT_WDI", "WORLD_BANK",
     "total reserves incl. gold over goods and services"),
]
# The calculated figure - TradingEconomics (or Oxford's) reserves stock over
# TradingEconomics' monthly goods imports - enters as one more candidate,
# ahead of the World Bank on a tie.
CALCULATED_SOURCE = "TRADING_ECONOMICS_CALC"
CALCULATED_BASIS = "goods (calculated from reported reserves and imports)"
RESERVES_PRIMARY = "OXFORD_ECONOMICS"

# The indicators the composite is built from, for the profile's "Role" column.
# The rating itself is read from sovereign_rating_observations, not from an
# indicator row, so SOVEREIGN_RISK (the workbook's transcribed label) is NOT
# listed: it no longer scores anything. Nor is SOVEREIGN_RATING_CREDR: rule 2
# replaced the Oxford fallback with the IMF debt-distress rating, so Oxford's
# average is shown and never scored [corrected 2026-12-15 - the profile's
# Overview still counted it as feeding the composite].
INPUT_INDICATORS = ("POLITICAL_STABILITY_WGI",
                    "REPATRIATION_RISK_SCORE",
                    "RESERVES_MONTHS_IMPORT", "RESERVES_MONTHS_IMPORT_GS",
                    "FX_RATE_USD", "CONVERTIBILITY_JUDGEMENT", "TRANSFER_JUDGEMENT",
                    "ENTRY_REGISTRATION", "REGULATORY_QUALITY_WGI", "RULE_OF_LAW_WGI")

# WGI inputs, keyed by the letter each feeds.
_WGI = {"POLITICAL_STABILITY_WGI": "ps", "REGULATORY_QUALITY_WGI": "rq",
        "RULE_OF_LAW_WGI": "rl"}
# The other three WGI dimensions [2026-12-12]: gathered so a configuration can
# weight them; the default never reads them.
_WGI_OTHER = {"VOICE_ACCOUNTABILITY_WGI": "va", "GOVERNMENT_EFFECTIVENESS_WGI": "ge",
              "CONTROL_OF_CORRUPTION_WGI": "cc"}
# Public, for the Governance tab: which WGI dimensions SCORE, and where. The
# page reads this rather than restating it, so the screen cannot claim a
# dimension scores when the composite does not read it [2026-12-12].
WGI_SCORED = {"POLITICAL_STABILITY_WGI": "half of the sovereign dimension",
              "REGULATORY_QUALITY_WGI": "half of the regulatory dimension",
              "RULE_OF_LAW_WGI": "half of the regulatory dimension"}
assert set(WGI_SCORED) == set(_WGI)

# Selection results that mean "no rating available from any source".
_NO_RATING = ("NA", "OLD")


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def _bands(conn, indicator_code) -> List[Dict[str, Any]]:
    return _rows(conn, """
        SELECT b.lower_bound, b.upper_bound, b.input_value_exact, b.score
        FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
        WHERE c.indicator_code = ?
        ORDER BY COALESCE(b.lower_bound, -999999);""", (indicator_code,))


def _window_days(conn, indicator_code, version=None) -> Optional[int]:
    sql = ("SELECT lookback_window_days FROM methodology_indicator_configs "
           "WHERE indicator_code = ? AND lookback_window_days IS NOT NULL")
    params = [indicator_code]
    if version:
        sql += " AND methodology_version = ?"
        params.append(version)
    rows = _rows(conn, sql + " LIMIT 1;", params)
    return int(rows[0]["lookback_window_days"]) if rows else None


def _date(value) -> Optional[datetime.date]:
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _month_shift(year_month: str, months_back: int) -> str:
    year, month = map(int, year_month.split("-"))
    total = year * 12 + (month - 1) - months_back
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _parameter(conn, name) -> Optional[float]:
    rows = _rows(conn, "SELECT value FROM methodology_parameters WHERE name = ? "
                       "ORDER BY methodology_version DESC LIMIT 1;", (name,))
    return float(rows[0]["value"]) if rows else None


def _score(value, bands) -> Optional[int]:
    s = score_from_bands(value, bands) if bands else None
    return int(s) if s is not None else None


# ------------------------------------------------------------------ reserves
def _latest_measured(conn, indicator, source, day):
    return {r["country_code"]: r for r in _rows(conn, """
        SELECT country_code, as_of_date, value, unit, frequency FROM (
            SELECT qo.country_code, qo.as_of_date, qo.value, qo.unit, qo.frequency,
                   ROW_NUMBER() OVER (PARTITION BY qo.country_code
                                      ORDER BY qo.as_of_date DESC) AS rn
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
            WHERE sim.indicator_code = ? AND sim.source_code = ?
              AND qo.is_forecast = 0 AND qo.as_of_date <= ?
        ) WHERE rn = 1;""", (indicator, source, day))}


def calculated_covers(conn, as_of: datetime.date,
                      published: Dict[str, List[float]]) -> Dict[str, Dict[str, Any]]:
    """Months of cover CALCULATED from reported reserves and goods imports.

    The same calculation the Reserves section has shown since 2026-09-11
    (backend/scoring/te_cover.py): TradingEconomics reserves where published,
    else Oxford's reserves stock, over TradingEconomics' latest monthly goods
    imports, each converted to USD at the rate the calculation specifies.

    A candidate only when it passes the plausibility guard against every
    published ratio for the market - a unit mislabel at the source (Malawi,
    Liberia, Sao Tome) must never become a scored figure. Where there is no
    published ratio to check against, the figure is 'unchecked' and is still
    offered: that is exactly the market the calculation exists for.

    Dated to the OLDER of its two inputs: a figure is only as current as its
    stalest ingredient, and the freshness gate must see that.
    """
    import json

    day = as_of.isoformat()
    params = _rows(conn, "SELECT source_params FROM source_indicator_mappings "
                         "WHERE source_code = 'FRANKFURTER' AND indicator_code = 'FX_RATE_USD';")
    try:
        currency_of = json.loads(params[0]["source_params"]).get("CurrencyByCountry", {})
    except (IndexError, TypeError, ValueError):
        currency_of = {}
    te_res = _latest_measured(conn, "RESERVES_FX_REPORTED", "TRADING_ECONOMICS_MACRO", day)
    te_imp = _latest_measured(conn, "IMPORTS_GOODS_REPORTED", "TRADING_ECONOMICS_MACRO", day)
    oxf_stock = _latest_measured(conn, "RESERVES_FX_USD", "OXFORD_ECONOMICS", day)
    rates: Dict[str, list] = {}
    for r in _rows(conn, """
        SELECT qo.country_code, qo.as_of_date, qo.value
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
        WHERE sim.indicator_code = 'FX_RATE_USD' AND sim.source_code = 'FRANKFURTER'
          AND qo.is_forecast = 0 AND qo.as_of_date <= ?
        ORDER BY qo.as_of_date;""", (day,)):
        rates.setdefault(r["country_code"], []).append((r["as_of_date"], r["value"]))

    out = {}
    for iso, imp in te_imp.items():
        if iso in te_res:
            r = te_res[iso]
            reserves = {"value": r["value"], "unit": r["unit"], "frequency": r["frequency"],
                        "as_of_date": r["as_of_date"], "source": "TRADING_ECONOMICS_MACRO"}
        elif iso in oxf_stock:
            r = oxf_stock[iso]
            reserves = {"value": r["value"], "unit": "USD Million", "frequency": None,
                        "as_of_date": r["as_of_date"], "source": "OXFORD_ECONOMICS"}
        else:
            continue
        calc = calculate_te_cover(
            reserves, {"value": imp["value"], "unit": imp["unit"],
                       "frequency": imp["frequency"], "as_of_date": imp["as_of_date"]},
            currency_of.get(iso), rates.get(iso, []))
        if calc["value"] is None:
            continue
        verdict, factor = plausibility(calc["value"], published.get(iso, []))
        dates = [str(d)[:10] for d in (calc["reserves_as_of"], calc["imports_as_of"]) if d]
        out[iso] = {**calc, "plausibility": verdict, "factor": factor,
                    "as_of_date": min(dates) if dates else None}
    return out


def reserves_resolutions(conn, as_of: Optional[datetime.date] = None) -> Dict[str, Dict]:
    """Every market's reserves cover, resolved. {} if no window is seeded."""
    as_of = as_of or datetime.date.today()
    # Several reads of the latest-observations view follow, and this is
    # also called on its own by the dashboard - materialise once.
    use_latest_snapshot(conn)
    window = _window_days(conn, "RESERVES_MONTHS_IMPORT")
    if window is None:
        return {}
    latest = _rows(conn, """
        SELECT country_code, indicator_code, source_code, as_of_date, value
        FROM (
            SELECT qo.country_code, sim.indicator_code, sim.source_code,
                   qo.as_of_date, qo.value,
                   ROW_NUMBER() OVER (
                       PARTITION BY qo.country_code, sim.id
                       ORDER BY qo.as_of_date DESC) AS rn
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON sim.id = qo.source_indicator_mapping_id
            WHERE qo.is_forecast = 0 AND qo.as_of_date <= ?
              AND sim.indicator_code IN ('RESERVES_MONTHS_IMPORT',
                                         'RESERVES_MONTHS_IMPORT_GS',
                                         'RESERVES_MONTHS_IMPORT_WDI',
                                         'RESERVES_MONTHS_IMPORT_IMF')
        ) WHERE rn = 1;""", (as_of.isoformat(),))
    analyst = _rows(conn, """
        SELECT country_code, as_of_date, override_value
        FROM (
            SELECT country_code, as_of_date, override_value,
                   ROW_NUMBER() OVER (
                       PARTITION BY country_code
                       ORDER BY as_of_date DESC, created_at DESC) AS rn
            FROM analyst_overrides
            WHERE indicator_code = 'RESERVES_MONTHS_IMPORT'
              AND voided_at IS NULL AND as_of_date <= ?
        ) WHERE rn = 1;""", (as_of.isoformat(),))
    pools = _rows(conn, "SELECT iso_code, reserves_pool FROM countries;")

    by_key = {(r["country_code"], r["indicator_code"], r["source_code"]):
              (r["as_of_date"], r["value"]) for r in latest}
    # The ratios a calculation is checked against: every PUBLISHED months-of-
    # cover figure for the market (Oxford, FRED, IMF ARA) - never the World
    # Bank's, whose broader basis would excuse a wrong unit.
    published: Dict[str, List[float]] = {}
    for (iso, ind, _src), (_d, v) in by_key.items():
        if ind in ("RESERVES_MONTHS_IMPORT", "RESERVES_MONTHS_IMPORT_GS",
                   "RESERVES_MONTHS_IMPORT_IMF"):
            published.setdefault(iso, []).append(float(v))
    calculated = calculated_covers(conn, as_of, published)
    analyst_by = {}
    for r in analyst:
        try:
            analyst_by[r["country_code"]] = {"as_of_date": r["as_of_date"],
                                             "value": float(r["override_value"])}
        except (TypeError, ValueError):
            pass            # a non-numeric entry cannot stand for a ratio

    out = {}
    for r in pools:
        iso = r["iso_code"]
        candidates = []
        for ind, src, basis in RESERVES_CANDIDATE_ORDER:
            if src == "WORLD_BANK":
                calc = calculated.get(iso)
                if calc and calc["plausibility"] != "implausible" and calc["as_of_date"]:
                    candidates.append({"source": CALCULATED_SOURCE,
                                       "as_of_date": calc["as_of_date"],
                                       "value": float(calc["value"]),
                                       "basis": CALCULATED_BASIS})
            if (iso, ind, src) in by_key:
                d, v = by_key[(iso, ind, src)]
                candidates.append({"source": src, "as_of_date": d,
                                   "value": float(v), "basis": basis})
        pool = r["reserves_pool"] if isinstance(r["reserves_pool"], str) else None
        out[iso] = resolve_reserves_cover(
            candidates, max_age_days=window, primary_source=RESERVES_PRIMARY,
            today=as_of, analyst=analyst_by.get(iso), pool=pool)
    return out


# ------------------------------------------------------------------ gather
def gather_all(conn, as_of: Optional[datetime.date] = None) -> Dict[str, Dict[str, Any]]:
    """{iso: inputs} for every market in the register, as of `as_of`.

    Each entry carries the dimension scores I, J, K, L, the flag, the
    composite (or the letters it is missing), and the components each
    dimension was built from, so the screen can say why.
    """
    as_of = as_of or datetime.date.today()
    day = as_of.isoformat()
    # Eight reads of the latest-observations view follow. Materialise it
    # once for this connection (backend/db.py) - same rows, same answers,
    # about a fifteenth of the time.
    use_latest_snapshot(conn)
    countries = [r["iso_code"] for r in
                 _rows(conn, "SELECT iso_code FROM countries ORDER BY iso_code;")]

    # ---- I: the rating --------------------------------------------------
    rating_bands = _bands(conn, "SOVEREIGN_RISK")
    # The whole action history, one row per (agency, action date) - the newest
    # ingestion run wins - so the rating can be resolved for TODAY and for the
    # trend's comparison date from one query.
    actions = _rows(conn, """
        SELECT country_code, agency, rating, outlook, as_of_date FROM (
            SELECT o.country_code, o.agency, o.rating, o.outlook, o.as_of_date,
                   ROW_NUMBER() OVER (
                       PARTITION BY o.country_code, o.agency, o.as_of_date
                       ORDER BY ir.retrieved_at DESC) AS rn
            FROM sovereign_rating_observations o
            JOIN ingestion_runs ir ON ir.id = o.ingestion_run_id
            WHERE o.as_of_date <= ?
        ) WHERE rn = 1;""", (day,))
    actions_by: Dict[str, List[Dict]] = {}
    for a in actions:
        actions_by.setdefault(a["country_code"], []).append(a)
    overrides_by: Dict[str, List[Dict]] = {}
    for r in _rows(conn, """
        SELECT country_code, as_of_date, override_value
        FROM analyst_overrides
        WHERE indicator_code = 'SOVEREIGN_RISK' AND voided_at IS NULL AND as_of_date <= ?
        ORDER BY as_of_date, created_at, rowid;""", (day,)):
        overrides_by.setdefault(r["country_code"], []).append(r)

    dsa_bands = _bands(conn, "LIC_DSA_RISK")
    current_months = _parameter(conn, "RATING_CURRENT_MONTHS")
    dsa_by: Dict[str, List[Dict]] = {}
    for r in _rows(conn, """
        SELECT country_code, value, as_of_date, justification
        FROM v_latest_analyst_assessments
        WHERE indicator_code = 'LIC_DSA_RISK' AND as_of_date <= ?
        ORDER BY as_of_date;""", (day,)):
        dsa_by.setdefault(r["country_code"], []).append(r)

    def rating_at(iso: str, when: datetime.date) -> Dict[str, Any]:
        """The rating dimension I scores, as it stood on `when` - rule 2 as written
        [decision 2026-09-17]:

          1. a CURRENT agency rating - an agency acted within RATING_CURRENT_MONTHS
             (seed, 36) - the weakest, as SPEC section 3 selects it;
          2. otherwise the IMF LIC-DSA risk of debt distress (Lookups table 9);
          3. otherwise nothing: I rests on political stability alone.

        An analyst rating dated on or after what stands replaces it. Oxford's
        CREDR equivalence and out-of-date agency ratings no longer score: rule 2
        names neither, and a 2005 rating is not evidence about 2026. They stay
        on the Sovereign tab as information.
        """
        stamp = when.isoformat()
        rating = {"value": None, "score": None, "basis": None, "as_of_date": None,
                  "agency": None, "stale": False, "outlook": None}
        newest: Dict[str, Dict] = {}
        for a in actions_by.get(iso, []):
            if a["as_of_date"] <= stamp and (a["agency"] not in newest
                                             or a["as_of_date"] > newest[a["agency"]]["as_of_date"]):
                newest[a["agency"]] = a
        floor = None
        if current_months:
            # The same calendar day RATING_CURRENT_MONTHS months earlier (the
            # 28th at most, so February always exists).
            total = when.year * 12 + (when.month - 1) - int(current_months)
            floor = datetime.date(total // 12, total % 12 + 1, min(when.day, 28))
        if rating_bands and floor is not None:
            selection = select_sovereign_rating(
                [AgencyRating(agency=a["agency"], rating=a["rating"], outlook=a["outlook"],
                              as_of_date=_date(a["as_of_date"])) for a in newest.values()],
                rating_bands, today=when, vintage_floor=floor, oxford_fallback=None,
                use_stale=False)
            if selection.basis not in _NO_RATING and selection.score is not None:
                rating.update(value=selection.value, basis=selection.basis,
                              score=int(selection.score),
                              as_of_date=(selection.as_of_date.isoformat()
                                          if selection.as_of_date else None),
                              agency=selection.agency, outlook=selection.outlook)
        if rating["value"] is None:
            dsa = [d for d in dsa_by.get(iso, []) if str(d["as_of_date"])[:10] <= stamp]
            if dsa:
                label = str(dsa[-1]["value"]).strip()
                score = next((b["score"] for b in dsa_bands
                              if (b.get("input_value_exact") or "").strip() == label), None)
                if score is not None:
                    rating.update(value=label, score=int(score), basis="LIC_DSA",
                                  as_of_date=str(dsa[-1]["as_of_date"])[:10], outlook=None)
        ovs = [o for o in overrides_by.get(iso, []) if str(o["as_of_date"])[:10] <= stamp]
        if ovs:
            ov = ovs[-1]
            label = str(ov["override_value"]).strip()
            ov_score = next((b["score"] for b in rating_bands
                             if (b.get("input_value_exact") or "").strip() == label), None)
            if (ov_score is not None and label not in _NO_RATING
                    and (rating["as_of_date"] is None
                         or str(ov["as_of_date"])[:10] >= rating["as_of_date"])):
                rating.update(value=label, score=int(ov_score), basis="ANALYST",
                              as_of_date=str(ov["as_of_date"])[:10], agency=None,
                              stale=False, outlook=None)
        return rating

    # ---- WGI --------------------------------------------------------------
    gov_bands = _bands(conn, "WGI_GOVERNANCE_SCORE")
    gov_days = _window_days(conn, "WGI_GOVERNANCE_SCORE")
    wgi: Dict[str, Dict[str, Dict]] = {}
    for r in _rows(conn, """
        SELECT country_code, indicator_code, as_of_date, value FROM (
            SELECT qo.country_code, sim.indicator_code, qo.as_of_date, qo.value,
                   ROW_NUMBER() OVER (PARTITION BY qo.country_code, sim.indicator_code
                                      ORDER BY qo.as_of_date DESC) AS rn
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON sim.id = qo.source_indicator_mapping_id
            WHERE sim.indicator_code IN ('POLITICAL_STABILITY_WGI',
                                         'REGULATORY_QUALITY_WGI', 'RULE_OF_LAW_WGI',
                                         'VOICE_ACCOUNTABILITY_WGI',
                                         'GOVERNMENT_EFFECTIVENESS_WGI',
                                         'CONTROL_OF_CORRUPTION_WGI')
              AND qo.as_of_date <= ?
        ) WHERE rn = 1;""", (day,)):
        d = _date(r["as_of_date"])
        key = _WGI.get(r["indicator_code"]) or _WGI_OTHER[r["indicator_code"]]
        wgi.setdefault(r["country_code"], {})[key] = {
            "value": float(r["value"]), "as_of_date": r["as_of_date"],
            "score": _score(float(r["value"]), gov_bands),
            # The vintage rule: marked, never forced to 1.
            "stale": bool(gov_days and d and (as_of - d).days > gov_days),
        }

    # ---- J ----------------------------------------------------------------
    reserves = reserves_resolutions(conn, as_of)
    res_bands = _bands(conn, "RESERVES_MONTHS_IMPORT")
    dep_bands = _bands(conn, "FX_DEPRECIATION_3M")
    dep36_bands = _bands(conn, "FX_DEPRECIATION_36M")
    dep36_days = _window_days(conn, "FX_DEPRECIATION_36M")
    dep36_months = round(dep36_days * 12 / 365) if dep36_days else None
    vol_bands = _bands(conn, "FX_VOLATILITY")
    vol_days = _window_days(conn, "FX_VOLATILITY")
    # Volatility as a configuration may weight it: the last year, the one-year
    # observation period of market-risk practice (option C, 2026-12-12).
    vol12_days = _parameter(conn, "CONFIG_VOLATILITY_WINDOW_DAYS")
    dep_days = _window_days(conn, "FX_DEPRECIATION_3M")
    dep_months = max(1, round(dep_days * 12 / 365)) if dep_days else None
    # A flat rate that is not a declared peg does not score until reviewed
    # (backend/scoring/administered.py). Pegs, currencies and band: seed.
    pegs = {r["currency"] for r in _rows(conn, "SELECT currency FROM fx_declared_pegs;")}
    _fr = _rows(conn, "SELECT source_params FROM source_indicator_mappings "
                      "WHERE source_code = 'FRANKFURTER' LIMIT 1;")
    try:
        import json as _json
        currency_of = _json.loads(_fr[0]["source_params"]).get("CurrencyByCountry", {}) if _fr else {}
    except (ValueError, TypeError):
        currency_of = {}
    stab_band = _parameter(conn, "FX_STABILISED_BAND_PCT")
    rate_reviews = {r["country_code"]: r for r in _rows(conn, """
        SELECT country_code, value, as_of_date, justification FROM (
            SELECT country_code, value, as_of_date, justification,
                   ROW_NUMBER() OVER (PARTITION BY country_code
                                      ORDER BY as_of_date DESC) AS rn
            FROM v_latest_analyst_assessments
            WHERE indicator_code = 'CURRENCY_RATE_REVIEW' AND as_of_date <= ?
        ) WHERE rn = 1;""", (day,))}
    fx: Dict[str, Dict[str, list]] = {}
    for r in _rows(conn, """
        SELECT qo.country_code, sim.source_code, qo.as_of_date, qo.value
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
        WHERE sim.indicator_code = 'FX_RATE_USD' AND qo.as_of_date <= ?
        ORDER BY qo.country_code, qo.as_of_date;""", (day,)):
        fx.setdefault(r["country_code"], {}).setdefault(r["source_code"], []).append(
            (r["as_of_date"], r["value"]))

    # ---- K ----------------------------------------------------------------
    judgements: Dict[str, Dict[str, Dict]] = {}
    for r in _rows(conn, """
        SELECT country_code, indicator_code, value, as_of_date
        FROM v_latest_analyst_assessments
        WHERE indicator_code IN ('CONVERTIBILITY_JUDGEMENT', 'TRANSFER_JUDGEMENT',
                                 'ENTRY_REGISTRATION')
          AND as_of_date <= ?
        ORDER BY as_of_date DESC;""", (day,)):
        judgements.setdefault(r["country_code"], {}).setdefault(r["indicator_code"], r)

    repatriation = {r["country_code"]: r for r in _rows(conn, """
        SELECT country_code, value, as_of_date, justification FROM (
            SELECT country_code, value, as_of_date, justification,
                   ROW_NUMBER() OVER (PARTITION BY country_code
                                      ORDER BY as_of_date DESC) AS rn
            FROM v_latest_analyst_assessments
            WHERE indicator_code = 'REPATRIATION_RISK_SCORE' AND as_of_date <= ?
        ) WHERE rn = 1;""", (day,))}

    # ---- Trend and appetite tier ------------------------------------------
    window_days = _parameter(conn, "TREND_WINDOW_DAYS")
    reserve_change = _parameter(conn, "TREND_RESERVE_CHANGE_MONTHS")
    breach_pct = _parameter(conn, "TREND_DEPRECIATION_BREACH_PCT")
    then = as_of - datetime.timedelta(days=int(window_days)) if window_days else None
    window_months = round(window_days * 12 / 365) if window_days else None
    ranks = {r["outlook"]: int(r["rank"]) for r in
             _rows(conn, "SELECT outlook, rank FROM outlook_ranks;")}
    tiers = _rows(conn, "SELECT tier_name, sort_order, max_composite, requires_trend "
                        "FROM appetite_tiers ORDER BY methodology_version DESC, sort_order;")
    # Reserve cover history per (country, source), measured values only, for
    # marker 2. The comparison is PERIOD ON PERIOD: the figure that stands
    # against the same source's figure one window before ITS OWN date - never
    # "the figure held a year ago". Oxford repeats an annual or quarterly
    # figure across every month, so a year-ago lookup from today lands inside
    # the same period for most markets and compares a figure with itself.
    reserve_history: Dict[tuple, List[tuple]] = {}
    if then:
        for r in _rows(conn, """
            SELECT qo.country_code, sim.source_code, qo.as_of_date, qo.value
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
            WHERE qo.is_forecast = 0 AND qo.as_of_date <= ?
              AND sim.indicator_code IN ('RESERVES_MONTHS_IMPORT', 'RESERVES_MONTHS_IMPORT_GS',
                                         'RESERVES_MONTHS_IMPORT_WDI')
            ORDER BY qo.as_of_date;""", (day,)):
            reserve_history.setdefault((r["country_code"], r["source_code"]), []).append(
                (str(r["as_of_date"])[:10], float(r["value"])))
        for r in _rows(conn, """
            SELECT country_code, as_of_date, override_value FROM analyst_overrides
            WHERE indicator_code = 'RESERVES_MONTHS_IMPORT' AND voided_at IS NULL
              AND as_of_date <= ? ORDER BY as_of_date, created_at;""", (day,)):
            try:
                reserve_history.setdefault((r["country_code"], "ANALYST"), []).append(
                    (str(r["as_of_date"])[:10], float(r["override_value"])))
            except (TypeError, ValueError):
                pass

    def reserves_a_window_before(iso, source, as_of_date):
        """(date, value) of `source`'s figure one window before `as_of_date`.

        The figure must fall in the month the window points at (a month-end
        stamp one year earlier), or the month before it: a series with nothing
        there has no comparable figure, and the marker stays blank rather than
        reaching further back.
        """
        if not (then and source and as_of_date):
            return None, None
        d = _date(as_of_date)
        target = _month_shift(f"{d.year:04d}-{d.month:02d}", window_months)
        earliest = _month_shift(target, 1)
        best = None
        for date_s, value in reserve_history.get((iso, source), []):
            if earliest <= date_s[:7] <= target:
                best = (date_s, value)
        return best if best else (None, None)
    trend_overrides = {}
    if then:
        trend_overrides = {r["country_code"]: r for r in _rows(conn, """
            SELECT country_code, value, as_of_date, justification FROM (
                SELECT country_code, value, as_of_date, justification,
                       ROW_NUMBER() OVER (PARTITION BY country_code
                                          ORDER BY as_of_date DESC) AS rn
                FROM v_latest_analyst_assessments
                WHERE indicator_code = 'TREND_OVERRIDE'
                  AND as_of_date > ? AND as_of_date <= ?
            ) WHERE rn = 1;""", (then.isoformat(), day))}

    # ---- M ----------------------------------------------------------------
    exp_days = _window_days(conn, "EXPROPRIATION_RISK", "v1.6.0-expropriation-draft")
    exp_years = max(1, round(exp_days / 365.25)) if exp_days else None
    flags = {r["country_code"]: r for r in _rows(conn, """
        SELECT country_code, flag, as_of_date FROM (
            SELECT country_code, flag, as_of_date,
                   ROW_NUMBER() OVER (PARTITION BY country_code
                                      ORDER BY as_of_date DESC, created_at DESC,
                                               rowid DESC) AS rn
            FROM expropriation_flags
            WHERE voided_at IS NULL AND as_of_date <= ?
        ) WHERE rn = 1;""", (day,))}
    precedents = {}
    precedent_rows: Dict[str, List[Dict[str, Any]]] = {}
    if exp_years:
        # The events themselves, not only how many: rule 5 requires "the event,
        # year, sector and source" to be recorded, and the run workbook has a
        # column for exactly that. One query, shared - the workbook and the
        # profile must not describe a precedent differently.
        for r in _rows(conn, """
            SELECT country_code, event_date, instrument, sector, source_citation
            FROM expropriation_events
            WHERE voided_at IS NULL AND event_date >= ? AND event_date <= ?
            ORDER BY country_code, event_date DESC;""",
                (precedent_window_start(as_of, exp_years).isoformat(), day)):
            precedent_rows.setdefault(r["country_code"], []).append(r)
        precedents = {iso: len(rs) for iso, rs in precedent_rows.items()}

    # ---- Configuration ----------------------------------------------------
    assigned = assignments_at(conn, as_of)
    config_weights: Dict[str, Dict[str, int]] = {}
    min_coverage = _parameter(conn, "CONFIG_MIN_COVERAGE")
    min_coverage = 0.8 if min_coverage is None else float(min_coverage)

    out: Dict[str, Dict[str, Any]] = {}
    for iso in countries:
        # I
        rating = rating_at(iso, as_of)
        # The latest IMF DSA held, whether or not it scores - the workbook's
        # LIC-DSA column carries it, and her formula prefers a rating over it.
        dsa_held = dsa_by.get(iso, [])
        lic_dsa = ({"value": dsa_held[-1]["value"], "as_of_date": str(dsa_held[-1]["as_of_date"])[:10],
                    "justification": dsa_held[-1]["justification"]} if dsa_held else None)
        gov = wgi.get(iso, {})
        ps = gov.get("ps", {})
        i = dimension_i(rating["score"], ps.get("score"))

        # J
        res = reserves.get(iso)
        res_value = res["value"] if res else None
        res_score = _score(res_value, res_bands) if res_value is not None else None
        dep = {"value": None, "score": None, "source": None,
               "start_month": None, "end_month": None, "unit_change": None}
        dep_then = None
        dep36 = {"value": None, "score": None, "source": None,
                 "start_month": None, "end_month": None, "unit_change": None}
        vol = {"value": None, "score": None, "source": None}
        vol12 = {"value": None, "score": None, "source": None, "window_days": vol12_days}
        rates = None
        if iso in fx:
            src, rates = choose_series(fx[iso], FX_SOURCE_PRIORITY)
            # Only the CURRENT unit of account is measurable: rates from before a
            # redenomination are a different unit, and measured through one they
            # read as an enormous appreciation - the best band - off a relabelling.
            ends, unit_change = current_unit(month_end_rates(rates, as_of) if rates else {})
            dep["unit_change"] = dep36["unit_change"] = unit_change
            # Cumulative depreciation (table 3b): the latest complete month-end
            # against the month-end dep36_months earlier, on the SAME series.
            if dep36_months and ends:
                end_m = max(ends)
                start_m = _month_shift(end_m, dep36_months)
                if start_m in ends:
                    v36 = depreciation_between(ends[start_m][1], ends[end_m][1])
                    if v36 is not None:
                        dep36.update(value=v36, score=_score(v36, dep36_bands), source=src,
                                     start_month=start_m, end_month=end_m)
            # Annualised volatility over the seeded window, as the Currency
            # section has always measured it.
            freq = infer_frequency(rates) if rates else None
            if freq and vol_days:
                v = annualised_volatility(rates, window=window_for_period(rates, vol_days),
                                          frequency=freq)
                if v is not None:
                    vol.update(value=v, score=_score(v, vol_bands), source=src)
            if freq and vol12_days:
                v12 = annualised_volatility(rates, window=window_for_period(rates, int(vol12_days)),
                                            frequency=freq)
                if v12 is not None:
                    vol12.update(value=v12, score=_score(v12, vol_bands), source=src)
        if dep_months and iso in fx:
            worst = (worst_depreciation(ends, window_months=DEPRECIATION_WINDOW_MONTHS,
                                        lookback_months=dep_months) if ends else None)
            if worst is not None:
                dep.update(value=worst["value"], score=_score(worst["value"], dep_bands),
                           source=src, start_month=worst["start_month"],
                           end_month=worst["end_month"])
                if window_months:
                    # The same measure, on the same series, ending twelve
                    # months before today's figure ends.
                    dep_then = worst_depreciation(
                        ends, window_months=DEPRECIATION_WINDOW_MONTHS,
                        lookback_months=dep_months,
                        end_month=_month_shift(worst["anchor_month"], window_months))
        currency = currency_score(dep["score"], dep36["score"])
        # A rate that did not move, for a currency that is not a declared peg,
        # is treated as administered: withheld until an analyst reviews it.
        review_state = {"status": None}
        if rates and stab_band is not None and dep36_months:
            avgs = monthly_averages(rates, as_of, dep36_months)
            flat, spread = stabilised(avgs, float(stab_band), int(dep36_months * 0.8))
            code = currency_of.get(iso)
            review_state = administered_decision(flat, code in pegs, rate_reviews.get(iso))
            review_state.update(range_pct=spread, currency=code, months=len(avgs))
            if review_state["status"] == WITHHELD:
                currency = None
                dep["score"] = dep36["score"] = vol12["score"] = None
            elif review_state["status"] == ANALYST_SCORE:
                currency = review_state["score_override"]
                dep["score"] = dep36["score"] = review_state["score_override"]
        j = dimension_j(res_score, currency)

        # K
        jd = judgements.get(iso, {})
        conv, trans, reg = (jd.get("CONVERTIBILITY_JUDGEMENT"),
                            jd.get("TRANSFER_JUDGEMENT"), jd.get("ENTRY_REGISTRATION"))
        reg_required = (str(reg["value"]).strip() == "1") if reg else None
        k_rubric = k_score(conv["value"] if conv else None, trans["value"] if trans else None,
                           entry_registration_required=reg_required)
        k_rubric_as_of = max((r["as_of_date"] for r in (conv, trans, reg) if r), default=None)
        rep = repatriation.get(iso)
        rep_score = rubric_level(rep["value"]) if rep else None
        # The most recent as-of date wins; a rubric judgement on the same day
        # as the imported score is the more specific statement and wins the tie.
        if k_rubric is not None and (rep_score is None or k_rubric_as_of >= rep["as_of_date"]):
            k, k_source, k_as_of = k_rubric, "RUBRIC", k_rubric_as_of
        elif rep_score is not None:
            k, k_source, k_as_of = rep_score, "REPATRIATION_SHEET", rep["as_of_date"]
        else:
            k, k_source, k_as_of = None, None, None

        # L
        rq, rl = gov.get("rq", {}), gov.get("rl", {})
        l = dimension_l(rq.get("score"), rl.get("score"))

        # M
        flag_row = flags.get(iso)
        flag = bool(flag_row["flag"]) if flag_row else None
        validity = flag_validity(flag, precedents.get(iso, 0))

        n = composite(i["score"], j, k, l, flag_validity=validity)

        # Trend
        rating_then = rating_at(iso, then) if then else {}
        res_then_date, res_then_value = reserves_a_window_before(
            iso, res["source"] if res else None, res_value is not None and res["as_of_date"])
        # The latest figure is itself older than the window: the comparison is
        # between two earlier periods, and says so.
        res_dated = bool(res_value is not None and res["as_of_date"] and then
                         and str(res["as_of_date"])[:10] < then.isoformat())
        outlook_now = normalise_outlook(rating["outlook"])
        outlook_then = normalise_outlook(rating_then.get("outlook"))
        markers = [
            marker_rating(rating["score"], rating_then.get("score"), outlook_now,
                          outlook_then, ranks) if then else None,
            marker_reserves(res_value, res_then_value, reserve_change)
            if then and reserve_change is not None else None,
            marker_currency(dep["value"], dep_then["value"] if dep_then else None, breach_pct)
            if then and breach_pct is not None else None,
        ]
        ov = trend_overrides.get(iso)
        p = trend(markers, override=({"value": ov["value"], "event": ov["justification"],
                                      "as_of_date": ov["as_of_date"]} if ov else None))
        p.update(compared_with=then.isoformat() if then else None, markers={
            "rating": {"value": markers[0], "now": rating["value"], "then": rating_then.get("value"),
                       "score_now": rating["score"], "score_then": rating_then.get("score"),
                       "outlook_now": outlook_now, "outlook_then": outlook_then},
            "reserves": {"value": markers[1], "now": res_value, "then": res_then_value,
                         "now_as_of": str(res["as_of_date"])[:10] if res and res["as_of_date"] else None,
                         "then_as_of": res_then_date, "source": res["source"] if res else None,
                         "dated": res_dated, "threshold": reserve_change},
            "currency": {"value": markers[2], "now": dep["value"],
                         "then": dep_then["value"] if dep_then else None,
                         "then_end_month": dep_then["end_month"] if dep_then else None,
                         "threshold": breach_pct},
        })
        out[iso] = {
            "as_of": day,
            "I": i["score"], "J": j, "K": k, "L": l,
            "composite": n,
            "trend": p,
            "appetite_tier": appetite_tier(n["value"], p["value"], tiers),
            "components": {
                "rating": rating,
                "lic_dsa": lic_dsa,
                "rating_gap": i["gap"],
                "political_stability": ps or None,
                "reserves": {"value": res_value, "score": res_score,
                             "status": res["status"] if res else None,
                             "flag": res["flag"] if res else None,
                             "source": res["source"] if res else None,
                             "as_of_date": res["as_of_date"] if res else None,
                             "pool": res["pool"] if res else None},
                "depreciation": dep,
                "depreciation_36m": dep36,
                "volatility": vol,
                "currency": currency,
                "convertibility": rubric_level(conv["value"]) if conv else None,
                "transfer": rubric_level(trans["value"]) if trans else None,
                "entry_registration": reg_required,
                "k_as_of": k_as_of,
                "k_source": k_source,
                "repatriation": ({"score": rep_score, "as_of_date": rep["as_of_date"],
                                  "floor": str(rep["justification"] or "").startswith(FLOOR_MARKER),
                                  "justification": rep["justification"]} if rep else None),
                "regulatory_quality": rq or None,
                "rule_of_law": rl or None,
                "voice_accountability": gov.get("va") or None,
                "government_effectiveness": gov.get("ge") or None,
                "control_of_corruption": gov.get("cc") or None,
                "volatility_12m": vol12,
                "currency_review": review_state,
                "flag": flag,
                "flag_validity": validity,
                "precedents": precedents.get(iso, 0),
                "precedent_events": precedent_rows.get(iso, []),
                "precedent_window_years": exp_years,
            },
        }
        # ---- configuration ------------------------------------------------
        # The formula's composite is always kept; a market on a custom
        # configuration has `composite` (and so the stored score, the tier, the
        # snapshot) from the weighted average instead.
        record = out[iso]
        record["default_composite"] = n
        cid = assigned.get(iso)
        record["configuration"] = cid
        if cid is not None:
            if cid not in config_weights:
                config_weights[cid] = weights_of(conn, cid)
            custom = weighted_composite(indicator_scores(record), config_weights[cid],
                                        min_coverage, validity)
            record["composite"] = custom
            record["appetite_tier"] = appetite_tier(custom["value"], p["value"], tiers)
    return out

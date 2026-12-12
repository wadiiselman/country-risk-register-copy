"""The Operating Reference inputs and composite, against the real schema and seed.

One market (Kenya) is given a complete, hand-checkable set of source data; the
test then asserts each dimension, the composite, the rule-2 substitution, the
flag cap and that the engine stores only a complete market.
"""
import datetime

import pytest

from backend.operating_reference_inputs import gather_all
from backend.scoring.engine import (
    OPERATING_REFERENCE_VERSION, calculate_operating_reference)

AS_OF = datetime.date(2026, 9, 17)
# Inside the precedent window whatever its seeded length: the window is at least a
# year, and a test about flag validity should not also be a test of its length.
IN_WINDOW = (AS_OF - datetime.timedelta(days=200)).isoformat()
ISO = "KEN"


def _run(conn, source):
    return conn.execute(
        "INSERT INTO ingestion_runs (source_code, status) VALUES (?, 'SUCCESS') RETURNING id",
        (source,)).fetchone()[0]


def _mapping(conn, source, indicator):
    return conn.execute(
        "SELECT id FROM source_indicator_mappings WHERE source_code = ? AND indicator_code = ?",
        (source, indicator)).fetchone()[0]


def _obs(conn, source, indicator, rows, iso=ISO):
    run = _run(conn, source)
    mapping = _mapping(conn, source, indicator)
    conn.executemany(
        "INSERT INTO quantitative_observations "
        "(source_indicator_mapping_id, country_code, as_of_date, value, ingestion_run_id) "
        "VALUES (?, ?, ?, ?, ?)",
        [(mapping, iso, d, v, run) for d, v in rows])


def _assess(conn, indicator, value, as_of="2026-09-01", iso=ISO):
    return conn.execute(
        "INSERT INTO analyst_assessments (country_code, indicator_code, as_of_date, value, "
        "justification, analyst_id) VALUES (?, ?, ?, ?, 'test evidence', 'tester') RETURNING id",
        (iso, indicator, as_of, value)).fetchone()[0]


@pytest.fixture
def kenya(seeded_db):
    conn = seeded_db
    # I: S&P B- (bands to 3) + political stability 40 (30-50 -> 3)  => I = 3
    run = _run(conn, "TRADING_ECONOMICS")
    conn.execute(
        "INSERT INTO sovereign_rating_observations "
        "(country_code, agency, rating, outlook, as_of_date, source_code, ingestion_run_id) "
        "VALUES (?, 'S&P', 'B-', 'Stable', '2026-03-01', 'TRADING_ECONOMICS', ?)", (ISO, run))
    # L: regulatory quality 60 (50-75 -> 4), rule of law 45 (-> 3)    => L = 3
    _obs(conn, "WORLD_BANK_WGI", "POLITICAL_STABILITY_WGI", [("2024-12-31", 40.0)])
    _obs(conn, "WORLD_BANK_WGI", "REGULATORY_QUALITY_WGI", [("2024-12-31", 60.0)])
    _obs(conn, "WORLD_BANK_WGI", "RULE_OF_LAW_WGI", [("2024-12-31", 45.0)])
    # J: reserve cover 4.5 months (4 to under 6 -> 4) + a near-flat currency
    #    drifting 0.1% a month: 3-month ~0.3% (under 2 -> 5), 36-month ~3.4%
    #    (0 to under 15 -> 4); currency = (5 + 4) / 2 -> 4              => J = 4
    #    Not PERFECTLY flat [2026-12-12]: a flat rate for a currency that is not
    #    a declared peg is now withheld as administered (test_administered.py);
    #    the drift keeps it outside the 2% stabilised-arrangement band.
    _obs(conn, "OXFORD_ECONOMICS", "RESERVES_MONTHS_IMPORT", [("2026-06-30", 4.5)])
    rates, d = [], datetime.date(2023, 6, 1)
    while d < AS_OF:
        months = (d.year - 2023) * 12 + d.month - 6
        rates.append((d.isoformat(), 129.0 * (1 + 0.001 * months)))
        d += datetime.timedelta(days=1)
    _obs(conn, "FRANKFURTER", "FX_RATE_USD", rates)
    conn.commit()
    return conn


def test_dimensions_without_k_leave_the_composite_missing(kenya):
    g = gather_all(kenya, AS_OF)[ISO]
    assert (g["I"], g["J"], g["K"], g["L"]) == (3, 4, None, 3)
    assert g["composite"]["value"] is None
    assert g["composite"]["missing"] == ["K"]
    assert g["components"]["rating"]["value"] == "B-"
    assert g["components"]["depreciation"]["source"] == "FRANKFURTER"


def test_complete_market_composite(kenya):
    _assess(kenya, "CONVERTIBILITY_JUDGEMENT", "4")
    _assess(kenya, "TRANSFER_JUDGEMENT", "5")
    _assess(kenya, "ENTRY_REGISTRATION", "0")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    # K = weaker of 4 and 5 = 4.  N = ROUND((3 + 4 + 4 + 3) / 4, 1) = 3.5
    assert g["K"] == 4
    assert g["composite"]["value"] == 3.5


def test_rule_2_no_rating_scores_i_on_political_stability(kenya):
    kenya.execute("DELETE FROM sovereign_rating_observations WHERE country_code = ?", (ISO,))
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["I"] == 3
    assert g["components"]["rating_gap"] == "NO_RATING"


def test_analyst_rating_dated_after_the_agency_stands(kenya):
    kenya.execute(
        "INSERT INTO analyst_overrides (country_code, indicator_code, as_of_date, "
        "override_value, justification, analyst_id) "
        "VALUES (?, 'SOVEREIGN_RISK', '2026-09-01', 'BB', 'upgrade seen', 'tester')", (ISO,))
    kenya.commit()
    rating = gather_all(kenya, AS_OF)[ISO]["components"]["rating"]
    assert (rating["value"], rating["basis"], rating["score"]) == ("BB", "ANALYST", 4)


def _flag(conn, flag):
    conn.execute("INSERT INTO expropriation_flags (country_code, flag, as_of_date, created_by) "
                 "VALUES (?, ?, '2026-09-10', 'tester')", (ISO, flag))


def test_a_valid_flag_caps_and_an_invalid_one_does_not(kenya):
    for code, v in (("CONVERTIBILITY_JUDGEMENT", "5"), ("TRANSFER_JUDGEMENT", "5"),
                    ("ENTRY_REGISTRATION", "0")):
        _assess(kenya, code, v)
    _flag(kenya, 1)
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["flag_validity"] == "NOT_VALID_NO_PRECEDENT"
    assert g["composite"]["value"] == 3.8          # (3 + 4 + 5 + 3) / 4 = 3.75

    kenya.execute(
        "INSERT INTO expropriation_events (country_code, event_date, instrument, "
        "compensation_status, sector, created_by) "
        "VALUES (?, ?, 'test seizure', 'NONE', 'Mining', 'tester')", (ISO, IN_WINDOW))
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["flag_validity"] == "VALID"
    assert g["composite"] == {"value": 2.5, "uncapped": 3.8, "capped": True, "missing": []}


def test_engine_stores_complete_markets_only_and_withdraws_an_undone_one(kenya):
    ids = [_assess(kenya, code, v) for code, v in (
        ("CONVERTIBILITY_JUDGEMENT", "4"), ("TRANSFER_JUDGEMENT", "4"),
        ("ENTRY_REGISTRATION", "1"))]
    kenya.commit()
    result = calculate_operating_reference(AS_OF, conn=kenya)
    assert result["stored"] == [ISO]
    row = kenya.execute(
        "SELECT id, overall_score FROM composite_scores WHERE country_code = ? "
        "AND methodology_version = ? AND as_of_date = ?",
        (ISO, OPERATING_REFERENCE_VERSION, AS_OF.isoformat())).fetchone()
    assert row[1] == 3.5
    letters = [r[0] for r in kenya.execute(
        "SELECT imputation_applied FROM composite_score_inputs WHERE composite_score_id = ? "
        "ORDER BY imputation_applied", (row[0],))]
    assert letters == ["DIMENSION_I", "DIMENSION_J", "DIMENSION_K", "DIMENSION_L"]

    # Undo the transfer judgement: K is gone, so the stored composite must go.
    kenya.execute("UPDATE analyst_assessments SET voided_at = '2026-09-17', voided_by = 'tester' "
                  "WHERE id = ?", (ids[1],))
    kenya.commit()
    result = calculate_operating_reference(AS_OF, conn=kenya)
    assert result["incomplete"][ISO] == ["K"]
    assert kenya.execute(
        "SELECT COUNT(*) FROM composite_scores WHERE country_code = ? AND methodology_version = ?",
        (ISO, OPERATING_REFERENCE_VERSION)).fetchone()[0] == 0


def test_the_operating_reference_is_the_methodology_offered(seeded_db):
    offered = [r[0] for r in seeded_db.execute(
        "SELECT m.version FROM methodologies m WHERE EXISTS ("
        "  SELECT 1 FROM tier_thresholds t WHERE t.methodology_version = m.version)")]
    assert offered == [OPERATING_REFERENCE_VERSION]


# ---- K from the repatriation risk assessment, trend, appetite tier -----------
def test_k_comes_from_the_repatriation_score(kenya):
    _assess(kenya, "REPATRIATION_RISK_SCORE", "3", as_of="2026-09-14")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["K"] == 3
    assert g["components"]["k_source"] == "REPATRIATION_SHEET"
    # (3 + 4 + 3 + 3) / 4 = 3.25 -> 3.3
    assert g["composite"]["value"] == 3.3


def test_a_later_rubric_judgement_replaces_the_repatriation_score(kenya):
    _assess(kenya, "REPATRIATION_RISK_SCORE", "3", as_of="2026-09-14")
    for code, v in (("CONVERTIBILITY_JUDGEMENT", "5"), ("TRANSFER_JUDGEMENT", "5"),
                    ("ENTRY_REGISTRATION", "0")):
        _assess(kenya, code, v, as_of="2026-09-16")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert (g["K"], g["components"]["k_source"]) == (5, "RUBRIC")


def test_a_floor_score_is_flagged(kenya):
    from backend.imports.repatriation_sheet import FLOOR_MARKER
    kenya.execute(
        "INSERT INTO analyst_assessments (country_code, indicator_code, as_of_date, value, "
        "justification, analyst_id) VALUES (?, 'REPATRIATION_RISK_SCORE', '2026-09-14', '3', ?, 't')",
        (ISO, FLOOR_MARKER + " test"))
    kenya.commit()
    assert gather_all(kenya, AS_OF)[ISO]["components"]["repatriation"]["floor"] is True


def test_trend_markers_compare_with_a_year_earlier(kenya):
    # A year earlier: S&P B (band 3, outlook Stable) and 2.5 months of cover.
    run = _run(kenya, "TRADING_ECONOMICS")
    kenya.execute(
        "INSERT INTO sovereign_rating_observations "
        "(country_code, agency, rating, outlook, as_of_date, source_code, ingestion_run_id) "
        "VALUES (?, 'S&P', 'B', 'Stable', '2025-06-01', 'TRADING_ECONOMICS', ?)", (ISO, run))
    _obs(kenya, "OXFORD_ECONOMICS", "RESERVES_MONTHS_IMPORT", [("2025-06-30", 2.5)])
    _assess(kenya, "REPATRIATION_RISK_SCORE", "3", as_of="2026-09-14")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    m = g["trend"]["markers"]
    assert m["rating"]["value"] == "Stable"          # B -> B-, both band 3, Stable -> Stable
    assert m["reserves"]["value"] == "Improving"     # 2.5 -> 4.5 months
    assert m["currency"]["value"] == "Stable"        # flat currency
    assert g["trend"]["value"] == "Stable"
    assert g["appetite_tier"] == "Standard"


def test_a_named_event_overrides_the_trend_and_moves_the_tier(kenya):
    _assess(kenya, "REPATRIATION_RISK_SCORE", "1", as_of="2026-09-14")
    _assess(kenya, "TREND_OVERRIDE", "Deteriorating", as_of="2026-08-01")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    # (3 + 4 + 1 + 3) / 4 = 2.75 -> 2.8: not High risk, so no Enhanced monitoring.
    assert g["trend"]["value"] == "Deteriorating" and g["trend"]["overridden"]
    assert g["appetite_tier"] == "Standard"
    kenya.execute("INSERT INTO expropriation_events (country_code, event_date, instrument, "
                  "compensation_status, sector, created_by) "
                  "VALUES (?, ?, 'x', 'NONE', 'Mining', 't')", (ISO, IN_WINDOW))
    kenya.execute("INSERT INTO expropriation_flags (country_code, flag, as_of_date, created_by) "
                  "VALUES (?, 1, '2026-09-10', 't')", (ISO,))
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["composite"]["value"] == 2.5
    assert g["appetite_tier"] == "Enhanced monitoring"


def _replace_reserves(conn, rows):
    mapping = _mapping(conn, "OXFORD_ECONOMICS", "RESERVES_MONTHS_IMPORT")
    conn.execute("DELETE FROM quantitative_observations WHERE country_code = ? "
                 "AND source_indicator_mapping_id = ?", (ISO, mapping))
    _obs(conn, "OXFORD_ECONOMICS", "RESERVES_MONTHS_IMPORT", rows)
    conn.commit()


def _monthly(year, value, months=range(1, 13)):
    import calendar
    return [(f"{year}-{m:02d}-{calendar.monthrange(year, m)[1]:02d}", value) for m in months]


def test_an_annual_figure_repeated_monthly_is_compared_with_the_year_before(kenya):
    # Oxford repeats an annual figure across its months. The latest measured
    # figure is 2025 (4.5); a year earlier it was 2024 (6.0). Comparing "today"
    # with "a calendar year ago" would read 2025 against 2025 - always Stable.
    _replace_reserves(kenya, _monthly(2024, 6.0) + _monthly(2025, 4.5))
    m = gather_all(kenya, AS_OF)[ISO]["trend"]["markers"]["reserves"]
    assert (m["then"], m["now"]) == (6.0, 4.5)
    assert (m["then_as_of"], m["now_as_of"]) == ("2024-12-31", "2025-12-31")
    assert m["value"] == "Deteriorating"


def test_an_old_latest_figure_is_compared_with_its_own_prior_year_and_marked(kenya):
    # Latest measured is 2024: the marker compares 2023 with 2024 and says so.
    _replace_reserves(kenya, _monthly(2023, 2.0) + _monthly(2024, 3.5))
    m = gather_all(kenya, AS_OF)[ISO]["trend"]["markers"]["reserves"]
    assert (m["then"], m["now"], m["value"]) == (2.0, 3.5, "Improving")
    assert m["dated"] is True


def test_no_figure_a_year_before_leaves_the_marker_blank(kenya):
    _replace_reserves(kenya, _monthly(2025, 4.5))
    m = gather_all(kenya, AS_OF)[ISO]["trend"]["markers"]["reserves"]
    assert m["then"] is None and m["value"] is None


def test_the_currency_score_combines_three_measures(kenya):
    g = gather_all(kenya, AS_OF)[ISO]["components"]
    assert (g["depreciation"]["score"], g["depreciation_36m"]["score"]) == (5, 4)
    assert 0 < g["volatility"]["value"] < 1           # shown, not scored
    # 0.1% a month, Aug 2023 -> Aug 2026: 1 - 1.002 / 1.038 of its value lost.
    assert g["depreciation_36m"]["value"] == pytest.approx((1 - 1.002 / 1.038) * 100, abs=0.01)
    assert (g["depreciation_36m"]["start_month"], g["depreciation_36m"]["end_month"]) == ("2023-08", "2026-08")
    assert g["currency"] == 4


def test_no_rate_36_months_back_scores_currency_on_the_3_month_limb(kenya):
    # Zimbabwe's case: the series starts too late for a 36-month figure; her
    # workbook then uses the 3-month limb alone.
    mapping = _mapping(kenya, "FRANKFURTER", "FX_RATE_USD")
    kenya.execute("DELETE FROM quantitative_observations WHERE source_indicator_mapping_id = ? "
                  "AND country_code = ? AND as_of_date < '2024-06-01'", (mapping, ISO))
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["depreciation_36m"]["value"] is None
    assert g["components"]["currency"] == 5
    assert g["J"] == 4                                  # (4 + 5) / 2


# ---- Rule 2 as written [decision 2026-09-17]: current rating (agency acted within
#      36 months), else the IMF LIC-DSA, else political stability alone.
def test_a_rating_older_than_36_months_is_not_current_and_the_dsa_stands(kenya):
    kenya.execute("UPDATE sovereign_rating_observations SET as_of_date = '2022-06-01' WHERE country_code = ?", (ISO,))
    _assess(kenya, "LIC_DSA_RISK", "High", as_of="2025-11-01")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    r = g["components"]["rating"]
    assert (r["value"], r["basis"], r["score"]) == ("High", "LIC_DSA", 2)
    assert g["I"] == 2                                  # (2 + PS 3) / 2 -> 2
    assert g["components"]["rating_gap"] is None


def test_a_rating_within_36_months_is_current_even_if_older_than_last_january(kenya):
    kenya.execute("UPDATE sovereign_rating_observations SET as_of_date = '2024-03-01' WHERE country_code = ?", (ISO,))
    _assess(kenya, "LIC_DSA_RISK", "In debt distress", as_of="2025-11-01")
    kenya.commit()
    r = gather_all(kenya, AS_OF)[ISO]["components"]["rating"]
    assert (r["value"], r["score"]) == ("B-", 3)          # the agency rating, not the DSA


def test_no_current_rating_and_no_dsa_scores_political_stability_alone(kenya):
    kenya.execute("UPDATE sovereign_rating_observations SET as_of_date = '2011-04-01' WHERE country_code = ?", (ISO,))
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["rating"]["value"] is None
    assert g["components"]["rating_gap"] == "NO_RATING"
    assert g["I"] == 3


def test_oxford_no_longer_scores_the_sovereign(kenya):
    kenya.execute("DELETE FROM sovereign_rating_observations WHERE country_code = ?", (ISO,))
    _obs(kenya, "OXFORD_ECONOMICS", "SOVEREIGN_RATING_CREDR", [("2025-12-31", 5.0)])
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["rating"]["value"] is None
    assert g["components"]["rating_gap"] == "NO_RATING"


def test_a_precedent_older_than_the_window_does_not_validate_a_flag(kenya):
    """The window is seed data - ten years since 2026-09-18 [user decision]. An event older than
    it stays on the record and stops counting, so a Y flag resting only on it is NOT VALID and
    does not cap the composite."""
    window_days = kenya.execute(
        "SELECT lookback_window_days FROM methodology_indicator_configs "
        "WHERE indicator_code = 'EXPROPRIATION_RISK'").fetchone()[0]
    too_old = (AS_OF - datetime.timedelta(days=window_days + 400)).isoformat()
    for code, v in (("CONVERTIBILITY_JUDGEMENT", "5"), ("TRANSFER_JUDGEMENT", "5"),
                    ("ENTRY_REGISTRATION", "0")):
        _assess(kenya, code, v)
    _flag(kenya, 1)
    kenya.execute("INSERT INTO expropriation_events (country_code, event_date, instrument, "
                  "compensation_status, sector, created_by) "
                  "VALUES (?, ?, 'old seizure', 'NONE', 'Mining', 't')", (ISO, too_old))
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["precedents"] == 0
    assert g["components"]["flag_validity"] == "NOT_VALID_NO_PRECEDENT"
    assert g["composite"]["capped"] is False


# ---- A rate that did not move [2026-12-12, user] -----------------------------
def _flatten(conn):
    mapping = _mapping(conn, "FRANKFURTER", "FX_RATE_USD")
    conn.execute("UPDATE quantitative_observations SET value = 129.0 "
                 "WHERE source_indicator_mapping_id = ? AND country_code = ?", (mapping, ISO))
    conn.commit()


def test_a_flat_rate_that_is_not_a_peg_is_withheld_until_reviewed(kenya):
    """Sudan's case: the shilling here never moves, and KES is no declared peg."""
    _flatten(kenya)
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["currency_review"]["status"] == "WITHHELD"
    assert g["components"]["currency"] is None and g["J"] is None


def test_the_analysts_market_rate_score_releases_it(kenya):
    _flatten(kenya)
    rid = _assess(kenya, "CURRENCY_RATE_REVIEW", "2", as_of="2026-09-01")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["currency_review"]["status"] == "ANALYST_SCORE"
    assert g["components"]["currency"] == 2
    # Undo voids it: withheld again.
    kenya.execute("UPDATE analyst_assessments SET voided_at = 'x' WHERE id = ?", (rid,))
    kenya.commit()
    assert gather_all(kenya, AS_OF)[ISO]["components"]["currency_review"]["status"] == "WITHHELD"


def test_confirming_the_rate_scores_it_as_measured(kenya):
    _flatten(kenya)
    _assess(kenya, "CURRENCY_RATE_REVIEW", "CONFIRMED", as_of="2026-09-01")
    kenya.commit()
    g = gather_all(kenya, AS_OF)[ISO]
    assert g["components"]["currency_review"]["status"] == "CONFIRMED"
    assert g["components"]["currency"] == 4          # (5 + 4) / 2, as measured

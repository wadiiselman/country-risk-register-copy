"""The six WGI dimensions, their intervals, and the World Bank's significance test.

[user, 2026-12-12] The register scored three of six WGI dimensions; the other
three are now shown. Each score is reported with the 90% interval and source
count the World Bank publishes, and a year-on-year change is called
significant only when the intervals do not overlap (WGI 2026 methodology,
section 4) - the rest is within the margin of error.
"""
import pandas as pd
import pytest

from backend.governance import dimensions, significance


def _rows(code, series, name, years):
    """years: {year: (score, lb, ub, sources)}"""
    out = []
    for y, (sc, lb, ub, n) in years.items():
        d = f"{y}-12-31"
        out += [
            {"code": code, "series": f"GOV_WGI_{series}.SC", "name": f"{name} - WGI Governance Score",
             "category": "Political", "value": sc, "as_of_date": d},
            {"code": code + "_LB", "series": f"GOV_WGI_{series}.SC_LB", "name": "lb",
             "category": "WGI detail", "value": lb, "as_of_date": d},
            {"code": code + "_UB", "series": f"GOV_WGI_{series}.SC_UB", "name": "ub",
             "category": "WGI detail", "value": ub, "as_of_date": d},
            {"code": code + "_SOURCES", "series": f"GOV_WGI_{series}.SR", "name": "n",
             "category": "WGI detail", "value": n, "as_of_date": d},
        ]
    return out


def test_significance_needs_non_overlapping_intervals():
    assert significance({"lb": 50, "ub": 60}, {"lb": 40, "ub": 49}) == "improved"
    assert significance({"lb": 30, "ub": 39}, {"lb": 40, "ub": 49}) == "declined"
    assert significance({"lb": 45, "ub": 55}, {"lb": 40, "ub": 49}) == "within margin"


def test_a_large_point_move_inside_the_margin_is_not_significant():
    """Eight points up, but the intervals overlap: not a real change."""
    assert significance({"lb": 40, "ub": 60, "score": 50},
                        {"lb": 32, "ub": 52, "score": 42}) == "within margin"


def test_nothing_to_compare():
    assert significance({"lb": 1, "ub": 2}, None) is None
    assert significance({"lb": None, "ub": 2}, {"lb": 1, "ub": 2}) is None


def test_dimensions_latest_year_interval_sources_and_change():
    rows = _rows("RULE_OF_LAW_WGI", "RL", "Rule of Law",
                 {2024: (40.0, 35.0, 45.0, 9), 2025: (42.5, 37.0, 48.0, 10)})
    (d,) = dimensions(rows)
    assert (d["year"], d["score"], d["lb"], d["ub"], d["sources"]) == (2025, 42.5, 37.0, 48.0, 10)
    assert d["previous"]["year"] == 2024
    assert d["change"] == pytest.approx(2.5)
    assert d["significance"] == "within margin"
    assert d["name"] == "Rule of Law"


def test_the_world_banks_order_not_alphabetical():
    rows = (_rows("CONTROL_OF_CORRUPTION_WGI", "CC", "Control of Corruption", {2025: (30, 25, 35, 8)})
            + _rows("VOICE_ACCOUNTABILITY_WGI", "VA", "Voice and Accountability", {2025: (30, 25, 35, 8)})
            + _rows("POLITICAL_STABILITY_WGI", "PV", "Political Stability", {2025: (30, 25, 35, 8)}))
    assert [d["letter"] for d in dimensions(rows)] == ["VA", "PV", "CC"]


def test_detail_series_are_never_dimensions():
    rows = _rows("RULE_OF_LAW_WGI", "RL", "Rule of Law", {2025: (40, 35, 45, 9)})
    assert len(dimensions(rows)) == 1


def test_a_first_year_has_no_change():
    (d,) = dimensions(_rows("RULE_OF_LAW_WGI", "RL", "Rule of Law", {2025: (40, 35, 45, 9)}))
    assert d["change"] is None and d["significance"] is None


def test_nulls_through_pandas_are_missing_not_values():
    """to_dict() turns NULL into NaN (SPEC.md, the undo trap)."""
    rows = _rows("RULE_OF_LAW_WGI", "RL", "Rule of Law", {2025: (40.0, None, None, None)})
    rows = pd.DataFrame(rows).to_dict("records")
    (d,) = dimensions(rows)
    assert d["lb"] is None and d["ub"] is None and d["sources"] is None


def test_seed_defines_all_six_dimensions_and_their_detail(seeded_db):
    codes = {c for (c,) in seeded_db.execute(
        "SELECT indicator_code FROM source_indicator_mappings WHERE source_code = 'WORLD_BANK_WGI'")}
    for dim in ("VOICE_ACCOUNTABILITY", "POLITICAL_STABILITY", "GOVERNMENT_EFFECTIVENESS",
                "REGULATORY_QUALITY", "RULE_OF_LAW", "CONTROL_OF_CORRUPTION"):
        for suffix in ("_WGI", "_WGI_LB", "_WGI_UB", "_WGI_SOURCES"):
            assert dim + suffix in codes, dim + suffix


def test_the_new_three_do_not_score(seeded_db):
    """Shown, not scored: the composite reads only the three it always has."""
    from backend.operating_reference_inputs import INPUT_INDICATORS
    for code in ("VOICE_ACCOUNTABILITY_WGI", "GOVERNMENT_EFFECTIVENESS_WGI",
                 "CONTROL_OF_CORRUPTION_WGI"):
        assert code not in INPUT_INDICATORS
        (role,) = seeded_db.execute(
            "SELECT role FROM signal_rules WHERE indicator_code = ?", (code,)).fetchone()
        assert role == "context"

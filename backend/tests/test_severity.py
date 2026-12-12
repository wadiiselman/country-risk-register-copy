"""Critical / Material / Minor - the grading the Signals page uses.

[user, 2026-12-12] Three tiers; a composite move of 0.3 or more as displayed
is Critical; "twice the normal move" makes an indicator change Material; and a
change of scoring configuration is a method effect, never an alert.
"""
import pytest

from backend.severity import (
    CRITICAL, DETERIORATION, IMPROVEMENT, MATERIAL, MINOR,
    compare_snapshots, crossed, currency_crash, indicator_tier, past_changes,
    rating_tier, robust_z, summary,
)

P = {"SEVERITY_COMPOSITE_CRITICAL": 0.3, "SEVERITY_ROBUST_Z_MATERIAL": 2,
     "SEVERITY_MIN_HISTORY": 8, "CURRENCY_CRASH_PCT": 25,
     "CURRENCY_CRASH_ACCELERATION_PP": 10, "RATING_DISTRESS_NOTCH": 6,
     "RATING_CRITICAL_NOTCHES": 2, "RESERVES_CRITICAL_MONTHS": 3}


# ------------------------------------------------------------ robust z
def test_robust_z_measures_against_the_indicators_own_moves():
    history = [-1, 1, -2, 2, -1, 1, 0, 0, -1, 1]     # typical move ~1
    assert robust_z(5.0, history, 8) == pytest.approx(5 / 1.4826, rel=1e-3)


def test_a_few_past_crises_do_not_inflate_the_typical_move():
    calm = [-1, 1, -1, 1, -1, 1, -1, 1, 0, 0]
    stormy = calm + [40, -35]                       # two crisis moves
    assert robust_z(5.0, stormy, 8) == pytest.approx(robust_z(5.0, calm, 8), rel=0.3)


def test_too_little_history_says_nothing():
    assert robust_z(5.0, [1, -1, 2], 8) is None


def test_a_series_that_never_moved_says_nothing():
    assert robust_z(5.0, [0] * 12, 8) is None


def test_past_changes_use_the_same_window():
    pts = [(f"2026-{m:02d}-28", float(m)) for m in range(1, 13)]
    ch = past_changes(pts, window_days=90, tolerance_days=10, measure="ABS")
    assert ch and all(c == pytest.approx(3.0) for c in ch)


# ------------------------------------------------------------ indicators
RULE = {"significance_test": "ROBUST_Z", "critical_level": None, "role": "scored"}
HIST = [-0.2, 0.2, -0.1, 0.1, -0.3, 0.3, 0.0, 0.1, -0.1, 0.2]


def test_within_normal_range_is_minor():
    tier, reasons, _ = indicator_tier({"change": 0.25, "previous": 5, "latest": 5.25},
                                      RULE, HIST, P)
    assert tier == MINOR and "within its normal range" in reasons[0]


def test_twice_the_normal_move_is_material():
    tier, reasons, z = indicator_tier({"change": -1.5, "previous": 5, "latest": 3.5},
                                      RULE, HIST, P)
    assert tier == MATERIAL and abs(z) >= 2


def test_crossing_three_months_with_an_unusual_move_is_critical():
    rule = dict(RULE, critical_level=3)
    tier, reasons, _ = indicator_tier({"change": -1.5, "previous": 4, "latest": 2.5},
                                      rule, HIST, P)
    assert tier == CRITICAL and reasons[0] == "crossed 3 (below)"


def test_a_breach_by_a_small_move_is_material_never_minor():
    rule = dict(RULE, critical_level=3)
    tier, _, _ = indicator_tier({"change": -0.1, "previous": 3.05, "latest": 2.95},
                                rule, HIST, P)
    assert tier == MATERIAL


def test_wgi_inside_the_margin_of_error_is_minor_however_large():
    rule = {"significance_test": "WGI_INTERVAL"}
    tier, reasons, _ = indicator_tier({"change": 6.0, "previous": 40, "latest": 46},
                                      rule, [], P, wgi_significance="within margin")
    assert tier == MINOR and "margin of error" in reasons[0]


def test_wgi_outside_the_margin_is_material():
    rule = {"significance_test": "WGI_INTERVAL"}
    tier, _, _ = indicator_tier({"change": 9.0}, rule, [], P, wgi_significance="declined")
    assert tier == MATERIAL


@pytest.mark.parametrize("level,before,after,expected", [
    (3, 3.2, 2.8, "below"), (3, 2.8, 3.2, "above"), (3, 3.0, 2.99, "below"),
    (3, 2.99, 3.0, "above"), (3, 3.5, 3.1, None), (None, 4, 2, None)])
def test_crossed(level, before, after, expected):
    assert crossed(level, before, after) == expected


# ------------------------------------------------------------ ratings
@pytest.mark.parametrize("before,after,tier", [
    (8, 7, MATERIAL),          # B -> B-, one notch
    (8, 6, CRITICAL),          # B -> CCC+, two notches and into distress
    (7, 6, CRITICAL),          # B- -> CCC+, into distress
    (6, 7, CRITICAL),          # out of distress
    (3, 1, CRITICAL),          # default
    (12, 11, MATERIAL),
    (8, 8, None)])
def test_rating_tier(before, after, tier):
    assert rating_tier(before, after, P)[0] == tier


# ------------------------------------------------------------ currency crash
def _months(rates):
    return [(f"{2024 + (i // 12)}-{(i % 12) + 1:02d}-28", r) for i, r in enumerate(rates)]


def test_currency_crash_frankel_rose():
    rates = [100] * 13 + [100 + 3 * k for k in range(1, 13)]     # +36% in the last year
    crash = currency_crash(_months(rates), P)
    assert crash and crash["depreciation_pct"] == pytest.approx(36.0)


def test_steady_high_depreciation_is_not_a_crash():
    """30% a year two years running: depreciation, not an acceleration."""
    rates = [100 * (1.3 ** (i / 12)) for i in range(25)]
    assert currency_crash(_months(rates), P) is None


def test_not_enough_months():
    assert currency_crash(_months([100] * 20), P) is None


# ------------------------------------------------------------ scores
def snap(**kw):
    base = {"composite": 3.0, "band": "Good", "appetite_tier": "Standard",
            "i_score": 3, "j_score": 3, "k_score": 3, "l_score": 3,
            "rating": "B", "reserves_months": 4.0, "configuration": "operating-reference"}
    base.update(kw)
    return base


def test_no_change_no_row():
    assert compare_snapshots({"EGY": snap()}, {"EGY": snap()}, P) == []


def test_band_change_is_critical():
    (c,) = compare_snapshots({"EGY": snap()}, {"EGY": snap(band="Moderate", composite=2.9)}, P)
    assert c["severity"] == CRITICAL and c["direction"] == DETERIORATION


def test_point_three_is_critical_on_the_displayed_composite():
    """2.75 displays 2.8; one dimension point down gives 2.5: a 0.3 move."""
    (c,) = compare_snapshots({"X": snap(composite=2.75, band="Moderate")},
                             {"X": snap(composite=2.5, band="Moderate", j_score=2)}, P)
    assert c["delta"] == pytest.approx(-0.3) and c["severity"] == CRITICAL


def test_point_two_with_a_dimension_move_is_material():
    """3.25 displays 3.3; one point up gives 3.5: 0.2 - the rounding case."""
    (c,) = compare_snapshots({"X": snap(composite=3.25)},
                             {"X": snap(composite=3.5, l_score=4)}, P)
    assert c["delta"] == pytest.approx(0.2) and c["severity"] == MATERIAL
    assert c["direction"] == IMPROVEMENT


def test_inputs_moving_without_a_score_change_are_minor():
    (c,) = compare_snapshots({"X": snap()}, {"X": snap(reserves_months=4.4)}, P)
    assert c["severity"] == MINOR and c["direction"] == IMPROVEMENT


def test_reserves_crossing_three_months_is_critical():
    (c,) = compare_snapshots({"X": snap()}, {"X": snap(reserves_months=2.9)}, P)
    assert c["severity"] == CRITICAL and "IMF" in " ".join(c["reasons"])


def test_appetite_tier_change_is_critical():
    (c,) = compare_snapshots({"X": snap()}, {"X": snap(appetite_tier="Restricted")}, P)
    assert c["severity"] == CRITICAL


def test_valid_expropriation_flag_is_critical():
    (c,) = compare_snapshots(
        {"X": snap(expropriation_flag=0, flag_validity=None)},
        {"X": snap(expropriation_flag=1, flag_validity="VALID")}, P)
    assert c["severity"] == CRITICAL


def test_an_agency_downgrade_into_distress_is_critical():
    notches = {"B": 8, "B-": 7, "CCC+": 6}
    acts = {"X": [{"agency": "S&P", "before": "B-", "after": "CCC+", "date": "2026-11-01"}]}
    (c,) = compare_snapshots({"X": snap(rating="B-")}, {"X": snap(rating="CCC+")}, P,
                             notch_of=notches, actions=acts)
    assert c["severity"] == CRITICAL
    assert "S&P downgrade B- → CCC+" in " ".join(c["reasons"])


def test_the_selection_switching_agency_is_not_a_rating_action():
    """Tunisia, end-Q3 2026 -> December: Fitch's B- aged out of the 90-day
    window and Moody's Caa1, unchanged since February 2025, became the weakest.
    No agency acted; it must not read "into distress"."""
    notches = {"B-": 7, "Caa1": 6}
    (c,) = compare_snapshots({"X": snap(rating="B-")}, {"X": snap(rating="Caa1")}, P,
                             notch_of=notches, actions={})
    text = " ".join(c["reasons"])
    assert "no agency changed its rating" in text and "distress" not in text
    assert c["severity"] == MINOR


def test_a_configuration_change_is_a_method_effect_not_an_alert():
    """[user] reweighting moves scores without anything happening in the country."""
    (c,) = compare_snapshots(
        {"X": snap()},
        {"X": snap(composite=2.0, band="High risk", configuration="analyst profile 7")}, P)
    assert c["attribution"] == "configuration"
    assert c["severity"] is None and c["direction"] is None
    assert summary([c]) == {CRITICAL: 0, MATERIAL: 0, MINOR: 0, "configuration": 1}


def test_worst_first():
    out = compare_snapshots(
        {"A": snap(), "B": snap(), "C": snap()},
        {"A": snap(reserves_months=4.4),                       # minor
         "B": snap(band="Moderate", composite=2.9),             # critical
         "C": snap(composite=3.25, l_score=4)}, P)               # material
    assert [c["iso"] for c in out] == ["B", "C", "A"]


def test_nulls_from_pandas_are_not_changes():
    import math
    (c,) = compare_snapshots({"X": snap(rating_score=math.nan, band="Good")},
                             {"X": snap(rating_score=None, reserves_months=4.4)}, P)
    assert [i["key"] for i in c["inputs"]] == ["reserves_months"]


def test_a_downgrade_is_named_a_downgrade_even_when_the_weakest_rating_rises():
    """Cameroon: Fitch cut B -> B-, while the rating used for scoring rose from
    Caa1 to B- because Moody's aged out of the window. The row must name the
    downgrade, not report a better rating."""
    notches = {"B": 8, "B-": 7, "Caa1": 6}
    acts = {"X": [{"agency": "Fitch", "before": "B", "after": "B-", "date": "2026-10-16"}]}
    (c,) = compare_snapshots({"X": snap(rating="Caa1")}, {"X": snap(rating="B-")}, P,
                             notch_of=notches, actions=acts)
    assert "Fitch downgrade B → B-" in " ".join(c["reasons"])


def test_a_crossing_on_an_unscored_source_is_noted_not_escalated():
    """Equatorial Guinea, 2026-12: FRED's goods-and-services cover crossed 3
    months on a normal move. The register does not score FRED: Minor, noted."""
    rule = {"significance_test": "ROBUST_Z", "critical_level": 3, "role": "context"}
    tier, reasons, _ = indicator_tier({"change": -0.1, "previous": 3.05, "latest": 2.95},
                                      rule, HIST, P)
    assert tier == MINOR and "unscored source" in reasons[0]


def test_one_alert_per_concept_the_scored_figure_leads():
    from backend.severity import group_by_concept
    sigs = [
        {"indicator_code": "RES_WDI", "role": "context", "severity": MATERIAL,
         "change": 2.7, "name": "WDI", "headline": "+2.69", "verdict": "GREEN"},
        {"indicator_code": "RES_OX", "role": "scored", "severity": MINOR,
         "change": 0.4, "name": "Oxford", "headline": "+0.4", "verdict": "GREEN"},
        {"indicator_code": "FX", "role": "scored", "severity": MATERIAL,
         "change": 12.8, "name": "FX", "headline": "+12.8%", "verdict": "RED"},
    ]
    out = group_by_concept(sigs, {"RES_WDI": "RESERVE_COVER", "RES_OX": "RESERVE_COVER"})
    assert len(out) == 2
    lead = next(s for s in out if s["indicator_code"] == "RES_OX")
    assert lead["severity"] == MINOR                 # the scored figure decides
    assert [a["name"] for a in lead["also"]] == ["WDI"]


def test_without_a_scored_member_the_most_serious_leads():
    from backend.severity import group_by_concept
    sigs = [{"indicator_code": "A", "role": "context", "severity": MINOR, "change": 1},
            {"indicator_code": "B", "role": "context", "severity": MATERIAL, "change": 1}]
    (lead,) = group_by_concept(sigs, {"A": "C", "B": "C"})
    assert lead["indicator_code"] == "B" and lead["severity"] == MATERIAL


def test_two_agencies_acting_stay_two_alerts():
    """Mozambique, 2026: Moody's and S&P both downgraded - two events, one code."""
    from backend.severity import group_by_concept
    sigs = [{"indicator_code": "SOVEREIGN_RATING_ACTION", "source": "Moody's",
             "severity": MATERIAL, "role": "scored"},
            {"indicator_code": "SOVEREIGN_RATING_ACTION", "source": "S&P",
             "severity": MATERIAL, "role": "scored"}]
    assert len(group_by_concept(sigs, {})) == 2


def test_an_upgrade_row_is_green_when_the_composite_does_not_move():
    """Burkina Faso, end-Q3 -> December 2026: S&P upgrade, composite unchanged,
    the currency a little weaker. The row is about the upgrade."""
    notches = {"CCC+": 6, "B-": 7}
    acts = {"X": [{"agency": "S&P", "before": "CCC+", "after": "B-", "date": "2026-11-06"}]}
    (c,) = compare_snapshots({"X": snap(rating="CCC+", depreciation_3m=2.0)},
                             {"X": snap(rating="B-", depreciation_3m=5.0)}, P,
                             notch_of=notches, actions=acts)
    assert c["severity"] == CRITICAL and c["direction"] == IMPROVEMENT


def test_a_reserve_pool_moving_is_one_alert():
    """WAEMU 2025: Oxford's cover roughly doubled for every member - one event."""
    from backend.severity import group_pooled
    items = [("SEN", {"indicator_code": "RES", "severity": CRITICAL, "verdict": "GREEN",
                      "headline": "+2.87"}),
             ("TGO", {"indicator_code": "RES", "severity": CRITICAL, "verdict": "GREEN",
                      "headline": "+2.72"}),
             ("BEN", {"indicator_code": "RES", "severity": MATERIAL, "verdict": "GREEN",
                      "headline": "+3.44"}),
             ("UGA", {"indicator_code": "FX", "severity": MATERIAL, "verdict": "RED"})]
    out = group_pooled(items, {"SEN": "BCEAO", "TGO": "BCEAO", "BEN": "BCEAO"},
                       {"RES": "RESERVE_COVER"})
    assert len(out) == 2
    key, union = next((k, s) for k, s in out if isinstance(k, tuple))
    assert set(key) == {"SEN", "TGO", "BEN"} and union["severity"] == CRITICAL
    assert "one union-level change" in union["severity_reasons"][0]


def test_a_single_pool_member_stays_a_national_alert():
    from backend.severity import group_pooled
    out = group_pooled([("SEN", {"indicator_code": "RES", "severity": MINOR})],
                       {"SEN": "BCEAO"}, {"RES": "RESERVE_COVER"})
    assert out[0][0] == "SEN"

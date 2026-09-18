"""Operating Reference v1.0 section 6 (trend) and section 7 (appetite tier).

The expected values follow the document's table and the Run workbook's own
formulas (Scoring!Q:U), which spell out the edge cases the prose leaves open.
"""
import pytest

from backend.scoring.trend import (
    appetite_tier, marker_currency, marker_rating, marker_reserves, trend)

RANKS = {"Positive": 3, "Stable": 2, "None": 2, "Negative": 1, "Watch negative": 0}
TIERS = [
    {"tier_name": "ExCo pre-approval", "sort_order": 1, "max_composite": 1.5, "requires_trend": None},
    {"tier_name": "Enhanced monitoring", "sort_order": 2, "max_composite": 2.5, "requires_trend": "Deteriorating"},
    {"tier_name": "High risk - IC notification", "sort_order": 3, "max_composite": 2.5, "requires_trend": None},
    {"tier_name": "Standard", "sort_order": 4, "max_composite": 5.0, "requires_trend": None},
]


# ---- Marker 1: rating action or outlook --------------------------------------
@pytest.mark.parametrize("now, then, out_now, out_then, expected", [
    (4, 3, "Stable", "Stable", "Improving"),          # upgrade
    (2, 3, "Stable", "Stable", "Deteriorating"),      # downgrade
    (3, 3, "Positive", "Stable", "Improving"),        # outlook revised upward
    (3, 3, "Negative", "Stable", "Deteriorating"),    # outlook revised downward
    (3, 3, "Watch negative", "Negative", "Deteriorating"),
    (3, 3, "Stable", "Stable", "Stable"),
    (3, 3, None, "Stable", "Stable"),                 # an unknown outlook ranks as None
    (3, 3, "Stable", None, "Stable"),
])
def test_marker_rating(now, then, out_now, out_then, expected):
    assert marker_rating(now, then, out_now, out_then, RANKS) == expected


def test_marker_rating_needs_both_scores():
    assert marker_rating(None, 3, "Stable", "Stable", RANKS) is None
    assert marker_rating(3, None, "Stable", "Stable", RANKS) is None


# ---- Marker 2: reserve cover -------------------------------------------------
@pytest.mark.parametrize("now, then, expected", [
    (5.2, 4.0, "Improving"),       # more than one month up
    (3.0, 4.1, "Deteriorating"),   # more than one month down
    (5.0, 4.0, "Stable"),          # exactly one month is not MORE than one
    (3.0, 4.0, "Stable"),
    (4.2, 4.0, "Stable"),
])
def test_marker_reserves(now, then, expected):
    assert marker_reserves(now, then, 1) == expected


def test_marker_reserves_needs_both():
    assert marker_reserves(None, 4.0, 1) is None
    assert marker_reserves(4.0, None, 1) is None


# ---- Marker 3: currency ------------------------------------------------------
@pytest.mark.parametrize("now, then, expected", [
    (12.0, 3.0, "Deteriorating"),   # a breach now
    (12.0, 15.0, "Deteriorating"),  # still breaching
    (4.0, 15.0, "Improving"),       # no breach, following a prior breach
    (4.0, 3.0, "Stable"),
    (10.0, 3.0, "Stable"),          # 10 is not ABOVE 10
    (4.0, None, "Stable"),          # no prior figure: nothing to recover from
])
def test_marker_currency(now, then, expected):
    assert marker_currency(now, then, 10) == expected


def test_marker_currency_needs_a_current_figure():
    assert marker_currency(None, 15.0, 10) is None


# ---- P: the trend ------------------------------------------------------------
@pytest.mark.parametrize("markers, expected", [
    (["Improving", "Improving", "Stable"], "Improving"),
    (["Improving", "Improving", "Improving"], "Improving"),
    (["Deteriorating", "Deteriorating", "Stable"], "Deteriorating"),
    (["Improving", "Improving", "Deteriorating"], "Stable"),   # both ways
    (["Improving", "Stable", "Stable"], "Stable"),
    (["Deteriorating", "Stable", "Stable"], "Stable"),
    (["Stable", "Stable", "Stable"], "Stable"),
])
def test_trend(markers, expected):
    assert trend(markers)["value"] == expected


def test_trend_needs_all_three_markers():
    # Scoring!T: fewer than three computable markers leaves the trend blank.
    t = trend(["Deteriorating", "Deteriorating", None])
    assert t["value"] is None
    assert t["missing_markers"] == [3]


def test_a_named_event_overrides_the_computed_trend():
    t = trend(["Improving", "Improving", "Stable"],
              override={"value": "Deteriorating", "event": "Coup", "as_of_date": "2026-08-01"})
    assert t["value"] == "Deteriorating"
    assert t["computed"] == "Improving"
    assert t["overridden"] is True


def test_an_override_applies_even_when_markers_are_missing():
    t = trend([None, None, None], override={"value": "Improving", "event": "Sanctions lifted",
                                            "as_of_date": "2026-05-01"})
    assert t["value"] == "Improving"


# ---- Q: appetite tier --------------------------------------------------------
@pytest.mark.parametrize("n, p, expected", [
    (1.5, "Stable", "ExCo pre-approval"),
    (1.2, "Deteriorating", "ExCo pre-approval"),
    (2.5, "Deteriorating", "Enhanced monitoring"),
    (2.0, "Deteriorating", "Enhanced monitoring"),
    (2.5, "Stable", "High risk - IC notification"),
    (1.6, None, "High risk - IC notification"),
    (2.6, "Deteriorating", "Standard"),
    (4.8, "Improving", "Standard"),
])
def test_appetite_tier(n, p, expected):
    assert appetite_tier(n, p, TIERS) == expected


def test_no_composite_no_tier():
    assert appetite_tier(None, "Deteriorating", TIERS) is None


def test_tier_order_comes_from_sort_order_not_list_order():
    assert appetite_tier(2.0, "Deteriorating", list(reversed(TIERS))) == "Enhanced monitoring"

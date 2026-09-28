"""A signal fires on a real move, in the right colour, or not at all.

The rule these pin: what counts as a deterioration is the INDICATOR's, not the
arithmetic's. Reserves falling is bad, an exchange rate rising is bad, an EPRE
score rising is bad, and a governance score rising is good - the same signed
change means opposite things, and a signal system that gets this backwards is
worse than none.
"""
import datetime

import pytest

from backend.signals import (
    GREEN,
    RED,
    UP_BAD,
    UP_GOOD,
    change_for,
    classify,
    comparison_point,
    describe,
    signal_for,
)

RESERVE_BANDS = [
    {"lower_bound": 6.0, "upper_bound": None, "input_value_exact": None, "score": 5.0},
    {"lower_bound": 4.0, "upper_bound": 6.0, "input_value_exact": None, "score": 4.0},
    {"lower_bound": 3.0, "upper_bound": 4.0, "input_value_exact": None, "score": 3.0},
    {"lower_bound": 2.0, "upper_bound": 3.0, "input_value_exact": None, "score": 2.0},
    {"lower_bound": None, "upper_bound": 2.0, "input_value_exact": None, "score": 1.0},
]

RESERVES_RULE = {"indicator_code": "RESERVES_MONTHS_IMPORT", "window_days": 365,
                 "tolerance_days": 60, "measure": "ABS", "direction": UP_GOOD,
                 "red_move": 1.0, "green_move": 1.0, "watch_bands": 1,
                 "role": "scored", "note": None}
FX_RULE = {"indicator_code": "FX_RATE_USD", "window_days": 90,
           "tolerance_days": 10, "measure": "PCT", "direction": UP_BAD,
           "red_move": 10.0, "green_move": 10.0, "watch_bands": 0,
           "role": "scored", "note": None}


def monthly(values, start=datetime.date(2025, 6, 30), step=30):
    day = start
    out = []
    for v in values:
        out.append((day.isoformat(), v))
        day += datetime.timedelta(days=step)
    return out


# ---- direction ----------------------------------------------------------

def test_a_fall_in_something_where_up_is_good_is_red():
    assert classify(-1.5, UP_GOOD, 1.0, 1.0) == RED
    assert classify(+1.5, UP_GOOD, 1.0, 1.0) == GREEN


def test_a_rise_in_something_where_up_is_bad_is_red():
    """An exchange rate rising is a depreciation; an EPRE score rising is worse."""
    assert classify(+12.0, UP_BAD, 10.0, 10.0) == RED
    assert classify(-12.0, UP_BAD, 10.0, 10.0) == GREEN


def test_a_move_under_the_threshold_is_not_a_signal():
    assert classify(0.9, UP_GOOD, 1.0, 1.0) is None
    assert classify(-0.9, UP_GOOD, 1.0, 1.0) is None


def test_a_threshold_exactly_met_fires():
    assert classify(-1.0, UP_GOOD, 1.0, 1.0) == RED


def test_an_indicator_can_report_only_bad_news():
    assert classify(-30.0, UP_BAD, 25.0, None) is None
    assert classify(+30.0, UP_BAD, 25.0, None) == RED


def test_nothing_to_measure_is_not_a_signal():
    assert classify(None, UP_GOOD, 1.0, 1.0) is None


# ---- the comparison point ----------------------------------------------

def test_the_comparison_is_the_observation_a_window_back():
    points = monthly([4.0, 3.8, 3.6, 3.4, 3.2, 3.0, 2.9, 2.8, 2.7, 2.6, 2.5, 2.4, 2.3])
    chosen = comparison_point(points, 365, 60)
    assert chosen is not None and chosen[1] == 4.0        # twelve months earlier


def test_no_observation_near_the_window_means_no_signal():
    """Two readings a month apart cannot answer a year-on-year question."""
    points = monthly([4.0, 2.0])
    assert comparison_point(points, 365, 60) is None
    assert signal_for(RESERVES_RULE, points, RESERVE_BANDS) is None


def test_one_observation_is_never_a_signal():
    assert signal_for(RESERVES_RULE, [("2026-06-30", 3.0)], RESERVE_BANDS) is None


# ---- whole signals ------------------------------------------------------

def test_a_year_on_year_reserve_fall_is_red_and_says_what_moved():
    points = monthly([4.6] + [4.5] * 11 + [3.1])
    signal = signal_for(RESERVES_RULE, points, RESERVE_BANDS)
    assert signal["verdict"] == RED
    assert signal["latest"] == 3.1 and signal["previous"] == 4.6
    assert signal["change"] == pytest.approx(-1.5)
    assert signal["role"] == "scored"
    assert "3.1" not in describe(signal)          # the phrase is the MOVE
    assert describe(signal, "months").startswith("-1.5 months")


def test_a_small_move_that_crosses_a_band_is_still_a_signal():
    """3.1 -> 2.9 is a tenth of the threshold and costs the market a score."""
    points = monthly([3.1] + [3.0] * 11 + [2.9])
    signal = signal_for(RESERVES_RULE, points, RESERVE_BANDS)
    assert signal["verdict"] == RED
    assert signal["band_changed"] is True
    assert (signal["band_from"], signal["band_to"]) == (3.0, 2.0)


def test_a_small_move_inside_one_band_is_not_a_signal():
    points = monthly([4.9] + [4.5] * 11 + [4.1])
    assert signal_for(RESERVES_RULE, points, RESERVE_BANDS) is None


def test_a_band_crossing_upwards_is_green():
    points = monthly([2.9] + [3.0] * 11 + [3.1])
    signal = signal_for(RESERVES_RULE, points, RESERVE_BANDS)
    assert signal["verdict"] == GREEN and signal["band_changed"] is True


def test_bands_are_ignored_where_the_rule_says_so():
    """FX has no band table of its own here - the depreciation score does."""
    points = monthly([100.0] + [105.0] * 2 + [118.0], step=30)
    signal = signal_for(FX_RULE, points, RESERVE_BANDS)
    assert signal["verdict"] == RED
    assert signal["band_changed"] is False
    assert signal["change"] == pytest.approx(18.0)


def test_a_percentage_move_needs_a_non_zero_base():
    assert change_for(0.0, 5.0, "PCT") is None
    assert change_for(0.0, 5.0, "ABS") == 5.0


def test_the_phrase_names_both_dates_and_the_band_change():
    points = monthly([3.1] + [3.0] * 11 + [2.9])
    text = describe(signal_for(RESERVES_RULE, points, RESERVE_BANDS), "months")
    assert "2025-06-30" in text and "band 3" in text and "2" in text


# ---- present tense ------------------------------------------------------

def test_a_series_that_stopped_years_ago_is_not_news():
    """Zimbabwe: its latest measured inflation is 2022, so a 2021 -> 2022 move
    must not be reported in 2026 as something that happened."""
    from backend.signals import is_current

    as_of = datetime.date(2026, 9, 28)
    assert is_current("2025-12-31", as_of, 400, 200) is True
    assert is_current("2022-12-31", as_of, 400, 200) is False


def test_the_freshness_gate_follows_the_window():
    from backend.signals import is_current

    as_of = datetime.date(2026, 9, 28)
    # A three-month rule tolerates a value a few months old, not a year.
    assert is_current("2026-07-31", as_of, 90, 10) is True
    assert is_current("2025-09-30", as_of, 90, 10) is False


def test_an_unreadable_date_is_not_current_rather_than_crashing():
    from backend.signals import is_current

    assert is_current(None, datetime.date(2026, 9, 28), 90, 10) is False
    assert is_current("not a date", datetime.date(2026, 9, 28), 90, 10) is False

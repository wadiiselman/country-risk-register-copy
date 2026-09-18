"""
Tests for the worst rolling three-month depreciation - Operating Reference v1.0.

The document: "Monthly official rate against the United States dollar; the
register computes the worst rolling three-month depreciation in the last 12
months." Scored 20%+ = 1 down to under 2% = 5.

Three decisions, made 2026-09-17, that these tests pin down:

  * VALUE LOST, not rate rise: 1 - rate_then / rate_now. A dollar going from
    100 to 125 local units means the currency lost 20% of its value - what
    "depreciated 20%" ordinarily means - whereas the rate rose 25%. The two
    put Ethiopia, South Sudan and Tanzania in different bands today.
  * MONTH-END rates from ONE source, never spliced. A month-average would
    smooth away the very moves this measures.
  * COMPLETE months only. The current month has not ended; its last
    observation so far is not a month-end rate.
"""
import datetime as dt

import pytest

from backend.scoring.depreciation import (
    depreciation,
    month_end_rates,
    rolling_depreciations,
    worst_depreciation,
)

TODAY = dt.date(2026, 9, 17)


def series(month_values, day=28):
    """[(date, rate)] with one observation on `day` of each 'YYYY-MM'."""
    return [(f"{ym}-{day:02d}", v) for ym, v in month_values]


class TestFormula:
    def test_value_lost_not_rate_rise(self):
        # 100 -> 125 local per USD: the currency lost 20% of its value.
        assert depreciation(100.0, 125.0) == pytest.approx(20.0)

    def test_appreciation_is_negative(self):
        assert depreciation(100.0, 80.0) == pytest.approx(-25.0)

    def test_no_change_is_zero(self):
        assert depreciation(50.0, 50.0) == 0.0

    @pytest.mark.parametrize("then,now", [(None, 1.0), (1.0, None), (0.0, 1.0), (1.0, 0.0),
                                          (-1.0, 1.0)])
    def test_a_missing_or_impossible_rate_is_none(self, then, now):
        assert depreciation(then, now) is None


class TestMonthEnds:
    def test_the_last_observation_of_each_month(self):
        obs = [("2026-05-03", 10.0), ("2026-05-29", 11.0), ("2026-05-15", 10.5),
               ("2026-06-30", 12.0)]
        ends = month_end_rates(obs, today=TODAY)
        assert ends["2026-05"] == ("2026-05-29", 11.0)
        assert ends["2026-06"] == ("2026-06-30", 12.0)

    def test_the_current_month_is_not_a_month_end(self):
        # 17 September: September has not ended, so its latest rate is not a
        # month-end rate and must not anchor a window.
        obs = [("2026-08-31", 10.0), ("2026-09-16", 11.0)]
        ends = month_end_rates(obs, today=TODAY)
        assert "2026-09" not in ends
        assert "2026-08" in ends

    def test_missing_values_are_ignored(self):
        ends = month_end_rates([("2026-05-29", None), ("2026-06-30", 12.0)], today=TODAY)
        assert "2026-05" not in ends


class TestWorstWindow:
    def test_the_worst_three_month_window_in_the_last_twelve(self):
        # Flat, then a 20% loss of value between February and May.
        months = [("2025-08", 100), ("2025-09", 100), ("2025-10", 100), ("2025-11", 100),
                  ("2025-12", 100), ("2026-01", 100), ("2026-02", 100), ("2026-03", 110),
                  ("2026-04", 120), ("2026-05", 125), ("2026-06", 125), ("2026-07", 125),
                  ("2026-08", 125)]
        worst = worst_depreciation(month_end_rates(series(months), today=TODAY),
                                   window_months=3, lookback_months=12)
        assert worst["value"] == pytest.approx(20.0)
        assert (worst["start_month"], worst["end_month"]) == ("2026-02", "2026-05")
        assert worst["anchor_month"] == "2026-08"

    def test_a_window_ending_before_the_lookback_does_not_count(self):
        # A 50% collapse ending in May 2025 is more than 12 months before the
        # August 2026 anchor, so it is history, not "the last 12 months".
        months = [("2025-02", 100), ("2025-05", 200)] + \
                 [(f"2025-{m:02d}", 200) for m in range(6, 13)] + \
                 [(f"2026-{m:02d}", 200) for m in range(1, 9)]
        worst = worst_depreciation(month_end_rates(series(months), today=TODAY),
                                   window_months=3, lookback_months=12)
        assert worst["value"] == pytest.approx(0.0)

    def test_a_window_across_a_gap_is_skipped_not_bridged(self):
        # No rate for June: the window ending in June (March -> June) and the
        # one starting there (June -> September) cannot be measured. A gap
        # must never read as a sudden move.
        months = [("2026-03", 100), ("2026-04", 100), ("2026-05", 100),
                  ("2026-07", 150), ("2026-08", 150)]
        windows = rolling_depreciations(month_end_rates(series(months), today=TODAY),
                                        window_months=3, lookback_months=12)
        assert "2026-06" not in {w["end_month"] for w in windows}
        # April -> July IS measurable: both endpoints exist.
        assert any(w["start_month"] == "2026-04" and w["end_month"] == "2026-07"
                   for w in windows)

    def test_a_currency_that_only_appreciated_has_a_negative_worst(self):
        months = [("2026-05", 120), ("2026-06", 115), ("2026-07", 110), ("2026-08", 100)]
        worst = worst_depreciation(month_end_rates(series(months), today=TODAY),
                                   window_months=3, lookback_months=12)
        assert worst["value"] < 0

    def test_too_short_a_series_gives_none(self):
        months = [("2026-07", 100), ("2026-08", 110)]
        assert worst_depreciation(month_end_rates(series(months), today=TODAY),
                                  window_months=3, lookback_months=12) is None

    def test_nothing_held_gives_none(self):
        assert worst_depreciation({}, window_months=3, lookback_months=12) is None

    def test_the_worst_is_reported_with_how_many_windows_it_beat(self):
        months = [(f"2026-{m:02d}", 100 + m) for m in range(1, 9)]
        worst = worst_depreciation(month_end_rates(series(months), today=TODAY),
                                   window_months=3, lookback_months=12)
        assert worst["windows"] == 5        # Apr, May, Jun, Jul, Aug ends


# --------------------------------------------------------------- unit breaks
# A redenomination is not a currency move. Zimbabwe replaced the ZWL with the
# ZiG in April 2024 at roughly 1:2,500, and the IMF series carries both under
# one code: measured straight through, the cumulative 36-month figure reads
# -21,341%, an "appreciation", which lands in the BEST band. The series before
# the break is a different unit of account, so it is dropped.
ZIG = {
    "2024-01": ("2024-01-31", 6_100.0),
    "2024-02": ("2024-02-29", 15_400.0),
    "2024-03": ("2024-03-31", 22_055.47),      # ZWL
    "2024-04": ("2024-04-30", 13.43),          # ZiG, a new unit
    "2024-05": ("2024-05-31", 13.56),
    "2024-06": ("2024-06-30", 13.66),
}


def test_a_redenomination_is_found_and_the_old_unit_is_dropped():
    from backend.scoring.depreciation import current_unit, unit_breaks

    breaks = unit_breaks(ZIG)
    assert [(b["from_month"], b["to_month"]) for b in breaks] == [("2024-03", "2024-04")]

    kept, brk = current_unit(ZIG)
    assert brk["to_month"] == "2024-04"
    assert sorted(kept) == ["2024-04", "2024-05", "2024-06"]


def test_a_large_devaluation_is_not_a_unit_break():
    """Ethiopia's July 2024 float roughly halved the birr in a month. That is a
    currency move and must still be measured - only a change of unit is not."""
    from backend.scoring.depreciation import current_unit, unit_breaks

    birr = {"2024-06": ("2024-06-30", 57.5), "2024-07": ("2024-07-31", 98.0),
            "2024-08": ("2024-08-31", 118.0)}
    assert unit_breaks(birr) == []
    kept, brk = current_unit(birr)
    assert brk is None and kept == birr


def test_no_figure_is_produced_across_a_redenomination():
    """The point of the guard: a window that spans the break is not measurable,
    rather than measurable and wrong."""
    from backend.scoring.depreciation import current_unit, rolling_depreciations

    kept, _ = current_unit(ZIG)
    # A three-month window ending in June 2024 would start in March - the old unit.
    assert rolling_depreciations(kept, window_months=3, lookback_months=1,
                                 end_month="2024-06") == []
    # Measured straight through, it would have read as a vast appreciation.
    through = rolling_depreciations(ZIG, window_months=3, lookback_months=1,
                                    end_month="2024-06")
    assert through and through[0]["value"] < -100_000

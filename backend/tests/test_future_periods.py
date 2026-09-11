"""
Tests for the period-end backstop: nothing that has not happened is measured.

WHY THIS IS A BACKSTOP AND NOT A PER-SOURCE FIX
------------------------------------------------
Every source that ships projections in the same series as actuals has its own
way of marking them, and each way has failed at least once here:

  * Oxford gives ONE per-country boundary, `HistoricalEndYear` +
    `HistoricalEndQuarter`, and nothing per value. For 21 rows it said 2026
    was historical, so an ANNUAL observation dated 2026-12-31 arrived flagged
    measured on 2026-09-10 - a year three and a half months from over,
    presented as the current sovereign rating for Nigeria, South Africa,
    Kenya and Egypt.
  * FRED marks nothing at all.
  * World Bank series derived from the WEO carry projections silently.

Fixing each ingestor separately means the next source repeats the mistake.
This rule sits in BaseIngestor, applies to every ingestor written now or
later, and cannot be forgotten: an observation whose period ENDS after the
day it was retrieved cannot be a measurement of that period.

It only ever tightens. A source that says "forecast" is believed; a source
that says "measured" about the future is not.
"""
import datetime

import pytest

from backend.ingestion.base import is_future_period


TODAY = datetime.date(2026, 9, 10)


class TestIsFuturePeriod:
    def test_a_year_that_has_not_ended_is_future(self):
        # The exact case that got through: annual, dated to 31 December.
        assert is_future_period("2026-12-31", TODAY) is True

    def test_last_year_is_not_future(self):
        assert is_future_period("2025-12-31", TODAY) is False

    def test_a_month_that_has_not_ended_is_future(self):
        assert is_future_period("2026-09-30", TODAY) is True

    def test_the_month_just_gone_is_not_future(self):
        assert is_future_period("2026-08-31", TODAY) is False

    def test_today_itself_is_not_future(self):
        # A daily FX quote for today is a real quote.
        assert is_future_period("2026-09-10", TODAY) is False

    def test_tomorrow_is_future(self):
        assert is_future_period("2026-09-11", TODAY) is True

    def test_a_quarter_still_running_is_future(self):
        assert is_future_period("2026-09-30", TODAY) is True

    def test_unparseable_date_is_not_claimed_either_way(self):
        # Cannot be judged, so the flag is left as the source set it rather
        # than guessed at.
        assert is_future_period("not-a-date", TODAY) is False

    def test_empty_date(self):
        assert is_future_period("", TODAY) is False

    def test_none_date(self):
        assert is_future_period(None, TODAY) is False

    def test_datetime_stamps_are_truncated_to_the_date(self):
        assert is_future_period("2026-12-31T00:00:00Z", TODAY) is True

    def test_defaults_to_the_real_today_when_no_date_given(self):
        far_future = f"{datetime.date.today().year + 3}-12-31"
        assert is_future_period(far_future) is True
        assert is_future_period("2000-12-31") is False


class TestBackstopCombination:
    """The rule that combines a source's own flag with the backstop."""

    @staticmethod
    def effective(source_flag, as_of, today=TODAY):
        # Mirrors what BaseIngestor does at INSERT time.
        return int(bool(source_flag) or is_future_period(as_of, today))

    def test_source_says_measured_but_period_is_future(self):
        """The Oxford bug: metadata wins nothing against the calendar."""
        assert self.effective(0, "2026-12-31") == 1

    def test_source_says_forecast_about_the_past_is_still_forecast(self):
        """Oxford's history boundary can precede today - 1,533 rows do.

        A country whose Oxford history ends in 2023 has 2024 and 2025 values
        that are projections despite being in the past. The backstop must not
        clear that flag.
        """
        assert self.effective(1, "2024-12-31") == 1

    def test_measured_and_past_stays_measured(self):
        assert self.effective(0, "2025-12-31") == 0

    def test_forecast_and_future_stays_forecast(self):
        assert self.effective(1, "2026-12-31") == 1

    def test_the_backstop_only_ever_tightens(self):
        """For every combination, the result is never LESS forecast."""
        for flag in (0, 1):
            for date in ("2020-12-31", "2025-12-31", "2026-12-31", "2030-12-31"):
                assert self.effective(flag, date) >= flag

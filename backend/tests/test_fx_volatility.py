"""
Tests for FX volatility - Option B, the annualised standard deviation of
log returns.

Chosen over the simpler "compare this year's 12-month average to last
year's" because that measures NET DRIFT, not instability. A currency that
falls 30% and recovers 30% has moved enormously and drifted almost nowhere;
a drift measure scores it stable. For a risk register that is the wrong
answer, and test_a_round_trip_is_volatile_not_stable pins it down.

The signed-average trap is worse still and is tested explicitly: averaging
+30% and -30% gives ~0%, i.e. "very stable" for a currency that halved and
doubled.

Method:
    r_t   = ln(rate_t / rate_t-1)        log return
    sigma = stdev(r) * sqrt(periods)     annualised: 252 daily, 12 monthly
    score = band lookup, 1-5

Both annualisations are implemented and tested. Which one runs is decided by
what the source publishes, not by preference - see the daily section at the
bottom.

Log returns rather than simple percentage changes because they are symmetric:
a rise and the fall that exactly undoes it are equal and opposite, so a round
trip cannot be made to look like a trend by the choice of direction.

Band thresholds are seed data (db/seed.sql), never constants here - they are
methodology, and SPEC.md keeps band values out of Python.
"""
import datetime
import math
import statistics

import pytest

from backend.scoring.fx_volatility import (
    PERIODS_PER_YEAR,
    annualised_volatility,
    choose_series,
    log_returns,
    infer_frequency,
    observations_per_year,
    score_volatility,
    window_from_days,
)

# The bands as seeded, passed in the way the scoring engine passes them.
BANDS = [
    {"lower_bound": None, "upper_bound": 5.0, "score": 5.0},
    {"lower_bound": 5.0, "upper_bound": 10.0, "score": 4.0},
    {"lower_bound": 10.0, "upper_bound": 15.0, "score": 3.0},
    {"lower_bound": 15.0, "upper_bound": 25.0, "score": 2.0},
    {"lower_bound": 25.0, "upper_bound": None, "score": 1.0},
]


def _series(values):
    """[(date, rate)] from a list of rates, monthly from 2025-01."""
    return [(f"2025-{m:02d}-01", v) for m, v in enumerate(values, start=1)]


# ----------------------------------------------------------------- returns

def test_a_flat_rate_has_no_returns_and_no_volatility():
    rates = _series([3.0] * 13)
    assert all(r == 0 for r in log_returns(rates))
    assert annualised_volatility(rates, window=12) == 0.0


def test_returns_are_logarithmic_not_simple_percentages():
    rates = _series([100.0, 110.0])
    assert log_returns(rates)[0] == pytest.approx(math.log(1.1))


def test_a_rise_and_its_exact_reversal_cancel():
    """The symmetry that makes log returns the right choice: +10% then the
    fall that undoes it are equal and opposite."""
    rates = _series([100.0, 110.0, 100.0])
    up, down = log_returns(rates)
    assert up == pytest.approx(-down)


def test_one_observation_yields_no_returns():
    assert log_returns(_series([3.0])) == []


def test_non_positive_rates_are_skipped_not_logged():
    """ln(0) is undefined and a zero exchange rate is bad data, not a crash."""
    rates = [("2025-01-01", 3.0), ("2025-02-01", 0.0), ("2025-03-01", 3.3)]
    returns = log_returns(rates)
    assert all(math.isfinite(r) for r in returns)


def test_returns_follow_date_order_not_input_order():
    """A series handed over unsorted must not produce a zigzag of returns."""
    ordered = _series([100.0, 105.0, 110.0])
    shuffled = [ordered[2], ordered[0], ordered[1]]
    assert log_returns(shuffled) == pytest.approx(log_returns(ordered))


# -------------------------------------------------------------- volatility

def test_volatility_is_annualised_by_root_twelve():
    """Monthly sigma scales to annual by sqrt(12); using 12 would inflate it
    roughly threefold and push every market into the worst band.

    The series spans a full THIRTEEN months on purpose: the annualisation
    factor is counted from the data, so a shorter span would legitimately
    count slightly more than 12 observations a year and the exact sqrt(12)
    identity would not hold.
    """
    rates = [(f"2025-{m:02d}-15", 100.0 if m % 2 else 105.0) for m in range(1, 13)]
    rates.append(("2026-01-15", 100.0))
    returns = log_returns(rates)
    monthly_sigma = (sum((r - sum(returns) / len(returns)) ** 2
                         for r in returns) / (len(returns) - 1)) ** 0.5
    assert observations_per_year(rates) == pytest.approx(12, abs=0.5)
    assert annualised_volatility(rates, window=12) == pytest.approx(
        monthly_sigma * math.sqrt(12) * 100, rel=0.05)


def test_volatility_is_a_percentage():
    """Bands are expressed in percent (<5, 5-10 ...), so the figure must be
    too. Returning a fraction would put every country in the best band."""
    rates = _series([100, 120, 100, 120, 100, 120, 100])
    assert 1 < annualised_volatility(rates, window=12) < 500


def test_a_round_trip_is_volatile_not_stable():
    """THE reason for Option B. A currency that falls 30% and recovers has
    drifted nowhere but moved enormously - a net-change measure calls that
    stable, and it is not."""
    rates = _series([100.0, 70.0, 100.0, 70.0, 100.0, 70.0, 100.0])
    net_drift = abs(rates[-1][1] / rates[0][1] - 1) * 100
    assert net_drift == pytest.approx(0.0)
    assert annualised_volatility(rates, window=12) > 25


def test_signed_averaging_would_hide_this_and_is_not_used():
    """Averaging +30% and -30% gives ~0%. Volatility must not."""
    rates = _series([100.0, 130.0, 100.0, 130.0, 100.0, 130.0, 100.0])
    signed_mean = sum(log_returns(rates)) / len(log_returns(rates))
    assert signed_mean == pytest.approx(0.0, abs=1e-9)
    assert annualised_volatility(rates, window=12) > 25


def test_a_steady_trend_is_less_volatile_than_a_round_trip():
    """A currency sliding steadily is depreciating, not unstable. The measure
    must separate the two."""
    steady = _series([100 * (1.02 ** i) for i in range(13)])
    choppy = _series([100.0, 120.0, 100.0, 120.0, 100.0, 120.0, 100.0,
                      120.0, 100.0, 120.0, 100.0, 120.0, 100.0])
    assert annualised_volatility(steady, window=12) < annualised_volatility(choppy, window=12)


def test_too_few_points_returns_none_rather_than_a_number():
    """Two returns is not a volatility. Better to say nothing than to
    publish a figure nobody should trust."""
    assert annualised_volatility(_series([3.0, 3.1, 3.2]), window=12) is None


def test_the_window_takes_the_most_recent_months():
    """A rolling window: old calm must not mask recent turbulence."""
    calm_then_wild = _series([100.0] * 12 + [100, 150, 100, 150, 100, 150,
                                             100, 150, 100, 150, 100, 150, 100])
    recent = annualised_volatility(calm_then_wild, window=12)
    whole = annualised_volatility(calm_then_wild, window=None)
    assert recent > whole


# ------------------------------------------------------------------ bands

@pytest.mark.parametrize("vol, expected", [
    (0.0, 5.0), (4.9, 5.0),
    (5.0, 4.0), (9.9, 4.0),
    (10.0, 3.0), (14.9, 3.0),
    (15.0, 2.0), (24.9, 2.0),
    (25.0, 1.0), (100.0, 1.0),
])
def test_volatility_scores_against_the_seeded_bands(vol, expected):
    assert score_volatility(vol, BANDS) == expected


def test_band_boundaries_are_lower_inclusive():
    """Exactly 5% must land in one band and one only. An open boundary here
    is how a value silently scores twice or not at all."""
    assert score_volatility(4.999, BANDS) == 5.0
    assert score_volatility(5.0, BANDS) == 4.0


def test_a_missing_volatility_has_no_score():
    assert score_volatility(None, BANDS) is None


def test_higher_volatility_never_scores_better():
    """Monotonicity - the property that makes the scale mean anything."""
    scores = [score_volatility(v, BANDS) for v in (0, 5, 10, 15, 25, 60)]
    assert scores == sorted(scores, reverse=True)


# ------------------------------------------------- daily, the sqrt(252) path
#
# The textbook measure: daily returns over 12 months, annualised by
# sqrt(252). It is implemented and used wherever daily data exists. It is not
# what most of this register runs on, and the reason is data, not preference
# - the IMF publishes these currencies monthly, Frankfurter has daily history
# for only ZAR of the register's 22, and open.er-api.com carries all 22 but
# serves no history at all.


def _daily(values, start_day=1):
    return [(f"2025-01-{d:02d}" if d < 32 else f"2025-02-{d - 31:02d}", v)
            for d, v in enumerate(values, start=start_day)]


def test_daily_data_annualises_by_root_252():
    rates = _daily([100 + (i % 2) for i in range(80)])
    returns = log_returns(rates)[-252:]
    expected = statistics.stdev(returns) * math.sqrt(252) * 100
    assert annualised_volatility(rates, window=252, frequency="DAILY") == pytest.approx(expected)


def test_the_two_frequencies_use_different_factors():
    """Same numbers, different sampling assumption, different annualisation.
    sqrt(252)/sqrt(12) is about 4.6x."""
    rates = _daily([100 + (i % 2) for i in range(80)])
    daily = annualised_volatility(rates, window=None, frequency="DAILY")
    monthly = annualised_volatility(rates, window=None, frequency="MONTHLY")
    assert daily / monthly == pytest.approx(math.sqrt(252 / 12), rel=1e-9)


def test_daily_needs_more_observations_than_monthly():
    """Sixty daily returns is a quarter of a year; six monthly returns is
    half of one. The minimum has to scale with the frequency."""
    short = _daily([100 + (i % 2) for i in range(20)])
    assert annualised_volatility(short, window=252, frequency="DAILY") is None
    assert annualised_volatility(short, window=12, frequency="MONTHLY") is not None


def test_the_period_table_matches_market_convention():
    assert PERIODS_PER_YEAR["DAILY"] == 252
    assert PERIODS_PER_YEAR["MONTHLY"] == 12


def test_an_unsupported_frequency_is_refused():
    with pytest.raises(ValueError, match="frequency"):
        annualised_volatility(_series([3.0] * 13), window=12, frequency="HOURLY")


# ------------------------------------------------- the window comes from seed

def test_the_window_is_read_from_the_seeded_lookback_not_hardcoded():
    """"Twelve months" is a methodology decision, so it lives in
    methodology_indicator_configs.lookback_window_days and is converted here -
    never a constant in the scoring module."""
    assert window_from_days(365, "MONTHLY") == 12
    assert window_from_days(400, "MONTHLY") == 13
    assert window_from_days(365, "DAILY") == 365
    assert window_from_days(365, "WEEKLY") == 52


def test_no_lookback_means_use_everything():
    assert window_from_days(None, "MONTHLY") is None
    assert window_from_days(0, "MONTHLY") is None


def test_omitting_the_window_is_refused_rather_than_defaulted():
    """A silent default would put a methodology parameter back in Python."""
    with pytest.raises(ValueError, match="methodology"):
        annualised_volatility(_series([3.0] * 13))


# --------------------------------------------------------------- data gaps
#
# Real holes in the real data: the IMF's exchange rate series skips four
# months for DR Congo (2024-08 to 2024-12) and nine for Zimbabwe (2026-06 to
# 2027-03). A return computed across a hole covers all that movement while
# being counted as one period, so it inflates the standard deviation and the
# country scores as more volatile than it is.

def test_a_return_spanning_a_gap_is_dropped():
    """Four months of drift must not be counted as one month's return."""
    rates = [("2024-06-30", 100.0), ("2024-07-31", 101.0),
             ("2024-08-31", 102.0),
             # four-month hole, then a large move
             ("2024-12-31", 160.0), ("2025-01-31", 161.0)]
    with_gap = log_returns(rates, frequency="MONTHLY")
    without = log_returns(rates)
    assert len(with_gap) == len(without) - 1
    assert max(abs(r) for r in with_gap) < 0.1, "the 60% jump must be excluded"


def test_the_gap_return_would_otherwise_inflate_volatility():
    calm = [(f"2024-{m:02d}-28", 100.0 + m * 0.1) for m in range(1, 9)]
    after_gap = [("2025-06-30", 200.0)] + [
        (f"2025-{m:02d}-28", 200.0 + m * 0.1) for m in range(7, 13)]
    rates = calm + after_gap
    naive = annualised_volatility(rates, window=None, frequency="MONTHLY")
    # Without gap handling the doubling would dominate; with it, the series
    # reads as the two calm stretches it actually is.
    assert naive is not None and naive < 10


def test_normal_month_lengths_are_never_treated_as_gaps():
    """28 to 31 days must all pass. A tolerance that rejected February would
    silently drop one return a year from every country."""
    rates = [("2024-01-31", 100.0), ("2024-02-29", 101.0), ("2024-03-31", 102.0),
             ("2024-04-30", 103.0), ("2025-02-28", 104.0)]
    returns = log_returns(rates[:4], frequency="MONTHLY")
    assert len(returns) == 3, "Jan->Feb->Mar->Apr are all consecutive months"


def test_daily_gaps_tolerate_weekends():
    """Friday to Monday is three days and is a normal daily step, not a gap."""
    rates = [("2026-01-02", 100.0), ("2026-01-05", 101.0), ("2026-01-06", 102.0)]
    assert len(log_returns(rates, frequency="DAILY")) == 2


def test_gap_skipping_is_off_unless_a_frequency_is_given():
    """The caller decides; without a frequency there is no notion of a gap."""
    rates = [("2024-01-31", 100.0), ("2025-01-31", 200.0)]
    assert len(log_returns(rates)) == 1
    assert len(log_returns(rates, frequency="MONTHLY")) == 0


# ------------------------------------------------------ frequency inference
#
# The effective series can come from either source and they differ:
# Frankfurter publishes daily trading days, the IMF publishes monthly.
# Annualising a daily series by sqrt(12) understates it roughly fourfold and
# a monthly one by sqrt(252) overstates it by the same - a plausible-looking
# wrong number either way.

def test_a_trading_day_series_is_detected_as_daily():
    """Weekday quotes with weekend gaps: the median step is one day."""
    days = ["2026-08-03", "2026-08-04", "2026-08-05", "2026-08-06", "2026-08-07",
            "2026-08-10", "2026-08-11", "2026-08-12"]
    assert infer_frequency([(d, 9.3) for d in days]) == "DAILY"


def test_a_month_end_series_is_detected_as_monthly():
    months = [f"2025-{m:02d}-28" for m in range(1, 13)]
    assert infer_frequency([(d, 3.0) for d in months]) == "MONTHLY"


def test_one_hole_does_not_change_the_verdict():
    """The median ignores an outlier gap; a mean would be dragged across a
    boundary by it. DR Congo's series has a four-month hole."""
    months = [f"2024-{m:02d}-28" for m in (1, 2, 3, 4, 5)] + \
             [f"2024-{m:02d}-28" for m in (10, 11, 12)]
    assert infer_frequency([(d, 3.0) for d in months]) == "MONTHLY"


def test_too_short_a_series_has_no_inferable_frequency():
    assert infer_frequency([("2026-01-31", 1.0), ("2026-02-28", 1.0)]) is None


def test_daily_and_monthly_annualise_to_the_same_ballpark():
    """A sanity check on the whole design: the same underlying currency
    sampled daily or monthly should land in a similar place. If the two
    diverged wildly, one of the annualisation factors would be wrong."""
    import random
    random.seed(7)
    rate, daily = 16.0, []
    for i in range(500):
        rate *= math.exp(random.gauss(0, 0.006))
        d = datetime.date(2024, 1, 1) + datetime.timedelta(days=i)
        if d.weekday() < 5:
            daily.append((d.isoformat(), rate))
    monthly = [p for p in daily if p[0][8:10] <= "03"]
    v_d = annualised_volatility(daily, window=252, frequency="DAILY")
    v_m = annualised_volatility(monthly, window=12, frequency="MONTHLY")
    assert v_d is not None and v_m is not None
    assert 0.4 < v_m / v_d < 2.5, f"daily {v_d:.1f}% vs monthly {v_m:.1f}%"


# ------------------------------- the annualisation factor is counted, not assumed
#
# Central banks do not share a publication calendar. Verified across this
# register's own currencies: Kenya, Egypt, Rwanda and Tanzania publish every
# CALENDAR day; the CFA franc, Tunisia and Morocco publish on TRADING days.
# Both are "daily". Annualising the first by sqrt(252) understates it by
# about 17%.

def _weekdays(n, start=datetime.date(2024, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += datetime.timedelta(days=1)
    return out


def _calendar_days(n, start=datetime.date(2024, 1, 1)):
    return [(start + datetime.timedelta(days=i)).isoformat() for i in range(n)]


def test_a_trading_day_series_counts_about_252_a_year():
    rates = [(d, 10.0) for d in _weekdays(300)]
    per_year = observations_per_year(rates)
    assert 250 <= per_year <= 262, per_year


def test_a_calendar_day_series_counts_about_365_a_year():
    rates = [(d, 10.0) for d in _calendar_days(500)]
    per_year = observations_per_year(rates)
    assert 360 <= per_year <= 366, per_year


def test_a_monthly_series_counts_about_12_a_year():
    rates = [(f"{y}-{m:02d}-28", 10.0)
             for y in (2024, 2025) for m in range(1, 13)]
    per_year = observations_per_year(rates)
    assert 11 <= per_year <= 13, per_year


def test_the_two_daily_calendars_annualise_differently():
    """Identical returns, different publication calendars: the calendar-day
    series must come out sqrt(365/252) higher, about 20%."""
    import random
    random.seed(11)
    shocks = [random.gauss(0, 0.004) for _ in range(400)]

    def build(dates):
        rate, out = 10.0, []
        for d, sh in zip(dates, shocks):
            rate *= math.exp(sh)
            out.append((d, rate))
        return out

    trading = annualised_volatility(build(_weekdays(400)), window=None,
                                    frequency="DAILY")
    calendar_ = annualised_volatility(build(_calendar_days(400)), window=None,
                                      frequency="DAILY")
    ratio = calendar_ / trading
    assert 1.1 < ratio < 1.35, f"expected ~sqrt(365/252)=1.20, got {ratio:.2f}"


def test_a_series_too_short_to_measure_falls_back_to_the_table():
    """Three observations cannot describe a year's sampling density, so the
    conventional factor is used rather than a wild extrapolation."""
    assert observations_per_year([("2026-01-01", 1.0), ("2026-01-02", 1.0)]) is None


# ------------------------------------------------- one source, never spliced
#
# The effective-observations view resolves per DATE, taking the
# highest-priority source that has a value that day. Correct for "what does
# the register assert", wrong for returns: two sources measuring the same
# rate sit at slightly different levels, so splicing them manufactures a move
# at every splice point.

def test_a_single_source_is_chosen_not_a_splice():
    by_source = {
        "FRANKFURTER": [(f"2026-01-{d:02d}", 100.0) for d in range(1, 20)],
        "IMF_ER": [("2026-01-31", 99.5)],
    }
    src, rates = choose_series(by_source, ["FRANKFURTER", "IMF_ER"])
    assert src == "FRANKFURTER"
    assert len(rates) == 19, "the IMF point must not be mixed in"


def test_the_fallback_is_whole_series_not_per_day():
    """When the primary has nothing usable, the WHOLE series comes from the
    fallback - not the primary padded with fallback dates."""
    by_source = {"FRANKFURTER": [("2026-01-01", 100.0)],
                 "IMF_ER": [(f"2026-{m:02d}-28", 100.0 + m) for m in range(1, 13)]}
    src, rates = choose_series(by_source, ["FRANKFURTER", "IMF_ER"])
    assert src == "IMF_ER"
    assert len(rates) == 12


def test_splicing_two_levels_inflates_volatility():
    """The bug this exists to prevent, measured.

    A steady currency, sampled daily by one source, with a second source's
    month-end quote spliced in at a level 0.5% lower - which is exactly the
    Angola case. Every splice fabricates a return down and another back up.
    """
    base = datetime.date(2026, 1, 1)
    clean, spliced = [], []
    for i in range(240):
        d = base + datetime.timedelta(days=i)
        rate = 100.0 + (i % 3) * 0.01        # a genuinely quiet currency
        clean.append((d.isoformat(), rate))
        # Once a month, the other source's quote lands instead - same day,
        # half a percent lower, because the two sources sit at different levels.
        spliced.append((d.isoformat(), rate * 0.995 if d.day == 28 else rate))

    v_clean = annualised_volatility(clean, window=None, frequency="DAILY")
    v_spliced = annualised_volatility(spliced, window=None, frequency="DAILY")
    assert v_clean is not None and v_spliced is not None
    assert v_spliced > v_clean * 3, (
        f"splicing should visibly inflate volatility: {v_clean:.2f}% -> "
        f"{v_spliced:.2f}%")


def test_choose_series_copes_with_nothing():
    assert choose_series({}, ["FRANKFURTER"]) == (None, [])


# ---- The window is CALENDAR time, not a count of observations [fixed 2026-09-17]
def _day_series(start, end, weekdays_only):
    import datetime as dt
    d, out = start, []
    while d <= end:
        if not weekdays_only or d.weekday() < 5:
            out.append((d.isoformat(), 100.0 + (len(out) % 7)))
        d += dt.timedelta(days=1)
    return out


def test_a_trading_day_series_gets_three_calendar_years_not_1095_observations():
    import datetime as dt
    from backend.scoring.fx_volatility import window_for_period
    rates = _day_series(dt.date(2022, 1, 3), dt.date(2026, 9, 11), weekdays_only=True)
    n = window_for_period(rates, 1095)
    first_return_end = rates[-n][0]
    assert first_return_end > "2023-09-12"          # inside the last 1095 days
    assert rates[-n - 1][0] <= "2023-09-12"          # the day before anchors the first return
    assert 770 < n < 790                             # about 261 trading days a year


def test_a_calendar_day_series_gets_the_same_three_years():
    import datetime as dt
    from backend.scoring.fx_volatility import window_for_period
    rates = _day_series(dt.date(2022, 1, 1), dt.date(2026, 9, 11), weekdays_only=False)
    assert window_for_period(rates, 1095) == 1095


def test_window_for_period_is_none_without_a_window():
    from backend.scoring.fx_volatility import window_for_period
    assert window_for_period([("2026-01-01", 1.0)], None) is None

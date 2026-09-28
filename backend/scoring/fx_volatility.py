"""
FX volatility - the annualised standard deviation of monthly log returns.

This is "Option B" of the two approaches discussed: a measure of INSTABILITY
rather than of net change. The distinction is the whole point.

A currency that falls 30% and recovers has drifted nowhere and moved
enormously. Comparing a 12-month average to the previous 12-month average
scores that as stable, because the two averages are similar. For a risk
register that answer is wrong: the exposure a fund carried through those
swings was real. Volatility sees it; drift does not.

Worse, and worth stating because it is the easy mistake: averaging SIGNED
changes over three years gives roughly zero for a currency that halved and
then doubled, which reads as "very stable". Anything measuring instability
must use dispersion (or at minimum absolute values), never a signed mean.

Method:

    r_t   = ln(rate_t / rate_t-1)     monthly log return
    sigma = stdev(r) x sqrt(12)       annualised, as a percentage
    score = band lookup, 1-5          bands from db/seed.sql

Log returns rather than simple percentage changes because they are
symmetric: a rise and the fall that exactly undoes it are equal and
opposite, so a round trip cannot be made to look like a trend by which
direction it happened to start in.

ROLLING BY CONSTRUCTION. The window takes the most recent N months, so the
figure re-computes itself at every review date without anyone editing a
reference year - the "s'actualise" property that a fixed 3-year comparison
loses as it ages.

No I/O and no band values (SPEC.md on both counts). Rates and bands are
passed in; these functions stay pure and testable.
"""
from __future__ import annotations

import datetime
import math
import statistics
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.scoring.band_score import score_from_bands

# Observations per year, by sampling frequency. Volatility annualises by the
# SQUARE ROOT of this, never by the number itself - multiplying by 12 would
# inflate every figure roughly threefold and push the whole register into the
# worst band.
#
# These are FALLBACKS ONLY, used when a series is too short to measure its
# own sampling density. The real factor is COUNTED FROM THE DATA - see
# observations_per_year - because a fixed table gets it wrong here:
#
# central banks do not share a publication calendar. Verified across this
# register's own currencies: Kenya, Egypt, Rwanda and Tanzania publish on
# CALENDAR days (~365 a year, weekends included), while the CFA franc,
# Tunisia and Morocco publish on TRADING days (~260). Annualising a
# calendar-day series by sqrt(252) understates it by sqrt(252/365), about
# 17% - a plausible-looking wrong number, which is worse than an obvious
# error.
PERIODS_PER_YEAR = {"DAILY": 252, "WEEKLY": 52, "MONTHLY": 12, "QUARTERLY": 4}

# Fewer returns than this is not a volatility, it is a rumour. A floor on
# statistical validity, not a methodology choice - half a year's worth at
# each frequency.
MIN_RETURNS = {"DAILY": 60, "WEEKLY": 20, "MONTHLY": 6, "QUARTERLY": 4}

# Days per observation, used to convert the SEEDED lookback window into a
# number of returns. The window itself is methodology and lives in
# methodology_indicator_configs.lookback_window_days, not here - see
# window_from_days.
DAYS_PER_PERIOD = {"DAILY": 1, "WEEKLY": 7, "MONTHLY": 30.44, "QUARTERLY": 91.31}

# A return is only comparable to its neighbours if it spans the SAME length of
# time. Sources have holes - the IMF's exchange rate series skips four months
# for DR Congo and nine for Zimbabwe - and a return computed across a hole
# covers months of movement while being counted as one period. That inflates
# the standard deviation and the country scores as more volatile than it is:
# a wrong number, arrived at silently, which is the failure this register
# exists to prevent.
#
# The tolerance is per frequency, not a single multiplier, because the two
# ends of the scale fail in opposite directions:
#
#   MONTHLY  - month lengths run 28 to 31 days, so 48 accepts every genuine
#              consecutive pair and rejects a skipped month (59+ days).
#   DAILY    - FX quotes on TRADING days. Friday to Monday is three days and
#              a public holiday makes four, none of which is a gap. A naive
#              "one day plus a bit" tolerance would discard every weekend,
#              which is most of the series. 5 accepts a long weekend and
#              rejects a week-long outage.
MAX_GAP_DAYS = {"DAILY": 5, "WEEKLY": 12, "MONTHLY": 48, "QUARTERLY": 145}


def window_from_days(lookback_window_days: Optional[int],
                     frequency: str) -> Optional[int]:
    """Seeded lookback window (in days) -> a number of returns.

    The window is METHODOLOGY - "twelve months" is a decision about how much
    history the measure should see - so it lives in
    methodology_indicator_configs.lookback_window_days and is read from
    there, never hardcoded. This converts it to the count of periods the
    calculation actually consumes.

    None means "use everything available".
    """
    if not lookback_window_days:
        return None
    frequency = frequency.upper()
    if frequency not in DAYS_PER_PERIOD:
        raise ValueError(f"unsupported frequency {frequency!r}")
    return max(1, int(round(lookback_window_days / DAYS_PER_PERIOD[frequency])))


def window_for_period(rates: Sequence[Tuple[str, float]],
                      lookback_window_days: Optional[int]) -> Optional[int]:
    """The number of most recent returns that fall inside the lookback, in
    CALENDAR days [fixed 2026-09-17].

    window_from_days() converts days to a count with a fixed days-per-period,
    and for DAILY that is 1: "1095 days" became 1,095 observations. A central
    bank publishing every calendar day (Kenya, Egypt) does get three years;
    one publishing on trading days (the CFA franc, Morocco, ~257 a year) got
    1,095 trading days - more than four years. Senegal's "three-year"
    volatility started in September 2022. Counting the observations dated
    inside the window measures the same calendar span for every publisher.

    A return belongs to the window when its END observation is dated after
    (last date - lookback); the observation just before the first one anchors
    it. None means "every observation", as for window_from_days.
    """
    if not lookback_window_days:
        return None
    dates = sorted(d for d, v in rates if v)
    if not dates:
        return None
    cutoff = _shift_days(dates[-1], -int(lookback_window_days))
    return max(1, sum(1 for d in dates if d > cutoff))


def log_returns(rates: Sequence[Tuple[str, float]],
                frequency: Optional[str] = None) -> List[float]:
    """[(as_of_date, rate)] -> the log return between consecutive observations.

    Sorted by date first: a series handed over unsorted would otherwise
    produce a zigzag of returns that are pure artefact.

    Non-positive rates are dropped rather than logged - ln(0) is undefined,
    and a zero or negative exchange rate is bad data, not a data point.

    GAPS ARE SKIPPED when `frequency` is given. A return computed across a
    hole in the series spans several periods while being counted as one, so
    it belongs to a different distribution than its neighbours and inflates
    the standard deviation. Dropping it loses one observation; keeping it
    corrupts the whole figure.
    """
    clean = sorted(((d, float(v)) for d, v in rates if v and float(v) > 0),
                   key=lambda p: p[0])

    max_gap = None
    if frequency:
        frequency = frequency.upper()
        if frequency not in MAX_GAP_DAYS:
            raise ValueError(f"unsupported frequency {frequency!r}")
        max_gap = MAX_GAP_DAYS[frequency]

    returns = []
    for i in range(1, len(clean)):
        if max_gap is not None and _days_between(clean[i - 1][0], clean[i][0]) > max_gap:
            continue
        returns.append(math.log(clean[i][1] / clean[i - 1][1]))
    return returns


def _days_between(earlier: str, later: str) -> float:
    """Days between two 'YYYY-MM-DD' strings, or 0 if either is unparseable."""
    try:
        a = datetime.date.fromisoformat(earlier[:10])
        b = datetime.date.fromisoformat(later[:10])
    except ValueError:
        return 0.0
    return (b - a).days


def infer_frequency(rates: Sequence[Tuple[str, float]]) -> Optional[str]:
    """Work out how a series is sampled, from the spacing of its dates.

    Needed because the effective series can come from either source and they
    differ: Frankfurter publishes DAILY (trading days) and the IMF's ER
    dataflow MONTHLY. Annualising a daily series by sqrt(12) would understate
    its volatility roughly fourfold, and a monthly one by sqrt(252) would
    overstate it by the same factor - either way a number that looks
    plausible and is wrong, which is worse than an obvious error.

    Uses the MEDIAN gap, not the mean: a single hole in the data would drag a
    mean across a boundary, while the median ignores it.
    """
    dates = sorted({d for d, _ in rates})
    if len(dates) < 3:
        return None
    gaps = sorted(_days_between(dates[i - 1], dates[i]) for i in range(1, len(dates)))
    median = gaps[len(gaps) // 2]
    if median <= 4:
        return "DAILY"           # trading days: 1, or 3 across a weekend
    if median <= 10:
        return "WEEKLY"
    if median <= 45:
        return "MONTHLY"
    return "QUARTERLY"


def choose_series(by_source, priority_order, min_returns: int = 10):
    """Pick ONE source's series to compute returns from. Never splice.

    v_effective_observations resolves per DATE - highest-priority source that
    has a value for that day - which is exactly right for "what does the
    register assert on the 31st" and exactly wrong for a return series.

    Two sources measuring the same rate sit at slightly different levels:
    Angola's IMF quotes run about 0.5% below Frankfurter's for the same days.
    Splice a monthly IMF point into a daily Frankfurter series and you
    manufacture a -0.7% return going in and +0.6% coming back out - six
    fabricated moves a year in a currency whose real daily moves are a
    fraction of that. Angola read 2.5% spliced against 2.1% on Frankfurter
    alone.

    So: take the highest-priority source that carries enough of the series to
    measure, and use it whole. The fallback is a whole-series fallback, not a
    per-day one. Returns (source_code, rates) or (None, []).
    """
    for src in priority_order:
        rates = by_source.get(src) or []
        if len(rates) > min_returns:
            return src, rates
    # Nobody has enough for a meaningful figure; give the richest series back
    # so the caller can decide, rather than silently returning nothing.
    if by_source:
        best = max(by_source, key=lambda k: len(by_source[k] or []))
        return (best, by_source[best]) if by_source[best] else (None, [])
    return None, []


def observations_per_year(rates: Sequence[Tuple[str, float]]) -> Optional[float]:
    """How many observations a year this series actually carries.

    COUNTED, not assumed. Volatility annualises by the square root of this
    number, and getting it from a table keyed on "daily" would be wrong for
    most of this register: Kenya's central bank publishes every calendar day
    (~365 a year) while Morocco's publishes on trading days (~260). The same
    label, a factor of sqrt(365/252) apart.

    Measured over the last full year of the series rather than its whole
    span, so a source that changed its publication calendar is described by
    what it does now.
    """
    dates = sorted({d for d, _ in rates})
    if len(dates) < 3:
        return None
    span_days = _days_between(dates[0], dates[-1])
    if span_days <= 0:
        return None
    if span_days >= 365:
        cutoff = _shift_days(dates[-1], -365)
        recent = [d for d in dates if d >= cutoff]
        if len(recent) >= 3:
            return float(len(recent) - 1)
    return (len(dates) - 1) * 365.25 / span_days


def _shift_days(date_str: str, days: int) -> str:
    try:
        d = datetime.date.fromisoformat(date_str[:10])
    except ValueError:
        return date_str
    return (d + datetime.timedelta(days=days)).isoformat()


def annualised_volatility(rates: Sequence[Tuple[str, float]],
                          window: Optional[int] = -1,
                          frequency: str = "MONTHLY") -> Optional[float]:
    """Annualised standard deviation of log returns, as a percentage.

    `frequency` says how the observations are sampled, and drives BOTH the
    annualisation factor (sqrt(252) for daily, sqrt(12) for monthly) and how
    many returns count as a year. Daily data therefore gives exactly the
    textbook measure - stdev of daily returns over 12 months, times
    sqrt(252) - and monthly data gives its monthly equivalent. Which one runs
    is decided by what the source publishes, not by preference.

    `window` is how many of the most RECENT returns to use, and is REQUIRED:
    it is methodology, so it comes from the seeded
    methodology_indicator_configs.lookback_window_days via window_from_days()
    rather than from a default in this module. None means "every observation".
    Taking the recent tail is what makes the measure rolling - old calm must
    not mask current turbulence.

    Returns None rather than a number when there are too few returns to
    support one. A volatility from three observations is not a volatility,
    and publishing it would give a figure nobody should act on.
    """
    frequency = frequency.upper()
    if frequency not in PERIODS_PER_YEAR:
        raise ValueError(f"unsupported frequency {frequency!r}")
    if window == -1:
        raise ValueError(
            "window must be given explicitly - it is methodology, read from "
            "methodology_indicator_configs.lookback_window_days via "
            "window_from_days(). Pass None to use every observation."
        )

    returns = log_returns(rates, frequency=frequency)
    if window:
        returns = returns[-window:]
    if len(returns) < MIN_RETURNS[frequency]:
        return None
    if all(r == 0 for r in returns):
        return 0.0

    # Counted from the series, with the table only as a fallback for one too
    # short to measure. See observations_per_year.
    per_year = observations_per_year(rates) or PERIODS_PER_YEAR[frequency]
    return statistics.stdev(returns) * math.sqrt(per_year) * 100


# A currency whose whole window fits inside this range has not moved: it is
# pegged, and what the series shows instead is how its quote was constructed.
# 3% is well clear of the register's real movers - the next-tightest series
# after the pegs moves several times this - while leaving room for the wobble a
# cross-rate puts on a fixed parity.
PEG_RANGE_PCT = 3.0


def total_range_pct(rates: Sequence[Tuple[str, float]]) -> Optional[float]:
    """High over low across the whole series, as a percentage.

    Not a risk measure - a shape test. Volatility answers "how much does this
    move day to day", which a quote reconstructed through a second currency
    answers wrongly for a pegged currency: the division carries the noise of
    two legs snapped at different moments. The full range says whether there
    was any movement to measure at all.
    """
    values = [float(value) for _, value in rates
              if value is not None and float(value) > 0]
    if len(values) < 2:
        return None
    return (max(values) / min(values) - 1.0) * 100.0


def looks_pegged(rates: Sequence[Tuple[str, float]],
                 tolerance_pct: float = PEG_RANGE_PCT) -> bool:
    """True where the series never leaves a narrow band around one level.

    Djibouti and Eritrea are the cases this exists for: both hold a hard USD
    peg, the IMF publishes the official rate unchanged month after month, and
    Frankfurter - which serves a USD pair by dividing two euro legs - wobbles
    around the same parity by about a percent. Annualised, that arithmetic
    reads as 2-5% volatility on currencies that did not move.
    """
    spread = total_range_pct(rates)
    return spread is not None and spread < tolerance_pct


def score_volatility(volatility: Optional[float],
                     bands: List[Dict[str, Any]]) -> Optional[float]:
    """Volatility percentage -> the 1-5 score from the seeded band table.

    Delegates to backend/scoring/band_score.py, which every scored indicator
    now shares: bounds are LOWER-INCLUSIVE, UPPER-EXCLUSIVE, and a NULL bound
    is unbounded, which is how the seed expresses "< 5%" and "> 25%". Two
    copies of that rule is how two band tables come to disagree about which
    side of a boundary belongs to which score.
    """
    return score_from_bands(volatility, bands)


def load_bands(conn, methodology_version: str,
               indicator_code: str) -> List[Dict[str, Any]]:
    """Read the volatility band table. The one I/O helper, kept out of the
    calculation so that stays pure (SPEC.md: no I/O in scoring)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT b.lower_bound, b.upper_bound, b.score
            FROM methodology_indicator_bands b
            JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id
            WHERE c.methodology_version = ? AND c.indicator_code = ?
            ORDER BY COALESCE(b.lower_bound, -999999);
            """,
            (methodology_version, indicator_code),
        )
        columns = [d[0] for d in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]

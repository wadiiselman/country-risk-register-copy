"""A pegged currency must not read as a volatile one.

Reported by the user, 2026-09-27: "the djibouti and eritrea figures of the fx
volatility ... the imf source is a straight line and frankfurter is very
volatile - is there a mistake in the extraction?".

There is not. Both currencies hold a hard USD peg, the IMF publishes the
official rate unchanged, and Frankfurter serves a USD pair by dividing two euro
legs (verified live: EUR/DJF 206.62 / EUR/USD 1.1635 = 177.586, served as
177.59). The two legs are not snapped at the same instant, so the quotient
wobbles around the parity by about a percent - which annualises into single
digit "volatility" on a currency that did not move.

These tests pin the shape test that lets the page say so.
"""
import math

from backend.scoring.fx_volatility import (
    PEG_RANGE_PCT,
    annualised_volatility,
    looks_pegged,
    total_range_pct,
)


def series(values, start_day=1):
    """Daily observations from 2026-01-01, whatever the values."""
    import datetime
    day = datetime.date(2026, 1, 1)
    return [((day + datetime.timedelta(days=i)).isoformat(), v)
            for i, v in enumerate(values)]


def test_a_flat_official_rate_is_pegged():
    assert looks_pegged(series([177.721] * 40)) is True
    assert total_range_pct(series([177.721] * 40)) == 0.0


def test_the_cross_rate_wobble_around_a_peg_is_still_a_peg():
    """Djibouti's real Frankfurter spread is under two percent end to end."""
    values = [176.16 + (i % 7) * 0.5 for i in range(200)]   # ~1.9% spread
    assert total_range_pct(series(values)) < PEG_RANGE_PCT
    assert looks_pegged(series(values)) is True


def test_a_currency_that_actually_moved_is_not_pegged():
    """A tenth of a percent a day for a year is a real float, not a parity."""
    values = [100 * (1.001 ** i) for i in range(260)]
    assert total_range_pct(series(values)) > PEG_RANGE_PCT
    assert looks_pegged(series(values)) is False


def test_the_wobble_annualises_into_a_figure_that_looks_like_risk():
    """Why the label is needed at all: the arithmetic is not small."""
    values = [177.721 * (1 + 0.0015 * math.sin(i)) for i in range(300)]
    volatility = annualised_volatility(series(values), window=None,
                                       frequency="DAILY")
    assert looks_pegged(series(values)) is True
    assert volatility > 1.0          # reads as movement...
    assert total_range_pct(series(values)) < 1.0    # ...on a 0.3% range


def test_too_few_points_is_not_a_peg_claim():
    assert total_range_pct([]) is None
    assert total_range_pct(series([15.075])) is None
    assert looks_pegged(series([15.075])) is False


def test_a_zero_or_missing_rate_never_divides():
    assert total_range_pct(series([0, None, 15.0, 15.1])) is not None
    assert looks_pegged(series([0, None, 15.0, 15.1])) is True

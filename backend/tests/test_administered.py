"""A flat rate for a currency that is not a declared peg does not score.

[user, 2026-12-12] Sudan's official rate sat at ~600/USD through a war and
earned the best currency score. The IMF's stabilised-arrangement test (2%)
on monthly averages finds it; a declared peg is exempt; an analyst's review
releases or replaces the score.
"""
import datetime

from backend.scoring.administered import (
    ANALYST_SCORE, CONFIRMED, WITHHELD, decide, monthly_averages, stabilised,
)

AS_OF = datetime.date(2026, 12, 12)


def _daily(level, wobble, months=36):
    out = []
    d = datetime.date(2023, 11, 1)
    i = 0
    while d < AS_OF:
        out.append((d.isoformat(), level * (1 + wobble * (1 if i % 2 else -1))))
        d += datetime.timedelta(days=1)
        i += 1
    return out


def test_daily_cross_rate_noise_does_not_hide_a_flat_rate():
    """Sudan: +-5% day to day, flat month to month."""
    avgs = monthly_averages(_daily(600, 0.05), AS_OF, 36)
    flat, spread = stabilised(avgs, 2.0, 30)
    assert flat and spread < 2


def test_a_moving_currency_is_not_stabilised():
    rates = [(f"{2024 + i // 12}-{i % 12 + 1:02d}-15", 100 * (1.01 ** i)) for i in range(36)]
    flat, spread = stabilised(monthly_averages(rates, AS_OF, 36), 2.0, 30)
    assert not flat and spread > 2


def test_too_few_months_says_nothing():
    assert stabilised([600.0] * 10, 2.0, 30) == (False, None)


def test_only_complete_months_count():
    rates = [("2026-12-05", 999.0), ("2026-11-15", 600.0)]
    assert monthly_averages(rates, AS_OF, 1) == [600.0]


def test_a_declared_peg_scores_normally():
    assert decide(True, True, None)["status"] is None


def test_an_undeclared_flat_rate_is_withheld():
    assert decide(True, False, None)["status"] == WITHHELD


def test_the_analyst_can_confirm_it():
    assert decide(True, False, {"value": "confirmed"})["status"] == CONFIRMED


def test_or_score_it_from_a_market_rate():
    d = decide(True, False, {"value": "1", "justification": "parallel rate 2,600/USD"})
    assert d["status"] == ANALYST_SCORE and d["score_override"] == 1


def test_a_moving_rate_is_untouched_whatever_the_review_says():
    assert decide(False, False, {"value": "1"})["status"] is None


def test_the_seed_lists_the_pegs_and_the_band(seeded_db):
    pegs = {c for (c,) in seeded_db.execute("SELECT currency FROM fx_declared_pegs")}
    assert {"XOF", "XAF", "DJF", "ERN", "LSL", "NAD", "SZL"} <= pegs
    assert "SDG" not in pegs and "MZN" not in pegs
    (band,) = seeded_db.execute("SELECT value FROM methodology_parameters "
                                "WHERE name = 'FX_STABILISED_BAND_PCT'").fetchone()
    assert band == 2

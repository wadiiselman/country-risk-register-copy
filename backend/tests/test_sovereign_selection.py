"""
Tests for sovereign rating SELECTION - which agency rating the register
scores, before the band table turns it into a 1-5 score.

Scoring itself is already covered by test_sovereign_scoring.py against the
generic engine. This module covers the step in front of it: given several
agency ratings of different ages, which one does SPEC.md §3 pick?

SPEC.md §3 as originally confirmed said: "use only 2025 or 2026 ratings,
most recent per agency, take the weakest". That is amended (see SPEC.md §3
"Recency window") to add a preference for very recent actions:

    1. Eligibility - drop anything older than the vintage floor (2025-01-01).
    2. Recency window - if any eligible rating is within 90 days, only those
       are considered.
    3. Weakest - lowest band score in the resulting pool wins.
    4. Tie - the more recent action wins.
    5. No eligible rating -> 'Old'.  No rating at all -> 'NA'.  Both score 1.

Ordering comes from the band table, not from a rating scale in Python
(SPEC.md: "No indicator mnemonics, units, or band values hardcoded").
Ratings that share a band are score-equivalent, so ranking by band score
loses nothing the register cares about.
"""
from datetime import date

import pytest

from backend.scoring.sovereign_selection import (
    AgencyRating,
    select_sovereign_rating,
)

# Same shape as test_sovereign_scoring.py's fixture - SPEC §3's table.
RATING_TO_SCORE = {
    "AAA": 5, "AA+": 5, "AA": 5, "AA-": 5, "A+": 5, "A": 5, "A-": 5,
    "BBB+": 5, "BBB": 5, "BBB-": 5,
    "Aaa": 5, "Aa1": 5, "Aa2": 5, "Aa3": 5, "A1": 5, "A2": 5, "A3": 5,
    "Baa1": 5, "Baa2": 5, "Baa3": 5,
    "BB+": 4, "BB": 4, "BB-": 4, "Ba1": 4, "Ba2": 4, "Ba3": 4,
    "B+": 3, "B": 3, "B-": 3, "B1": 3, "B2": 3, "B3": 3,
    "CCC+": 2, "CCC": 2, "CCC-": 2, "Caa1": 2, "Caa2": 2, "Caa3": 2,
    "SD": 1, "D": 1, "RD": 1, "CC": 1, "C": 1, "Ca": 1,
    "Old": 1, "NA": 1,
}

BANDS = [
    {"lower_bound": None, "upper_bound": None, "input_value_exact": r, "score": s}
    for r, s in RATING_TO_SCORE.items()
]

TODAY = date(2026, 9, 7)
FLOOR = date(2025, 1, 1)


def r(agency, rating, d):
    return AgencyRating(agency=agency, rating=rating, outlook=None, as_of_date=d)


def select(ratings, today=TODAY):
    return select_sovereign_rating(ratings, BANDS, today=today, vintage_floor=FLOOR)


# ------------------------------------------------------------------ SPEC §3
def test_weakest_across_agencies_wins():
    """Both eligible and outside the recency window: weakest wins."""
    out = select([
        r("S&P", "BB-", date(2025, 3, 1)),       # score 4
        r("Moody's", "B3", date(2025, 6, 1)),    # score 3 - weaker
    ])
    assert out.value == "B3"
    assert out.agency == "Moody's"
    assert out.score == 3


def test_weakest_wins_even_when_older():
    """A weaker older rating beats a stronger newer one, inside the pool."""
    out = select([
        r("S&P", "BB", date(2026, 5, 1)),        # newer, score 4
        r("Moody's", "Caa1", date(2025, 2, 1)),  # older, score 2 - weaker
    ])
    assert out.value == "Caa1"


def test_ratings_before_vintage_floor_are_excluded():
    """A 2024 rating cannot be selected even though it is the weakest."""
    out = select([
        r("S&P", "B", date(2025, 10, 10)),       # eligible, score 3
        r("Moody's", "Caa1", date(2024, 3, 7)),  # pre-2025, weaker, ignored
    ])
    assert out.value == "B"
    assert out.agency == "S&P"
    assert "Moody's" in out.excluded_stale


def test_no_eligible_rating_uses_the_weakest_stale_one_and_flags_it():
    """Nothing since the floor: the newest evidence is used, and FLAGGED.

    Changed 2026-09-14 by instruction. Previously this scored 1 ('Old'),
    which discarded the only evidence the register had and told the reader
    less than the evidence plus a warning does. The weakest-of-the-pool rule
    still applies within the stale ratings.
    """
    out = select([
        r("S&P", "B-", date(2024, 3, 22)),        # score 3
        r("Moody's", "Caa1", date(2023, 7, 27)),  # score 2 - weaker, wins
    ])
    assert out.basis == "STALE_AGENCY"
    assert out.is_stale
    assert (out.value, out.score) == ("Caa1", 2)
    assert "confirm before use" in out.rationale


def test_the_old_rule_still_stands_when_stale_data_is_refused():
    """use_stale=False keeps the strict reading: nothing current -> 'Old'."""
    out = select_sovereign_rating(
        [r("S&P", "B-", date(2024, 3, 22))], BANDS,
        today=TODAY, vintage_floor=FLOOR, use_stale=False)
    assert (out.basis, out.value, out.score) == ("OLD", "Old", 1)


def test_no_ratings_at_all_is_na():
    out = select([])
    assert out.value == "NA"
    assert out.score == 1
    assert out.basis == "NA"


def test_placeholder_ratings_are_ignored():
    """TradingEconomics prints 'N/A' / '-' where an agency has no live rating."""
    out = select([
        r("S&P", "N/A", date(2026, 8, 1)),
        r("Moody's", "Caa1", date(2025, 2, 28)),
    ])
    assert out.value == "Caa1"
    assert out.agency == "Moody's"


def test_unknown_rating_string_is_not_selected():
    """A rating with no band row cannot be scored, so it cannot be chosen."""
    out = select([
        r("S&P", "ZZZ", date(2026, 8, 1)),
        r("Moody's", "B2", date(2026, 7, 1)),
    ])
    assert out.value == "B2"
    assert "S&P" in out.excluded_unscorable


# ------------------------------------------------- amended recency window
def test_recent_window_takes_priority_over_older_weaker():
    """
    The amendment: a rating inside the 90-day window is preferred even when
    an older *eligible* rating is weaker. This is the case that distinguishes
    the amended rule from SPEC §3 as originally written.
    """
    out = select([
        r("S&P", "B", date(2026, 8, 28)),        # 10 days old, score 3
        r("Moody's", "Caa1", date(2025, 2, 1)),  # eligible but old, score 2
    ])
    assert out.value == "B"
    assert out.basis == "RECENT_WINDOW"
    assert "Moody's" in out.excluded_outside_window


def test_weakest_within_the_recent_window():
    """Two ratings inside the window: the weakest of them wins."""
    out = select([
        r("S&P", "BB-", date(2026, 8, 1)),       # score 4
        r("Moody's", "B3", date(2026, 7, 15)),   # score 3 - weaker
    ])
    assert out.value == "B3"
    assert out.basis == "RECENT_WINDOW"


def test_falls_back_to_full_pool_when_window_empty():
    """No rating inside 90 days -> weakest across everything eligible."""
    out = select([
        r("S&P", "BB", date(2025, 5, 1)),
        r("Moody's", "Caa2", date(2025, 9, 1)),
    ])
    assert out.value == "Caa2"
    assert out.basis == "VINTAGE_POOL"


def test_tie_on_band_score_breaks_to_most_recent():
    """B- and B3 both score 3; the newer action is reported."""
    out = select([
        r("S&P", "B-", date(2026, 1, 10)),
        r("Moody's", "B3", date(2026, 4, 2)),
    ])
    assert out.score == 3
    assert out.agency == "Moody's"
    assert out.as_of_date == date(2026, 4, 2)


# ------------------------------------------------------- Fitch incompleteness
def test_missing_fitch_is_flagged_incomplete():
    """
    SPEC §3 requires the weakest of S&P, Fitch and Moody's. The
    TradingEconomics feed carries no Fitch, so every selection from it is
    incomplete and must say so - the true weakest may be unobserved.
    """
    out = select([
        r("S&P", "B", date(2026, 5, 15)),
        r("Moody's", "B3", date(2026, 8, 28)),
    ])
    assert out.is_incomplete is True
    assert out.missing_agencies == ("Fitch",)


def test_complete_when_all_three_present():
    out = select([
        r("S&P", "B", date(2026, 5, 15)),
        r("Moody's", "B3", date(2026, 8, 28)),
        r("Fitch", "B", date(2026, 4, 10)),
    ])
    assert out.is_incomplete is False
    assert out.missing_agencies == ()


def test_old_and_na_are_still_flagged_incomplete():
    """An absent-Fitch feed cannot prove 'Old' either."""
    assert select([]).is_incomplete is True
    assert select([r("S&P", "B", date(2024, 1, 1))]).is_incomplete is True


# ---------------------------------------------------------------- provenance
def test_result_carries_provenance_for_the_audit_trail():
    out = select([
        r("S&P", "B", date(2026, 5, 15)),
        r("Moody's", "B3", date(2026, 8, 28)),
    ])
    assert out.considered == 2
    assert out.agencies_present == ("Moody's", "S&P")
    assert out.as_of_date == date(2026, 8, 28)
    assert "recency window" in out.rationale.lower()


def test_only_one_agency_still_selects():
    out = select([r("Moody's", "Caa2", date(2026, 5, 29))])
    assert out.value == "Caa2"
    assert out.agencies_present == ("Moody's",)
    assert out.is_incomplete is True

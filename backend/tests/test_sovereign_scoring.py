"""
Tests for SPEC.md §3 (sovereign risk band table), against the real engine.

Originally written against a hypothetical backend.scoring.sovereign module
with a hardcoded rating->score dict. That would have violated SPEC.md:
"No indicator mnemonics, units, or band values hardcoded in Python or in
migrations. They live in seed data." The generic engine
(ScoringEngine.map_value_to_score(), driven entirely by
methodology_indicator_bands rows) already handles arbitrary categorical
bands - adding SOVEREIGN_RISK is a data change
(supabase/migrations/20260801000000_register_27_countries.sql), not a code
change. So these tests call the real engine directly, with a bands fixture
shaped like SPEC §3's table - the same data that migration seeds - rather
than a bespoke module. map_value_to_score() takes the bands list as a plain
argument, so no DB connection is needed here.

SPEC §3: weakest of S&P / Fitch / Moody's, most recent 2025/2026 rating per
agency. Moody's ratings land in the same five score buckets as S&P/Fitch -
SPEC states this via explicit examples (Aaa=AAA, Ba1=BB+, B1=B+,
Caa1=CCC+) and one shorthand range ("Baa3 … Aaa" for score 5). The score-5
Moody's list below expands that range using the standard, unambiguous
Moody's notch order (Baa3, Baa2, Baa1, A3, A2, A1, Aa3, Aa2, Aa1, Aaa) -
SPEC itself doesn't spell out each notch, flagging that expansion here
rather than presenting it as verbatim SPEC text.
"""
import pytest

from backend.scoring.engine import ScoringEngine

# SPEC.md §3 band table: rating -> score. Same data as the
# SOVEREIGN_RISK rows in 20260801000000_register_27_countries.sql.
RATING_TO_SCORE = {
    # Score 5 - S&P / Fitch
    "AAA": 5, "AA+": 5, "AA": 5, "AA-": 5,
    "A+": 5, "A": 5, "A-": 5,
    "BBB+": 5, "BBB": 5, "BBB-": 5,
    # Score 5 - Moody's ("Baa3 … Aaa" expanded, see module docstring)
    "Aaa": 5, "Aa1": 5, "Aa2": 5, "Aa3": 5,
    "A1": 5, "A2": 5, "A3": 5,
    "Baa1": 5, "Baa2": 5, "Baa3": 5,
    # Score 4
    "BB+": 4, "BB": 4, "BB-": 4,
    "Ba1": 4, "Ba2": 4, "Ba3": 4,
    # Score 3
    "B+": 3, "B": 3, "B-": 3,
    "B1": 3, "B2": 3, "B3": 3,
    # Score 2
    "CCC+": 2, "CCC": 2, "CCC-": 2,
    "Caa1": 2, "Caa2": 2, "Caa3": 2,
    # Score 1
    "SD": 1, "D": 1, "RD": 1, "CC": 1, "C": 1,
    "Ca": 1,
    # Score 1 - special markers, SPEC §3
    "Old": 1,   # "No 2025/2026 action from any agency"
    "NA": 1,    # "Never rated"
}

SOVEREIGN_BANDS = [
    {"lower_bound": None, "upper_bound": None, "input_value_exact": rating, "score": score}
    for rating, score in RATING_TO_SCORE.items()
]


@pytest.fixture
def engine():
    return ScoringEngine("test")


@pytest.mark.parametrize("rating,expected_score", sorted(RATING_TO_SCORE.items()))
def test_rating_to_score(engine, rating, expected_score):
    assert engine.map_value_to_score(rating, SOVEREIGN_BANDS, "SOVEREIGN_RISK") == expected_score


def test_unrated_and_unrecognized_values_raise():
    engine = ScoringEngine("test")
    with pytest.raises(ValueError):
        engine.map_value_to_score("NotARating", SOVEREIGN_BANDS, "SOVEREIGN_RISK")


# weakest_score (multi-agency aggregation - SPEC §3: "weakest, not average")
# is NOT implemented anywhere yet. It needs distinct S&P/Fitch/Moody's
# fields per country, which the schema doesn't have (analyst_assessments
# stores one value per indicator/country/date, not three separate agency
# ratings) - that's separate, larger work than this session's register
# seeding. Left as an explicit gap rather than faked with a passing test.
@pytest.mark.skip(reason="multi-agency rating storage does not exist yet - SPEC §3 'weakest, not average'")
def test_weakest_score_takes_the_worst_not_the_average():
    pass

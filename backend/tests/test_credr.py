"""
Tests for the Oxford CREDR <-> agency rating conversion.

CREDR is Oxford's "Credit rating, average", units "AAA=20": a 20-point scale
running the same direction as this register's notch (higher = better credit),
averaged across Moody's, S&P and Fitch.

The scale is DERIVED from notch in db/seed.sql rather than transcribed, so
these tests check that derivation as much as the conversion. The register has
22 points because it separates CC, C and SD/D/RD; Oxford has 20 because it
collapses them. Hence credr = notch - 2, floored at 1.

Calibration is confirmed against real Oxford values and the agency ratings
already in the database:

    Ethiopia      CREDR  1.00   S&P SD    -> credr 1
    Burkina Faso  CREDR  4.00   S&P CCC+  -> credr 4
    Mauritius     CREDR 11.00   S&P BBB-  -> credr 11
    Botswana      CREDR 11.75   S&P BBB-  -> credr 11

This replaces an earlier attempt using Oxford's published "Sovereign Credit
Rating (CREDR_EPRE)" 1-10 glossary table. That table does not describe the
CREDR_EPRE series this subscription returns: it converted Ethiopia, a
sovereign in selective default, to "BB+/BB", and every one of the 27 to a
rating better than the agencies assign.
"""
import pytest

from backend.scoring.credr import (
    credr_to_rating_band,
    rating_to_credr,
    round_credr,
    scale_bounds,
)

# The full S&P side of Oxford's 20-point scale.
SP_SCALE = [
    (20, "AAA"), (19, "AA+"), (18, "AA"), (17, "AA-"),
    (16, "A+"), (15, "A"), (14, "A-"),
    (13, "BBB+"), (12, "BBB"), (11, "BBB-"),
    (10, "BB+"), (9, "BB"), (8, "BB-"),
    (7, "B+"), (6, "B"), (5, "B-"),
    (4, "CCC+"), (3, "CCC"), (2, "CCC-"),
]

MOODYS_EQUIVALENT = [
    (20, "Aaa"), (13, "Baa1"), (11, "Baa3"), (6, "B2"), (2, "Caa3"),
]


@pytest.fixture
def scale(seeded_db):
    """The seeded scale, read from the real database so a drift between
    db/seed.sql and these expectations fails here, not in production."""
    rows = seeded_db.execute(
        "SELECT agency_scale, rating, notch, credr_score FROM sovereign_rating_scale"
    ).fetchall()
    return [{"agency_scale": a, "rating": r, "notch": n, "credr_score": c}
            for a, r, n, c in rows]


# ------------------------------------------------------- rating -> CREDR

@pytest.mark.parametrize("expected, rating", SP_SCALE)
def test_sp_ratings_sit_on_oxfords_20_point_scale(scale, expected, rating):
    assert rating_to_credr(rating, "S&P", scale) == expected


@pytest.mark.parametrize("expected, rating", MOODYS_EQUIVALENT)
def test_moodys_ratings_match_their_sp_equivalent(scale, expected, rating):
    assert rating_to_credr(rating, "Moody's", scale) == expected


def test_the_scale_tops_out_at_twenty(scale):
    """Units are literally "AAA=20"."""
    assert rating_to_credr("AAA", "S&P", scale) == scale_bounds(scale)[1] == 20


def test_everything_at_or_below_cc_collapses_to_one(scale):
    """Oxford has 20 points where this register has 22, because it does not
    separate CC, C and the default variants."""
    for rating in ("CC", "C", "D", "RD", "SD"):
        assert rating_to_credr(rating, "S&P", scale) == scale_bounds(scale)[0] == 1


def test_bbb_plus_is_thirteen(scale):
    """The value that identified this scale in the live data."""
    assert rating_to_credr("BBB+", "S&P", scale) == 13


def test_an_unknown_rating_returns_none_rather_than_guessing(scale):
    assert rating_to_credr("NR", "S&P", scale) is None
    assert rating_to_credr("", "S&P", scale) is None


def test_c_is_resolved_per_scale(scale):
    """'C' is a real rating on BOTH scales and means different things."""
    assert rating_to_credr("C", "S&P", scale) == 1
    assert rating_to_credr("C", "Moody's", scale) == 1


# ------------------------------------------------------- CREDR -> rating

@pytest.mark.parametrize("score, rating", SP_SCALE)
def test_each_score_maps_back_to_its_rating(scale, score, rating):
    band = credr_to_rating_band(score, scale)
    assert band["sp"] == [rating], f"CREDR {score}"


def test_most_scores_are_one_to_one_unlike_epre(scale):
    """Oxford's 20-point scale is 1:1 with the register's notch down to CCC-,
    so it yields a single rating rather than a band - the whole reason it is
    a better cross-check than the 1-10 EPRE table."""
    assert credr_to_rating_band(11, scale)["label"] == "BBB-"
    assert credr_to_rating_band(13, scale)["label"] == "BBB+"


def test_the_bottom_of_the_scale_is_a_band(scale):
    """CREDR 1 covers CC, C and every default variant. It reads as a range."""
    band = credr_to_rating_band(1, scale)
    assert band["sp"] == ["CC", "C", "D", "RD", "SD"]
    assert band["label"] == "CC to SD"


def test_moodys_side_comes_back_too(scale):
    band = credr_to_rating_band(13, scale)
    assert band["moodys"] == ["Baa1"]


def test_an_out_of_range_score_yields_no_band(scale):
    assert credr_to_rating_band(0, scale) is None
    assert credr_to_rating_band(21, scale) is None


# --------------------------------------------------------------- rounding

def test_a_fractional_score_rounds_to_a_whole_rating():
    """Oxford publishes 5.58 and 11.75 because CREDR averages three agencies."""
    assert round_credr(5.58) == 6
    assert round_credr(11.75) == 12
    assert round_credr(4.92) == 5


def test_rounding_is_half_up_not_bankers():
    """Python's round() sends 4.5 to 4 and 5.5 to 6 - two values the same
    distance from their boundary rounding in opposite directions."""
    assert round_credr(4.5) == 5
    assert round_credr(5.5) == 6
    assert round_credr(10.5) == 11


def test_rounding_clamps_to_the_seeded_range(scale):
    """The bounds come from the seeded scale, not from constants in Python -
    so a change to db/seed.sql changes them and nothing drifts."""
    assert round_credr(0.2, scale) == 1
    assert round_credr(20.9, scale) == 20


def test_the_scale_bounds_are_read_not_assumed(scale):
    assert scale_bounds(scale) == (1, 20)


def test_scale_bounds_refuses_an_unseeded_scale():
    with pytest.raises(ValueError, match="credr_score"):
        scale_bounds([{"agency_scale": "S&P", "rating": "AAA", "credr_score": None}])


def test_a_missing_score_stays_missing():
    assert round_credr(None) is None


# --------------------------------------------- direction against the register

def test_credr_runs_the_same_way_as_notch(scale):
    """Unlike EPRE, higher CREDR is BETTER credit - the same direction as the
    register's notch and its 1-5 score. No inversion anywhere."""
    assert rating_to_credr("AAA", "S&P", scale) > rating_to_credr("B", "S&P", scale)
    assert rating_to_credr("B", "S&P", scale) > rating_to_credr("D", "S&P", scale)


def test_conversion_round_trips_for_every_unambiguous_rating(scale):
    """Every rating above CC survives rating -> CREDR -> rating unchanged."""
    for row in scale:
        if row["agency_scale"] != "S&P" or (row["notch"] or 0) < 4:
            continue
        score = rating_to_credr(row["rating"], "S&P", scale)
        assert credr_to_rating_band(score, scale)["sp"] == [row["rating"]]

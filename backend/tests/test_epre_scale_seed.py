"""The EPRE column must be SEEDED, because the dashboard reads it on load.

This is a regression test for a seed gap that took the All Countries page down
in a freshly bootstrapped copy of the register. `epre_score` stopped being the
scale that SCORES a sovereign when CREDR replaced it, and db/seed.sql stopped
populating it - but the column is still READ, to show what Oxford's own table
would call each EPRE figure beside the agency ratings. Every working database
had values from an older seed run, so nothing failed here; a database built
from schema.sql + seed.sql had NULLs, and `scale_bounds` raises rather than
inventing a range:

    ValueError: sovereign_rating_scale has no epre_score values.

which reached the browser as a traceback where the register's landing table
should have been.

So these tests are about the SEED, not the arithmetic - test_credr.py covers
the conversion mechanics that both scales share. They read the real seed
through `seeded_db`, which is the only way this class of gap shows up: a
hand-written fixture would carry the values the live database happens to have.
"""
import pytest

from backend.scoring.epre import (
    epre_to_rating_band,
    load_scale,
    round_epre,
    scale_bounds,
)


@pytest.fixture
def scale(seeded_db):
    return load_scale(seeded_db)


def test_the_seed_populates_epre_score_for_every_rating(scale):
    """Not one NULL. A partly-filled column is worse than an empty one: the
    bounds would come back from whatever happened to be seeded."""
    missing = [r["rating"] for r in scale if r["epre_score"] is None]
    assert missing == [], f"no epre_score for {missing} - db/seed.sql must derive it"


def test_the_scale_covers_oxfords_published_range(scale):
    assert scale_bounds(scale) == (1, 10)


def test_epre_walks_the_agency_scale_in_pairs(scale):
    """Oxford's table groups two notches per score from the top - AAA/AA+ = 1,
    AA/AA- = 2 - and collapses CCC- and below into 10. Checked against the
    letters rather than re-running the seed's own arithmetic."""
    expected = {
        "AAA": 1, "AA+": 1, "AA": 2, "AA-": 2, "A+": 3, "A": 3,
        "A-": 4, "BBB+": 4, "BBB": 5, "BBB-": 5, "BB+": 6, "BB": 6,
        "BB-": 7, "B+": 7, "B": 8, "B-": 8, "CCC+": 9, "CCC": 9,
        "CCC-": 10, "CC": 10, "C": 10, "D": 10, "SD": 10, "RD": 10,
    }
    for row in scale:
        if row["agency_scale"] != "S&P":
            continue
        assert row["epre_score"] == expected[row["rating"]], row["rating"]


def test_higher_epre_is_worse_credit_the_opposite_of_credr(scale):
    """The one thing that makes these two Oxford scales dangerous together.
    A sign error here would print AAA where the series says default."""
    by_rating = {r["rating"]: r for r in scale if r["agency_scale"] == "S&P"}
    assert by_rating["AAA"]["epre_score"] < by_rating["B"]["epre_score"]
    assert by_rating["B"]["epre_score"] < by_rating["SD"]["epre_score"]
    assert by_rating["AAA"]["credr_score"] > by_rating["SD"]["credr_score"]


def test_a_fractional_epre_converts_to_a_rating_band(scale):
    """What the register actually does with this column: Oxford publishes 3.8
    because it averages three agencies, and the page shows the letters that
    figure lands on."""
    band = epre_to_rating_band(round_epre(3.8, scale), scale)
    assert band["epre"] == 4
    assert band["sp"] == ["A-", "BBB+"]


def test_the_table_is_optimistic_and_that_is_visible(scale):
    """Ethiopia's EPRE sits near 6, which Oxford's table calls BB+/BB while the
    agencies have it in selective default. The conversion is DISPLAYED for
    exactly this reason and never scored - see SPEC.md."""
    band = epre_to_rating_band(round_epre(6.0, scale), scale)
    assert band["sp"] == ["BB+", "BB"]

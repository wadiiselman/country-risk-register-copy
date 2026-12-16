"""
Tests for the Wikipedia sovereign ratings source.

fixtures/wikipedia/credit_ratings_parse.json is the VERBATIM MediaWiki API
response for "List of countries by credit rating", revision 1390821713,
captured 2026-12-12. Every guard below exists because anyone can edit the
page: nothing it says is scored without a date, a place on the agency's
scale, and - for a large move - an analyst's confirmation.
"""
import json
from pathlib import Path

import pytest

from backend.ingestion.wikipedia_ratings import (
    AGENCIES,
    article_key,
    keys_for,
    normalize_rating,
    parse_date,
    parse_page,
    review,
)

FX = Path(__file__).parent / "fixtures" / "wikipedia" / "credit_ratings_parse.json"


@pytest.fixture(scope="module")
def parsed():
    html = json.loads(FX.read_text(encoding="utf-8"))["parse"]["text"]
    return parse_page(html)


def _row(parsed, article, agency):
    rows, _, _ = parsed
    found = [r for r in rows if r["article"] == article and r["agency"] == agency]
    assert len(found) == 1, (article, agency, found)
    return found[0]


# --------------------------------------------------------------- the page
class TestPage:
    def test_all_three_agencies_are_found(self, parsed):
        _, found, _ = parsed
        assert set(AGENCIES) <= set(found)

    def test_other_agencies_are_skipped(self, parsed):
        """DBRS, Scope, JCR are on the page; SPEC section 3 names three."""
        rows, found, _ = parsed
        assert set(found) == set(AGENCIES)
        assert {r["agency"] for r in rows} == set(AGENCIES)

    def test_cameroon_fitch_is_the_october_downgrade(self, parsed):
        """The action TheGlobalEconomy never delivered."""
        r = _row(parsed, "cameroon", "Fitch")
        assert (r["rating"], r["as_of_date"]) == ("B-", "2026-10-16")

    def test_the_unicode_minus_is_normalised(self, parsed):
        rows, _, _ = parsed
        assert not any("−" in r["rating"] for r in rows)

    def test_fitch_rows_cite_fitch(self, parsed):
        r = _row(parsed, "egypt", "Fitch")
        assert r["source_url"] and "fitchratings.com" in r["source_url"]

    def test_moodys_uses_moodys_notation(self, parsed):
        assert _row(parsed, "egypt", "Moody's")["rating"].startswith("Caa")

    def test_congo_is_matched_by_article_not_by_the_text_shown(self, parsed):
        """Moody's table shows "Congo" for Brazzaville and "DR Congo" for
        Kinshasa - the reverse of TradingEconomics' /congo/."""
        assert _row(parsed, "republicofthecongo", "Moody's")["name"] == "Congo"
        assert _row(parsed, "democraticrepublicofthecongo", "Moody's")["name"] == "DR Congo"

    def test_every_row_is_dated(self, parsed):
        rows, _, _ = parsed
        assert rows and all(r["as_of_date"] for r in rows)


# ----------------------------------------------------------- small parsers
@pytest.mark.parametrize("raw,expected", [
    ("B−", "B-"), ("BBB+", "BBB+"), ("Caa1", "Caa1"), ("CCC+[a]", "CCC+"),
    ("AA*", "AA"), ("—", None), ("NR", None), ("", None)])
def test_normalize_rating(raw, expected):
    assert normalize_rating(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("27 March 2026", "2026-03-27"), ("8 October 2026", "2026-10-08"),
    ("March 27, 2026", "2026-03-27"), ("March 2026", "2026-03-01"),
    ("27 March 2026[3]", "2026-03-27"), ("", None), ("recently", None)])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_article_key_decodes_the_url():
    assert article_key("/wiki/S%C3%A3o_Tom%C3%A9_and_Pr%C3%ADncipe") == "saotomeandprincipe"
    assert article_key("#cite_note-3") is None


@pytest.mark.parametrize("iso,name,article", [
    ("CIV", "Côte d'Ivoire", "/wiki/Ivory_Coast"),
    ("COD", "DR Congo", "/wiki/Democratic_Republic_of_the_Congo"),
    ("COG", "Congo, Rep.", "/wiki/Republic_of_the_Congo"),
    ("CPV", "Cabo Verde", "/wiki/Cape_Verde"),
    ("SWZ", "Eswatini", "/wiki/Eswatini"),
    ("EGY", "Egypt", "/wiki/Egypt")])
def test_register_markets_reach_their_article(iso, name, article):
    assert article_key(article) in keys_for(iso, name)


def test_brazzaville_can_never_read_kinshasa():
    assert article_key("/wiki/Democratic_Republic_of_the_Congo") not in keys_for("COG", "Congo, Rep.")


# ---------------------------------------------------------------- guards
NOTCH = {("S&P", "BB"): 11, ("S&P", "B"): 8, ("S&P", "B-"): 7, ("S&P", "CCC+"): 6,
         ("Moody's", "Caa1"): 6, ("Moody's", "B3"): 7}


def cand(rating, date="2026-10-16", agency="Fitch"):
    return {"agency": agency, "rating": rating, "as_of_date": date}


def prev(rating, date="2026-04-01", agency="Fitch"):
    return {"agency": agency, "rating": rating, "as_of_date": date}


class TestReview:
    def test_one_notch_is_accepted(self):
        assert review(cand("B-"), prev("B"), NOTCH, 2) == ("accept", None)

    def test_two_notches_is_accepted(self):
        assert review(cand("CCC+"), prev("B"), NOTCH, 2)[0] == "accept"

    def test_more_than_the_seeded_jump_is_held(self):
        verdict, why = review(cand("CCC+"), prev("BB"), NOTCH, 2)
        assert verdict == "hold"
        assert "5 notches from BB" in why

    def test_off_scale_is_refused(self):
        """A typo or a vandalised cell never scores."""
        verdict, why = review(cand("BBBB"), prev("B"), NOTCH, 2)
        assert verdict == "refuse"
        assert "not on the S&P scale" in why

    def test_fitch_is_checked_on_the_sp_scale(self):
        assert review(cand("Caa1", agency="Fitch"), None, NOTCH, 2)[0] == "refuse"

    def test_moodys_on_its_own_scale(self):
        assert review(cand("Caa1", agency="Moody's"),
                      prev("B3", agency="Moody's"), NOTCH, 2)[0] == "accept"

    def test_a_first_rating_is_accepted(self):
        assert review(cand("BB"), None, NOTCH, 2)[0] == "accept"

    def test_an_older_row_is_accepted_whatever_the_jump(self):
        """It cannot displace the newer action, so it cannot change a score.
        This is how Wikipedia's lagging Moody's rows are made harmless."""
        assert review(cand("BB", date="2022-01-01"), prev("CCC+"), NOTCH, 2)[0] == "accept"


# ------------------------------------------------------------------ seed
def test_seed_defines_the_source_and_the_threshold(seeded_db):
    assert seeded_db.execute(
        "SELECT refresh_expected_days FROM data_sources WHERE code = 'WIKIPEDIA'"
    ).fetchone() == (45,)
    (value,) = seeded_db.execute(
        "SELECT value FROM methodology_parameters "
        "WHERE name = 'RATING_JUMP_REVIEW_NOTCHES'").fetchone()
    assert value == 2


def test_it_runs_with_everything_else():
    from backend.ingestion.registry import SOURCES
    assert "WIKIPEDIA" in {s.code for s in SOURCES}

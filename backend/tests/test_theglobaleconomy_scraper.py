"""
Tests for the TheGlobalEconomy sovereign rating scraper.

fixtures/theglobaleconomy/*.html are live captures (2026-09-14) trimmed to
the ratings table - the pages are ~185 KB of site furniture around a 2 KB
table, and the fixture should be the thing under test.

Each case below is a failure mode found in the live site before the ingestor
was written:

  * A BAD SLUG RETURNS AN EMPTY BODY WITH HTTP 200 - no 404, no placeholder.
    That is cleanly distinguishable from a real page with no table, which is
    a genuinely unrated sovereign (Somalia). The two must never be confused:
    one is a bug in our URL, the other is a fact about the world.
  * DATES ARE MONTH PRECISION ("5/2026"). Stored as the first of the month,
    which can only make an action look older, never newer, so it cannot
    smuggle a stale rating past the SPEC §3 eligibility floor.
  * A FOURTH AGENCY, SCOPE, APPEARS for some markets. SPEC §3 names three;
    letting a fourth in would change the methodology silently, so it is
    skipped AND reported.
  * AGENCY NAMES MUST MATCH THE OTHER SOURCE'S. v_latest_sovereign_ratings
    partitions by (country, agency), so "Standard & Poor's" here and "S&P"
    from TradingEconomics would be two agencies, and both would survive as
    "latest" - quietly doubling one agency's vote in a weakest-of-three rule.
"""
from pathlib import Path

import pytest

from backend.ingestion.theglobaleconomy import (
    SLUG_OVERRIDES,
    normalize_name,
    parse_country_index,
    parse_date,
    parse_ratings_page,
    slug_for,
)

FX = Path(__file__).parent / "fixtures" / "theglobaleconomy"


def html(name):
    return (FX / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def angola():
    rows, skipped = parse_ratings_page(html("angola.html"))
    return rows, skipped


# ------------------------------------------------------------------ dates
class TestDate:
    @pytest.mark.parametrize("raw,expected", [
        ("5/2026", "2026-05-01"),
        ("11/2025", "2025-11-01"),
        ("1/1994", "1994-01-01"),
        ("12/2024", "2024-12-01"),
        ("2026-05-01", "2026-05-01"),
    ])
    def test_month_precision_becomes_first_of_month(self, raw, expected):
        assert parse_date(raw) == expected

    @pytest.mark.parametrize("raw", ["", "  ", "13/2026", "May 2026", "2026", "-"])
    def test_unparseable_dates_are_rejected_not_guessed(self, raw):
        # An undated action cannot be ranked by SPEC §3, so it is dropped
        # rather than given a plausible date.
        assert parse_date(raw) is None


# ------------------------------------------------------------- one country
class TestRatingsTable:
    def test_full_history_is_kept_not_just_the_latest(self, angola):
        rows, _ = angola
        assert len(rows) == 59

    def test_all_three_agencies_are_present(self, angola):
        rows, _ = angola
        assert sorted({r["agency"] for r in rows}) == ["Fitch", "Moody's", "S&P"]

    def test_agency_labels_match_the_other_ratings_source(self, angola):
        # "Standard & Poor's" on the page, "S&P" in the register - the same
        # spelling TradingEconomics writes. See the module docstring.
        rows, _ = angola
        assert "Standard & Poor's" not in {r["agency"] for r in rows}

    def test_fitch_is_current(self, angola):
        # The whole reason this source exists: TradingEconomics has no Fitch,
        # and its absence produced false "Old" verdicts.
        rows, _ = angola
        fitch = [r for r in rows if r["agency"] == "Fitch"]
        assert max(r["as_of_date"] for r in fitch) == "2026-05-01"
        newest = [r for r in fitch if r["as_of_date"] == "2026-05-01"][0]
        assert (newest["rating"], newest["outlook"]) == ("B-", "Stable")

    def test_nr_outlook_is_dropped_not_stored_as_a_word(self, angola):
        rows, _ = angola
        sp = [r for r in rows if r["agency"] == "S&P"
              and r["as_of_date"] == "2026-03-01"][0]
        assert sp["rating"] == "B-"
        assert sp["outlook"] is None

    def test_every_row_is_dated_and_rated(self, angola):
        rows, _ = angola
        assert all(r["as_of_date"] and r["rating"] for r in rows)


# ------------------------------------------------------ agencies and gaps
class TestAgencyFiltering:
    def test_scope_is_skipped_and_reported(self):
        rows, skipped = parse_ratings_page(html("south_africa_with_scope.html"))
        assert skipped == ["Scope"]
        assert "Scope" not in {r["agency"] for r in rows}
        assert sorted({r["agency"] for r in rows}) == ["Fitch", "Moody's", "S&P"]

    def test_unrated_sovereign_is_empty_not_an_error(self):
        # Somalia: a real page, no ratings table. Distinct from a bad URL,
        # which the ingestor detects from an empty response body.
        rows, skipped = parse_ratings_page(html("unrated.html"))
        assert rows == [] and skipped == []


# -------------------------------------------------------------- routing
class TestSlugs:
    INDEX = {"angola": "Angola", "southafrica": "South-Africa",
             "kenya": "Kenya", "nigeria": "Nigeria"}

    def test_index_supplies_the_slug_so_new_markets_need_no_code(self):
        assert slug_for("ZAF", "South Africa", self.INDEX) == "South-Africa"
        assert slug_for("KEN", "Kenya", self.INDEX) == "Kenya"

    def test_market_absent_from_the_index_returns_none_not_a_guess(self):
        # 16 of the register's 54 are not published by this source. None
        # means "not covered"; guessing a slug would turn that into a run
        # failure every time.
        assert slug_for("SOM", "Somalia", self.INDEX) is None
        assert slug_for("SSD", "South Sudan", self.INDEX) is None

    @pytest.mark.parametrize("iso,expected", [
        ("CIV", "Ivory-Coast"),
        ("COD", "Democratic-Republic-of-the-Congo"),
        ("COG", "Republic-of-the-Congo"),
        ("CPV", "Cape-Verde"),
        ("SWZ", "Swaziland"),
    ])
    def test_overrides_win_over_the_index(self, iso, expected):
        # These five cannot be matched by name: the site keeps two former
        # country names and spells both Congos out in full.
        assert slug_for(iso, "irrelevant", self.INDEX) == expected
        assert SLUG_OVERRIDES[iso] == expected

    def test_derived_slug_is_the_fallback_when_the_index_is_unreachable(self):
        assert slug_for("ZAF", "South Africa", None) == "South-Africa"
        assert slug_for("STP", "Sao Tome and Principe", None) == "Sao-Tome-and-Principe"

    def test_accents_and_apostrophes_are_folded(self):
        assert normalize_name("Côte d'Ivoire") == "cotedivoire"
        assert normalize_name("Cote d Ivoire") == "cotedivoire"
        assert slug_for("XXX", "Côte d'Ivoire", None) == "Cote-dIvoire"

    def test_index_is_parsed_from_the_sites_own_links(self):
        index = parse_country_index(
            '<a href="/Angola/credit_rating/">Angola</a>'
            '<a href="/South-Africa/credit_rating/">South Africa</a>'
            '<a href="/Angola/gdp/">not a ratings link</a>')
        assert index == {"angola": "Angola", "southafrica": "South-Africa"}

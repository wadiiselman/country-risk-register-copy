"""
Tests for the TradingEconomics reserves / imports scraper.

fixtures/te_macro/*.html are VERBATIM captures of live pages (2026-09-11):
the two country-list pages, five per-country indicator pages, and the page
the site serves for a country that does not exist.

Each failure mode below was found in those captures before any scraper code
was written - which is the point of testing against real HTML:

  * THE PLACEHOLDER IS NO LONGER SMALL. An unknown country page is now
    ~100 KB with no tables. The ratings scraper's 20 KB size guard was
    written when it was ~2 KB and no longer fires; here the guard is "does
    the indicator's own summary table exist", which a placeholder cannot
    fake.
  * LIST LINKS USE DIFFERENT SLUGS FROM THE RATINGS PAGES. Cote d'Ivoire is
    /cote-d-ivoire/... in the list but "ivory-coast" in the ratings scraper;
    DR Congo is listed simply as "Congo". Matching by NAME missed DR Congo
    entirely yesterday. Matching is by the link's slug, against every slug
    each market is known by.
  * FREQUENCY CANNOT BE INFERRED. Nigeria's latest is dated "Mar/26" and
    looks quarterly; the page says Monthly. It is read from the page.
"""
from pathlib import Path

import pytest

from backend.ingestion.trading_economics_macro import (
    NotAnIndicatorPage,
    build_slug_map,
    parse_list_page,
    parse_number,
    parse_summary,
    period_end,
    previous_period_end,
)

FX = Path(__file__).parent / "fixtures" / "te_macro"


def html(name):
    return (FX / name).read_text(encoding="utf-8")


# Module-level, parsed once: the list page is 400 KB and every test in the
# class reads the same result.
@pytest.fixture(scope="module")
def imports():
    return parse_list_page(html("list_imports.html"))


# ------------------------------------------------------------- list page
class TestListPage:
    def test_egypt_row(self, imports):
        row = imports["egypt"]
        assert row["last"] == 12432.0
        assert row["previous"] == 8517.0
        assert row["reference"] == "Jun/26"
        assert row["unit"] == "USD Million"

    def test_rows_are_keyed_by_the_link_slug_not_the_name(self, imports):
        # "Congo" in the NAME column; the link is what identifies it.
        assert "congo" in imports
        assert "cote-d-ivoire" in imports

    def test_negative_values_are_kept_as_published(self, imports):
        """Guinea-Bissau's -288 is recorded faithfully; refusing it is the
        calculation's job, not the parser's."""
        assert imports["guinea-bissau"]["last"] < 0

    def test_many_countries_are_parsed(self, imports):
        assert len(imports) > 150

    def test_reserves_list_parses(self):
        res = parse_list_page(html("list_reserves.html"))
        assert res["egypt"]["unit"] == "USD Million"
        assert res["tunisia"]["unit"] == "TND Thousand"

    def test_a_page_without_the_table_raises(self):
        with pytest.raises(NotAnIndicatorPage):
            parse_list_page(html("placeholder.html"))


# ----------------------------------------------------- per-country summary
class TestSummary:
    def test_monthly_market(self):
        s = parse_summary(html("egypt_imports.html"))
        assert s["frequency"] == "Monthly"
        assert s["unit"] == "USD Million"
        assert s["actual"] == 12432.0
        assert s["previous"] == 8517.0

    def test_nigeria_is_monthly_despite_a_march_date(self):
        assert parse_summary(html("nigeria_imports.html"))["frequency"] == "Monthly"

    def test_quarterly_market(self):
        s = parse_summary(html("mali_imports.html"))
        assert s["frequency"] == "Quarterly"
        assert s["unit"] == "XOF Billion"

    def test_plural_unit_verbatim(self):
        assert parse_summary(html("gambia_imports.html"))["unit"] == "GMD Thousands"

    def test_reserves_page(self):
        s = parse_summary(html("tunisia_reserves.html"))
        assert s["unit"] == "TND Thousand"
        assert s["frequency"] == "Monthly"

    def test_the_100kb_placeholder_is_detected(self):
        """The guard the ratings scraper lost: size says nothing now."""
        page = html("placeholder.html")
        assert len(page) > 20_000                       # the old guard's blind spot
        with pytest.raises(NotAnIndicatorPage):
            parse_summary(page)


# ---------------------------------------------------------------- numbers
class TestNumbers:
    @pytest.mark.parametrize("raw,expected", [
        ("12432", 12432.0), ("12432.00", 12432.0), ("-288", -288.0),
        ("4,736,895.02", 4736895.02), (" 57220 ", 57220.0)])
    def test_parse(self, raw, expected):
        assert parse_number(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "-", "n/a", "12.3.4"])
    def test_unparseable(self, raw):
        assert parse_number(raw) is None


# ---------------------------------------------------------------- periods
class TestPeriods:
    @pytest.mark.parametrize("ref,expected", [
        ("Aug/26", "2026-08-31"), ("Jun/26", "2026-06-30"),
        ("Feb/24", "2024-02-29"), ("Feb/25", "2025-02-28"),
        ("Dec/24", "2024-12-31"), ("Mar/26", "2026-03-31")])
    def test_period_end(self, ref, expected):
        assert period_end(ref) == expected

    @pytest.mark.parametrize("ref", ["", None, "Q1/26", "August 2026", "13/26"])
    def test_unreadable_reference(self, ref):
        assert period_end(ref) is None

    def test_previous_month(self):
        assert previous_period_end("2026-06-30", "Monthly") == "2026-05-31"

    def test_previous_month_across_a_year(self):
        assert previous_period_end("2026-01-31", "Monthly") == "2025-12-31"

    def test_previous_quarter(self):
        assert previous_period_end("2026-03-31", "Quarterly") == "2025-12-31"

    def test_previous_year(self):
        assert previous_period_end("2025-12-31", "Yearly") == "2024-12-31"

    def test_previous_unknown_frequency(self):
        assert previous_period_end("2026-03-31", "Weekly") is None


# ------------------------------------------------------------- slug map
MARKETS = [("CIV", "Côte d'Ivoire"), ("COD", "DR Congo"),
           ("COG", "Congo, Rep."), ("SWZ", "Eswatini"),
           ("CPV", "Cabo Verde"), ("EGY", "Egypt"),
           ("GNB", "Guinea-Bissau"), ("STP", "Sao Tome and Principe")]


@pytest.fixture(scope="module")
def slugs():
    return build_slug_map(MARKETS)


class TestSlugMap:
    @pytest.mark.parametrize("slug,iso", [
        ("cote-d-ivoire", "CIV"), ("ivory-coast", "CIV"),
        ("congo", "COD"), ("republic-of-the-congo", "COG"),
        ("swaziland", "SWZ"), ("cape-verde", "CPV"), ("egypt", "EGY"),
        ("guinea-bissau", "GNB"), ("sao-tome-and-principe", "STP")])
    def test_every_known_slug_resolves(self, slugs, slug, iso):
        assert slugs[slug] == iso

    def test_congo_is_dr_congo_not_brazzaville(self, slugs):
        """The trap both TradingEconomics scrapers share: "congo" is DR Congo."""
        assert slugs["congo"] == "COD"
        assert slugs["republic-of-the-congo"] == "COG"

    def test_no_slug_maps_to_two_markets(self, slugs):
        # A dict cannot, but the builder must not silently overwrite either.
        assert len(set(slugs.values())) == len(MARKETS)

    def test_a_market_named_congo_cannot_capture_dr_congos_page(self):
        """If the register ever names Congo-Brazzaville plain "Congo", its
        name-derived slug must lose to DR Congo's explicit one."""
        m = build_slug_map([("COD", "DR Congo"), ("COG", "Congo")])
        assert m["congo"] == "COD"

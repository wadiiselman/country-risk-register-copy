"""
Tests for the TradingEconomics reserves / imports scraper.

fixtures/te_macro/*.html are VERBATIM captures of live pages (2026-12-12,
after the site's redesign): seven per-country indicator pages and the page
the site serves for a market it does not publish. The 2026-09-11 list-page
captures were removed with the list pages themselves: those pages no longer
carry a table, and answer a browser engine with 403.

Each failure mode below was found in real captures before code was written:

  * THE PLACEHOLDER IS NOT SMALL. An unknown country's page is 100 KB+ with
    no tables. The guard is "do the indicator's own tables exist", which a
    placeholder cannot fake.
  * SLUGS DIFFER BY PAGE TYPE. Cote d'Ivoire is /cote-d-ivoire/ on indicator
    pages but "ivory-coast" in the ratings scraper; DR Congo is /congo/.
  * FREQUENCY CANNOT BE INFERRED. It is read from the page (Gambia and Mali
    are quarterly; Nigeria monthly).
  * THE REFERENCE FORMAT CHANGED: "Oct 2026" since the redesign, "Oct/26"
    before it.
"""
from pathlib import Path

import pytest

from backend.ingestion.trading_economics_macro import (
    NotAnIndicatorPage,
    candidate_slugs,
    parse_indicator_page,
    parse_number,
    parse_related,
    parse_summary,
    period_end,
    previous_period_end,
)

FX = Path(__file__).parent / "fixtures" / "te_macro"


def html(name):
    return (FX / name).read_text(encoding="utf-8")


# -------------------------------------------------------- related table
class TestRelatedRow:
    def test_egypt_imports(self):
        row = parse_related(html("egypt_imports.html"), "Imports")
        assert row == {"last": 10640.0, "previous": 11071.0,
                       "unit": "USD Million", "reference": "Sep 2026"}

    def test_the_row_is_found_by_name_not_position(self):
        """Imports sits third in the table, after Balance of Trade and Exports."""
        row = parse_related(html("nigeria_imports.html"), "Imports")
        assert row["last"] == 4852803.77
        assert row["unit"] == "NGN Million"

    def test_reserves_row(self):
        row = parse_related(html("tunisia_reserves.html"), "Foreign Exchange Reserves")
        assert row["unit"] == "TND Thousand"
        assert row["reference"] == "Oct 2026"

    def test_a_name_not_in_the_table_raises(self):
        with pytest.raises(NotAnIndicatorPage):
            parse_related(html("egypt_imports.html"), "Foreign Exchange Reserves")

    def test_the_placeholder_raises(self):
        with pytest.raises(NotAnIndicatorPage):
            parse_related(html("placeholder.html"), "Imports")


class TestIndicatorPage:
    def test_both_tables_combined(self):
        page = parse_indicator_page(html("egypt_reserves.html"), "Foreign Exchange Reserves")
        assert page["last"] == 57600.0
        assert page["previous"] == 57500.0
        assert page["frequency"] == "Monthly"
        assert page["reference"] == "Nov 2026"

    def test_cote_d_ivoire_page(self):
        page = parse_indicator_page(html("civ_imports.html"), "Imports")
        assert page["unit"] == "XOF Billion"

    def test_value_disagreement_is_refused(self):
        """The two tables describe one figure; if they differ, neither is trusted."""
        page = html("egypt_imports.html").replace("10640.00", "10641.00", 1)
        with pytest.raises(NotAnIndicatorPage, match="mismatch"):
            parse_indicator_page(page, "Imports")

    def test_placeholder_is_not_covered(self):
        page = html("placeholder.html")
        assert len(page) > 20_000                       # size says nothing
        with pytest.raises(NotAnIndicatorPage):
            parse_indicator_page(page, "Foreign Exchange Reserves")


# ----------------------------------------------------- per-country summary
class TestSummary:
    def test_monthly_market(self):
        s = parse_summary(html("egypt_imports.html"))
        assert s["frequency"] == "Monthly"
        assert s["unit"] == "USD Million"
        assert s["actual"] == 10640.0
        assert s["previous"] == 11071.0

    def test_nigeria_is_monthly_despite_a_march_date(self):
        assert parse_summary(html("nigeria_imports.html"))["frequency"] == "Monthly"

    def test_quarterly_market(self):
        s = parse_summary(html("mali_imports.html"))
        assert s["frequency"] == "Quarterly"
        assert s["unit"] == "XOF Billion"

    def test_plural_unit_verbatim(self):
        s = parse_summary(html("gambia_imports.html"))
        assert s["unit"] == "GMD Thousands"
        assert s["frequency"] == "Quarterly"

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
        ("Dec/24", "2024-12-31"), ("Mar/26", "2026-03-31"),
        # the format since the 2026-12 redesign
        ("Oct 2026", "2026-10-31"), ("Feb 2024", "2024-02-29"),
        ("Mar 2025", "2025-03-31")])
    def test_period_end(self, ref, expected):
        assert period_end(ref) == expected

    @pytest.mark.parametrize("ref", ["", None, "Q1/26", "August 2026", "13/26", "Foo 2026", "Oct 26"])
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


# ------------------------------------------------------------- slugs
class TestCandidateSlugs:
    @pytest.mark.parametrize("iso,name,expected", [
        ("EGY", "Egypt", ["egypt"]),
        ("GNB", "Guinea-Bissau", ["guinea-bissau"]),
        ("STP", "Sao Tome and Principe", ["sao-tome-and-principe"]),
        ("CIV", "Côte d'Ivoire", ["cote-d-ivoire", "ivory-coast"]),
        ("COD", "DR Congo", ["congo"]),
        ("COG", "Congo, Rep.", ["republic-of-the-congo"]),
        ("SWZ", "Eswatini", ["swaziland"]),
        ("CPV", "Cabo Verde", ["cape-verde"])])
    def test_slugs(self, iso, name, expected):
        assert candidate_slugs(iso, name) == expected

    def test_congo_brazzaville_named_congo_never_reads_dr_congos_page(self):
        """The trap both TradingEconomics scrapers share: /congo/ is DR Congo.
        An explicit slug is the ONLY one tried, so no name-derived fallback
        can reach it."""
        assert "congo" not in candidate_slugs("COG", "Congo")


def test_seed_names_the_related_row_for_every_mapping():
    """RelatedName is seed data; a mapping without it would fail every market."""
    import json
    import re
    seed = (Path(__file__).resolve().parents[2] / "db" / "seed.sql").read_text(encoding="utf-8")
    rows = re.findall(r"\('TRADING_ECONOMICS_MACRO'[^\n]*\n\s*'(\{.*?\})'", seed)
    assert len(rows) == 2
    for raw in rows:
        params = json.loads(raw)
        assert params["RelatedName"] and params["IndicatorPath"]
        assert "ListPath" not in params

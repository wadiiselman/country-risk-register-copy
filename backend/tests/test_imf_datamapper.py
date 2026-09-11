"""
Tests for the IMF DataMapper ingestor - the IMF's own ready-made months of
import cover, "Reserve/(Import/12)", from its ARA (Assessing Reserve
Adequacy) dataset. Additional information only: annual, and it covers nine
of this register's markets.

fixtures/imf_datamapper_reserves_m.json is a VERBATIM capture of
https://www.imf.org/external/datamapper/api/v1/Reserves_M (2026-09-11).

Two silent failures this API offers, both pinned below:

  * THE "@ARA" SUFFIX. The DataMapper web page's URL writes the indicator as
    Reserves_M@ARA. The API given that id answers HTTP 200 with the list of
    COUNTRIES and no values at all - a success that holds nothing. The id
    must be bare.
  * THE COUNTRY FILTER IS IGNORED. /Reserves_M/EGY returns every country.
    So one request serves the register, filtered here.
"""
import json
from pathlib import Path

import pytest

from backend.ingestion.imf_datamapper import (
    EmptyResponse,
    ImfDataMapperIngestor,
    build_url,
    parse_values,
)

FIXTURE = Path(__file__).parent / "fixtures" / "imf_datamapper_reserves_m.json"
REGISTER_NINE = {"AGO", "DZA", "EGY", "GAB", "MAR", "MUS", "SYC", "TUN", "ZAF"}


@pytest.fixture(scope="module")
def payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class TestUrl:
    def test_bare_indicator_id(self):
        assert build_url("Reserves_M") == \
            "https://www.imf.org/external/datamapper/api/v1/Reserves_M"

    def test_the_web_pages_suffix_is_stripped(self):
        """Reserves_M@ARA returns the country list and no values - HTTP 200."""
        assert build_url("Reserves_M@ARA") == build_url("Reserves_M")


class TestParse:
    def test_the_nine_register_markets_are_present(self, payload):
        assert REGISTER_NINE <= set(parse_values(payload, "Reserves_M"))

    def test_egypt_2025(self, payload):
        rows = dict(parse_values(payload, "Reserves_M")["EGY"])
        assert rows["2025-12-31"] == pytest.approx(4.89, abs=0.01)

    def test_annual_values_are_dated_to_year_end(self, payload):
        dates = [d for d, _ in parse_values(payload, "Reserves_M")["AGO"]]
        assert all(d.endswith("-12-31") for d in dates)

    def test_rows_are_date_ordered(self, payload):
        dates = [d for d, _ in parse_values(payload, "Reserves_M")["TUN"]]
        assert dates == sorted(dates)

    def test_non_numeric_values_are_skipped_not_zeroed(self):
        p = {"values": {"Reserves_M": {"XXX": {"2023": 3.1, "2024": None,
                                               "2025": "n/a"}}}}
        assert parse_values(p, "Reserves_M")["XXX"] == [("2023-12-31", 3.1)]

    def test_the_countries_list_response_is_an_error(self):
        """What the @ARA id returns: 200, a list of countries, no values."""
        p = {"countries": {"EGY": {"label": "Egypt"}}, "api": {"version": "1"}}
        with pytest.raises(EmptyResponse):
            parse_values(p, "Reserves_M")

    def test_an_empty_series_is_an_error(self):
        with pytest.raises(EmptyResponse):
            parse_values({"values": {"Reserves_M": {}}}, "Reserves_M")


class TestIngestor:
    def test_market_outside_the_series_returns_nothing_and_says_so(self, payload):
        ing = ImfDataMapperIngestor()
        ing._cache["Reserves_M"] = parse_values(payload, "Reserves_M")
        rows, note = ing.fetch_and_parse(
            "NGA", {"source_indicator_code": "Reserves_M"})
        assert rows == []
        assert "not in" in note

    def test_market_in_the_series(self, payload):
        ing = ImfDataMapperIngestor()
        ing._cache["Reserves_M"] = parse_values(payload, "Reserves_M")
        rows, _ = ing.fetch_and_parse("EGY", {"source_indicator_code": "Reserves_M"})
        assert rows and rows[-1]["as_of_date"] == "2025-12-31"
        assert all("value" in r for r in rows)

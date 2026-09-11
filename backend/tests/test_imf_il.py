"""
Tests for the IMF International Liquidity ingestor.

fixtures/imf_il_reserves.csv is a VERBATIM capture of a real SDMX-CSV
response for RXF11FX_REVS / USD / M, cut to three countries. Senegal was
requested and is deliberately ABSENT from it - it is one of the six WAEMU
states that report reserves through the BCEAO rather than individually, and
a missing country must produce no rows rather than an exception.

Two things here would be silent failures in production and so get their own
tests:

  * SCALE. The IMF returns raw USD (8,350,000,000) and the register stores
    US$ millions. The factor lives in the mapping's source_params, not in
    Python. Get it wrong and every IMF figure is off by a million against
    the Oxford figure it is supposed to cross-check.
  * EMPTY-BUT-OK. This API answers a malformed key, an unknown code and its
    own throttling with HTTP 200 and a bare header row. A run that treats
    that as "no data" reports SUCCESS having stored nothing.

No network: every test drives parse_csv / build_url / period_end_date.
"""
import json
from pathlib import Path

import pytest

from backend.ingestion.imf_il import (
    EmptyResponse,
    ImfInternationalLiquidityIngestor,
)

FIXTURE = Path(__file__).parent / "fixtures" / "imf_il_reserves.csv"

MAPPING = {
    "id": "test-imf-mapping",
    "indicator_code": "RESERVES_FX_USD",
    "source_indicator_code": "RXF11FX_REVS",
    "frequency": "MONTHLY",
    "unit": "USD_MN",
    "source_params": json.dumps({
        "Dataflow": "IL", "Agency": "IMF.STA", "Version": "+",
        "Unit": "USD", "Frequency": "M", "ValueScale": 0.000001,
    }),
}

COUNTRIES = ["TUN", "NGA", "ZAF", "SEN", "MLI"]


@pytest.fixture
def ingestor():
    return ImfInternationalLiquidityIngestor()


@pytest.fixture
def csv_text():
    return FIXTURE.read_text(encoding="utf-8")


# ----------------------------------------------------------------- periods

@pytest.mark.parametrize("period, expected", [
    ("2026-M01", "2026-01-31"),
    ("2024-M02", "2024-02-29"),      # leap year
    ("2025-M02", "2025-02-28"),
    ("2026-M07", "2026-07-31"),
    ("2026-M12", "2026-12-31"),
])
def test_month_period_becomes_month_end(period, expected):
    assert ImfInternationalLiquidityIngestor.period_end_date(period) == expected


@pytest.mark.parametrize("period, expected", [
    ("2026-Q1", "2026-03-31"),
    ("2026-Q4", "2026-12-31"),
    ("2026", "2026-12-31"),
])
def test_other_period_shapes(period, expected):
    """IL mixes M and Q rows in one response; both must date to period end,
    the same convention the Oxford series is stored under."""
    assert ImfInternationalLiquidityIngestor.period_end_date(period) == expected


@pytest.mark.parametrize("bad", ["2026-M13", "2026-M00", "2026-Q5", "nonsense"])
def test_unparseable_periods_are_rejected(bad):
    with pytest.raises(ValueError):
        ImfInternationalLiquidityIngestor.period_end_date(bad)


# --------------------------------------------------------------------- URL

def test_url_uses_star_wildcards_not_empty_segments(ingestor):
    """SDMX 3.0 wildcard is '*'. The 2.1 spelling '*..M' returns a header
    row and no data, HTTP 200 - the failure that made this look unusable."""
    url = ingestor.build_url(MAPPING)
    assert url.endswith("/IL/+/*.RXF11FX_REVS.USD.M")
    assert ".." not in url.rsplit("/", 1)[-1]


def test_url_pins_the_unit_dimension(ingestor):
    """IL publishes the same series in USD, XDR and FTO. Dropping UNIT mixes
    three currencies into one column."""
    assert ".USD." in ingestor.build_url(MAPPING)


def test_url_asks_for_every_country(ingestor):
    """Naming a country in the key returns nothing on this dataflow, so the
    country position must stay '*' and filtering happens client-side."""
    assert "/+/*." in ingestor.build_url(MAPPING)


def test_a_mapping_without_source_params_fails_loudly(ingestor):
    with pytest.raises(ValueError, match="source_params"):
        ingestor.build_url(dict(MAPPING, source_params=None))


# ------------------------------------------------------------------ parsing

def test_parses_the_countries_it_was_asked_for(ingestor, csv_text):
    parsed = ingestor.parse_csv(csv_text, MAPPING, COUNTRIES)
    assert set(parsed) == {"TUN", "NGA", "ZAF"}


def test_a_country_that_does_not_report_yields_no_rows(ingestor, csv_text):
    """Senegal reports through the BCEAO, not individually. Absence is a
    coverage fact, not an error."""
    parsed = ingestor.parse_csv(csv_text, MAPPING, COUNTRIES)
    assert "SEN" not in parsed
    assert "MLI" not in parsed


def test_values_are_scaled_to_millions(ingestor, csv_text):
    """The wire carries raw USD; the register stores US$ millions. Tunisia
    is single-digit billions, so the stored figure must be four digits."""
    parsed = ingestor.parse_csv(csv_text, MAPPING, COUNTRIES)
    latest = parsed["TUN"][-1]["value"]
    assert 1_000 < latest < 100_000, f"{latest} is not US$ millions"


def test_scale_comes_from_seed_data_not_from_python(ingestor, csv_text):
    """Changing ValueScale must change the output - proving the factor is
    read from the mapping rather than hardcoded."""
    unscaled = dict(MAPPING, source_params=json.dumps(
        {**json.loads(MAPPING["source_params"]), "ValueScale": 1}))
    a = ingestor.parse_csv(csv_text, MAPPING, COUNTRIES)["TUN"][-1]["value"]
    b = ingestor.parse_csv(csv_text, unscaled, COUNTRIES)["TUN"][-1]["value"]
    assert b == pytest.approx(a * 1_000_000)


def test_observations_are_date_sorted(ingestor, csv_text):
    parsed = ingestor.parse_csv(csv_text, MAPPING, COUNTRIES)
    for rows in parsed.values():
        dates = [r["as_of_date"] for r in rows]
        assert dates == sorted(dates)


def test_nothing_is_marked_forecast(ingestor, csv_text):
    """IL publishes observed data only - unlike Oxford, which mixes in
    projections."""
    parsed = ingestor.parse_csv(csv_text, MAPPING, COUNTRIES)
    assert all(r["is_forecast"] == 0 for rows in parsed.values() for r in rows)


def test_blank_observations_are_skipped_not_stored_as_zero(ingestor, csv_text):
    lines = csv_text.splitlines()
    header, first = lines[0], lines[1]
    cols = header.split(",")
    idx = cols.index("OBS_VALUE")
    parts = first.split(",")
    parts[idx] = ""
    doctored = "\n".join([header, ",".join(parts)] + lines[2:])
    parsed = ingestor.parse_csv(doctored, MAPPING, COUNTRIES)
    assert all(r["value"] != 0 for rows in parsed.values() for r in rows)


# ------------------------------------------------------- the silent failure

def test_an_empty_body_raises_instead_of_reporting_success(ingestor, csv_text):
    """HTTP 200 with only a header row means a rejected key, an unknown code
    or throttling. Never an empty world, and never a successful run."""
    header = csv_text.splitlines()[0]
    with pytest.raises(EmptyResponse):
        ingestor.parse_csv(header + "\n", MAPPING, COUNTRIES)


def test_a_response_full_of_other_countries_is_not_an_error(ingestor, csv_text):
    """Rows came back, just none for this register. That is real coverage
    information, distinct from an empty response."""
    parsed = ingestor.parse_csv(csv_text, MAPPING, ["MLI"])
    assert parsed == {}

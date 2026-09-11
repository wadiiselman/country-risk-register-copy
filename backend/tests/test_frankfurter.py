"""
Tests for the Frankfurter (v2) exchange-rate ingestor.

Frankfurter v2 is the register's PRIMARY FX source: 86 central banks, 201
currencies, and all 22 that this register's 27 markets use, published DAILY.

The v1/v2 distinction is the thing worth guarding, because getting it wrong
is silent and expensive. They are different services:

    /v1  ->  30 currencies, ECB reference rates only. ZAR is the sole
             African one - no MAD, TND, NGN, KES. Response shape is
             {"rates": {date: {currency: rate}}}.
    /v2  -> 165 currencies. All of ours. Response is a FLAT LIST of
             {date, base, quote, rate}, and the query parameter is `quotes`,
             not v1's `symbols` (which returns HTTP 422).

A v1 parser pointed at a v2 response reads nothing at all, which is why
parse_rates rejects the wrong shape loudly rather than returning an empty
result.

Daily matters beyond coverage: it is what makes the textbook volatility
measure possible, the standard deviation of daily returns annualised over
the observed number of trading days. The IMF's ER dataflow is monthly.
"""
import json

import pytest

from backend.ingestion.frankfurter import (
    FrankfurterIngestor,
    NoCurrencyMapping,
)

# Six of this register's countries share XOF and one more uses XAF, so the
# map is deliberately many-to-one.
CURRENCY_BY_COUNTRY = {"MAR": "MAD", "TUN": "TND", "SEN": "XOF", "BEN": "XOF",
                       "ZAF": "ZAR"}

MAPPING = {
    "id": "test-frankfurter",
    "indicator_code": "FX_RATE_USD",
    "source_indicator_code": "USD",
    "frequency": "DAILY",
    "source_params": json.dumps(
        {"CurrencyByCountry": CURRENCY_BY_COUNTRY, "ValueScale": 1}),
}

# A v2 response: flat, one row per (date, quote). Trading days only - Friday
# the 7th is followed by Monday the 10th.
V2_PAYLOAD = [
    {"date": "2026-08-06", "base": "USD", "quote": "MAD", "rate": 9.3098},
    {"date": "2026-08-06", "base": "USD", "quote": "TND", "rate": 2.9303},
    {"date": "2026-08-06", "base": "USD", "quote": "XOF", "rate": 565.67},
    {"date": "2026-08-06", "base": "USD", "quote": "ZAR", "rate": 16.02},
    {"date": "2026-08-07", "base": "USD", "quote": "MAD", "rate": 9.3162},
    {"date": "2026-08-07", "base": "USD", "quote": "TND", "rate": 2.9371},
    {"date": "2026-08-07", "base": "USD", "quote": "XOF", "rate": 565.90},
    {"date": "2026-08-07", "base": "USD", "quote": "ZAR", "rate": 16.05},
    {"date": "2026-08-10", "base": "USD", "quote": "MAD", "rate": 9.3136},
    {"date": "2026-08-10", "base": "USD", "quote": "TND", "rate": 2.9350},
    {"date": "2026-08-10", "base": "USD", "quote": "XOF", "rate": 565.10},
    {"date": "2026-08-10", "base": "USD", "quote": "ZAR", "rate": 16.11},
]


@pytest.fixture
def ingestor():
    return FrankfurterIngestor()


# ------------------------------------------------------------ v2 parsing

def test_the_flat_v2_list_is_parsed_per_country(ingestor):
    parsed = FrankfurterIngestor.parse_rates(V2_PAYLOAD, CURRENCY_BY_COUNTRY)
    assert set(parsed) == {"MAR", "TUN", "SEN", "BEN", "ZAF"}


def test_every_published_day_is_kept(ingestor):
    """Daily, not downsampled. Three trading days in, three observations out -
    the volatility measure needs the daily series, not a month-end sample."""
    parsed = FrankfurterIngestor.parse_rates(V2_PAYLOAD, CURRENCY_BY_COUNTRY)
    assert [o["as_of_date"] for o in parsed["MAR"]] == [
        "2026-08-06", "2026-08-07", "2026-08-10"]


def test_one_currency_serves_several_countries(ingestor):
    """XOF covers six of this register's markets. They carry the same rate
    because the CFA franc is pegged to the euro at a fixed parity - if Benin
    and Senegal ever diverged, that would be the bug."""
    parsed = FrankfurterIngestor.parse_rates(V2_PAYLOAD, CURRENCY_BY_COUNTRY)
    assert [o["value"] for o in parsed["SEN"]] == [o["value"] for o in parsed["BEN"]]


def test_observations_are_date_sorted(ingestor):
    shuffled = list(reversed(V2_PAYLOAD))
    parsed = FrankfurterIngestor.parse_rates(shuffled, CURRENCY_BY_COUNTRY)
    dates = [o["as_of_date"] for o in parsed["TUN"]]
    assert dates == sorted(dates)


def test_nothing_is_marked_forecast(ingestor):
    """The ECB and its peers publish observed rates only."""
    parsed = FrankfurterIngestor.parse_rates(V2_PAYLOAD, CURRENCY_BY_COUNTRY)
    assert all(o["is_forecast"] == 0 for rows in parsed.values() for o in rows)


def test_the_scale_is_applied(ingestor):
    parsed = FrankfurterIngestor.parse_rates(V2_PAYLOAD, CURRENCY_BY_COUNTRY, scale=2.0)
    assert parsed["MAR"][0]["value"] == pytest.approx(9.3098 * 2)


def test_non_positive_rates_are_dropped(ingestor):
    payload = V2_PAYLOAD + [{"date": "2026-08-11", "base": "USD",
                             "quote": "MAD", "rate": 0}]
    parsed = FrankfurterIngestor.parse_rates(payload, CURRENCY_BY_COUNTRY)
    assert all(o["value"] > 0 for o in parsed["MAR"])
    assert "2026-08-11" not in [o["as_of_date"] for o in parsed["MAR"]]


def test_a_currency_not_in_the_payload_is_simply_absent(ingestor):
    parsed = FrankfurterIngestor.parse_rates(
        V2_PAYLOAD, dict(CURRENCY_BY_COUNTRY, KEN="KES"))
    assert "KEN" not in parsed


# ------------------------------------------------------ v1 / v2 confusion

def test_a_v1_shaped_response_is_rejected_loudly(ingestor):
    """v1 returns {"rates": {date: {currency: rate}}}. Parsing it as v2 would
    quietly yield nothing, so it raises instead."""
    v1_shape = {"amount": 1.0, "base": "USD",
                "rates": {"2026-08-06": {"ZAR": 16.02}}}
    with pytest.raises(NoCurrencyMapping, match="flat list"):
        FrankfurterIngestor.parse_rates(v1_shape, CURRENCY_BY_COUNTRY)


# ------------------------------------------------------------- validation

def test_an_empty_currency_map_is_refused(ingestor):
    with pytest.raises(NoCurrencyMapping):
        ingestor._fetch(dict(MAPPING,
                             source_params=json.dumps({"CurrencyByCountry": {}})))


def test_a_mapping_without_source_params_fails_loudly(ingestor):
    with pytest.raises(ValueError, match="source_params"):
        ingestor._params_of(dict(MAPPING, source_params=None))

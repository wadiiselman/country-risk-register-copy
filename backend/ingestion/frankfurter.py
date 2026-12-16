"""
Frankfurter exchange-rate ingestor - DAILY rates, the primary FX source.

Frankfurter is free, needs no key, and its **v2** API tracks 86 central banks
and 201 currencies back to 1948. It carries ALL 22 currencies this register's
27 markets use, daily, with history from 1998-99 (ZAR from 1987).

READ THAT AGAIN IF YOU HAVE SEEN THE v1 API. The two are not the same
service, and confusing them is an easy and expensive mistake:

    /v1/currencies  ->  30 currencies, ECB reference rates only.
                        ZAR is the ONLY African one. No MAD, TND, NGN, KES.
    /v2/currencies  -> 165 currencies from 86 central banks. All 22 of ours.

Everything about v1 said "fallback for South Africa". v2 makes Frankfurter
the primary source for the whole register - and, because it publishes DAILY,
it is what makes the textbook volatility measure possible at all: the
standard deviation of daily returns annualised by sqrt(252). The IMF's ER
dataflow is monthly, so on IMF data only the sqrt(12) monthly equivalent can
be computed.

v2 request shape, confirmed against the live API:

    GET /v2/rates?base=USD&quotes=MAD,TND,...&from=2023-09-10&to=2026-09-09

Three differences from v1 that each return an error rather than data:

  * The parameter is `quotes`, NOT `symbols` (v1's name). Sending `symbols`
    returns HTTP 422 "unknown parameter".
  * Ranges use `from`/`to`, not v1's `start..end` path segment.
  * The response is a FLAT LIST of {date, base, quote, rate} objects, where
    v1 returned {"rates": {date: {currency: rate}}}. A v1 parser reads
    nothing from a v2 response.

DAILY MEANS TRADING DAYS. Verified: August 2026 returns 22 quotes for MAD,
Monday to Friday, no weekends. That is what makes 252 the right
annualisation factor - a calendar-day series with weekends carried forward
would be roughly 2/7 zero returns and would understate volatility badly.

Rates are stored as published: units of the local currency per US dollar
(base=USD), the same convention as the IMF's XDC_USD, which is what makes
the two comparable.

Run:  python -m backend.ingestion.frankfurter
"""
from __future__ import annotations

import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.ingestion.base import BaseIngestor

SOURCE_CODE = "FRANKFURTER"
RATES_URL = "https://api.frankfurter.dev/v2/rates"
CURRENCIES_URL = "https://api.frankfurter.dev/v2/currencies"
TIMEOUT_SECONDS = 300.0

# How much daily history to pull. Three years: a rolling twelve-month
# volatility needs one, and the second and third give the chart something to
# show and the measure something to be compared against. Operational, like
# wgi.py's DATE_RANGE - not methodology, which is the lookback window in
# methodology_indicator_configs.
#
# Cost is real at this resolution: three years of trading days is ~780
# observations per country, ~21,000 rows across the register. Widening this
# is cheap to type and not cheap to store.
# [2026-09-11] 3 -> 4: the volatility score now uses a THREE-year window,
# which needs three full years of returns plus the day before the first one.
# Three years of history left it a few days short.
HISTORY_YEARS = 4

# A DAILY refresh asks for the last weeks only [2026-12-15]. Four years for every
# market is ~73,000 rows, and re-storing them every day would add a gigabyte in
# a few months to say the same thing. The table is append-only and each date keeps
# its newest row, so a short download extends the series exactly as a long one.
# The whole history is still re-read monthly, which picks up any revision. The
# window is longer than the monthly cycle, so the two can never leave a hole.
RECENT_DAYS = 45
FULL_HISTORY_EVERY_DAYS = 30


class NoCurrencyMapping(RuntimeError):
    """The mapping lists no currencies, or names ones Frankfurter will not serve."""


class FrankfurterIngestor(BaseIngestor):
    """Daily exchange rates from Frankfurter v2."""

    def __init__(self):
        super().__init__(source_code=SOURCE_CODE)
        self._cache: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        self._missing: Dict[str, List[str]] = {}
        # Set by the background refresh when the history held is complete.
        self.recent_only = False

    def history_is_held(self, conn, today: Optional[datetime.date] = None) -> bool:
        """Does every market already hold its full history, read recently enough?

        False for a market just added to the register: its series would otherwise
        start six weeks ago and its 36-month depreciation would never be measured.
        """
        today = today or datetime.date.today()
        older_than = (today - datetime.timedelta(days=RECENT_DAYS)).isoformat()
        read_since = (today - datetime.timedelta(days=FULL_HISTORY_EVERY_DAYS)).isoformat()
        markets = set(self.get_active_countries(conn))
        for mapping in self.get_indicator_mappings(conn):
            expected = markets & set(self._params_of(mapping).get("CurrencyByCountry") or {})
            held = {r[0] for r in conn.execute(
                """SELECT DISTINCT qo.country_code
                   FROM quantitative_observations qo
                   JOIN ingestion_runs ir ON ir.id = qo.ingestion_run_id
                   WHERE qo.source_indicator_mapping_id = ?
                     AND ir.status = 'SUCCESS' AND ir.retrieved_at >= ?
                     AND qo.as_of_date < ?;""",
                (mapping["id"], read_since, older_than)).fetchall()}
            if expected - held:
                return False
        return True

    @staticmethod
    def _params_of(mapping: Dict[str, Any]) -> Dict[str, Any]:
        raw = mapping.get("source_params")
        if not raw:
            raise ValueError(
                f"source_indicator_mappings row for {mapping.get('indicator_code')} has no "
                "source_params; the Frankfurter ingestor needs CurrencyByCountry. "
                "Add it in db/seed.sql."
            )
        return json.loads(raw) if isinstance(raw, str) else raw

    @staticmethod
    def parse_rates(payload: Any, currency_by_country: Dict[str, str],
                    scale: float = 1.0) -> Dict[str, List[Dict[str, Any]]]:
        """v2's flat [{date, base, quote, rate}] -> {iso_code: [observation]}.

        One currency can serve several countries - XOF covers six of this
        register's markets and XAF another - so the same series is fanned out
        to each country that uses it. They are genuinely the same rate: both
        CFA francs are pegged to the euro at a fixed parity, so against the
        dollar they move identically. If they ever diverged, that would be
        the bug.

        Kept separate from the HTTP call so it can be tested without a
        network.
        """
        if not isinstance(payload, list):
            raise NoCurrencyMapping(
                "Frankfurter v2 returns a flat list of {date, base, quote, rate}. "
                f"Got {type(payload).__name__} - the v1 response shape, or an error."
            )

        by_currency: Dict[str, List[Dict[str, Any]]] = {}
        for row in payload:
            quote, date, rate = row.get("quote"), row.get("date"), row.get("rate")
            if not quote or not date or rate is None:
                continue
            try:
                value = float(rate) * scale
            except (TypeError, ValueError):
                continue
            if value <= 0:
                continue          # a non-positive rate is bad data, not a data point
            by_currency.setdefault(quote, []).append({
                "as_of_date": date,
                "value": value,
                "source_vintage": "frankfurter-v2",
                "is_forecast": 0,        # published rates only
            })
        for series in by_currency.values():
            series.sort(key=lambda o: o["as_of_date"])

        return {iso: by_currency[cur]
                for iso, cur in currency_by_country.items()
                if by_currency.get(cur)}

    def _fetch(self, mapping: Dict[str, Any]) -> None:
        params = self._params_of(mapping)
        by_country = params.get("CurrencyByCountry") or {}
        if not by_country:
            raise NoCurrencyMapping(
                "Frankfurter has no CurrencyByCountry entries; see db/seed.sql."
            )

        currencies = sorted(set(by_country.values()))
        end = datetime.date.today()
        # 29 February has no anniversary three years in four.
        start = (end - datetime.timedelta(days=RECENT_DAYS) if self.recent_only
                 else end - datetime.timedelta(days=round(365.25 * HISTORY_YEARS)))

        response = httpx.get(
            RATES_URL,
            params={
                "base": mapping["source_indicator_code"],
                # `quotes`, not v1's `symbols` - v2 answers 422 for the old name.
                "quotes": ",".join(currencies),
                "from": start.isoformat(),
                "to": end.isoformat(),
            },
            timeout=TIMEOUT_SECONDS,
            follow_redirects=True,
        )
        response.raise_for_status()

        scale = float(params.get("ValueScale", 1))
        found = self.parse_rates(response.json(), by_country, scale)

        # A currency Frankfurter does not carry is dropped SILENTLY when other
        # quotes in the same request are valid, so absence has to be checked
        # rather than assumed from the status code.
        returned_currencies = {by_country[iso] for iso in found}
        absent = [c for c in currencies if c not in returned_currencies]
        if absent and self.recent_only:
            # No quote in the last weeks is not "not carried": ask for it all.
            self.recent_only = False
            return self._fetch(mapping)
        if absent:
            raise NoCurrencyMapping(
                f"Frankfurter returned no rates for {', '.join(sorted(absent))}. "
                "Check the code against /v2/currencies - and note that the v1 API "
                "carries only 30 major currencies where v2 carries 165."
            )

        self._cache[mapping["id"]] = found
        self._missing[mapping["id"]] = [c for c in by_country if c not in found]

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        if mapping["id"] not in self._cache:
            self._fetch(mapping)

        observations = self._cache[mapping["id"]].get(country_code)
        if not observations:
            return [], f"{country_code}: no currency mapped, or none published"

        first, last = observations[0], observations[-1]
        return observations, (
            f"{country_code}: {len(observations)} daily rates "
            f"{first['as_of_date']}..{last['as_of_date']}, "
            f"latest {last['value']:,.4f} per USD"
        )

    def run_sync(self):
        super().run_sync()
        covered = {iso for cache in self._cache.values() for iso in cache}
        print(f"Frankfurter v2 covers {len(covered)} of the register's countries, daily.")
        for missing in self._missing.values():
            if missing:
                print(f"  No currency mapped for: {', '.join(sorted(missing))}")


if __name__ == "__main__":
    FrankfurterIngestor().run_sync()

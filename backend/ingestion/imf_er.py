"""
IMF Exchange Rates (ER) ingestor - domestic currency per US dollar, monthly.

Feeds FX_RATE_USD, from which backend/scoring/fx_volatility.py DERIVES the
volatility score. The rate is the observation; the volatility is a rule
applied to it, and is never stored as if a source had published it
(SPEC.md: never write a value where a rule belongs).

PRIMARY source for FX, on coverage. It carries all 27 of this register's
markets, monthly, back to 2021. Frankfurter - the obvious free alternative -
is a wrapper over ECB reference rates and carries exactly ONE of the 22
currencies these markets use (ZAR), because the ECB lists only majors. That
is why the priority runs IMF first, and it is a fact about the data rather
than a preference.

Request shape (same API and the same four traps as backend/ingestion/imf_il.py):

    GET /external/sdmx/3.0/data/dataflow/IMF.STA/ER/+/*.XDC_USD.EOP_RT.M
    header: Accept: text/csv

  * Wildcards are '*', not empty segments.
  * The version marker is '+'.
  * Naming a country in the key returns nothing; ask for '*' and filter.
  * An HTTP 200 with a bare header row means a rejected key or throttling,
    never an empty world - so it raises rather than reporting SUCCESS.

The ER dataflow's third dimension is TYPE_OF_TRANSFORMATION, carrying EOP_RT
(end of period) and PA_RT (period average). END OF PERIOD is used: volatility
is measured between point observations, and a period average has already
smoothed away part of the movement being measured.

The indicator dimension offers XDC_USD (domestic currency per USD) and its
reciprocal USD_XDC. XDC_USD is stored because volatility of a rate and of its
reciprocal are near-identical for small moves but not for large ones, and
"units of local currency per dollar" is the convention every desk quotes
these markets in.

Run:  python -m backend.ingestion.imf_er
"""
from __future__ import annotations

import calendar
import csv
import io
import json
from typing import Any, Dict, List, Tuple

import httpx

from backend.db import get_db_connection
from backend.ingestion.base import BaseIngestor
from backend.ingestion.imf_il import EmptyResponse, USER_AGENT

SOURCE_CODE = "IMF_ER"
BASE_URL = "https://api.imf.org/external/sdmx/3.0/data/dataflow"
TIMEOUT_SECONDS = 300.0

# Enough history for a rolling 12-month volatility plus room to see it move.
START_PERIOD = "2021-M01"


class ImfExchangeRateIngestor(BaseIngestor):
    """Monthly end-of-period exchange rates from the IMF's ER dataflow."""

    def __init__(self):
        super().__init__(source_code=SOURCE_CODE)
        self._cache: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        self._missing: Dict[str, List[str]] = {}

    @staticmethod
    def _params_of(mapping: Dict[str, Any]) -> Dict[str, Any]:
        raw = mapping.get("source_params")
        if not raw:
            raise ValueError(
                f"source_indicator_mappings row for {mapping.get('indicator_code')} has no "
                "source_params; the IMF ER ingestor needs Dataflow / Agency / Unit / "
                "Frequency. Add them in db/seed.sql."
            )
        return json.loads(raw) if isinstance(raw, str) else raw

    @staticmethod
    def period_end_date(period: str) -> str:
        """'2026-M07' -> '2026-07-31'. Same convention as every other series."""
        period = period.strip()
        year = int(period[:4])
        if "-M" not in period:
            raise ValueError(f"not a month period: {period!r}")
        month = int(period.split("-M")[1])
        if not 1 <= month <= 12:
            raise ValueError(f"not a month period: {period!r}")
        return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"

    def build_url(self, mapping: Dict[str, Any]) -> str:
        p = self._params_of(mapping)
        key = f"*.{mapping['source_indicator_code']}.{p['Unit']}.{p['Frequency']}"
        return (f"{BASE_URL}/{p.get('Agency', 'IMF.STA')}/{p['Dataflow']}"
                f"/{p.get('Version', '+')}/{key}")

    def parse_csv(self, text: str, mapping: Dict[str, Any],
                  countries: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        scale = float(self._params_of(mapping).get("ValueScale", 1))
        wanted = set(countries)
        rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get("COUNTRY")]
        if not rows:
            raise EmptyResponse(
                "IMF ER returned HTTP 200 with no data rows - a rejected key, an "
                "unknown code, or throttling. Never an empty world."
            )

        by_country: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            iso = row["COUNTRY"]
            if iso not in wanted:
                continue
            raw = (row.get("OBS_VALUE") or "").strip()
            if not raw:
                continue
            try:
                value = float(raw) * scale
                as_of = self.period_end_date(row["TIME_PERIOD"])
            except ValueError:
                continue
            if value <= 0:
                continue          # a non-positive exchange rate is bad data
            by_country.setdefault(iso, []).append({
                "as_of_date": as_of,
                "value": value,
                "source_vintage": row.get("STRUCTURE_ID") or "",
                "is_forecast": 0,        # observed rates only
            })
        for obs in by_country.values():
            obs.sort(key=lambda o: o["as_of_date"])
        return by_country

    def _fetch_all_countries(self, mapping: Dict[str, Any]) -> None:
        conn = get_db_connection()
        try:
            countries = self.get_active_countries(conn)
        finally:
            conn.close()

        response = httpx.get(
            self.build_url(mapping),
            params={"c[TIME_PERIOD]": f"ge:{START_PERIOD}"},
            headers={"Accept": "text/csv", "User-Agent": USER_AGENT},
            timeout=TIMEOUT_SECONDS,
            follow_redirects=True,
        )
        response.raise_for_status()
        found = self.parse_csv(response.text, mapping, countries)
        self._cache[mapping["id"]] = found
        self._missing[mapping["id"]] = [c for c in countries if c not in found]

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        if mapping["id"] not in self._cache:
            self._fetch_all_countries(mapping)

        observations = self._cache[mapping["id"]].get(country_code)
        if not observations:
            return [], f"{country_code}: no exchange rate reported to the IMF"

        first, last = observations[0], observations[-1]
        return observations, (
            f"{country_code}: {len(observations)} monthly rates "
            f"{first['as_of_date']}..{last['as_of_date']}, "
            f"latest {last['value']:,.4f} per USD"
        )

    def run_sync(self):
        super().run_sync()
        for missing in self._missing.values():
            if missing:
                print(f"No IMF exchange rate for {len(missing)} of the register's "
                      f"countries: {', '.join(sorted(missing))}")


if __name__ == "__main__":
    ImfExchangeRateIngestor().run_sync()

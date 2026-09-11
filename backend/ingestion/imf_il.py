"""
IMF International Liquidity (IL) ingestor - FX reserves in US dollars.

Exists to CROSS-VERIFY Oxford Economics, not to replace it. Oxford publishes
reserves as months of import cover; the IMF publishes only the stock of
reserves. Rebuilding Oxford's ratio from IMF data would need an imports
denominator whose formula Oxford itself varies by country (Tunisia is
3 x RES$ / MG$, Nigeria is 12 x Reserves / Imports), so the two ratios would
disagree even when both are right. Comparing the STOCK is like-for-like.
Both sources therefore feed RESERVES_FX_USD, and source_indicator_mappings
.priority decides which one the register treats as effective.

Why IL and not IRFCL
--------------------
IRFCL was tried first and rejected on coverage. It is the SDDS reserve
template, and only 7 of this register's 27 markets submit it - Tunisia,
Nigeria, Kenya and Ghana are all absent. IL is the IFS reserves section and
covers 20. (Note also that IRFCL and IL measure different things: IRFCL's
IRFCLDT1_IRFCL65_USD is total official reserve assets INCLUDING gold, SDRs
and the IMF reserve position, while IL's RXF11FX_REVS is foreign exchange
only. For Egypt in 2026-M05 that is 50.5bn against 30.9bn. Oxford's own
metadata says "Reserves, foreign exchange", which is the IL concept.)

SDMX 3.0 request shape, confirmed against the live API
------------------------------------------------------
    GET /external/sdmx/3.0/data/dataflow/IMF.STA/IL/+/*.RXF11FX_REVS.USD.M
    header: Accept: text/csv

Four things about this API cost real time to find, each of which returns an
EMPTY RESULT rather than an error when you get it wrong:

  * WILDCARDS ARE '*', NOT EMPTY SEGMENTS. SDMX 2.1 writes "TUN...M"; 3.0
    wants "TUN.*.*.M". An empty segment returns a header row and nothing
    else, HTTP 200.
  * THE VERSION MARKER IS '+' (latest). '~' also returns 200 and no rows.
  * UNIT IS A DIMENSION. The same series is published in USD, XDR and FTO.
    Omitting it silently mixes three currencies into one column.
  * FILTERING BY COUNTRY IN THE KEY DOES NOT WORK on this dataflow -
    "TUN.RXF11FX_REVS.USD.M" returns nothing while "*.RXF11FX_REVS.USD.M"
    returns Tunisia among 184 countries. So the request asks for every
    country and filters client-side, which is one call rather than 27
    anyway.

Values arrive as RAW USD (34822400000). The register stores US$ millions, so
the mapping's source_params carries ValueScale. Getting that wrong is a
silent factor-of-a-million error, which is why it is seed data and has its
own test rather than living as a constant here.

Everything written is an OBSERVATION. is_forecast is 0 throughout: IL
publishes observed data only, no projections.

Run:  python -m backend.ingestion.imf_il
"""
from __future__ import annotations

import calendar
import csv
import io
import json
import traceback
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.db import get_db_connection
from backend.ingestion.base import BaseIngestor

SOURCE_CODE = "IMF_IL"
BASE_URL = "https://api.imf.org/external/sdmx/3.0/data/dataflow"
TIMEOUT_SECONDS = 300.0
START_PERIOD = "2024-M01"

# The API answers an unauthenticated client but rejects one with no
# User-Agent under load; it also 403s a client that hammers it.
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# Month lengths are computed per YEAR, not from a fixed table: a table built
# on a non-leap year dates every February to the 28th, which silently
# misdates one observation in four.


class EmptyResponse(RuntimeError):
    """HTTP 200 with no data rows.

    Raised rather than swallowed. This API returns a bare header row for a
    malformed key, an unknown code, AND when it is throttling - all with
    status 200. Treating that as "no data for these countries" would let a
    run that fetched nothing report SUCCESS, which is worse than failing.
    """


class ImfInternationalLiquidityIngestor(BaseIngestor):
    """FX reserves in USD from the IMF's International Liquidity dataflow."""

    def __init__(self):
        super().__init__(source_code=SOURCE_CODE)
        self._cache: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        self._missing: Dict[str, List[str]] = {}

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _params_of(mapping: Dict[str, Any]) -> Dict[str, Any]:
        raw = mapping.get("source_params")
        if not raw:
            raise ValueError(
                f"source_indicator_mappings row for {mapping.get('indicator_code')} has no "
                "source_params; the IMF IL ingestor needs Dataflow / Agency / Unit / "
                "Frequency / ValueScale. Add them in db/seed.sql."
            )
        return json.loads(raw) if isinstance(raw, str) else raw

    @staticmethod
    def period_end_date(period: str) -> str:
        """'2026-M07' -> '2026-07-31'; '2026-Q2' -> '2026-06-30'; '2026' -> '2026-12-31'.

        Dated to period END so it lines up with the Oxford series, which is
        stored the same way, and because 'YYYY-MM-DD' sorts chronologically
        as text (db/schema.sql, note 3).
        """
        period = period.strip()
        year = int(period[:4])
        if "-M" in period:
            month = int(period.split("-M")[1])
            if not 1 <= month <= 12:
                raise ValueError(f"not a month period: {period!r}")
        elif "-Q" in period:
            quarter = int(period.split("-Q")[1])
            if not 1 <= quarter <= 4:
                raise ValueError(f"not a quarter period: {period!r}")
            month = quarter * 3
        elif len(period) == 4:
            month = 12
        else:
            raise ValueError(f"unrecognised period: {period!r}")
        return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"

    def build_url(self, mapping: Dict[str, Any]) -> str:
        """The data URL for one indicator, every country.

        The country position is '*' deliberately - see the module docstring:
        naming a country there returns nothing on this dataflow.
        """
        p = self._params_of(mapping)
        key = f"*.{mapping['source_indicator_code']}.{p['Unit']}.{p['Frequency']}"
        return (f"{BASE_URL}/{p.get('Agency', 'IMF.STA')}/{p['Dataflow']}"
                f"/{p.get('Version', '+')}/{key}")

    # -------------------------------------------------------------- parse
    def parse_csv(self, text: str, mapping: Dict[str, Any],
                  countries: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """SDMX-CSV -> {iso_code: [observation, ...]}.

        Kept separate from the HTTP call so it can be tested against a saved
        response without a network.
        """
        scale = float(self._params_of(mapping).get("ValueScale", 1))
        wanted = set(countries)
        rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get("COUNTRY")]
        if not rows:
            raise EmptyResponse(
                "IMF returned HTTP 200 with no data rows. That means a rejected key, "
                "an unknown code, or throttling - never an empty world."
            )

        by_country: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            iso = row["COUNTRY"]
            if iso not in wanted:
                continue
            raw = (row.get("OBS_VALUE") or "").strip()
            if not raw:
                continue                  # a gap in the series, not a zero
            try:
                value = float(raw) * scale
            except ValueError:
                continue
            try:
                as_of = self.period_end_date(row["TIME_PERIOD"])
            except ValueError:
                continue                  # a period shape this ingestor does not model
            by_country.setdefault(iso, []).append({
                "as_of_date": as_of,
                "value": value,
                # No vintage field in SDMX-CSV; the dataflow version is the
                # closest honest equivalent and is stable per release.
                "source_vintage": row.get("STRUCTURE_ID") or "",
                # IL publishes observed data only.
                "is_forecast": 0,
            })
        for obs in by_country.values():
            obs.sort(key=lambda o: o["as_of_date"])
        return by_country

    # -------------------------------------------------------------- fetch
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
        # Reported, never raised: the WAEMU states report reserves through
        # the BCEAO regionally rather than individually, which is a coverage
        # fact about this register's markets, not a broken run.
        self._missing[mapping["id"]] = [c for c in countries if c not in found]

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        if mapping["id"] not in self._cache:
            self._fetch_all_countries(mapping)

        observations = self._cache[mapping["id"]].get(country_code)
        if not observations:
            return [], f"{country_code}: not reported to IMF International Liquidity"

        first, last = observations[0], observations[-1]
        return observations, (
            f"{country_code}: {len(observations)} monthly points "
            f"{first['as_of_date']}..{last['as_of_date']}, "
            f"latest {last['value']:,.1f} US$mn"
        )

    # ---------------------------------------------------------------- sync
    def run_sync(self):
        super().run_sync()
        for missing in self._missing.values():
            if missing:
                print(f"No IMF International Liquidity data for {len(missing)} of the "
                      f"register's countries: {', '.join(sorted(missing))}")

    def missing_countries(self) -> List[str]:
        return sorted({c for m in self._missing.values() for c in m})


if __name__ == "__main__":
    ImfInternationalLiquidityIngestor().run_sync()

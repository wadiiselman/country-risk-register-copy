"""
IMF DataMapper ingestor - the IMF's own months of import cover.

Indicator Reserves_M, labelled by the IMF "Reserve/(Import/12)", from its
ARA (Assessing Reserve Adequacy) dataset. ADDITIONAL INFORMATION ONLY, by
decision (2026-09-11): it is annual, and it covers nine of this register's
markets (AGO, DZA, EGY, GAB, MAR, MUS, SYC, TUN, ZAF). It sits beside
Oxford's figure as the IMF's own reading and is never scored.

This is a different API from the SDMX 3.0 service imf_il.py and imf_er.py
use. SDMX is the IMF's data API proper; the DataMapper serves the ready-made
ratios behind the imf.org charts, which SDMX does not carry.

TWO THINGS IT DOES SILENTLY
---------------------------
  * The chart page's URL writes the id as "Reserves_M@ARA". Given that id,
    the API answers HTTP 200 with the list of COUNTRIES and no values - a
    success holding nothing. build_url strips the suffix, and parse_values
    raises EmptyResponse on any payload without values, so it cannot pass
    unnoticed.
  * The country filter in the path is ignored: /Reserves_M/EGY returns all
    74 countries. One request serves the whole register.

Run:  python -m backend.ingestion.imf_datamapper
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import httpx

from backend.ingestion.base import BaseIngestor

SOURCE_CODE = "IMF_DATAMAPPER"
BASE_URL = "https://www.imf.org/external/datamapper/api/v1"
TIMEOUT_SECONDS = 60.0
USER_AGENT = "Mozilla/5.0 (risk-register ingestion)"


class EmptyResponse(RuntimeError):
    """HTTP 200 with no values - what a wrong indicator id returns."""


def build_url(indicator: str) -> str:
    """The API URL for an indicator, with any '@DATASET' suffix removed."""
    return f"{BASE_URL}/{indicator.split('@', 1)[0]}"


def parse_values(payload: Dict[str, Any], indicator: str
                 ) -> Dict[str, List[Tuple[str, float]]]:
    """{'values': {id: {iso: {year: v}}}} -> {iso: [(YYYY-12-31, v), ...]}.

    Annual figures are dated to 31 December, the END of the year they
    describe, like every other period in this register. Non-numeric entries
    are skipped - a gap, not a zero.
    """
    series = (payload.get("values") or {}).get(indicator.split("@", 1)[0]) or {}
    if not series:
        raise EmptyResponse(
            f"DataMapper returned no values for {indicator!r} (keys: "
            f"{sorted(payload)[:4]}). A '@DATASET' suffix on the id produces "
            f"exactly this: the country list, HTTP 200, and nothing else.")
    out: Dict[str, List[Tuple[str, float]]] = {}
    for iso, by_year in series.items():
        rows = []
        for year, value in (by_year or {}).items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if not str(year).isdigit():
                continue
            rows.append((f"{int(year)}-12-31", float(value)))
        if rows:
            out[iso] = sorted(rows)
    return out


class ImfDataMapperIngestor(BaseIngestor):
    """The IMF's own ratio into quantitative_observations, one request per indicator."""

    def __init__(self):
        super().__init__(SOURCE_CODE)
        self._cache: Dict[str, Dict[str, List[Tuple[str, float]]]] = {}

    def _fetch(self, indicator: str) -> Dict[str, List[Tuple[str, float]]]:
        resp = httpx.get(build_url(indicator), timeout=TIMEOUT_SECONDS,
                         headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        return parse_values(resp.json(), indicator)

    def fetch_and_parse(self, country_code: str, mapping: Dict[str, Any]):
        indicator = mapping["source_indicator_code"]
        if indicator not in self._cache:
            self._cache[indicator] = self._fetch(indicator)
        rows = self._cache[indicator].get(country_code)
        if not rows:
            # Expected for most of the register: the ARA dataset covers nine
            # of its markets.
            return [], f"{country_code}: not in the IMF DataMapper {indicator} series"
        return ([{"as_of_date": d, "value": v, "source_vintage": "DataMapper ARA"}
                 for d, v in rows],
                f"{country_code}: {len(rows)} annual values, latest {rows[-1][0]} "
                f"= {rows[-1][1]:.2f}")


if __name__ == "__main__":
    ImfDataMapperIngestor().run_sync()

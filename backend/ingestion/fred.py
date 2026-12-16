"""
FRED (Federal Reserve Bank of St. Louis) ingestor.

FRED is a republisher: it carries series compiled by the IMF, World Bank and
national statistical offices under its own identifiers. It is here to fill
gaps the other sources leave and to give a third opinion on reserves.

WHAT MAKES IT DIFFERENT FROM EVERY OTHER SOURCE HERE
----------------------------------------------------
Every other feed takes ONE indicator code and returns every country. FRED
identifies a series by a single opaque id that encodes the country AND the
indicator: SENBRASSMIMH is Senegal's months-of-import-cover, TUNFAFARUSD is
Tunisia's reserves. There is no way to ask "this indicator, all countries".

So the mapping carries SeriesByCountry - {iso: series_id} - in seed data, and
adding a country is an edit there. That is also why coverage grows one
country at a time rather than all at once.

FORECASTS ARE NOT FLAGGED, BUT THEY ARE DETECTABLE
--------------------------------------------------
FRED marks no observation as a projection. It does publish, per series, when
the series was last updated - and a value describing a period that had not
FINISHED by then cannot be a measurement of it.

The comparison is against the period's END, and getting that wrong is easy,
because FRED dates an annual observation to 1 JANUARY of the year it
describes:

    SENBRASSMIMH  last updated 2026-01-22, carries a value dated 2026-01-01.
                  Against the DATE, 1 Jan precedes 22 Jan and the value looks
                  measured. Against the PERIOD, it describes the whole of
                  2026 - eleven months of which had not happened. It is an
                  IMF projection, and 2025 is the latest real figure.

    TUNFAFARUSD   last updated 2024-11-06, carries values dated 2024 and
                  2025. Both are projections; 2023 is the latest measured.

So period_end() runs first and is_forecast_observation() compares that. The
most recent point of all three of these series is a projection, which is
exactly the thing a headline figure must not quietly present as fact.

A NOTE ON BASIS, WHICH MATTERS MORE THAN IT SOUNDS
--------------------------------------------------
FRED's months-of-cover series is "Net Reserves by Months of Imported Goods
AND SERVICES". Oxford's RES$M is goods only, on a formula that varies by
country. They are not the same measure and do not agree: Tunisia 4.50
against Oxford's 5.31 for 2024, Senegal 3.28 against 2.54. Services imports
enlarge the denominator, so FRED's reading is consistently lower.

They are therefore stored as SEPARATE indicators. Merging them into one
series would make a country's ratio jump whenever the source changed, which
is the same class of error as splicing two FX sources into one return
series.

Run:  python -m backend.ingestion.fred
"""
from __future__ import annotations

import datetime
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend.ingestion.base import UNREACHABLE_LIMIT, BaseIngestor, not_answering

SOURCE_CODE = "FRED"
BASE_URL = "https://api.stlouisfed.org/fred"
TIMEOUT_SECONDS = 60.0
OBSERVATION_START = "2000-01-01"

# FRED writes a missing observation as a single full stop.
MISSING = "."


def _end_of_month(year: int, month: int) -> datetime.date:
    """Last day of a month, carrying past December, and leap-year correct.

    Built by stepping back a day from the first of the NEXT month rather
    than from a table of month lengths - a hand-written table is how a
    February dated the 28th in a leap year gets into a codebase.
    """
    year, month = year + (month - 1) // 12, (month - 1) % 12 + 1
    first_of_next = (datetime.date(year + 1, 1, 1) if month == 12
                     else datetime.date(year, month + 1, 1))
    return first_of_next - datetime.timedelta(days=1)


class MissingApiKey(RuntimeError):
    """Raised when FRED_API_KEY is absent, rather than sending an unkeyed request."""


class FredIngestor(BaseIngestor):
    """Per-country FRED series into quantitative_observations."""

    def __init__(self, api_key: Optional[str] = None):
        super().__init__(source_code=SOURCE_CODE)
        # os.environ, never a literal (SPEC.md: "No secrets in code"). The
        # parameter exists so tests can pass a dummy.
        self.api_key = (api_key if api_key is not None
                        else os.environ.get("FRED_API_KEY", ""))
        self._cache: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        self._errors: Dict[str, Dict[str, str]] = {}
        self._missing: Dict[str, List[str]] = {}

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _params_of(mapping: Dict[str, Any]) -> Dict[str, Any]:
        raw = mapping.get("source_params")
        if not raw:
            raise ValueError(
                f"source_indicator_mappings row for {mapping.get('indicator_code')} "
                "has no source_params; the FRED ingestor needs SeriesByCountry. "
                "Add it in db/seed.sql."
            )
        return json.loads(raw) if isinstance(raw, str) else raw

    @staticmethod
    def is_forecast_observation(period_end: str, last_updated: Optional[str]) -> bool:
        """True when a period had not ENDED by the series' last update.

        FRED flags nothing as a projection, so this is the only signal
        available - and it is a sound one: nobody can measure a year that has
        not finished.

        Takes the period END, not FRED's raw observation date. Passing the
        raw date would call Senegal's 2026 figure measured on the strength of
        its 1 January stamp.

        Unknown last_updated means the question cannot be answered, and the
        conservative answer is "not measured" - the register would rather
        under-claim than present a projection as fact.
        """
        if not last_updated:
            return True
        try:
            ends = datetime.date.fromisoformat(period_end[:10])
            # FRED stamps last_updated with a time and a UTC offset
            # ("2026-01-22 15:11:46-06"); only the date matters here.
            updated = datetime.date.fromisoformat(str(last_updated)[:10])
        except ValueError:
            return True
        return ends > updated

    def _get(self, path: str, **params) -> Dict[str, Any]:
        if not self.api_key:
            raise MissingApiKey(
                "FRED_API_KEY is not set. Put it in .env (gitignored) - never in code."
            )
        response = httpx.get(
            f"{BASE_URL}/{path}",
            params={**params, "api_key": self.api_key, "file_type": "json"},
            timeout=TIMEOUT_SECONDS,
        )
        if response.is_error:
            # Not raise_for_status: its message quotes the whole address, and FRED
            # takes the key IN the address. The message goes to the run log, which
            # the audit page shows [found 2026-12-15].
            raise httpx.HTTPStatusError(
                f"FRED answered HTTP {response.status_code} for {path} "
                f"{params.get('series_id', '')}".rstrip(),
                request=httpx.Request("GET", f"{BASE_URL}/{path}"), response=response)
        return response.json()

    # -------------------------------------------------------------- parse
    @classmethod
    def parse_observations(cls, payload: Dict[str, Any], last_updated: Optional[str],
                           frequency: str = "A",
                           scale: float = 1.0) -> List[Dict[str, Any]]:
        """A FRED observations payload -> observation rows.

        Kept separate from the HTTP call so it can be tested without a
        network.

        `frequency` is FRED's own frequency_short from the series metadata,
        and it has to be passed rather than inferred: FRED stamps every
        period with its FIRST day, so "2025-01-01" is the year 2025 in an
        annual series and January 2025 in a monthly one - the same string
        meaning a period twelve times longer in one than in the other.
        """
        rows = []
        for obs in payload.get("observations", []):
            value = (obs.get("value") or "").strip()
            date = obs.get("date")
            if not date or value == MISSING or not value:
                continue                  # a gap in the series, not a zero
            try:
                numeric = float(value) * scale
            except ValueError:
                continue
            ends = cls.period_end(date, frequency)
            rows.append({
                "as_of_date": ends,
                "value": numeric,
                "source_vintage": str(last_updated or "")[:10],
                "is_forecast": int(cls.is_forecast_observation(ends, last_updated)),
            })
        rows.sort(key=lambda r: r["as_of_date"])
        return rows

    @staticmethod
    def period_end(date: str, frequency: str = "A") -> str:
        """FRED's period-START stamp -> the period's last day.

        Every other series in this register dates a period to its end. Left
        alone, an annual FRED figure would sit eleven months before every
        other source's figure for the same year, and a chart would show it
        leading them.

        Anything shorter than a month (daily, weekly) is already a single
        day and is returned untouched.
        """
        try:
            start = datetime.date.fromisoformat(date[:10])
        except ValueError:
            return date
        freq = (frequency or "A").upper()[:1]
        if freq == "A":
            return f"{start.year}-12-31"
        if freq in ("Q", "S"):            # quarterly, semiannual
            span = 3 if freq == "Q" else 6
            return _end_of_month(start.year, start.month + span - 1).isoformat()
        if freq == "M":
            return _end_of_month(start.year, start.month).isoformat()
        return date


    # -------------------------------------------------------------- fetch
    def _fetch(self, mapping: Dict[str, Any]) -> None:
        params = self._params_of(mapping)
        by_country = params.get("SeriesByCountry") or {}
        if not by_country:
            raise ValueError(
                f"FRED mapping for {mapping.get('indicator_code')} lists no "
                "SeriesByCountry entries; see db/seed.sql."
            )
        scale = float(params.get("ValueScale", 1))

        # One series per market, so one failing series costs ONE market. It used to
        # end the whole fetch uncached, and the next market started again from the
        # first: on 2026-12-15 a single HTTP 500 for Algeria cost every market's
        # figures and two hours of asking. What could not be read is remembered and
        # raised for that market alone; its earlier data stands.
        found: Dict[str, List[Dict[str, Any]]] = {}
        errors: Dict[str, str] = {}
        down = 0
        for iso, series_id in by_country.items():
            if down >= UNREACHABLE_LIMIT:
                errors[iso] = f"not asked: FRED had not answered {down} times in a row"
                continue
            try:
                rows = self._read_series(series_id, scale)
                down = 0
            except (httpx.HTTPError, ValueError) as error:
                errors[iso] = f"{series_id}: {type(error).__name__}: {error}"
                down = down + 1 if not_answering(error) else 0
                continue
            if rows:
                found[iso] = rows

        self._cache[mapping["id"]] = found
        self._errors[mapping["id"]] = errors
        self._missing[mapping["id"]] = [c for c in by_country if c not in found]

    def _read_series(self, series_id: str, scale: float) -> List[Dict[str, Any]]:
        """One market's series: its metadata, then its values."""
        meta = self._get("series", series_id=series_id)
        series = (meta.get("seriess") or [{}])[0]
        payload = self._get("series/observations", series_id=series_id,
                            observation_start=OBSERVATION_START)
        return self.parse_observations(payload, series.get("last_updated"),
                                       series.get("frequency_short", "A"), scale)

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        if mapping["id"] not in self._cache:
            self._fetch(mapping)

        failed = self._errors.get(mapping["id"], {}).get(country_code)
        if failed:
            raise RuntimeError(failed)       # counted and logged as this market's
        rows = self._cache[mapping["id"]].get(country_code)
        if not rows:
            # Expected for most countries: a FRED series has to be named for
            # each one individually, and only a few are mapped.
            return [], f"{country_code}: no FRED series mapped for this indicator"

        measured = sum(1 for r in rows if not r["is_forecast"])
        last = rows[-1]
        return rows, (
            f"{country_code}: {len(rows)} points ({measured} measured, "
            f"{len(rows) - measured} projected), latest {last['as_of_date']} "
            f"= {last['value']:,.2f}, series vintage {last['source_vintage']}"
        )

    def run_sync(self):
        super().run_sync()
        covered = {iso for cache in self._cache.values() for iso in cache}
        print(f"FRED covers {len(covered)} country/indicator pair(s) "
              f"across {len(self._cache)} mapping(s).")


if __name__ == "__main__":
    FredIngestor().run_sync()

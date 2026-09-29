"""
Oxford Economics ingestor.

Was a stub until 2026-09-08, held there by SPEC.md's "Do not build yet"
entry: indicator codes and subscription scope were unconfirmed. They are now
confirmed FOR ONE SERIES ONLY - RES$M, "Reserves, months of import cover" -
by a live call against the account's own key. Every other Oxford indicator
is still unconfirmed and still out of scope; the variable dictionary has not
been pulled. Add a row to db/seed.sql when one is confirmed, not code here.

Request shape, confirmed against the live API:

    POST /api/download?includemetadata=true
    headers: api-key, content-type
    body:    IsTemporarySelection true, one Variables entry, one Regions
             entry per country

The response carries one object per country that returned data, each with
AnnualData / QuarterlyData / MonthlyData plus a Metadata block. It arrives
in EITHER of two envelopes - {"value": [...], "Count": n} or a bare JSON
array - and which one is not under the caller's control; see entries_of.
Three things in that response drive this module:

  * PERIOD KEYS ARE AMBIGUOUS. Monthly and quarterly keys are both six
    digits: "202401" is January 2024 at monthly frequency and Q1 2024 at
    quarterly. Only the frequency the data was requested at separates them,
    which is why frequency is threaded through per country rather than
    assumed. Each key becomes one observation dated the LAST day of its
    period - reserves cover is a stock measured at period end, and
    'YYYY-MM-DD' sorts chronologically as text (db/schema.sql, note 3).
  * Metadata.LastUpdate is the vintage, and it is PER COUNTRY, not per run -
    Nigeria was refreshed 03 September 2026, Tunisia 10 March 2026. It goes
    to source_vintage, which is part of the observation's uniqueness key.
  * Metadata.HistoricalEndYear/HistoricalEndQuarter is where measured data
    stops and Oxford's projection begins, and it too is per country
    (Nigeria 2026 Q2, Tunisia 2026 Q1). Points after it are marked
    is_forecast = 1.

    THIS IS THE ONLY FORECAST SIGNAL THE API GIVES - the same fact the
    Databank UI shows by colouring forecast cells red. Individual values
    carry no flag of their own, and there is no HistoricalEndMonth even
    when the request was monthly, so the boundary is a QUARTER at every
    frequency. Drop the metadata and projections become measurements
    silently.

MONTHLY IS UP-SAMPLED, NOT MEASURED MONTHLY. Oxford answers a monthly
request for every country, but by repeating each period's figure across its
months: Nigeria's 2024 monthly series holds 4 distinct numbers (its
quarterly values, each carried over three months), Benin's holds 1 (its
annual value over twelve). Nothing in the response says so - the repetition
is the only evidence, which native_resolution reads back for the UI. Monthly
therefore buys uniform handling and coverage, not extra information.

Two coverage traps, both silent - a country simply does not appear in the
response, with no error and no empty entry to notice:

  * FREQUENCY. Coverage depends on what is asked for. A QUARTERLY request
    returns only the 13 countries that publish quarterly, omitting the other
    14 entirely; a MONTHLY request returns 26. Whatever a request omits is
    re-asked annually rather than lost.
  * REGION CODE. Oxford files DR Congo under ZAR, the retired Zaire code,
    so a request for COD returns nothing. The overrides live in the
    mapping's source_params; see region_codes.

With both handled, 26 of 27 return. Mali has no Oxford series for this
indicator at any frequency - a real coverage gap, recorded in the run's raw
payload and reported, never raised.

Everything written here is an OBSERVATION. Nothing here touches the
register, which changes only through an accepted review decision
(SPEC.md).

Run:  python -m backend.ingestion.oxford_economics
"""
from __future__ import annotations

import calendar
import datetime
import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from backend.db import get_db_connection
from backend.ingestion.base import BaseIngestor, is_future_period

SOURCE_CODE = "OXFORD_ECONOMICS"
DOWNLOAD_URL = "https://services.oxfordeconomics.com/api/download"

# Request window. Years, not mnemonics - the same kind of constant as
# wgi.py's DATE_RANGE, and deliberately not seed data: it says how much
# history to pull, which is an operational choice, not methodology.
#
# Per frequency, because the same number of years buys very different
# amounts of chart. 2024 monthly is 36 points and 2024 quarterly is 12, but
# 2024 annual is three, which is not a history - and for DR Congo, whose
# measured data ends in 2023, a 2024 start returns no measured value at
# all. The annual window (used only by the fallback) reaches back further.
#
# 2020, not 2024 [2026-09-17]: the trend's reserve marker compares the latest
# MEASURED figure with the same series a year before it. Where the latest
# measurement is 2024, a 2024 start holds no 2023 figure at all, and the marker
# could never be computed for eleven markets.
START_YEAR = {"MONTHLY": 2020, "QUARTERLY": 2020, "ANNUAL": 2015}
TIMEOUT_SECONDS = 120.0

# The month each quarter ends in. Reserves cover is a stock at period end.
_QUARTER_END_MONTH = {1: 3, 2: 6, 3: 9, 4: 12}

# Which field of the response object holds the series, per frequency. The
# other two come back as empty objects, so reading the wrong one yields no
# observations and no error.
_SERIES_FIELD = {
    "MONTHLY": "MonthlyData",
    "QUARTERLY": "QuarterlyData",
    "ANNUAL": "AnnualData",
}

# What to send as Frequency in the request body.
_REQUEST_FREQUENCY = {"MONTHLY": "Monthly", "QUARTERLY": "Quarterly", "ANNUAL": "Annual"}


class MissingApiKey(RuntimeError):
    """Raised when OE_API_KEY is absent, rather than sending an unauthenticated POST."""


class OxfordEconomicsIngestor(BaseIngestor):
    """Oxford Economics series into quantitative_observations.

    Frequency comes from the mapping row (monthly today) and is re-asked
    annually for any country the preferred frequency omits.
    """

    def __init__(self, api_key: Optional[str] = None):
        super().__init__(source_code=SOURCE_CODE)
        # os.environ, never a literal and never a config default (SPEC.md:
        # "No secrets in code"). The parameter exists so tests can pass a
        # dummy without touching the environment.
        self.api_key = api_key if api_key is not None else os.environ.get("OE_API_KEY", "")
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._missing: Dict[str, List[str]] = {}
        # Which frequency each country's data actually came back at, which
        # is not the mapping's preferred one for every country.
        self._frequency: Dict[str, Dict[str, str]] = {}

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _end_of_month(year: int, month: int) -> str:
        return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"

    @classmethod
    def period_end_date(cls, period_key: str, frequency: str) -> str:
        """A period key -> the last day of the period it names.

        THE KEY FORMAT IS AMBIGUOUS. Monthly and quarterly keys are both six
        digits: "202401" is January 2024 at monthly frequency and Q1 2024 at
        quarterly. Only the frequency the data was REQUESTED at tells them
        apart, which is why frequency is threaded through this module per
        country rather than assumed. Reading a monthly key as a quarter
        would date December to March.

        Dated to period END because reserves cover is a stock measured at
        period end, and because 'YYYY-MM-DD' sorts chronologically as text
        (db/schema.sql, note 3).
        """
        frequency = frequency.upper()
        year = int(period_key[:4])
        if frequency == "ANNUAL":
            return cls._end_of_month(year, 12)

        period = int(period_key[4:])
        if frequency == "MONTHLY":
            if not 1 <= period <= 12:
                raise ValueError(f"not a month key: {period_key!r}")
            return cls._end_of_month(year, period)
        if period not in _QUARTER_END_MONTH:
            raise ValueError(f"not a quarter key: {period_key!r}")
        return cls._end_of_month(year, _QUARTER_END_MONTH[period])

    @staticmethod
    def is_forecast(period_key: str, metadata: Dict[str, Any],
                    frequency: str = "QUARTERLY") -> bool:
        """True when this period falls after the country's historical end.

        THIS IS THE ONLY FORECAST SIGNAL THE API GIVES. Individual values
        carry no flag; the boundary lives once per country in the metadata,
        as HistoricalEndYear + HistoricalEndQuarter. It is the same fact the
        Databank UI renders by colouring forecast cells red.

        There is no HistoricalEndMonth, even when the data is requested
        monthly. The boundary is therefore a QUARTER at every frequency, and
        a monthly point is measured up to the last month of that quarter -
        Algeria ends 2026 Q1, so March 2026 is measured and April is not.

        Compared as a tuple, never by year alone: 2026 Q3 is after 2026 Q2,
        and a year-only test would call both historical.

        No HistoricalEndYear means Oxford has not said where actuals stop.
        Everything is then forecast - the conservative reading, since the
        alternative silently asserts that unmarked data was measured.
        """
        end_year = metadata.get("HistoricalEndYear")
        if end_year is None:
            return True
        # Absent on annual-only series; Q4 then means "all of that year is
        # historical".
        end_quarter = int(metadata.get("HistoricalEndQuarter") or 4)
        frequency = frequency.upper()
        year = int(period_key[:4])

        if frequency == "ANNUAL":
            return year > int(end_year)
        if frequency == "MONTHLY":
            last_measured_month = _QUARTER_END_MONTH[end_quarter]
            return (year, int(period_key[4:])) > (int(end_year), last_measured_month)
        return (year, int(period_key[4:])) > (int(end_year), end_quarter)

    @staticmethod
    def entries_of(payload: Any) -> List[Dict[str, Any]]:
        """The per-country objects, whichever envelope the API used.

        Oxford answers this endpoint in two shapes, and which one you get is
        not something the request controls:

            {"value": [ ... ], "Count": n}     wrapped
            [ ... ]                            bare array

        Both were observed against the same endpoint on the same day - the
        wrapped form for a 3-country request, the bare array for a
        27-country one. Assuming either shape alone means the ingestor
        silently stores nothing.
        """
        if isinstance(payload, dict):
            return payload.get("value") or []
        if isinstance(payload, list):
            return payload
        return []

    @staticmethod
    def _params_of(mapping: Dict[str, Any]) -> Dict[str, Any]:
        """The mapping's source_params JSON, as a dict."""
        raw = mapping.get("source_params")
        if not raw:
            raise ValueError(
                f"source_indicator_mappings row for {mapping.get('indicator_code')} has no "
                "source_params; Oxford Economics needs DatabankCode / ProductTypeCode / "
                "MeasureCode. Add them in db/seed.sql."
            )
        return json.loads(raw) if isinstance(raw, str) else raw

    @classmethod
    def region_codes(cls, mapping: Dict[str, Any], countries: List[str]) -> Dict[str, str]:
        """ISO code -> the region code Oxford files that country under.

        Identical for all but the exceptions listed in the mapping's
        RegionCodeOverrides. DR Congo is the one that matters today: Oxford
        uses ZAR (the retired Zaire code), and asking for COD returns
        nothing at all - no error, no entry, just a country silently absent
        from the response.
        """
        overrides = cls._params_of(mapping).get("RegionCodeOverrides") or {}
        return {iso: overrides.get(iso, iso) for iso in countries}

    def build_body(self, mapping: Dict[str, Any], countries: List[str],
                   frequency: Optional[str] = None) -> Dict[str, Any]:
        """The POST body for one indicator across every country, in one call.

        `frequency` overrides the mapping's preferred one, which is what the
        annual retry in _fetch_all_countries uses.
        """
        params = self._params_of(mapping)
        databank = params["DatabankCode"]
        measure = params.get("MeasureCode", "L")
        wanted = (frequency or mapping["frequency"]).upper()
        if wanted not in _REQUEST_FREQUENCY:
            raise ValueError(f"unsupported frequency {wanted!r}")
        regions = self.region_codes(mapping, countries)

        return {
            "IsTemporarySelection": True,
            "DatabankCode": databank,
            "MeasureCode": measure,
            "Sequence": "EarliestToLatest",
            "Order": "IndicatorLocation",
            "IndicatorSortOrder": "AlphabeticalOrder",
            "LocationSortOrder": "AlphabeticalOrder",
            "GroupingMode": False,
            "Format": 0,
            "LegacyDatafeedFileStructure": False,
            "ListingType": "Private",
            "IsDatafeed": False,
            "StartYear": START_YEAR[wanted],
            "EndYear": datetime.date.today().year,
            "Frequency": _REQUEST_FREQUENCY[wanted],
            "StackedQuarters": False,
            "Variables": [{
                "VariableCode": mapping["source_indicator_code"],
                "ProductTypeCode": params["ProductTypeCode"],
                "MeasureCodes": [measure],
            }],
            "Regions": [{"DatabankCode": databank, "RegionCode": regions[c]}
                        for c in countries],
        }

    # -------------------------------------------------------------- parse
    def parse_country(self, entry: Dict[str, Any], frequency: str,
                      value_scale: float = 1.0) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """One country's response object -> its observations.

        Kept separate from the HTTP call so it can be tested against a saved
        response without a network (backend/tests/test_oxford_economics.py).
        """
        metadata = entry.get("Metadata") or {}
        vintage = metadata.get("LastUpdate") or ""
        frequency = frequency.upper()
        series = entry.get(_SERIES_FIELD.get(frequency, "AnnualData")) or {}

        observations = []
        for period_key, value in sorted(series.items()):
            if value is None:
                continue                  # a gap in the series, not a zero
            observations.append({
                "as_of_date": self.period_end_date(period_key, frequency),
                # value_scale normalises this source's units to the register's
                # stored unit for the indicator. 1 for everything Oxford
                # publishes today; it exists so RESERVES_FX_USD can be stored
                # in the same unit as the IMF's copy of the same series.
                "value": float(value) * value_scale,
                "source_vintage": vintage,
                "is_forecast": int(self.is_forecast(period_key, metadata, frequency)),
                # The resolution this market's series was READ at, stored on the
                # row. pick_frequency chooses it per market, so it cannot be
                # inferred from the mapping, and counting points per year to
                # guess it would read an annual series with one measured year
                # as anything at all. The page states it beside the figure.
                "frequency": frequency.capitalize(),
            })
        return observations, metadata

    @staticmethod
    def native_resolution(observations: List[Dict[str, Any]]) -> str:
        """The resolution Oxford ACTUALLY publishes, inferred from the values.

        Requesting Monthly does not produce monthly measurement. Oxford
        up-samples by repeating the period's value: Nigeria's 2024 monthly
        series holds 4 distinct numbers (its quarterly figures, each carried
        across three months) and Benin's holds 1 (its annual figure across
        twelve). The API says nothing about this - the repetition is the
        only evidence.

        Returned so the UI can say which it is, because a step-shaped line
        otherwise reads as measurement that stopped moving.
        """
        by_year: Dict[str, set] = {}
        for o in observations:
            by_year.setdefault(o["as_of_date"][:4], set()).add(round(o["value"], 6))
        full_years = [v for year, v in by_year.items()
                      if sum(1 for o in observations if o["as_of_date"][:4] == year) >= 12]
        if not full_years:
            return "unknown"
        distinct = max(len(v) for v in full_years)
        if distinct <= 1:
            return "annual"
        if distinct <= 4:
            return "quarterly"
        return "monthly"

    # -------------------------------------------------------------- fetch
    def frequency_order(self, mapping: Dict[str, Any]) -> List[str]:
        """Frequencies to request, finest first, starting at the mapping's own.

        The seed still says what a series is published at; this only adds the
        coarser fallbacks beneath it, so a mapping set to QUARTERLY never asks
        for monthly data that does not exist.
        """
        chain = ["MONTHLY", "QUARTERLY", "ANNUAL"]
        start = mapping["frequency"].upper()
        return chain[chain.index(start):] if start in chain else ["ANNUAL"]

    def newest_measured(self, entry: Dict[str, Any], frequency: str) -> Optional[str]:
        """The newest period in this entry that has actually been MEASURED.

        None where the entry carries nothing measured - a series that is all
        projection, or empty. Uses the same two rules the register stores by:
        Oxford's own historical-end metadata, tightened by the calendar, since
        a period that has not ENDED cannot have been measured.
        """
        observations, _metadata = self.parse_country(entry, frequency)
        measured = [str(o["as_of_date"])[:10] for o in observations
                    if not o.get("is_forecast")
                    and not is_future_period(str(o["as_of_date"])[:10])]
        return max(measured) if measured else None

    def steps(self, entry: Dict[str, Any], frequency: str) -> int:
        """How many times the MEASURED series changes value.

        The test for whether a finer series is real or up-sampled. Oxford
        repeats a period's figure across its sub-periods, so an annual figure
        asked for monthly comes back twelve times with the same value and takes
        exactly as many steps as the annual series does. A series that genuinely
        moves within the year takes more.

        Counted on consecutive pairs rather than on distinct values, so a rating
        that falls and recovers to where it began still counts as two moves.
        """
        observations, _metadata = self.parse_country(entry, frequency)
        measured = [o["value"] for o in observations
                    if not o.get("is_forecast")
                    and not is_future_period(str(o["as_of_date"])[:10])]
        return sum(1 for i in range(1, len(measured))
                   if measured[i] != measured[i - 1])

    def pick_frequency(self, by_frequency: Dict[str, Dict[str, Any]],
                       order: Sequence[str]) -> Optional[str]:
        """Which frequency to keep for ONE market, given each one's entry.

        Three tests in order [user, 2026-09-28/29: "I always need the most
        recent quarters for all indicators, and the actual ones not
        projections"]. Frequency is a property of the market's series, not of
        the indicator: Oxford publishes South Africa's sovereign risk monthly to
        2026-06 and Chad's annually to 2024, and asking one frequency for
        everyone either loses markets or loses months.

          1. THE FRESHEST MEASURED PERIOD WINS. Recency is the whole point.
          2. Then the series that MOVES MOST (`steps`). Two frequencies can end
             on the same date and say different amounts about how the value got
             there. Egypt's exchange-rate risk is the case: the quarterly series
             moves almost every quarter from 2020Q1 through the devaluations to
             2024Q4, where the annual series shows one point a year and both end
             on 2024-12-31. Taking the coarser one there discards real
             resolution without gaining a day of recency.
          3. Then the COARSEST, which is what strips up-sampling. Where Oxford
             holds only an annual figure it repeats it across the months, so the
             monthly series ends on the same date with the same number of moves
             - and storing it would keep twelve copies of one number and draw a
             staircase that reads as data.

        Test 2 was added on 2026-09-29 and is deliberately narrow: across the
        whole register it moves ONE series, because where Oxford's finer series
        reaches further rule 1 had already taken it, and where it does not move
        more the coarser one is the right answer. The register is not more
        recent for it - it is more detailed in the one place detail existed.
        """
        best_frequency, best_key = None, None
        for frequency in order:                      # finest first
            entry = by_frequency.get(frequency)
            if entry is None:
                continue
            end = self.newest_measured(entry, frequency)
            if end is None:
                continue
            # >= and not >: the chain runs finest to coarsest, so a series that
            # ties on BOTH reach and resolution lets the COARSER one take it.
            key = (end, self.steps(entry, frequency))
            if best_key is None or key >= best_key:
                best_frequency, best_key = frequency, key
        return best_frequency

    def _post(self, mapping: Dict[str, Any], countries: List[str],
              frequency: str) -> Dict[str, Dict[str, Any]]:
        """One POST for a set of countries at one frequency, keyed back by ISO.

        Oxford answers with ITS region code, so the response is translated
        back to the register's ISO codes here - otherwise DR Congo's data
        would arrive under 'ZAR' and match no country in the database.
        """
        response = httpx.post(
            DOWNLOAD_URL,
            params={"includemetadata": "true"},
            headers={"api-key": self.api_key, "content-type": "application/json"},
            json=self.build_body(mapping, countries, frequency),
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()

        back = {oxford: iso
                for iso, oxford in self.region_codes(mapping, countries).items()}
        found = {}
        for entry in self.entries_of(response.json()):
            location = entry.get("LocationCode")
            if location in back:
                found[back[location]] = entry
        return found

    def _fetch_all_countries(self, mapping: Dict[str, Any]) -> None:
        """Every country, cached per mapping - each at ITS freshest frequency.

        Same shape as wgi.py: base.run_sync calls fetch_and_parse once per
        country, but the API answers many at once, so the calls are made on the
        first country and sliced thereafter.

        THREE calls, not one, because frequency is a property of the COUNTRY's
        series and not of the indicator, and because Oxford's coverage and its
        freshness both depend on what is asked for:

          * a MONTHLY request for sovereign risk returns 44 markets, ten of them
            measured to 2026-06; the ANNUAL request returns the same 44 but
            stops at 2025-12;
          * a QUARTERLY request for the rating average returns 13 markets, the
            ANNUAL one 30 - asking either alone loses something;
          * reserves are freshest monthly for 44 markets and ANNUAL for two
            (Botswana, Mozambique), whose monthly series stops earlier.

        So every frequency is requested and each market keeps the one whose
        newest MEASURED period reaches furthest (pick_frequency). A market that
        no frequency returns is recorded as not covered, never raised: that is a
        coverage fact about frontier markets, not a broken run.
        """
        if not self.api_key:
            raise MissingApiKey(
                "OE_API_KEY is not set. Put it in .env (gitignored) - never in code."
            )

        conn = get_db_connection()
        try:
            countries = self.get_active_countries(conn)
        finally:
            conn.close()

        order = self.frequency_order(mapping)
        replies = {}
        for frequency in order:
            try:
                replies[frequency] = self._post(mapping, countries, frequency)
            except httpx.HTTPStatusError as error:
                # One frequency refused is not the run: the others still answer.
                print(f"Oxford {mapping['source_indicator_code']} {frequency}: "
                      f"HTTP {error.response.status_code}")
                replies[frequency] = {}

        found, per_country_frequency = {}, {}
        for iso in countries:
            by_frequency = {f: replies[f][iso] for f in order
                            if iso in replies.get(f, {})}
            if not by_frequency:
                continue
            chosen = self.pick_frequency(by_frequency, order)
            if chosen is None:
                # Returned, but with nothing measured - keep the finest reply so
                # the projection is still visible on the page, flagged as one.
                chosen = next(iter(by_frequency))
            found[iso] = by_frequency[chosen]
            per_country_frequency[iso] = chosen

        self._cache[mapping["id"]] = found
        self._frequency[mapping["id"]] = per_country_frequency
        self._missing[mapping["id"]] = [c for c in countries if c not in found]

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        if mapping["id"] not in self._cache:
            self._fetch_all_countries(mapping)

        entry = self._cache[mapping["id"]].get(country_code)
        if entry is None:
            return [], (f"{country_code}: no data returned for "
                        f"{mapping['source_indicator_code']}")

        frequency = self._frequency.get(mapping["id"], {}).get(
            country_code, mapping["frequency"])
        scale = float(self._params_of(mapping).get("ValueScale", 1))
        observations, metadata = self.parse_country(entry, frequency, scale)
        actuals = sum(1 for o in observations if not o["is_forecast"])
        raw = (
            f"{country_code}: {len(observations)} {frequency.lower()} points "
            f"({actuals} historical, {len(observations) - actuals} forecast), "
            f"vintage {metadata.get('LastUpdate')!r}, "
            f"historical end {metadata.get('HistoricalEndYear')} "
            f"Q{metadata.get('HistoricalEndQuarter')}, "
            f"units {metadata.get('Units')!r}"
        )
        return observations, raw

    # ---------------------------------------------------------------- sync
    def run_sync(self):
        """base.run_sync, plus a report of which countries returned nothing."""
        super().run_sync()
        for missing in self._missing.values():
            if missing:
                print(f"No Oxford Economics data for {len(missing)} of the register's "
                      f"countries: {', '.join(sorted(missing))}")

    def missing_countries(self) -> List[str]:
        """Countries requested but not returned by the last run, for the UI."""
        return sorted({c for missing in self._missing.values() for c in missing})


if __name__ == "__main__":
    OxfordEconomicsIngestor().run_sync()

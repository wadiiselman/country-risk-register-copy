import datetime
from typing import Dict, Any, List
import httpx
from backend.db import get_db_connection
from backend.ingestion.base import BaseIngestor


class WGIIngestor(BaseIngestor):
    """
    Ingestor for World Bank Worldwide Governance Indicators (source id 3),
    e.g. GOV_WGI_RQ.SC / GOV_WGI_RL.SC / GOV_WGI_PV.SC.

    Not the default WB source used by WorldBankIngestor (source id 2) - WGI
    needs &source=3 explicitly, and mrv doesn't work against a non-default
    source, so this uses an explicit date range like world_bank.py already
    does for GDP/CPI.

    One HTTP call retrieves all countries for a given indicator
    (semicolon-joined ISO codes), not one call per country. run_sync() in
    base.py still calls fetch_and_parse() once per country, so the batched
    response is fetched once per indicator and cached on self, then sliced
    per country on every subsequent call for that same mapping.
    """

    SOURCE = 3
    DATE_RANGE = "2015:2026"
    TIMEOUT_SECONDS = 60.0
    MAX_ATTEMPTS = 3

    def __init__(self):
        super().__init__(source_code="WORLD_BANK_WGI")
        self._cache: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        self._fetched_mappings: set = set()

    def _fetch_all_countries(self, mapping: Dict[str, Any]) -> None:
        conn = get_db_connection()
        try:
            countries = self.get_active_countries(conn)
        finally:
            conn.close()

        indicator_code = mapping["source_indicator_code"]
        country_list = ";".join(countries)
        url = f"https://api.worldbank.org/v2/country/{country_list}/indicator/{indicator_code}"
        params = {
            "source": self.SOURCE,
            "date": self.DATE_RANGE,
            "format": "json",
            "per_page": 1000,
        }

        # The batched request (27 countries x ~10 years in one call) is slow
        # enough that a single timeout isn't reliable. Retrying HERE, inside
        # the one-time-per-mapping fetch, matters: run_sync() in base.py
        # calls fetch_and_parse() once per country, and only sets
        # self._cache[mapping["id"]] on a resolved outcome (success or
        # exhausted retries) - so a bare exception escaping this method
        # would leave the mapping uncached, and every subsequent country in
        # run_sync's loop would retry the full batch fetch from scratch
        # (a retry storm, and any country whose turn the timeout happened
        # to land on would be silently missing from that run's results,
        # even though the data exists - confirmed for Benin's first run).
        response = None
        last_error = None
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            print(f"Fetching WGI ({indicator_code}), attempt {attempt}/{self.MAX_ATTEMPTS}: {url}")
            try:
                response = httpx.get(url, params=params, timeout=self.TIMEOUT_SECONDS)
                break
            except httpx.TransportError as e:
                last_error = e
                print(f"WGI request failed (attempt {attempt}/{self.MAX_ATTEMPTS}): {e}")

        if response is None:
            print(f"WGI fetch for {indicator_code} failed after {self.MAX_ATTEMPTS} attempts: {last_error}")
            self._cache[mapping["id"]] = {}
            self._raw_payload_for_mapping = f"FETCH FAILED after {self.MAX_ATTEMPTS} attempts: {last_error}"
            return

        if response.status_code != 200:
            print(f"WGI API error: HTTP {response.status_code}")
            self._cache[mapping["id"]] = {}
            self._raw_payload_for_mapping = response.text
            return

        raw_payload = response.text
        try:
            data = response.json()
        except Exception as json_err:
            print(f"Failed to parse WGI JSON response: {json_err}")
            self._cache[mapping["id"]] = {}
            self._raw_payload_for_mapping = raw_payload
            return

        if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
            print(f"WGI response is empty or invalid format for indicator {indicator_code}.")
            self._cache[mapping["id"]] = {}
            self._raw_payload_for_mapping = raw_payload
            return

        # WB response metadata (data[0]) carries lastupdated for the whole
        # batch - one vintage value for every observation this call returns,
        # not derived per-record the way world_bank.py does it.
        lastupdated = data[0].get("lastupdated", "UNKNOWN")
        source_vintage = f"WB_WGI_LASTUPDATED_{lastupdated}"

        by_country: Dict[str, List[Dict[str, Any]]] = {}
        for record in data[1]:
            val = record.get("value")
            if val is None:
                continue

            country_info = record.get("countryiso3code") or (record.get("country") or {}).get("id")
            if not country_info:
                continue

            date_val = record.get("date")
            try:
                as_of_date = datetime.date(int(date_val), 12, 31)
            except (TypeError, ValueError):
                print(f"Failed to parse WGI date '{date_val}' in record: {record}")
                continue

            by_country.setdefault(country_info, []).append({
                "as_of_date": as_of_date,
                "value": float(val),
                "source_vintage": source_vintage,
            })

        self._cache[mapping["id"]] = by_country
        self._raw_payload_for_mapping = raw_payload

    def fetch_and_parse(self, country_code: str, mapping: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
        mapping_id = mapping["id"]

        if mapping_id not in self._cache:
            self._fetch_all_countries(mapping)
            # Only the call that actually performed the fetch returns the
            # payload - run_sync() only logs truthy raw_payload, so later
            # cache-hit calls for the same mapping correctly log nothing.
            raw_payload = self._raw_payload_for_mapping
        else:
            raw_payload = None

        observations = self._cache.get(mapping_id, {}).get(country_code, [])
        return observations, raw_payload


# Runnable from the command line like every other ingestor. Without this,
# "python -m backend.ingestion.wgi" imports the module, defines the class
# and exits silently having done nothing - which looks exactly like a run
# that found no data.
if __name__ == "__main__":
    WGIIngestor().run_sync()

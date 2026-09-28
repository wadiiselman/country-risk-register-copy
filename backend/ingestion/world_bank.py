import datetime
import json

import httpx
from typing import Dict, Any, List
from backend.ingestion.base import BaseIngestor
from backend.db import get_db_connection

class WorldBankIngestor(BaseIngestor):
    """
    Ingestor implementation for the World Bank API.
    Fetches raw indicators dynamically using mapped codes.
    """

    def __init__(self):
        super().__init__(source_code="WORLD_BANK")
        # mapping id -> {iso: [observation]}, filled once per indicator.
        self._cache: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        self._raw_payload_for_mapping = None

    def parse_wb_date(self, date_str: str) -> datetime.date:
        """
        Parses World Bank API date formats (e.g., YYYY, YYYYQ# or YYYYM##)
        into a standard datetime.date representing the end of that period.
        """
        if not date_str:
            raise ValueError("Empty date string")
            
        # 1. Monthly: e.g. 2024M05
        if "M" in date_str:
            year, month = map(int, date_str.split("M"))
            # Get last day of month
            if month == 12:
                return datetime.date(year, 12, 31)
            else:
                next_month = datetime.date(year, month + 1, 1)
                return next_month - datetime.timedelta(days=1)
                
        # 2. Quarterly: e.g. 2024Q2
        if "Q" in date_str:
            year, quarter = map(int, date_str.split("Q"))
            if quarter == 1:
                return datetime.date(year, 3, 31)
            elif quarter == 2:
                return datetime.date(year, 6, 30)
            elif quarter == 3:
                return datetime.date(year, 9, 30)
            elif quarter == 4:
                return datetime.date(year, 12, 31)
                
        # 3. Annual: e.g. 2024
        if len(date_str) == 4 and date_str.isdigit():
            year = int(date_str)
            return datetime.date(year, 12, 31)
            
        raise ValueError(f"Unrecognized date format: {date_str}")

    def _fetch_all_countries(self, mapping: Dict[str, Any]) -> None:
        """One request per INDICATOR, for every market at once.

        This used to be one request per (indicator, country): 54 markets x 2
        indicators = 108 sequential calls, each with a 45-second timeout and a
        retry. Under a run of that length the World Bank API slows down and
        starts timing out, so a refresh took many minutes and looked stuck -
        which is exactly what it did from the dashboard [user, 2026-09-28].

        The API accepts a semicolon-separated list of countries in the path, so
        the whole register is one call. The WGI ingestor has always worked this
        way; this is the same pattern, and the parsed data is identical.
        """
        conn = get_db_connection()
        try:
            countries = self.get_active_countries(conn)
        finally:
            conn.close()

        indicator_code = mapping["source_indicator_code"]
        url = (f"https://api.worldbank.org/v2/country/{';'.join(countries)}"
               f"/indicator/{indicator_code}")

        # The window comes from the mapping, not from here. Reserve cover
        # (FI.RES.TOTL.MO) is the reason: several African economies last
        # reported it in the 1990s, and a fixed 2020-2026 window would return
        # nothing for them - indistinguishable from "the country has no
        # reserves data at all" when the truth is "the latest figure is from
        # 1994". A source's own staleness has to be visible, not filtered out.
        params_json = mapping.get("source_params")
        if isinstance(params_json, str):
            params_json = json.loads(params_json)
        date_range = (params_json or {}).get("DateRange", "2020:2026")

        # per_page must cover every country x every year in one page, or the
        # response is silently truncated and the markets at the end of the
        # alphabet come back empty.
        years = 60
        try:
            first, last = (int(part) for part in str(date_range).split(":"))
            years = max(1, last - first + 1)
        except ValueError:
            pass
        params = {"date": date_range, "format": "json",
                  "per_page": max(1000, len(countries) * years + 100)}

        print(f"Fetching World Bank ({len(countries)} markets in one call): "
              f"{indicator_code} {date_range}")

        # 60 seconds and one retry: one batched call carries what 54 calls used
        # to, so it is slower on its own and far faster in total.
        try:
            response = httpx.get(url, params=params, timeout=60.0)
        except httpx.TimeoutException:
            print(f"World Bank timed out on {indicator_code}; retrying once")
            response = httpx.get(url, params=params, timeout=60.0)

        self._raw_payload_for_mapping = response.text
        parsed: Dict[str, List[Dict[str, Any]]] = {}

        if response.status_code != 200:
            print(f"World Bank API error: HTTP {response.status_code}")
            self._cache[mapping["id"]] = parsed
            return

        try:
            data = response.json()
        except Exception as json_err:
            print(f"Failed to parse JSON response: {json_err}")
            self._cache[mapping["id"]] = parsed
            return

        # item 0 is metadata, item 1 the records.
        if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
            print(f"World Bank response is empty or invalid for {indicator_code}.")
            self._cache[mapping["id"]] = parsed
            return

        pages = data[0].get("pages") if isinstance(data[0], dict) else None
        if pages and int(pages) > 1:
            # Never silently drop the markets on page 2: the register would
            # show them as "this source does not publish them".
            print(f"World Bank returned {pages} pages for {indicator_code} - "
                  f"raise per_page; only page 1 was read.")

        for record in data[1]:
            value = record.get("value")
            if value is None:
                continue
            iso = (record.get("countryiso3code")
                   or (record.get("country") or {}).get("id"))
            date_val = record.get("date")
            try:
                parsed_date = self.parse_wb_date(date_val)
            except Exception as e:
                print(f"Failed to parse date '{date_val}': {e}")
                continue
            parsed.setdefault(iso, []).append({
                "as_of_date": parsed_date,
                "value": float(value),
                "source_vintage": f"WB_RELEASE_{date_val}",
            })

        found = sum(1 for iso in countries if parsed.get(iso))
        print(f"  {indicator_code}: {len(data[1])} records, "
              f"{found} of {len(countries)} markets carry a value")
        self._cache[mapping["id"]] = parsed

    def fetch_and_parse(self, country_code: str, mapping: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
        """This market's rows out of the one batched response.

        run_sync() calls this once per country; the fetch happens on the first
        call for a mapping and every later call is a dictionary lookup.
        """
        mapping_id = mapping["id"]
        raw_payload = None
        if mapping_id not in self._cache:
            self._fetch_all_countries(mapping)
            # Only the call that performed the fetch returns the payload -
            # run_sync() logs any truthy raw_payload, so later cache hits for
            # the same mapping correctly log nothing.
            raw_payload = self._raw_payload_for_mapping

        return self._cache.get(mapping_id, {}).get(country_code, []), raw_payload


# Runnable from the command line like every other ingestor. Without this,
# "python -m backend.ingestion.world_bank" imports the module, defines the class
# and exits silently having done nothing - which looks exactly like a run
# that found no data.
if __name__ == "__main__":
    WorldBankIngestor().run_sync()

import httpx
import datetime
from typing import Dict, Any, List
from backend.ingestion.base import BaseIngestor

class WorldBankIngestor(BaseIngestor):
    """
    Ingestor implementation for the World Bank API.
    Fetches raw indicators dynamically using mapped codes.
    """

    def __init__(self):
        super().__init__(source_code="WORLD_BANK")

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

    def fetch_and_parse(self, country_code: str, mapping: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
        indicator_code = mapping["source_indicator_code"]
        
        # World Bank uses 2-letter codes or 3-letter codes. 
        # The API accepts 3-letter ISO codes (e.g., 'USA', 'ZAF') directly.
        url = f"https://api.worldbank.org/v2/country/{country_code}/indicator/{indicator_code}"
        params = {
            "date": "2020:2026",
            "format": "json",
            "per_page": 100
        }
        
        print(f"Fetching World Bank: {url} with params {params}")
        
        # Perform network request
        response = httpx.get(url, params=params, timeout=15.0)
        
        # Log response status
        if response.status_code != 200:
            print(f"World Bank API error: HTTP {response.status_code}")
            return [], response.text

        raw_payload = response.text
        
        try:
            data = response.json()
        except Exception as json_err:
            print(f"Failed to parse JSON response: {json_err}")
            return [], raw_payload

        # World Bank API returns a list where item 0 has metadata and item 1 has records
        if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
            print(f"World Bank response is empty or invalid format for {country_code} ({indicator_code}).")
            return [], raw_payload

        observations = []
        records = data[1]
        
        for record in records:
            # Check for non-null value
            val = record.get("value")
            if val is None:
                continue
                
            date_val = record.get("date")
            try:
                parsed_date = self.parse_wb_date(date_val)
                observations.append({
                    "as_of_date": parsed_date,
                    "value": float(val),
                    "source_vintage": f"WB_RELEASE_{date_val}" # default vintage tracking
                })
            except Exception as e:
                print(f"Failed to parse date '{date_val}' in observation: {e}")
                continue

        return observations, raw_payload


# Runnable from the command line like every other ingestor. Without this,
# "python -m backend.ingestion.world_bank" imports the module, defines the class
# and exits silently having done nothing - which looks exactly like a run
# that found no data.
if __name__ == "__main__":
    WorldBankIngestor().run_sync()

"""
TradingEconomics sovereign rating ingestor.

Writes agency ratings to sovereign_rating_observations - NOT to
quantitative_observations (whose value is REAL and cannot hold 'B-'), and
NOT to the register (SPEC.md: "Ingestion writes observations"; only an
accepted review decision changes what the register asserts).

Selection of the weakest rating per SPEC.md §3 is
backend/scoring/sovereign_selection.py and happens at read time, never here.
This ingestor's only job is to record what each agency currently says.

COVERAGE LIMIT: TradingEconomics publishes S&P and Moody's only. It carries
no Fitch. SPEC.md §3 asks for the weakest of three agencies, so any
selection built on this source alone is incomplete and may understate risk.
SovereignSelection.is_incomplete carries that fact to the UI.

Run:  python -m backend.ingestion.trading_economics
"""
from __future__ import annotations

import re
import time
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

from backend.db import get_db_connection
from backend.ingestion.base import ratings_run_status, BaseIngestor

SOURCE_CODE = "TRADING_ECONOMICS"
BASE_URL = "https://tradingeconomics.com"
REQUEST_TIMEOUT = 30
REQUEST_DELAY = 1.5          # be polite; ~27 requests per run

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# URL path per country. These are site routing, not methodology values, so
# they live here rather than in seed data. Only the two that cannot be
# derived from the country name are listed; everything else slugifies.
#   CIV - TradingEconomics files Cote d'Ivoire under "ivory-coast".
#   COD - its "congo" page is DR Congo (S&P B-/Moody's B3).
#         "republic-of-the-congo" is Congo-Brazzaville, a DIFFERENT country.
SLUG_OVERRIDES = {
    "CIV": "ivory-coast",
    # "congo" is DR Congo here; "republic-of-the-congo" is Congo-Brazzaville.
    "COD": "congo",
    "COG": "republic-of-the-congo",
    # The site still uses the pre-2013 and pre-2018 names for these two.
    "CPV": "cape-verde",
    "SWZ": "swaziland",
}

# A slug that does not exist returns HTTP 200 with a ~2KB placeholder page -
# no 404, no error, and no ratings table, so it is indistinguishable from a
# country that is genuinely unrated. A real country page is 170KB+.
# Anything far below that is a bad slug, and saying so is the difference
# between "this market has no rating" and "we asked the wrong URL".
MIN_REAL_PAGE_BYTES = 20_000

# Printed by the source where an agency has no live rating.
PLACEHOLDERS = {"", "-", "--", "n/a", "na", "nr", "wr", "withdrawn"}

_DATE_FORMATS = ("%b %d %Y", "%B %d %Y", "%b %d, %Y", "%d %b %Y", "%Y-%m-%d")


class TradingEconomicsRatingsIngestor(BaseIngestor):
    """Sovereign agency ratings from TradingEconomics country pages."""

    def __init__(self):
        super().__init__(SOURCE_CODE)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })

    # ------------------------------------------------------------- helpers
    @staticmethod
    def slug_for(iso_code: str, name: str) -> str:
        if iso_code in SLUG_OVERRIDES:
            return SLUG_OVERRIDES[iso_code]
        return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")

    @staticmethod
    def _parse_date(raw: str) -> Optional[str]:
        raw = (raw or "").strip()
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(raw, fmt).date().isoformat()
            except ValueError:
                continue
        return None

    @staticmethod
    def _find_ratings_table(soup: BeautifulSoup):
        """Locate the table by its headers, not its position.

        Position-based lookup breaks silently the moment another table is
        inserted above it, which would write nulls into the register rather
        than failing.
        """
        for table in soup.find_all("table"):
            head = table.find("tr")
            if not head:
                continue
            cells = [c.get_text(" ", strip=True).lower()
                     for c in head.find_all(["th", "td"])]
            if "agency" in cells and "rating" in cells:
                return table, {n: i for i, n in enumerate(cells)}
        return None, None

    def get_countries(self, conn) -> List[Dict[str, str]]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_code, name FROM countries ORDER BY name;")
            return [{"iso_code": r[0], "name": r[1]} for r in cur.fetchall()]

    # -------------------------------------------------------------- fetch
    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
        """Return (rating rows, raw payload) for one country.

        `mapping` carries {"slug", "name"} here rather than a
        source_indicator_mappings row - this source has no indicator mapping
        because a rating is a category, not a measured indicator.
        """
        url = f"{BASE_URL}/{mapping['slug']}/rating"
        resp = self.session.get(url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        if len(resp.text) < MIN_REAL_PAGE_BYTES:
            raise ValueError(
                f"{url} returned {len(resp.text)} bytes - that is the placeholder "
                f"page TradingEconomics serves for an unknown slug, not a country "
                f"page. Check SLUG_OVERRIDES for {country_code}."
            )

        soup = BeautifulSoup(resp.text, "lxml")
        table, index = self._find_ratings_table(soup)
        if table is None:
            # No table is a real state (Algeria, Zimbabwe are unrated), not a
            # parse failure. Record the page so the run stays auditable.
            return [], f"GET {url} -> 200, no ratings table (unrated or removed)"

        i_ag, i_rt = index["agency"], index["rating"]
        i_out, i_dt = index.get("outlook"), index.get("date")
        widest = max(i for i in (i_ag, i_rt, i_out, i_dt) if i is not None)

        rows: List[Dict[str, Any]] = []
        for tr in table.find_all("tr")[1:]:
            cells = [" ".join(td.get_text(" ", strip=True).split())
                     for td in tr.find_all(["td", "th"])]
            if len(cells) <= widest:
                continue
            agency, rating = cells[i_ag], cells[i_rt]
            if not agency or agency.lower() == "agency":
                continue
            if rating.strip().lower() in PLACEHOLDERS:
                continue          # no live rating from this agency
            as_of = self._parse_date(cells[i_dt]) if i_dt is not None else None
            if not as_of:
                continue          # an undated action cannot be ranked by SPEC §3
            outlook = cells[i_out] if i_out is not None else None
            if outlook and outlook.strip().lower() in PLACEHOLDERS:
                outlook = None
            rows.append({
                "agency": agency,
                "rating": rating,
                "outlook": outlook or None,
                "as_of_date": as_of,
            })

        return rows, f"GET {url} -> 200, {len(rows)} rating rows"

    # ---------------------------------------------------------------- sync
    def run_sync(self):
        """Ingest every country's ratings under one audited run.

        Overrides BaseIngestor.run_sync because that writes to
        quantitative_observations; ratings land in
        sovereign_rating_observations instead. Run auditing, raw payload
        capture and the FAILED-until-proven-SUCCESS pattern are unchanged.
        """
        conn = get_db_connection()
        # RUNNING while in flight - see BaseIngestor.run_sync for why.
        run_id = self.create_run(conn, "RUNNING", None)
        raw_responses: List[str] = []
        inserted = 0
        failures = 0
        parsed = 0

        try:
            countries = self.get_countries(conn)
            for i, country in enumerate(countries):
                if i:
                    time.sleep(REQUEST_DELAY)
                iso, name = country["iso_code"], country["name"]
                slug = self.slug_for(iso, name)
                try:
                    rows, raw = self.fetch_and_parse(
                        iso, {"slug": slug, "name": name})
                    raw_responses.append(f"{iso} ({name}): {raw}")

                    if rows:
                        parsed += 1
                        with conn.cursor() as cur:
                            for r in rows:
                                cur.execute(
                                    """
                                    INSERT INTO sovereign_rating_observations
                                    (country_code, agency, rating, outlook,
                                     as_of_date, source_code, ingestion_run_id)
                                    VALUES (?, ?, ?, ?, ?, ?, ?)
                                    ON CONFLICT (country_code, agency, as_of_date,
                                                 rating, ingestion_run_id)
                                    DO NOTHING;
                                    """,
                                    (iso, r["agency"], r["rating"], r["outlook"],
                                     r["as_of_date"], SOURCE_CODE, run_id),
                                )
                        conn.commit()
                        inserted += len(rows)
                except Exception as exc:
                    failures += 1
                    raw_responses.append(f"{iso} ({name}): ERROR {exc}")
                    print(f"Error fetching ratings for {iso} ({name}): {exc}")
                    traceback.print_exc()

            log = "\n".join(raw_responses) or "No responses retrieved."
            status, reason = ratings_run_status(
                len(countries), parsed, failures)
            if reason:
                log = reason + "\n\n" + log
                print(reason)
            self.update_run(conn, run_id, status, log)
            print(f"Run {run_id}: inserted {inserted} rating rows across "
                  f"{len(countries)} countries ({failures} failed).")

        except Exception as exc:
            print(f"Fatal error running sync for {self.source_code}: {exc}")
            traceback.print_exc()
            self.update_run(conn, run_id, "FAILED",
                            f"Traceback:\n{traceback.format_exc()}")
        finally:
            conn.close()


if __name__ == "__main__":
    TradingEconomicsRatingsIngestor().run_sync()

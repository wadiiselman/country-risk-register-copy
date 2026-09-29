"""
TheGlobalEconomy sovereign rating ingestor - the only source here that
carries FITCH.

Why it exists: TradingEconomics publishes S&P and Moody's only, and SPEC.md
§3 asks for the weakest of THREE agencies. A selection missing Fitch does not
merely understate risk, it invents staleness - Côte d'Ivoire, Namibia and
Tanzania each had a current Fitch action while the register called them
"Old". This source closes that gap: 38 of the 54 markets carry a table, 26 of
them with Fitch.

Like TradingEconomics it writes to sovereign_rating_observations, never to
quantitative_observations (whose value is REAL and cannot hold 'B-') and
never to the register itself - ingestion writes observations; only an
accepted review decision changes what the register asserts. Selection per
SPEC.md §3 happens at read time in backend/scoring/sovereign_selection.py.

Scraping permission, checked 2026-09-14: robots.txt is `Allow: /` with two
Disallow entries, `/test.html` and `/indi_menu.php`. Neither is used here -
the country pages are fetched directly and the disallowed indicator menu
(an iframe on every page) is never requested. Pages are server-rendered, use
is local and not redistributed. Same terms as the TradingEconomics
exception; it does not reopen scraping generally.

Four things this source does that cost a probe to find:

- **A bad slug returns HTTP 200 with an EMPTY body**, not a 404 and not a
  placeholder page. That is cleaner than TradingEconomics' 2KB placeholder:
  an empty response is a wrong URL, full stop, and is raised as one. A real
  page that simply has no table (Somalia, Eritrea) is a genuinely unrated
  sovereign and is recorded as such.
- **Dates are month precision** - "5/2026", no day. Stored as the FIRST of
  the month, which is the conservative reading: it never makes an action
  look more recent than it was.
- **The site uses its own country names**, including two the countries
  themselves have since changed (Cabo Verde is "Cape-Verde", Eswatini is
  "Swaziland"), and the two Congos are spelled out in full. Slugs preserve
  the site's capitalisation.
- **A fourth agency, Scope, appears for some markets** (South Africa, Egypt).
  SPEC.md §3 names S&P, Fitch and Moody's, so Scope is deliberately skipped:
  letting a fourth agency into a "weakest of three" rule would change the
  methodology silently.

Run:  python -m backend.ingestion.theglobaleconomy
"""
from __future__ import annotations

import re
import time
import traceback
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from backend.db import get_db_connection
from backend.ingestion.base import ratings_run_status, BaseIngestor

SOURCE_CODE = "THEGLOBALECONOMY"
BASE_URL = "https://www.theglobaleconomy.com"
# The site's own list of every country it rates - 160 of them. Read once per
# run so the scraper can tell "this source does not cover Somalia" (a fact)
# from "we asked the wrong URL" (a bug). It is also what makes the source
# scalable: a market added to the register matches itself against this index,
# and only a country the SITE spells differently needs an override below.
COUNTRY_INDEX_URL = f"{BASE_URL}/rankings/credit_rating/"
REQUEST_TIMEOUT = 30
REQUEST_DELAY = 1.0          # be polite; ~54 requests per run

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# URL path per country: site routing, not methodology, so it lives here and
# not in seed data. ONLY the five names the site spells differently are
# listed - every other market is matched against the site's own index, so a
# new country needs no code change. Each of these five would otherwise match
# nothing: the site keeps two pre-independence-era names and spells both
# Congos out in full.
SLUG_OVERRIDES = {
    "CIV": "Ivory-Coast",                            # not "Cote-dIvoire"
    "COD": "Democratic-Republic-of-the-Congo",       # register name "DR Congo"
    "COG": "Republic-of-the-Congo",                  # register name "Congo, Rep."
    "CPV": "Cape-Verde",                             # pre-2013 name
    "SWZ": "Swaziland",                              # pre-2018 name
}

# The register scores the weakest of these three (SPEC.md §3). The site's own
# labels on the left; Scope is absent on purpose - see the module docstring.
AGENCY_NAMES = {
    "standard & poor's": "S&P",
    "standard and poor's": "S&P",
    "s&p": "S&P",
    "fitch": "Fitch",
    "moody's": "Moody's",
    "moodys": "Moody's",
}

# Printed where an agency has no live rating: not rated, withdrawn, none.
PLACEHOLDERS = {"", "-", "--", "n/a", "na", "nr", "wr", "wd", "withdrawn"}


def normalize_name(name: str) -> str:
    """A country name reduced to letters and digits, accents folded.

    Used only to match the register's name against the site's own index, so
    "Cote d'Ivoire", "Côte d'Ivoire" and "cote divoire" all meet.
    """
    folded = unicodedata.normalize("NFKD", name)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", folded.lower())


def parse_country_index(html_text: str) -> Dict[str, str]:
    """{normalized country name: slug} from the site's ratings index."""
    slugs = set(re.findall(r'href="/([A-Za-z0-9\-]+)/credit_rating/"', html_text))
    return {normalize_name(s.replace("-", " ")): s for s in sorted(slugs)}


def slug_for(iso_code: str, name: str,
             index: Optional[Dict[str, str]] = None) -> Optional[str]:
    """The site's URL path for a market, or None if it does not cover it.

    Order matters: an explicit override wins, then the site's own index,
    then - only when the index could not be fetched - a slug derived from
    the country name. None means "this source has no page for this market",
    which is a fact about 16 of the register's 54 (Somalia and Eritrea have
    never been rated; Algeria and Zimbabwe are not listed), NOT an error.
    """
    if iso_code in SLUG_OVERRIDES:
        return SLUG_OVERRIDES[iso_code]
    if index:
        return index.get(normalize_name(name))
    folded = unicodedata.normalize("NFKD", name)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = folded.replace("'", "").replace("’", "")
    return re.sub(r"[^A-Za-z0-9]+", "-", folded).strip("-") or None


def parse_date(raw: str) -> Optional[str]:
    """"5/2026" -> "2026-05-01".

    Month precision is all the source gives. The first of the month is the
    conservative choice: it can only make an action look older than it was,
    never newer, so it cannot smuggle a stale rating past the eligibility
    floor in SPEC.md §3.
    """
    raw = (raw or "").strip()
    m = re.fullmatch(r"(\d{1,2})\s*/\s*(\d{4})", raw)
    if m:
        month, year = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            return f"{year:04d}-{month:02d}-01"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    return None


def find_ratings_table(soup: BeautifulSoup):
    """Locate the table by its headers, never by position.

    The page ships several tables; position-based lookup breaks silently the
    moment one is inserted above, which would write nulls rather than fail.
    `id="creditTable"` is the fast path, headers the fallback.
    """
    table = soup.find("table", id="creditTable")
    candidates = [table] if table else soup.find_all("table")
    for candidate in candidates:
        if candidate is None:
            continue
        head = candidate.find("tr")
        if not head:
            continue
        cells = [c.get_text(" ", strip=True).lower()
                 for c in head.find_all(["th", "td"])]
        if "agency" in cells and "rating" in cells:
            return candidate, {n: i for i, n in enumerate(cells)}
    return None, None


def parse_ratings_page(html_text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Every dated agency action on one country page.

    Returns (rows, skipped agency names). The full history is kept, not just
    the newest: it feeds the rating chart and the upgrade/downgrade
    classification in backend/scoring/rating_history.py. The newest per
    agency is picked at read time by v_latest_sovereign_ratings.

    An empty list is a real answer - Somalia and Eritrea have never been
    rated - and is distinct from a bad URL, which the caller detects from an
    empty response body.
    """
    soup = BeautifulSoup(html_text, "lxml")
    table, index = find_ratings_table(soup)
    if table is None:
        return [], []

    i_ag, i_rt = index["agency"], index["rating"]
    i_out, i_dt = index.get("outlook"), index.get("date")
    widest = max(i for i in (i_ag, i_rt, i_out, i_dt) if i is not None)

    rows: List[Dict[str, Any]] = []
    skipped: set = set()
    for tr in table.find_all("tr")[1:]:
        cells = [" ".join(td.get_text(" ", strip=True).split())
                 for td in tr.find_all(["td", "th"])]
        if len(cells) <= widest:
            continue
        agency_raw, rating = cells[i_ag], cells[i_rt]
        agency = AGENCY_NAMES.get(agency_raw.strip().lower())
        if agency is None:
            # Scope, or a name the site adds later. Never guessed at: an
            # unmapped agency inside a "weakest of three" rule would change
            # the methodology without anyone deciding to.
            if agency_raw.strip() and agency_raw.strip().lower() != "agency":
                skipped.add(agency_raw.strip())
            continue
        if rating.strip().lower() in PLACEHOLDERS:
            continue              # not rated / withdrawn, not a rating
        as_of = parse_date(cells[i_dt]) if i_dt is not None else None
        if not as_of:
            continue              # an undated action cannot be ranked by SPEC §3
        outlook = cells[i_out] if i_out is not None else None
        if outlook and outlook.strip().lower() in PLACEHOLDERS:
            outlook = None
        rows.append({
            "agency": agency,
            "rating": rating.strip(),
            "outlook": outlook or None,
            "as_of_date": as_of,
        })
    return rows, sorted(skipped)


class TheGlobalEconomyRatingsIngestor(BaseIngestor):
    """Sovereign agency ratings, all three agencies, with full history."""

    def __init__(self):
        super().__init__(SOURCE_CODE)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })

    # ------------------------------------------------------------- helpers
    def fetch_country_index(self) -> Dict[str, str]:
        """The site's own list of rated countries, or {} if unreachable.

        A failure here is not fatal: the run falls back to slugs derived
        from country names, which is how it worked before the index existed.
        """
        try:
            resp = self.session.get(COUNTRY_INDEX_URL, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            return parse_country_index(resp.text)
        except Exception as exc:
            print(f"Country index unavailable ({exc}); falling back to derived slugs.")
            return {}

    def get_countries(self, conn) -> List[Dict[str, str]]:
        with conn.cursor() as cur:
            cur.execute("SELECT iso_code, name FROM countries ORDER BY name;")
            return [{"iso_code": r[0], "name": r[1]} for r in cur.fetchall()]

    # -------------------------------------------------------------- fetch
    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        """Return (rating rows, raw payload summary) for one country.

        `mapping` carries {"slug", "name"}: this source has no indicator
        mapping because a rating is a category, not a measured indicator.

        Every dated action on the page is returned, not just the newest. The
        history is what the rating chart and the upgrade/downgrade
        classification in backend/scoring/rating_history.py read; the newest
        per agency is picked by v_latest_sovereign_ratings at read time.
        """
        url = f"{BASE_URL}/{mapping['slug']}/credit_rating/"
        resp = self.session.get(url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        if not resp.text.strip():
            raise ValueError(
                f"{url} returned an EMPTY body with HTTP 200 - that is what this "
                f"site serves for an unknown country path, not a country with no "
                f"ratings. Check SLUG_OVERRIDES for {country_code}."
            )

        rows, skipped = parse_ratings_page(resp.text)
        if not rows and not skipped:
            # A real state, not a parse failure: Somalia, Eritrea and South
            # Sudan have never been rated. Recorded so the run stays auditable.
            return [], f"GET {url} -> 200, no ratings table (unrated sovereign)"

        note = f"GET {url} -> 200, {len(rows)} rating rows"
        if skipped:
            note += f" (skipped non-SPEC agencies: {', '.join(skipped)})"
        return rows, note

    # ---------------------------------------------------------------- sync
    def run_sync(self):
        """Ingest every country's rating history under one audited run.

        Overrides BaseIngestor.run_sync because that writes to
        quantitative_observations. Run auditing, raw payload capture and the
        FAILED-until-proven-SUCCESS pattern are unchanged.
        """
        conn = get_db_connection()
        run_id = self.create_run(conn, "RUNNING", None)
        raw_responses: List[str] = []
        inserted = 0
        failures = 0
        parsed = 0

        try:
            countries = self.get_countries(conn)
            index = self.fetch_country_index()
            raw_responses.append(
                f"country index: {len(index)} countries listed by the source")
            not_covered = 0
            for i, country in enumerate(countries):
                iso, name = country["iso_code"], country["name"]
                slug = slug_for(iso, name, index)
                if slug is None:
                    # The source does not publish this market at all. A fact
                    # about the source, recorded as such - not a failure, or
                    # every run would end red for the 16 markets it lacks.
                    not_covered += 1
                    raw_responses.append(
                        f"{iso} ({name}): not covered by this source")
                    continue
                if i:
                    time.sleep(REQUEST_DELAY)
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
            attempted = len(countries) - not_covered
            status, reason = ratings_run_status(
                attempted, parsed, failures)
            if reason:
                log = reason + "\n\n" + log
                print(reason)
            self.update_run(conn, run_id, status, log)
            print(f"Run {run_id}: inserted {inserted} rating rows from {attempted} "
                  f"of {len(countries)} markets ({not_covered} not covered by this "
                  f"source, {failures} failed).")

        except Exception as exc:
            print(f"Fatal error running sync for {self.source_code}: {exc}")
            traceback.print_exc()
            self.update_run(conn, run_id, "FAILED",
                            f"Traceback:\n{traceback.format_exc()}")
        finally:
            conn.close()


if __name__ == "__main__":
    TheGlobalEconomyRatingsIngestor().run_sync()

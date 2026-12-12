"""
Wikipedia sovereign ratings - S&P, Moody's and Fitch, each action dated and
cited. Replaces TheGlobalEconomy as the register's only feed of FITCH and
MOODY'S (TradingEconomics carries S&P alone).

[user, 2026-12-12: "use B" - find another public source for Fitch - then,
on the recommendation, "ok go ahead".]

WHY THIS SOURCE
---------------
TheGlobalEconomy withdrew its rating pages (HTTP 410) in December 2026.
Fitch's own site is off limits (SPEC.md), countryeconomy.com disallows
AI crawlers by name in robots.txt, and worldgovernmentbonds.com serves ratings
only through a private JSON API. Wikipedia's "List of countries by credit
rating" is read through the MediaWiki API, which permits automated access,
and every row carries a date and a citation - for Fitch, to the agency's own
press release. On first comparison its Fitch table agreed with
TheGlobalEconomy's last values on 21 of 22 register markets, and the 22nd was
a NEWER action (Cameroon).

ANYONE CAN EDIT IT - so nothing is taken on trust
--------------------------------------------------
  * A row without a usable date is refused: SPEC section 3 ranks by date.
  * A rating that is not on the agency's scale (sovereign_rating_scale) is
    refused, never scored. Fitch is on S&P's scale.
  * A NEWER rating more than RATING_JUMP_REVIEW_NOTCHES (seed) away from the
    rating it would replace is HELD in sovereign_rating_held, not written to
    sovereign_rating_observations. Held rows cannot score: every reader of
    the observations table is unaffected by construction, rather than each
    having to remember a filter. The Sovereign tab shows them; the analyst
    confirms one with Edit (an override), which is how any rating change
    the register cannot verify is entered.
  * Each stored row keeps its citation URL, so the agency's announcement is
    one click from the rating.
  * Old rows are harmless: the newest DATED action per agency wins, so
    Wikipedia's lagging Moody's rows (some 2022-23) never displace a newer
    action already held.
  * If any of the three agency tables is missing, the run FAILS: a section
    renamed on the page must not quietly cost the register an agency.

The page is CC BY-SA 4.0; the source is credited on screen wherever these
ratings are described.

MATCHING
--------
Rows are matched by the ARTICLE each country cell links to
(/wiki/Republic_of_the_Congo), never by the text shown: the table shows
"Congo" for Brazzaville - where TradingEconomics' /congo/ is DR Congo - and
"DR Congo" or "Democratic Republic of the Congo" depending on the agency.

Run:  python -m backend.ingestion.wikipedia_ratings
"""
from __future__ import annotations

import datetime
import os
import re
import traceback
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup

from backend.db import get_db_connection
from backend.ingestion.base import BaseIngestor, ratings_run_status

SOURCE_CODE = "WIKIPEDIA"
API_URL = "https://en.wikipedia.org/w/api.php"
PAGE_TITLE = "List of countries by credit rating"
PAGE_URL = "https://en.wikipedia.org/wiki/List_of_countries_by_credit_rating"
REQUEST_TIMEOUT = 60

# Wikimedia's API policy asks for a descriptive User-Agent with a contact.
# The contact is read from the environment (never typed here); without it
# the agent still names the tool.
_CONTACT = os.environ.get("WIKIMEDIA_CONTACT", "").strip()
USER_AGENT = ("AfricInvestCountryRiskRegister/1.0 (internal research tool"
              + (f"; {_CONTACT}" if _CONTACT else "") + ") python-requests")

# Section heading -> the agency name the register uses. Only the three SPEC
# section 3 names; DBRS, Scope, JCR and the rest are skipped on purpose,
# exactly as TheGlobalEconomy's Scope was.
AGENCY_HEADINGS = {
    "standard & poor's": "S&P",
    "s&p global ratings": "S&P",
    "s&p": "S&P",
    "fitch": "Fitch",
    "fitch ratings": "Fitch",
    "moody's": "Moody's",
    "moody's investors service": "Moody's",
    "moody's ratings": "Moody's",
}
AGENCIES = ("S&P", "Fitch", "Moody's")

# Register market -> the Wikipedia ARTICLE its row links to, where the two
# names differ. Site naming, not methodology - so here, like the scrapers'
# SLUG_OVERRIDES. Every other market matches its own register name.
ARTICLE_ALIASES = {
    "CIV": ("Ivory Coast",),
    "COD": ("Democratic Republic of the Congo",),
    "COG": ("Republic of the Congo",),
    "CPV": ("Cape Verde",),
    "GMB": ("The Gambia",),
    "STP": ("São Tomé and Príncipe",),
    "SWZ": ("Eswatini",),
}

PLACEHOLDERS = {"", "-", "--", "—", "–", "n/a", "na", "nr", "wr",
                "withdrawn", "not rated"}


# ------------------------------------------------------------ pure parsing
def norm(text: str) -> str:
    """A name reduced to letters and digits, accents folded."""
    folded = unicodedata.normalize("NFKD", text or "")
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", folded.lower())


def article_key(href: Optional[str]) -> Optional[str]:
    """'/wiki/S%C3%A3o_Tom%C3%A9_and_Pr%C3%ADncipe' -> 'saotomeandprincipe'."""
    if not href or not href.startswith("/wiki/"):
        return None
    title = unquote(href[len("/wiki/"):]).split("#")[0].replace("_", " ")
    return norm(title) or None


def keys_for(iso: str, name: str) -> List[str]:
    """Every article key a register market may appear under."""
    return [norm(a) for a in ARTICLE_ALIASES.get(iso, ())] + [norm(name)]


def normalize_rating(raw: str) -> Optional[str]:
    """'B−' -> 'B-'; footnote markers and stray marks dropped; placeholders -> None."""
    txt = (raw or "").replace("−", "-").replace("–", "-")
    txt = re.sub(r"\[[^\]]*\]", "", txt)          # [a], [12]
    txt = txt.replace("*", "").strip()
    if txt.lower() in PLACEHOLDERS:
        return None
    return txt or None


def parse_date(raw: str) -> Optional[str]:
    """'27 March 2026' -> '2026-03-27'. Month-only -> the FIRST of the month,
    which can only make an action look older, never newer. Anything else None."""
    txt = re.sub(r"\[[^\]]*\]", "", raw or "").strip()
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(txt, fmt).date().isoformat()
        except ValueError:
            pass
    for fmt in ("%B %Y", "%b %Y"):
        try:
            return datetime.datetime.strptime(txt, fmt).date().replace(day=1).isoformat()
        except ValueError:
            pass
    return None


def _cell_text(td) -> str:
    return " ".join(td.get_text(" ", strip=True).split())


def _citation_url(soup: BeautifulSoup, td) -> Optional[str]:
    """The first external link of the reference the row's Ref. cell points to."""
    if td is None:
        return None
    for a in td.find_all("a", href=True):
        if not a["href"].startswith("#cite_note"):
            continue
        li = soup.find("li", id=a["href"][1:])
        ext = li.find("a", class_="external", href=True) if li else None
        if ext:
            return ext["href"]
    return None


def parse_page(html: str) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """(rows, agencies found, refused) from the page's agency tables.

    A table is an agency table when its header row names Rating and Date and
    the heading above it names one of the three agencies. Found by headers
    and heading, never by position.
    """
    soup = BeautifulSoup(html, "lxml")
    rows: List[Dict[str, Any]] = []
    found: List[str] = []
    refused: List[str] = []
    for table in soup.find_all("table", class_="wikitable"):
        heading = table.find_previous(["h2", "h3"])
        agency = AGENCY_HEADINGS.get(
            (heading.get_text(" ", strip=True) if heading else "").strip().lower())
        trs = table.find_all("tr")
        if agency is None or not trs:
            continue
        heads = [_cell_text(c).lower() for c in trs[0].find_all(["th", "td"])]
        idx = {h: i for i, h in enumerate(heads)}
        if "rating" not in idx or "date" not in idx:
            continue
        i_rt, i_dt = idx["rating"], idx["date"]
        i_out = idx.get("outlook")
        i_ref = next((i for h, i in idx.items() if h.startswith("ref")), None)
        if agency not in found:
            found.append(agency)
        for tr in trs[1:]:
            cells = tr.find_all(["td", "th"])
            if len(cells) <= max(i_rt, i_dt):
                continue
            link = cells[0].find("a", href=True)
            key = article_key(link["href"]) if link else None
            name = _cell_text(cells[0])
            if key is None:
                continue
            rating = normalize_rating(_cell_text(cells[i_rt]))
            if rating is None:
                continue                         # not rated / withdrawn
            as_of = parse_date(_cell_text(cells[i_dt]))
            if as_of is None:
                refused.append(f"{agency} {name}: undated ({_cell_text(cells[i_dt])!r})")
                continue
            outlook = _cell_text(cells[i_out]) if i_out is not None and len(cells) > i_out else ""
            outlook = None if outlook.strip().lower() in PLACEHOLDERS else outlook
            rows.append({
                "article": key, "name": name, "agency": agency,
                "rating": rating, "outlook": outlook, "as_of_date": as_of,
                "source_url": _citation_url(soup, cells[i_ref] if i_ref is not None
                                            and len(cells) > i_ref else None),
            })
    return rows, found, refused


def scale_of(agency: str) -> str:
    """Fitch publishes on S&P's notation; the scale table carries two."""
    return "Moody's" if agency == "Moody's" else "S&P"


def review(candidate: Dict[str, Any], previous: Optional[Dict[str, Any]],
           notch_of: Dict[Tuple[str, str], int], max_jump: float) -> Tuple[str, Optional[str]]:
    """('accept' | 'refuse' | 'hold', reason) for one candidate rating.

    `previous` is the newest rating the register holds for the same market
    and agency (any source), or None. Only a candidate NEWER than it can
    change what scores, so only such a candidate is held for a jump.
    """
    scale = scale_of(candidate["agency"])
    notch = notch_of.get((scale, candidate["rating"]))
    if notch is None:
        return "refuse", (f"{candidate['rating']!r} is not on the {scale} scale")
    if previous is None or candidate["as_of_date"] <= previous["as_of_date"]:
        return "accept", None
    prev_notch = notch_of.get((scale_of(previous["agency"]), previous["rating"]))
    if prev_notch is None:
        return "accept", None
    jump = abs(notch - prev_notch)
    if jump > max_jump:
        return "hold", (f"{jump} notches from {previous['rating']} "
                        f"({previous['as_of_date']}) - more than the "
                        f"{int(max_jump)} a single action usually moves")
    return "accept", None


# ---------------------------------------------------------------- ingestor
class WikipediaRatingsIngestor(BaseIngestor):
    """S&P, Moody's and Fitch from one Wikipedia page, guarded."""

    def __init__(self):
        super().__init__(SOURCE_CODE)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def fetch_page(self) -> Tuple[str, Any]:
        resp = self.session.get(API_URL, timeout=REQUEST_TIMEOUT, params={
            "action": "parse", "page": PAGE_TITLE, "prop": "text|revid",
            "formatversion": "2", "format": "json", "redirects": "1"})
        resp.raise_for_status()
        body = resp.json()
        if "error" in body:
            raise ValueError(f"MediaWiki API error: {body['error']}")
        return body["parse"]["text"], body["parse"].get("revid")

    def fetch_and_parse(self, country_code, mapping):     # pragma: no cover
        raise NotImplementedError("one page serves every market; see run_sync")

    def run_sync(self):
        conn = get_db_connection()
        run_id = self.create_run(conn, "RUNNING", None)
        log: List[str] = []
        try:
            countries = [{"iso": r[0], "name": r[1]} for r in conn.execute(
                "SELECT iso_code, name FROM countries ORDER BY name;").fetchall()]
            notch_of = {(r[0], r[1]): r[2] for r in conn.execute(
                "SELECT agency_scale, rating, notch FROM sovereign_rating_scale;")}
            max_jump = conn.execute(
                "SELECT value FROM methodology_parameters "
                "WHERE name = 'RATING_JUMP_REVIEW_NOTCHES' "
                "ORDER BY methodology_version DESC LIMIT 1;").fetchone()
            if max_jump is None:
                raise ValueError("RATING_JUMP_REVIEW_NOTCHES is not seeded")
            max_jump = max_jump[0]
            previous = {(r[0], r[1]): {"agency": r[1], "rating": r[2], "as_of_date": r[3]}
                        for r in conn.execute(
                            "SELECT country_code, agency, rating, as_of_date "
                            "FROM v_latest_sovereign_ratings;")}

            html, revid = self.fetch_page()
            rows, found, refused = parse_page(html)
            log.append(f"GET {API_URL} page={PAGE_TITLE!r} revid={revid} -> "
                       f"{len(rows)} dated rows; agency tables: {', '.join(found)}")
            missing = [a for a in AGENCIES if a not in found]

            by_key: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                by_key.setdefault(r["article"], []).append(r)

            parsed = inserted = held = 0
            for c in countries:
                mine = [r for k in keys_for(c["iso"], c["name"])
                        for r in by_key.get(k, [])]
                if not mine:
                    log.append(f"{c['iso']} ({c['name']}): not on the page")
                    continue
                parsed += 1
                for r in mine:
                    verdict, why = review(r, previous.get((c["iso"], r["agency"])),
                                          notch_of, max_jump)
                    if verdict == "refuse":
                        refused.append(f"{c['iso']} {r['agency']}: {why}")
                        continue
                    if verdict == "hold":
                        prev = previous[(c["iso"], r["agency"])]
                        conn.execute(
                            """INSERT INTO sovereign_rating_held
                               (country_code, agency, rating, outlook, as_of_date,
                                previous_rating, previous_as_of_date, reason,
                                source_url, source_code, ingestion_run_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                               ON CONFLICT (country_code, agency, as_of_date, rating,
                                            ingestion_run_id) DO NOTHING;""",
                            (c["iso"], r["agency"], r["rating"], r["outlook"],
                             r["as_of_date"], prev["rating"], prev["as_of_date"], why,
                             r["source_url"], SOURCE_CODE, run_id))
                        held += 1
                        log.append(f"{c['iso']} {r['agency']} {r['rating']} "
                                   f"({r['as_of_date']}): HELD - {why}")
                        continue
                    conn.execute(
                        """INSERT INTO sovereign_rating_observations
                           (country_code, agency, rating, outlook, as_of_date,
                            source_code, ingestion_run_id, source_url)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT (country_code, agency, as_of_date, rating,
                                        ingestion_run_id) DO NOTHING;""",
                        (c["iso"], r["agency"], r["rating"], r["outlook"],
                         r["as_of_date"], SOURCE_CODE, run_id, r["source_url"]))
                    inserted += 1
                    log.append(f"{c['iso']} {r['agency']} {r['rating']} "
                               f"({r['as_of_date']}) {r['source_url'] or 'no citation'}")
            conn.commit()

            for line in refused:
                log.append(f"REFUSED {line}")
            status, reason = ratings_run_status(len(countries), parsed, 0)
            if status == "SUCCESS" and missing:
                status, reason = "FAILED", (
                    f"no table found for {', '.join(missing)} - the page's sections "
                    f"have most likely been renamed. What WAS read was written; "
                    f"the previous observations for {', '.join(missing)} stand.")
            text = "\n".join(log)
            if reason:
                text = reason + "\n\n" + text
                print(reason)
            self.update_run(conn, run_id, status, text)
            print(f"Run {run_id} ({status}): {inserted} ratings written, {held} held "
                  f"for review, {len(refused)} refused, {parsed} of {len(countries)} "
                  f"markets on the page (revision {revid}).")
        except Exception as exc:
            print(f"Fatal error running sync for {self.source_code}: {exc}")
            traceback.print_exc()
            self.update_run(conn, run_id, "FAILED",
                            f"Traceback:\n{traceback.format_exc()}")
        finally:
            conn.close()


if __name__ == "__main__":
    WikipediaRatingsIngestor().run_sync()

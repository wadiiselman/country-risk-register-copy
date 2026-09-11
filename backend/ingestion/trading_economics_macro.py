"""
TradingEconomics reserves and imports, scraped. DISPLAY ONLY.

Feeds RESERVES_FX_REPORTED and IMPORTS_GOODS_REPORTED - "as reported"
indicators kept in each market's own currency, scale and period. Converting
them to US$ millions per month happens at read time, in
backend/scoring/te_cover.py, where every step is shown. Nothing here is
scored and nothing here writes to the register.

HOW IT READS THE SITE
---------------------
Two requests per indicator for the whole register, then one per market:

  1. the all-countries LIST page (country-list/imports) gives every
     market's latest and previous value, reference period and unit in one
     request;
  2. each market's own indicator page gives the one thing the list does
     not: FREQUENCY. It cannot be inferred - Nigeria's latest is dated
     "Mar/26" and looks quarterly, and the page says Monthly. Frequency
     decides the previous period's date and whether a figure is divided by
     three, so it is read, never guessed.

THREE THINGS FOUND IN THE LIVE PAGES, ALL HANDLED
-------------------------------------------------
  * THE PLACEHOLDER IS LARGE. An unknown country's indicator page is now
    ~100 KB with no tables, titled "20 Million Indicators for 196
    Countries". A size check cannot tell it from a real page; the
    indicator's own summary table (Actual / Previous / Unit / Frequency)
    can, and its absence raises NotAnIndicatorPage. (The /rating pages still
    serve a 2 KB "PAGE NOT FOUND", so the ratings scraper's size guard
    still holds there.)
  * SLUGS DIFFER BY PAGE TYPE. The list links Cote d'Ivoire as
    /cote-d-ivoire/...; the ratings pages use ivory-coast. DR Congo is
    listed under the NAME "Congo". So rows are matched by the link's slug,
    against every slug a market is known by - never by name.
  * VALUES ARE STORED AS PUBLISHED, sign included. Guinea-Bissau's imports
    are -288 (a debit convention); the calculation refuses them, the
    scraper does not rewrite them.

Run:  python -m backend.ingestion.trading_economics_macro
"""
from __future__ import annotations

import calendar
import datetime
import json
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from backend.ingestion.base import BaseIngestor
from backend.ingestion.trading_economics import (
    BASE_URL,
    REQUEST_DELAY,
    REQUEST_TIMEOUT,
    SLUG_OVERRIDES,
    USER_AGENT,
)

SOURCE_CODE = "TRADING_ECONOMICS_MACRO"

# Slugs the LIST pages use that differ from the ratings pages' slugs.
# Site routing, not methodology - so here, like SLUG_OVERRIDES.
LIST_SLUG_ALIASES: Dict[str, Tuple[str, ...]] = {
    "CIV": ("cote-d-ivoire",),
}

# Transient failures worth retrying; a 404 or a placeholder is not.
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3

_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_MONTHS_IN = {"monthly": 1, "quarterly": 3, "yearly": 12, "annual": 12}


class NotAnIndicatorPage(ValueError):
    """The page is not the indicator page asked for (placeholder, redesign)."""


# ------------------------------------------------------------ pure parsing
def parse_number(raw: Any) -> Optional[float]:
    """'4,736,895.02' -> 4736895.02; '-288' -> -288.0; anything else -> None."""
    if not isinstance(raw, str):
        return None
    txt = raw.strip().replace(",", "")
    if not re.fullmatch(r"-?\d+(\.\d+)?", txt):
        return None
    return float(txt)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def build_slug_map(markets: Iterable[Tuple[str, str]]) -> Dict[str, str]:
    """{slug: iso} over every slug each market is known by.

    Explicit slugs (the ratings scraper's overrides, the list-page aliases)
    are claimed FIRST and are authoritative: they exist precisely because
    the name-derived slug is wrong on this site. A name-derived slug that
    collides with one already claimed for a DIFFERENT market is skipped -
    a register naming Congo-Brazzaville "Congo" must not capture the
    "congo" page, which is DR Congo's.
    """
    markets = list(markets)
    out: Dict[str, str] = {}
    for iso, _ in markets:
        for slug in ((SLUG_OVERRIDES[iso],) if iso in SLUG_OVERRIDES else ()) \
                + LIST_SLUG_ALIASES.get(iso, ()):
            out[slug] = iso
    for iso, name in markets:
        slug = _slugify(name)
        if slug and slug not in out:
            out[slug] = iso
    return out


def parse_list_page(html: str) -> Dict[str, Dict[str, Any]]:
    """The all-countries list -> {slug: {name, last, previous, reference, unit}}.

    The data table is found by shape - the table with the most rows whose
    first cell links to a country page - not by position, so a banner table
    added above it cannot shift what is read.
    """
    soup = BeautifulSoup(html, "lxml")
    best = None
    for table in soup.find_all("table"):
        rows = [tr for tr in table.find_all("tr")
                if len(tr.find_all("td")) >= 5 and tr.find("a", href=True)]
        if best is None or len(rows) > len(best):
            best = rows
    if not best or len(best) < 10:
        raise NotAnIndicatorPage("no country-list table on the page")

    out: Dict[str, Dict[str, Any]] = {}
    for tr in best:
        tds = tr.find_all("td")
        link = tds[0].find("a", href=True) or tr.find("a", href=True)
        slug = link["href"].strip("/").split("/")[0].lower()
        last = parse_number(tds[1].get_text(" ", strip=True))
        if not slug or last is None:
            continue
        out[slug] = {
            "name": tds[0].get_text(" ", strip=True),
            "last": last,
            "previous": parse_number(tds[2].get_text(" ", strip=True)),
            "reference": tds[3].get_text(" ", strip=True),
            "unit": tds[4].get_text(" ", strip=True),
        }
    return out


def parse_summary(html: str) -> Dict[str, Any]:
    """An indicator page's summary row -> {actual, previous, unit, frequency}.

    Found by its headers. Its absence is the placeholder test: an unknown
    country's page is ~100 KB and table-free, so size proves nothing and the
    table proves everything.
    """
    soup = BeautifulSoup(html, "lxml")
    for table in soup.find_all("table"):
        heads = [th.get_text(" ", strip=True) for th in table.find_all("th")]
        if not {"Actual", "Unit", "Frequency"} <= set(heads):
            continue
        idx = {h: i for i, h in enumerate(heads) if h}
        for tr in table.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cells) > idx["Frequency"]:
                return {
                    "actual": parse_number(cells[idx["Actual"]]),
                    "previous": (parse_number(cells[idx["Previous"]])
                                 if "Previous" in idx else None),
                    "unit": cells[idx["Unit"]],
                    "frequency": cells[idx["Frequency"]],
                }
    raise NotAnIndicatorPage("no indicator summary table on the page")


def _month_end(year: int, month: int) -> str:
    return datetime.date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def period_end(reference: Any) -> Optional[str]:
    """'Aug/26' -> '2026-08-31'. Leap-year correct; anything else -> None.

    The list's reference is the period's END month for every frequency - a
    quarter reads "Mar/26" - so this alone dates the latest value. The
    PREVIOUS value needs the frequency too; see previous_period_end.
    """
    if not isinstance(reference, str):
        return None
    m = re.fullmatch(r"\s*([A-Za-z]{3})/(\d{2})\s*", reference)
    if not m or m.group(1).lower() not in _MONTHS:
        return None
    return _month_end(2000 + int(m.group(2)), _MONTHS[m.group(1).lower()])


def previous_period_end(end: str, frequency: Any) -> Optional[str]:
    """The period before the one ending at `end`: a month, a quarter or a year back."""
    months = _MONTHS_IN.get(str(frequency or "").strip().lower())
    try:
        d = datetime.date.fromisoformat(str(end)[:10])
    except ValueError:
        return None
    if months is None:
        return None
    y, m = d.year, d.month - months
    while m <= 0:
        m += 12
        y -= 1
    return _month_end(y, m)


# ---------------------------------------------------------------- ingestor
class TradingEconomicsMacroIngestor(BaseIngestor):
    """Reserves and imports as reported, into quantitative_observations."""

    def __init__(self):
        super().__init__(SOURCE_CODE)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT,
                                     "Accept-Language": "en-US,en;q=0.9"})
        self._lists: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._slugs: Optional[Dict[str, str]] = None
        self._first_request = True
        # Per mapping: iso -> outcome, printed as a coverage report at the end.
        self.outcomes: Dict[str, Dict[str, str]] = {}

    def _get(self, path: str) -> str:
        """GET with politeness delay and a bounded retry on transient errors."""
        url = f"{BASE_URL}/{path.lstrip('/')}"
        last_exc: Optional[Exception] = None
        for attempt in range(MAX_ATTEMPTS):
            if not self._first_request:
                time.sleep(REQUEST_DELAY)
            self._first_request = False
            try:
                resp = self.session.get(url, timeout=REQUEST_TIMEOUT)
                if resp.status_code in RETRY_STATUSES:
                    last_exc = requests.HTTPError(f"HTTP {resp.status_code} for {url}")
                    time.sleep(2 ** attempt)
                    continue
                resp.raise_for_status()
                return resp.text
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_exc = exc
                time.sleep(2 ** attempt)
        raise last_exc or RuntimeError(f"GET {url} failed")

    def _slug_map(self, conn=None) -> Dict[str, str]:
        if self._slugs is None:
            from backend.db import get_db_connection
            c = conn or get_db_connection()
            try:
                with c.cursor() as cur:
                    cur.execute("SELECT iso_code, name FROM countries;")
                    self._slugs = build_slug_map(cur.fetchall())
            finally:
                if conn is None:
                    c.close()
        return self._slugs

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        params = mapping.get("source_params") or "{}"
        params = json.loads(params) if isinstance(params, str) else params
        outcomes = self.outcomes.setdefault(mapping["indicator_code"], {})

        if mapping["id"] not in self._lists:
            self._lists[mapping["id"]] = parse_list_page(self._get(params["ListPath"]))
        listing = self._lists[mapping["id"]]

        slugs = [s for s, iso in self._slug_map().items()
                 if iso == country_code and s in listing]
        if not slugs:
            outcomes[country_code] = "not listed"
            return [], f"{country_code}: not on {params['ListPath']}"
        slug = slugs[0]
        row = listing[slug]

        summary = parse_summary(self._get(f"{slug}/{params['IndicatorPath']}"))
        unit, freq = summary["unit"], summary["frequency"]
        # The list and the page must agree on the unit. If they do not, one
        # of them changed shape and neither can be trusted blind.
        if unit.strip().lower() != row["unit"].strip().lower():
            outcomes[country_code] = f"unit mismatch ({row['unit']} vs {unit})"
            return [], (f"{country_code}: list says {row['unit']!r}, page says "
                        f"{unit!r} - refused")

        as_of = period_end(row["reference"])
        if as_of is None:
            outcomes[country_code] = f"unreadable period {row['reference']!r}"
            return [], f"{country_code}: unreadable reference {row['reference']!r}"

        vintage = f"scraped {datetime.date.today().isoformat()}"
        obs = [{"as_of_date": as_of, "value": row["last"], "unit": unit,
                "frequency": freq, "source_vintage": vintage}]
        prev_date = previous_period_end(as_of, freq)
        if row["previous"] is not None and prev_date:
            obs.append({"as_of_date": prev_date, "value": row["previous"],
                        "unit": unit, "frequency": freq, "source_vintage": vintage})

        outcomes[country_code] = f"ok {row['reference']} {freq} {unit}"
        return obs, (f"{country_code} via /{slug}: {row['last']:,} {unit} "
                     f"{freq} as of {as_of}; previous {row['previous']}")

    def run_sync(self):
        super().run_sync()
        # A coverage report, because "SUCCESS" alone does not say which
        # markets were read. Every register market appears in one bucket.
        for indicator, results in self.outcomes.items():
            ok = sorted(i for i, o in results.items() if o.startswith("ok"))
            missing = sorted(i for i, o in results.items() if o == "not listed")
            other = {i: o for i, o in results.items()
                     if not o.startswith("ok") and o != "not listed"}
            print(f"\n{indicator}: {len(ok)} read, {len(missing)} not listed, "
                  f"{len(other)} refused")
            if missing:
                print("   not listed:", ", ".join(missing))
            for iso, why in sorted(other.items()):
                print(f"   refused {iso}: {why}")


if __name__ == "__main__":
    TradingEconomicsMacroIngestor().run_sync()

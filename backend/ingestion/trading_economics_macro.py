"""
TradingEconomics reserves and imports, scraped. DISPLAY ONLY.

Feeds RESERVES_FX_REPORTED and IMPORTS_GOODS_REPORTED - "as reported"
indicators kept in each market's own currency, scale and period. Converting
them to US$ millions per month happens at read time, in
backend/scoring/te_cover.py, where every step is shown. Nothing here is
scored and nothing here writes to the register.

HOW IT READS THE SITE
---------------------
One request per market per indicator: the market's own indicator page
(<slug>/imports, <slug>/foreign-exchange-reserves). It carries two tables:

  1. "Related" - Last / Previous / Unit / Reference, one row per related
     indicator. The row named by the mapping's `RelatedName` (seed data) is
     this indicator's latest and previous value and its reference period;
  2. the summary - Actual / Previous / ... / Unit / Frequency. FREQUENCY is
     the one thing that cannot be inferred: Nigeria's latest is dated
     "Mar/26" and looks quarterly, and the page says Monthly. Frequency
     decides the previous period's date and whether a figure is divided by
     three, so it is read, never guessed.

The two tables must agree on the latest value and the unit. If they do not,
one of them changed shape and neither can be trusted blind.

UNTIL 2026-12-12 the values came from the all-countries LIST pages
(country-list/imports), all markets in one request. TradingEconomics rebuilt
its site: those pages now ship no table in the HTML, and answer a browser
engine with 403 "Access denied". That is a bot block and is deliberately not
worked around. The per-country pages are still server-rendered and carry
everything the list did, so they are what is read now.

THINGS FOUND IN THE LIVE PAGES, ALL HANDLED
-------------------------------------------
  * THE PLACEHOLDER IS LARGE. An unknown country's indicator page is 100 KB
    or more with no tables, titled "20 Million Indicators for 196
    Countries". A size check cannot tell it from a real page; the
    indicator's own tables can, and their absence raises
    NotAnIndicatorPage, recorded as "not covered". A layout change would
    look the same for EVERY market - which observation_run_status turns
    into a FAILED run rather than a quiet success.
  * SLUGS DIFFER BY PAGE TYPE. Cote d'Ivoire's indicator pages are
    /cote-d-ivoire/...; its ratings page is ivory-coast. DR Congo is
    /congo/. A market with an explicit slug is asked ONLY under that slug,
    so a Congo-Brazzaville named "Congo" can never read DR Congo's page.
  * THE REFERENCE FORMAT CHANGED with the redesign: "Oct 2026", formerly
    "Oct/26". Both are read.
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
from typing import Any, Dict, List, Optional, Tuple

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

# Slugs the INDICATOR pages use that differ from the ratings pages' slugs.
# Site routing, not methodology - so here, like SLUG_OVERRIDES. Tried before
# the ratings slug.
PAGE_SLUG_ALIASES: Dict[str, Tuple[str, ...]] = {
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


def candidate_slugs(iso: str, name: str) -> List[str]:
    """The URL slugs to try for one market, in order.

    A market with an explicit slug (a page alias, or the ratings scraper's
    override) is asked under those ONLY: they exist because the name-derived
    slug is wrong on this site, and falling back to it is how a register
    naming Congo-Brazzaville "Congo" would read DR Congo's /congo/ page.
    """
    explicit = list(PAGE_SLUG_ALIASES.get(iso, ()))
    if iso in SLUG_OVERRIDES and SLUG_OVERRIDES[iso] not in explicit:
        explicit.append(SLUG_OVERRIDES[iso])
    if explicit:
        return explicit
    slug = _slugify(name)
    return [slug] if slug else []


def _cells(tr) -> List[str]:
    return [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]


def parse_related(html: str, related_name: str) -> Dict[str, Any]:
    """The "Related" table's row for this indicator -> {last, previous, unit, reference}.

    Found by the table's headers and the row's NAME, never by position: the
    table lists the indicator beside its neighbours (Exports, Balance of
    Trade) and their order is the site's to change.
    """
    soup = BeautifulSoup(html, "lxml")
    for table in soup.find_all("table"):
        trs = table.find_all("tr")
        if not trs:
            continue
        heads = _cells(trs[0])
        if not {"Last", "Unit", "Reference"} <= set(heads):
            continue
        idx = {h: i for i, h in enumerate(heads) if h}
        for tr in trs[1:]:
            cells = _cells(tr)
            if len(cells) <= max(idx.values()):
                continue
            if cells[0].strip().lower() != related_name.strip().lower():
                continue
            return {
                "last": parse_number(cells[idx["Last"]]),
                "previous": (parse_number(cells[idx["Previous"]])
                             if "Previous" in idx else None),
                "unit": cells[idx["Unit"]],
                "reference": cells[idx["Reference"]],
            }
    raise NotAnIndicatorPage(f"no {related_name!r} row in a Related table")


def parse_summary(html: str) -> Dict[str, Any]:
    """An indicator page's summary row -> {actual, previous, unit, frequency}.

    Found by its headers. Its absence is the placeholder test: an unknown
    country's page is large and table-free, so size proves nothing and the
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


def parse_indicator_page(html: str, related_name: str) -> Dict[str, Any]:
    """Both tables, cross-checked -> {last, previous, unit, reference, frequency}.

    The summary and the Related row describe the same figure. If they
    disagree on the value or the unit, the page has changed shape and the
    row is refused rather than half-trusted.
    """
    summary = parse_summary(html)
    related = parse_related(html, related_name)
    if related["unit"].strip().lower() != summary["unit"].strip().lower():
        raise NotAnIndicatorPage(
            f"unit mismatch: Related says {related['unit']!r}, summary says "
            f"{summary['unit']!r}")
    if related["last"] is None or related["last"] != summary["actual"]:
        raise NotAnIndicatorPage(
            f"value mismatch: Related says {related['last']}, summary says "
            f"{summary['actual']}")
    return {**related, "frequency": summary["frequency"]}


def _month_end(year: int, month: int) -> str:
    return datetime.date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def period_end(reference: Any) -> Optional[str]:
    """'Oct 2026' or 'Aug/26' -> the month's last day. Leap-year correct.

    The reference is the period's END month for every frequency - a quarter
    reads "Mar 2026" - so this alone dates the latest value. The PREVIOUS
    value needs the frequency too; see previous_period_end. "Oct 2026" is
    the format since the 2026-12 redesign, "Aug/26" the one before it.
    """
    if not isinstance(reference, str):
        return None
    m = re.fullmatch(r"\s*([A-Za-z]{3})\s+(\d{4})\s*", reference)
    if m:
        year = int(m.group(2))
    else:
        m = re.fullmatch(r"\s*([A-Za-z]{3})/(\d{2})\s*", reference)
        if not m:
            return None
        year = 2000 + int(m.group(2))
    if m.group(1).lower() not in _MONTHS:
        return None
    return _month_end(year, _MONTHS[m.group(1).lower()])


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
        self._names: Optional[Dict[str, str]] = None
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

    def _name(self, iso: str) -> str:
        if self._names is None:
            from backend.db import get_db_connection
            c = get_db_connection()
            try:
                with c.cursor() as cur:
                    cur.execute("SELECT iso_code, name FROM countries;")
                    self._names = dict(cur.fetchall())
            finally:
                c.close()
        return self._names.get(iso, iso)

    def fetch_and_parse(self, country_code: str,
                        mapping: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
        params = mapping.get("source_params") or "{}"
        params = json.loads(params) if isinstance(params, str) else params
        outcomes = self.outcomes.setdefault(mapping["indicator_code"], {})
        path, related_name = params["IndicatorPath"], params["RelatedName"]

        page, slug, why = None, None, "no slug"
        for candidate in candidate_slugs(country_code, self._name(country_code)):
            try:
                page = parse_indicator_page(
                    self._get(f"{candidate}/{path}"), related_name)
                slug = candidate
                break
            except NotAnIndicatorPage as exc:
                why = str(exc)
        if page is None:
            # The placeholder: this source does not publish the market. A
            # fact, not an error - unless it happens for EVERY market, which
            # observation_run_status reports as a FAILED run.
            outcomes[country_code] = "not covered"
            return [], f"{country_code}: no {path} page ({why})"

        unit, freq = page["unit"], page["frequency"]
        as_of = period_end(page["reference"])
        if as_of is None:
            outcomes[country_code] = f"unreadable period {page['reference']!r}"
            return [], f"{country_code}: unreadable reference {page['reference']!r}"

        vintage = f"scraped {datetime.date.today().isoformat()}"
        obs = [{"as_of_date": as_of, "value": page["last"], "unit": unit,
                "frequency": freq, "source_vintage": vintage}]
        prev_date = previous_period_end(as_of, freq)
        if page["previous"] is not None and prev_date:
            obs.append({"as_of_date": prev_date, "value": page["previous"],
                        "unit": unit, "frequency": freq, "source_vintage": vintage})

        outcomes[country_code] = f"ok {page['reference']} {freq} {unit}"
        return obs, (f"{country_code} via /{slug}/{path}: {page['last']:,} {unit} "
                     f"{freq} as of {as_of}; previous {page['previous']}")

    def run_sync(self):
        super().run_sync()
        # A coverage report, because "SUCCESS" alone does not say which
        # markets were read. Every register market appears in one bucket.
        for indicator, results in self.outcomes.items():
            ok = sorted(i for i, o in results.items() if o.startswith("ok"))
            missing = sorted(i for i, o in results.items() if o == "not covered")
            other = {i: o for i, o in results.items()
                     if not o.startswith("ok") and o != "not covered"}
            print(f"\n{indicator}: {len(ok)} read, {len(missing)} not covered, "
                  f"{len(other)} refused")
            if missing:
                print("   not covered:", ", ".join(missing))
            for iso, why in sorted(other.items()):
                print(f"   refused {iso}: {why}")


if __name__ == "__main__":
    TradingEconomicsMacroIngestor().run_sync()

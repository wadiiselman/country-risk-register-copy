"""Are the convertibility & transfer sources still there, and do they say what is cited?

[user, 2026-12-12: "verify the convertibility and transfer sections sources ...
for Algeria ... Decree 25-304; practical transfer experience - Legal 500 ...
the source or the page was not found"]

Every citation in `repatriation_sources` is checked, and the result appended to
`source_link_checks` - append-only, so a link that dies in June still shows it
was alive in December. A run is logged in ingestion_runs as SOURCE_LINK_CHECK,
which puts it on the audit page's Source health panel (seed: expected every
90 days), because links rot and a year is long.

PERMISSION FIRST, PER DOMAIN
----------------------------
  * robots.txt disallows the page for everyone, or disallows AI crawlers by
    name (AI_AGENTS below): NOT fetched, marked NOT_PERMITTED - verify
    manually. A site's opt-out from AI crawlers is respected even though this
    check identifies itself as an ordinary browser.
  * robots.txt cannot be read (imf.org answers it 403): permission is not
    established, so NOT fetched. IMF Article IV citations are instead matched
    to the records in references/imf_article_iv/ - the report fetched and read
    in September 2026, with verbatim passages and page numbers.
  * robots.txt permits, but the site refuses the request (403/429): BLOCKED,
    verify manually. A refusal is the site saying no to automated access, and
    it is respected - a browser engine is NOT used to get past it [2026-12-12].

LINK STATUS: OK, LOCAL_RECORD, MISSING (404/410, or a "page not found" served
with 200, or a redirect to the home page), UNREACHABLE (DNS, TLS, timeout, no
answer), BLOCKED, NOT_PERMITTED.

CONTENT: the distinctive terms of the cited claim - figures, decree numbers,
acronyms - looked for in the page text. ALL / SOME / NONE / NO_TERMS (nothing
checkable in the claim) / NOT_READ. It shows the page MENTIONS what is cited;
whether that supports the score stays the analyst's judgement.

ARCHIVE: for MISSING and UNREACHABLE, the Wayback Machine copy closest to the
citation's date, and the same term check on it - which shows what the page
said when it was cited.

Nothing here changes a score, an answer, or the citations themselves.

Run:  python -m backend.source_verification
"""
from __future__ import annotations

import datetime
import io
import json
import re
import time
import traceback
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib import robotparser
from urllib.parse import urlparse

import requests

from backend.db import get_db_connection

SOURCE_CODE = "SOURCE_LINK_CHECK"
ROOT = Path(__file__).resolve().parents[1]
IMF_RECORDS = ROOT / "references" / "imf_article_iv"

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
# Crawler names a robots.txt may single out to opt out of AI use. Matching
# them is what makes such an opt-out apply to this check too.
AI_AGENTS = ("ClaudeBot", "Claude-SearchBot", "Claude-Web", "anthropic-ai", "Claude-User")
TIMEOUT = 30
MAX_BYTES = 25_000_000
SAME_HOST_DELAY = 1.0

# Placeholder pages served with HTTP 200.
_SOFT_404 = re.compile(r"page not found|404|not be found|no longer available|"
                       r"page (?:does not|doesn.t) exist|page unavailable|error",
                       re.IGNORECASE)
# Words too common in this subject to prove anything.
_COMMON_ACRONYMS = {"USD", "FX", "IMF", "US", "EUR", "ICS", "ID", "GDP", "CFA",
                    "MAD", "XOF", "XAF", "NB", "OK", "EU", "AND", "THE"}
_YEAR = re.compile(r"^(19|20)\d\d$")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ------------------------------------------------------------ pure helpers
def fold(text: str) -> str:
    """Lowercase, accents folded, every dash a hyphen, whitespace collapsed."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[‐-―−]", "-", t)
    return re.sub(r"\s+", " ", t).lower()


def key_terms(claim: str) -> List[str]:
    """The checkable terms of a cited claim, folded.

    Figures and identifiers ('25-304', '616.3', '8.55') and acronyms ('RBM',
    'IGOC', 'MCP') - the parts a page either contains or does not. Years and
    the subject's everyday acronyms prove nothing and are left out. A unit
    glued to a figure ('616.3m', '15.7bn') is dropped from it, so the page's
    '616.3 million' still matches.
    """
    terms: List[str] = []
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9.,\-‐-―/]*", claim or ""):
        tok = raw.strip(".,;:-/")
        if not tok:
            continue
        if re.search(r"\d", tok):
            num = re.sub(r"(?<=\d)(bn|m|k|%|pc)$", "", tok, flags=re.IGNORECASE)
            num = num.replace(",", "")
            if _YEAR.match(num) or re.fullmatch(r"\d{1,2}", num):
                continue                 # years and small counts prove nothing
            terms.append(fold(num))
        elif re.fullmatch(r"[A-Z]{2,}s?", tok):
            acro = tok[:-1] if tok.endswith("s") and tok[:-1].isupper() else tok
            if acro not in _COMMON_ACRONYMS:
                terms.append(fold(acro))
    seen: List[str] = []
    for t in terms:
        if t not in seen:
            seen.append(t)
    return seen


def terms_found(text: str, terms: Iterable[str]) -> Tuple[List[str], str]:
    """(terms present, verdict) with verdict ALL / SOME / NONE / NO_TERMS."""
    terms = list(terms)
    if not terms:
        return [], "NO_TERMS"
    body = fold(text)
    body_nocomma = body.replace(",", "")
    found = [t for t in terms
             if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", body)
             or re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", body_nocomma)]
    if len(found) == len(terms):
        return found, "ALL"
    return found, ("SOME" if found else "NONE")


def classify(status: Optional[int], original: str, final: Optional[str],
             title: str) -> str:
    """The link status for one plain HTTP answer."""
    if status is None:
        return "UNREACHABLE"
    if status in (404, 410):
        return "MISSING"
    if status in (401, 403, 429):
        return "BLOCKED"
    if 200 <= status < 300:
        if status == 202:
            return "UNREACHABLE"         # accepted, nothing served
        if title and _SOFT_404.search(title):
            return "MISSING"
        if final and urlparse(final).path.strip("/") == "" \
                and urlparse(original).path.strip("/") != "":
            return "MISSING"             # sent to the home page
        return "OK"
    if 500 <= status:
        return "UNREACHABLE"
    return "UNREACHABLE"


def robots_verdict(robots_status: Optional[int], robots_text: str, url: str) -> str:
    """PERMITTED / DISALLOWED / AI_DISALLOWED / UNKNOWN for one URL.

    A missing robots.txt (404) permits, by the standard. One that cannot be
    read (403, 5xx, no answer) establishes nothing - UNKNOWN, not permission.
    """
    if robots_status == 404 or robots_status == 410:
        return "PERMITTED"
    if robots_status is None or robots_status != 200:
        return "UNKNOWN"
    rp = robotparser.RobotFileParser()
    rp.parse((robots_text or "").splitlines())
    for agent in AI_AGENTS:
        named = re.search(r"(?im)^\s*user-agent:\s*" + re.escape(agent) + r"\s*$",
                          robots_text or "")
        if named and not rp.can_fetch(agent, url):
            return "AI_DISALLOWED"
    return "PERMITTED" if rp.can_fetch("*", url) else "DISALLOWED"


def citation_timestamp(source_date: Optional[str]) -> str:
    """'Sep 2026' / '22 Jul 2026' / '2026' / 'February 2026' -> 'YYYYMMDD' for the Wayback API."""
    txt = (source_date or "").strip().lower()
    y = re.search(r"(19|20)\d\d", txt)
    if not y:
        return datetime.date.today().strftime("%Y%m%d")
    year = int(y.group(0))
    month = next((n for m, n in _MONTHS.items() if re.search(r"\b" + m, txt)), 6)
    d = re.search(r"\b(\d{1,2})\b", txt.replace(y.group(0), ""))
    day = int(d.group(1)) if d and 1 <= int(d.group(1)) <= 28 else 15
    return f"{year:04d}{month:02d}{day:02d}"


def page_text(content: bytes, content_type: str) -> Tuple[str, str]:
    """(title, text) from an HTML or PDF body."""
    if b"%PDF" in content[:1024] or "pdf" in (content_type or "").lower():
        try:
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(content))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
            return "", text
        except Exception:
            return "", ""
    html = content.decode("utf-8", "ignore")
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return title, soup.get_text(" ", strip=True)
    except Exception:
        return title, re.sub(r"<[^>]+>", " ", html)


def imf_records(folder: Path = IMF_RECORDS) -> Dict[str, Dict[str, Any]]:
    """{url: record} from the Article IV records read in September 2026."""
    out: Dict[str, Dict[str, Any]] = {}
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec.get("url"):
            out[rec["url"].strip()] = {**rec, "file": f.name}
    return out


# ------------------------------------------------------------------ network
class Checker:
    """Network side. One robots.txt read per host; politeness per host."""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT,
                                     "Accept-Language": "en-US,en;q=0.9"})
        self._robots: Dict[str, Tuple[Optional[int], str]] = {}
        self._last_hit: Dict[str, float] = {}

    def _polite(self, host: str):
        wait = SAME_HOST_DELAY - (time.time() - self._last_hit.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self._last_hit[host] = time.time()

    def robots(self, url: str) -> str:
        p = urlparse(url)
        host = f"{p.scheme}://{p.netloc}"
        if host not in self._robots:
            try:
                r = self.session.get(host + "/robots.txt", timeout=TIMEOUT)
                self._robots[host] = (r.status_code, r.text if r.status_code == 200 else "")
            except requests.RequestException:
                self._robots[host] = (None, "")
        status, text = self._robots[host]
        return robots_verdict(status, text, url)

    def fetch(self, url: str) -> Dict[str, Any]:
        """Plain request. {status, final, title, text, error}."""
        self._polite(urlparse(url).netloc)
        try:
            r = self.session.get(url, timeout=TIMEOUT, allow_redirects=True, stream=True)
            content = r.raw.read(MAX_BYTES, decode_content=True)
            title, text = page_text(content, r.headers.get("content-type", ""))
            return {"status": r.status_code, "final": r.url, "title": title,
                    "text": text, "error": None}
        except requests.RequestException as exc:
            return {"status": None, "final": None, "title": "", "text": "",
                    "error": type(exc).__name__}

    def archive(self, url: str, stamp: str) -> Optional[Dict[str, Any]]:
        """The Wayback snapshot closest to `stamp`, fetched, or None."""
        try:
            r = self.session.get("https://archive.org/wayback/available",
                                 params={"url": url, "timestamp": stamp}, timeout=TIMEOUT)
            snap = (r.json().get("archived_snapshots") or {}).get("closest") or {}
        except (requests.RequestException, ValueError):
            return None
        if not snap.get("available") or str(snap.get("status")) != "200":
            return None
        got = self.fetch(snap["url"])
        return {"url": snap["url"], "timestamp": snap.get("timestamp"),
                "text": got["text"] if got["status"] == 200 else ""}

    def close(self):
        self.session.close()


def check_citation(checker: Checker, c: Dict[str, Any],
                   imf: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """One citation -> one source_link_checks row (without run id)."""
    url = (c.get("url") or "").strip()
    terms = key_terms(c.get("supports") or "")
    out = {"url": url, "scope": c.get("scope"), "supports": c.get("supports"),
           "source": c.get("source"), "terms": terms, "found": [],
           "http_status": None, "method": None, "link_status": None,
           "content_status": "NOT_READ", "final_url": None, "archive_url": None,
           "archive_content_status": None, "note": None}
    if not url.startswith("http"):
        out.update(link_status="MISSING", note="no URL recorded")
        return out

    rec = imf.get(url)
    if rec is not None:
        # The cited report NUMBER against the report on record [2026-12-12]. The
        # claim on these rows is a generic descriptor ("Exchange system,
        # restrictions, MCPs ..."), and looking for its words in the few quoted
        # passages flagged 40 sound citations as "mentions none".
        cited = re.search(r"(?<![0-9])([0-9]{2}/[0-9]{1,3})(?![0-9])", c.get("source") or "")
        held = str(rec.get("report_no") or "")
        if cited:
            same = cited.group(1) == held
            out.update(terms=[cited.group(1)], found=[cited.group(1)] if same else [],
                       content_status="ALL" if same else "NONE")
        else:
            text = (rec.get("head") or "") + " " + " ".join(
                h.get("text", "") for h in rec.get("hits", []))
            found, verdict = terms_found(text, terms)
            out.update(found=found, content_status=verdict)
        out.update(link_status="LOCAL_RECORD", method="local record",
                   note=(f"IMF Country Report {held} ({rec.get('date')}), "
                         f"{rec.get('pages')} pages read in September 2026, "
                         f"{len(rec.get('hits', []))} passages quoted; record "
                         f"references/imf_article_iv/{rec['file']}."
                         + ("" if not cited or cited.group(1) == held else
                            f" The citation names report {cited.group(1)} - a "
                            f"DIFFERENT report from the one on record.")))
        return out

    verdict = checker.robots(url)
    if verdict in ("DISALLOWED", "AI_DISALLOWED", "UNKNOWN"):
        out.update(link_status="NOT_PERMITTED", method="none",
                   note={"DISALLOWED": "robots.txt disallows this page",
                         "AI_DISALLOWED": "robots.txt disallows AI crawlers by name",
                         "UNKNOWN": "robots.txt could not be read, so permission is not "
                                    "established"}[verdict] + " - verify manually.")
        return out

    got = checker.fetch(url)
    status = classify(got["status"], url, got["final"], got["title"])
    method = "request"
    out.update(http_status=got["status"], method=method, link_status=status,
               final_url=got["final"])
    if status == "OK":
        found, cverdict = terms_found(got["text"], terms)
        out.update(found=found, content_status=cverdict)
    elif status == "BLOCKED":
        out["note"] = ("the site refuses automated requests (HTTP "
                       f"{got['status']}) - verify manually in a browser.")
    elif got.get("error"):
        out["note"] = got["error"]

    if status in ("MISSING", "UNREACHABLE"):
        snap = checker.archive(url, citation_timestamp(c.get("source_date")))
        if snap:
            afound, averdict = terms_found(snap["text"], terms)
            out.update(archive_url=snap["url"], archive_content_status=averdict)
            if not out["found"]:
                out["found"] = afound
    return out


# ------------------------------------------------------------------ reading
LINK_LABELS = {
    "OK": "Opens",
    "LOCAL_RECORD": "IMF report on record",
    "MISSING": "Missing",
    "UNREACHABLE": "Does not answer",
    "BLOCKED": "Refuses automated checks - verify manually",
    "NOT_PERMITTED": "Not checked (site's robots.txt) - verify manually",
}
# The ones the analyst has to act on: the link is gone, or nobody could look.
NEEDS_ATTENTION = ("MISSING", "UNREACHABLE", "BLOCKED", "NOT_PERMITTED")


def content_label(status: Optional[str], terms: List[str], found: List[str]) -> str:
    """'all cited terms' / '1 of 3: rbm' / 'none of: 25-304' / ..."""
    if status == "ALL":
        return "all cited terms (" + ", ".join(terms) + ")"
    if status == "SOME":
        return f"{len(found)} of {len(terms)}: " + ", ".join(found)
    if status == "NONE":
        return "none of: " + ", ".join(terms)
    if status == "NO_TERMS":
        return "nothing checkable in the claim"
    return "not read"


def latest_checks(conn) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """{(url, supports): newest check} across every run."""
    cur = conn.execute("""
        SELECT * FROM (
            SELECT c.*, ROW_NUMBER() OVER (PARTITION BY c.url, c.supports
                                           ORDER BY c.checked_at DESC, c.rowid DESC) AS rn
            FROM source_link_checks c)
        WHERE rn = 1;""")
    names = [d[0] for d in cur.description]
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in cur.fetchall():
        row = dict(zip(names, r))
        for k in ("terms", "terms_found"):
            try:
                row[k] = json.loads(row[k]) if row[k] else []
            except ValueError:
                row[k] = []
        out[(row["url"] or "", row["supports"] or "")] = row
    return out


# ------------------------------------------------------------------ runner
def run(conn=None, limit: Optional[int] = None,
        local_only: bool = False) -> Dict[str, Any]:
    """Check every citation; append the results under one logged run.

    `local_only` re-checks only the citations held as local IMF records - no
    network at all - for when the local check itself changes.
    """
    own = conn is None
    conn = conn or get_db_connection()
    checker = Checker()
    run_id = conn.execute(
        "INSERT INTO ingestion_runs (source_code, status, raw_payload_ref) "
        "VALUES (?, 'RUNNING', NULL) RETURNING id;", (SOURCE_CODE,)).fetchone()[0]
    conn.commit()
    counts: Dict[str, int] = {}
    log: List[str] = []
    try:
        cites = [dict(zip(("scope", "supports", "source", "source_date", "url"), r))
                 for r in conn.execute(
                     "SELECT scope, supports, source, source_date, url "
                     "FROM repatriation_sources ORDER BY scope, source;").fetchall()]
        if limit:
            cites = cites[:limit]
        imf = imf_records()
        if local_only:
            cites = [c for c in cites if (c.get("url") or "").strip() in imf]
        for i, c in enumerate(cites):
            row = check_citation(checker, c, imf)
            counts[row["link_status"]] = counts.get(row["link_status"], 0) + 1
            conn.execute(
                """INSERT INTO source_link_checks
                   (ingestion_run_id, scope, source, supports, url, method, http_status,
                    link_status, final_url, terms, terms_found, content_status,
                    archive_url, archive_content_status, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                (run_id, row["scope"], row["source"], row["supports"], row["url"],
                 row["method"], row["http_status"], row["link_status"], row["final_url"],
                 json.dumps(row["terms"]), json.dumps(row["found"]), row["content_status"],
                 row["archive_url"], row["archive_content_status"], row["note"]))
            conn.commit()
            log.append(f"{row['link_status']:<13} {row['content_status']:<9} "
                       f"{row['scope']} | {row['source']} | {row['url']}")
            print(f"[{i + 1}/{len(cites)}] {row['link_status']} {row['url'][:90]}")
        reached = sum(v for k, v in counts.items()
                      if k in ("OK", "LOCAL_RECORD", "MISSING"))
        status = "SUCCESS" if reached else "FAILED"
        summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
        head = f"{len(cites)} citations checked: {summary}."
        if not reached:
            head = ("No citation could be reached at all - the network is most likely "
                    "down. Nothing about the sources was learned. " + head)
        conn.execute("UPDATE ingestion_runs SET status = ?, raw_payload_ref = ? WHERE id = ?;",
                     (status, head + "\n\n" + "\n".join(log), run_id))
        conn.commit()
        print(head)
        return {"run_id": run_id, "status": status, "counts": counts}
    except Exception:
        conn.execute("UPDATE ingestion_runs SET status = 'FAILED', raw_payload_ref = ? "
                     "WHERE id = ?;", (f"Traceback:\n{traceback.format_exc()}", run_id))
        conn.commit()
        raise
    finally:
        checker.close()
        if own:
            conn.close()


if __name__ == "__main__":
    run()

"""Import the IMF's LIC-DSA risk of debt distress, from its published list.

    python -m backend.imports.lic_dsa [path-to-DSAlist.pdf]

Source: "List of LIC DSAs for PRGT-Eligible Countries" (imf.org/external/pubs/
ft/dsa/dsalist.pdf), one table for every PRGT-eligible country. The IMF blocks
automated downloads, so the PDF is saved by hand into references/ and this
reads it - the table is parsed from the PDF text, never retyped.

Operating Reference v1.0, rule 2 [applied 2026-09-17]: a rating is current if
an agency has acted within 36 months; otherwise the LIC-DSA risk of debt
distress stands in for it (Lookups table 9: Low 4, Moderate 3, High 2, In debt
distress 1); where neither exists, dimension I rests on political stability
alone.

Each country's risk is written as an ANALYST ASSESSMENT (LIC_DSA_RISK), dated
to that country's DSA publication date and citing the list and its "as of"
date - on the Change Log, undoable, and replaced by a newer list on the
most-recent-date rule. Countries the list names without a DSA (Eritrea) are
reported, not invented.
"""
from __future__ import annotations

import datetime
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Tuple

__all__ = ["DEFAULT_PATH", "INDICATOR", "parse_list", "match_register", "import_rows"]

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "references" / "IMF_LIC_DSA_list_2026-03-31.pdf"
INDICATOR = "LIC_DSA_RISK"
PLACEHOLDER_ANALYST = "00000000-0000-0000-0000-000000000000"
RISKS = ("In debt distress", "Moderate", "High", "Low")

# The IMF's country names that the register spells differently.
NAME_ALIASES = {
    "congo democratic republic of": "COD",
    "congo republic of": "COG",
    "gambia the": "GMB",
}

_ROW = re.compile(
    r"^\s*\d+\s+(?P<name>.+?)\s+(?:\d/\s+)?(?P<date>\d{1,2}/\d{1,2}/\d{4})\s+"
    r"(?P<risk>In debt distress|Moderate|High|Low)(?:\s+\d/)?"
    r"(?:\s+(?P<assessment>Sustainable|Unsustainable)(?:\s+\d/)?)?\s+(?:Yes|No)\s*$")
_BARE = re.compile(r"^\s*\d+\s+(?P<name>[A-Za-z][^\d/]*?)\s*$")
_AS_OF = re.compile(r"As of (\w+ \d{1,2}, \d{4})")


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]+", " ", text.lower()).strip()


def parse_list(text: str) -> Dict[str, Any]:
    """{as_of, rows: [{name, published, risk, assessment}], without_dsa: [names]}."""
    rows, without = [], []
    for line in text.splitlines():
        m = _ROW.match(line)
        if m:
            rows.append({
                "name": m.group("name").strip(),
                "published": datetime.datetime.strptime(m.group("date"), "%m/%d/%Y").date(),
                "risk": m.group("risk"),
                "assessment": m.group("assessment"),
            })
            continue
        b = _BARE.match(line)
        if b and not any(r in line for r in RISKS):
            without.append(b.group("name").strip())
    as_of = None
    found = _AS_OF.search(text)
    if found:
        as_of = datetime.datetime.strptime(found.group(1), "%B %d, %Y").date()
    return {"as_of": as_of, "rows": rows, "without_dsa": without}


def match_register(rows: List[Dict[str, Any]], countries: Dict[str, str]) -> Tuple[List[Dict], List[str]]:
    """Attach the register's ISO code; return (matched rows, unmatched names)."""
    by_key = {_key(name): iso for iso, name in countries.items()}
    by_key.update(NAME_ALIASES)
    matched, unmatched = [], []
    for r in rows:
        iso = by_key.get(_key(r["name"]))
        if iso and iso in countries:
            matched.append({**r, "iso": iso})
        else:
            unmatched.append(r["name"])
    return matched, unmatched


def import_rows(conn, parsed: Dict[str, Any], *, source_name: str,
                analyst_id: str = PLACEHOLDER_ANALYST) -> Dict[str, Any]:
    if parsed["as_of"] is None:
        raise ValueError("No 'As of <date>' found in the list; refusing to guess its date.")
    countries = dict(conn.execute("SELECT iso_code, name FROM countries").fetchall())
    matched, _ = match_register(parsed["rows"], countries)
    as_of_text = f"{parsed['as_of'].day} {parsed['as_of']:%B %Y}"
    written, skipped = [], []
    for r in matched:
        day = r["published"].isoformat()
        held = conn.execute(
            "SELECT 1 FROM analyst_assessments WHERE country_code = ? AND indicator_code = ? "
            "AND as_of_date = ? AND value = ? AND voided_at IS NULL",
            (r["iso"], INDICATOR, day, r["risk"])).fetchone()
        if held:
            skipped.append(r["iso"])
            continue
        justification = (f"IMF List of LIC DSAs for PRGT-Eligible Countries, as of {as_of_text} "
                         f"({source_name}): risk of external debt distress '{r['risk']}'"
                         + (f", debt assessed {r['assessment']}" if r["assessment"] else "")
                         + f", DSA published {day}. Used under Operating Reference rule 2 where no "
                           f"agency has acted within 36 months.")
        conn.execute(
            "INSERT INTO analyst_assessments (country_code, indicator_code, as_of_date, value, "
            "justification, analyst_id) VALUES (?, ?, ?, ?, ?, ?)",
            (r["iso"], INDICATOR, day, r["risk"], justification, analyst_id))
        written.append(r["iso"])
    conn.commit()
    by_key = {_key(name): iso for iso, name in countries.items()}
    no_dsa = [by_key[_key(n)] for n in parsed["without_dsa"] if _key(n) in by_key]
    return {"as_of": parsed["as_of"].isoformat(), "written": written, "skipped": skipped,
            "no_dsa": no_dsa}


def read_pdf(path: Path) -> str:
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


if __name__ == "__main__":
    from backend.db import get_db_connection

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    parsed = parse_list(read_pdf(target))
    _conn = get_db_connection()
    try:
        result = import_rows(_conn, parsed, source_name=target.name)
    finally:
        _conn.close()
    print(f"List as of {result['as_of']}: {len(result['written'])} written, "
          f"{len(result['skipped'])} already held; listed without a DSA: {', '.join(result['no_dsa']) or 'none'}")

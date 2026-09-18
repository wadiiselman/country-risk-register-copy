"""Import the repatriation risk assessment's scores as dimension K.

    python -m backend.imports.repatriation_sheet [path-to-workbook]

Decision 2026-09-17: until further notice the convertibility & transfer
dimension (K) is the "Risk Score (1-5)" of the repatriation risk assessment
workbook (Master Summary sheet) - the score only, nothing else from it.

Each score is written as an ANALYST ASSESSMENT (indicator
REPATRIATION_RISK_SCORE), not seeded and not stored as an observation: it is a
judgement somebody made, so it sits on the Change Log with its provenance and
can be undone. The as-of date is the workbook's own "Prepared" date, read from
its Read Me sheet. Re-running is safe: a country that already holds the same
score for the same date is skipped.

Countries whose practical-accessibility answer (Q2) is "n/c" - could not be
confirmed - carry a score that is a FLOOR, the best case consistent with the
evidence. The score is still used [decision 2026-09-17] and the justification
starts with FLOOR_MARKER so the dashboard can flag it.
"""
from __future__ import annotations

import datetime
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, Optional

__all__ = ["DEFAULT_PATH", "FLOOR_MARKER", "INDICATOR", "newest_revision", "read_scores",
           "import_scores"]

# The workbook the register reads, newest revision first. Revision 2 (2026-09-17)
# reconciles the assessment against the IMF Article IV staff reports; revision 1 is
# the original. Listed rather than globbed so which file is authoritative is a
# decision written down here, not whatever sorts last in a folder.
_REVISIONS = [
    "final/Repatriation_Risk_Africa_All_54_IMF_ArticleIV_final.xlsx",
    "Repatriation_Risk_Africa_All_54(kalthoum).xlsx",
]
_REFERENCES = Path(__file__).resolve().parents[2] / "references"


def newest_revision(references_dir: Path = _REFERENCES) -> Path:
    """The first revision in _REVISIONS that exists, else the oldest (so the
    path is always nameable, and a missing file fails where it is opened)."""
    return next((p for p in (references_dir / r for r in _REVISIONS) if p.exists()),
                references_dir / _REVISIONS[-1])


DEFAULT_PATH = newest_revision()
INDICATOR = "REPATRIATION_RISK_SCORE"
FLOOR_MARKER = "FLOOR - Q2 not confirmed."
PLACEHOLDER_ANALYST = "00000000-0000-0000-0000-000000000000"

# Names the workbook spells differently from the register. Everything else
# matches on the name with accents and punctuation removed.
NAME_ALIASES = {
    "central african rep": "CAF",
    "congo dem rep": "COD",
}


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]+", " ", text.lower()).strip()


def _prepared_date(wb) -> Optional[datetime.date]:
    """The 'Prepared 14 September 2026' sentence on the Read Me sheet."""
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(values_only=True):
            for cell in row:
                m = re.search(r"Prepared (\d{1,2} \w+ \d{4})", str(cell or ""))
                if m:
                    return datetime.datetime.strptime(m.group(1), "%d %B %Y").date()
    return None


def read_scores(path: Path, countries: Dict[str, str]) -> Dict[str, Any]:
    """{as_of, rows: [...], unmatched: [...]} from the Master Summary sheet.

    `countries` is {iso: register name}. The score is the sheet's own Risk
    Score; it is re-derived from the Raw Total through the sheet's Scoring
    Bands and a disagreement is reported rather than silently accepted.
    """
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    bands = {}
    for raw, score, label in wb["Scoring Bands"].iter_rows(min_row=4, max_col=3, values_only=True):
        if isinstance(raw, (int, float)) and isinstance(score, (int, float)):
            bands[int(raw)] = (int(score), label)

    ws = wb["Master Summary"]
    header_row = next(r for r in range(1, 10) if ws.cell(r, 2).value == "Country")
    header = [c.value for c in ws[header_row]]
    col = {name: i for i, name in enumerate(header) if name}
    by_key = {_key(name): iso for iso, name in countries.items()}
    by_key.update(NAME_ALIASES)

    rows, unmatched = [], []
    for values in ws.iter_rows(min_row=header_row + 1, values_only=True):
        name = values[col["Country"]]
        if not name or values[col["Q1"]] is None:
            continue
        iso = by_key.get(_key(name))
        if iso is None:
            unmatched.append(name)
            continue
        q = [values[col["Q1"]], values[col["Q2"]], values[col["Q3"]]]
        raw_total = sum(v for v in q if isinstance(v, (int, float)))
        derived = bands.get(int(raw_total), (None, None))
        score = values[col["Risk Score (1-5)"]]
        score = int(score) if isinstance(score, (int, float)) else derived[0]
        rows.append({
            "iso": iso, "name": name, "q": q, "raw_total": raw_total,
            "score": score, "label": values[col["Risk Label"]] or derived[1],
            "floor": any(str(v).strip().lower() == "n/c" for v in q),
            "matches_bands": score == derived[0],
        })
    return {"as_of": _prepared_date(wb), "rows": rows, "unmatched": unmatched}


def _justification(row: Dict[str, Any], path: Path) -> str:
    q = ", ".join(f"Q{i} {v}" for i, v in enumerate(row["q"], start=1))
    text = (f"Repatriation risk assessment ({path.name}, Master Summary): {q}; raw total "
            f"{row['raw_total']} -> score {row['score']} ({row['label']}). Used as the "
            f"convertibility & transfer score by decision of 2026-09-17.")
    if row["floor"]:
        text = (f"{FLOOR_MARKER} The raw total is a floor and the score the best case "
                f"consistent with the evidence. " + text)
    return text


def import_scores(conn, path: Path = DEFAULT_PATH,
                  analyst_id: str = PLACEHOLDER_ANALYST) -> Dict[str, Any]:
    """Write the scores as analyst assessments. Returns what was done."""
    countries = dict(conn.execute("SELECT iso_code, name FROM countries").fetchall())
    data = read_scores(path, countries)
    if data["as_of"] is None:
        raise ValueError(f"No 'Prepared <date>' found in {path.name}; refusing to guess a date.")
    bad = [r["name"] for r in data["rows"] if not r["matches_bands"]]
    if bad:
        raise ValueError(f"Risk Score disagrees with the sheet's Scoring Bands for: {', '.join(bad)}")

    written, skipped = [], []
    day = data["as_of"].isoformat()
    for row in data["rows"]:
        held = conn.execute(
            "SELECT 1 FROM analyst_assessments WHERE country_code = ? AND indicator_code = ? "
            "AND as_of_date = ? AND value = ? AND voided_at IS NULL",
            (row["iso"], INDICATOR, day, str(row["score"]))).fetchone()
        if held:
            skipped.append(row["iso"])
            continue
        conn.execute(
            "INSERT INTO analyst_assessments (country_code, indicator_code, as_of_date, value, "
            "justification, analyst_id) VALUES (?, ?, ?, ?, ?, ?)",
            (row["iso"], INDICATOR, day, str(row["score"]), _justification(row, path), analyst_id))
        written.append(row["iso"])
    conn.commit()
    return {"as_of": day, "written": written, "skipped": skipped,
            "unmatched": data["unmatched"], "floors": [r["iso"] for r in data["rows"] if r["floor"]]}


if __name__ == "__main__":
    from backend.db import get_db_connection

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    _conn = get_db_connection()
    try:
        result = import_scores(_conn, target)
    finally:
        _conn.close()
    print(f"As of {result['as_of']}: {len(result['written'])} written, "
          f"{len(result['skipped'])} already held, floors: {', '.join(result['floors']) or 'none'}")
    if result["unmatched"]:
        print("NOT MATCHED to a register country:", ", ".join(result["unmatched"]))

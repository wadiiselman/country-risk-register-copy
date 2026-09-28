"""Import the repatriation assessment's REASONING, not only its score.

`repatriation_sheet.py` imports the Risk Score, which is what dimension K is.
This imports what the score was decided on: the three question scores with the
assessment written against each, every source cited with its date and URL, and
the summary row's own columns (bloc, evidence vintage, the IMF Article IV report
read, whether the override bar was met).

Why it belongs in the database rather than staying a spreadsheet: the analyst
revising a market's convertibility score has to see what the current one rests
on, and "open the workbook, find the country, read three sheets" is how a
register drifts from its own evidence.

BLOC-AWARE, because the assessment is. A UEMOA or CEMAC member's evidence is its
own rows PLUS its bloc's, so scopes are stored as the workbook writes them and
a country row carries the bloc it belongs to.

NOTHING HERE SCORES ANYTHING. analyst_assessments stays the one place a K comes
from.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.imports.repatriation_sheet import (
    DEFAULT_PATH,
    NAME_ALIASES,
    _key,
    _prepared_date,
)

__all__ = ["read_detail", "import_detail", "assessment_for", "questions_for",
           "sources_for"]

# Master Summary column heading -> stored column. The headings are the
# workbook's own; a revision that renames one leaves that column NULL rather
# than failing, and the missing value is visible on the page.
SUMMARY_COLUMNS = {
    "Bloc": "bloc",
    "Q1": "q1",
    "Q2": "q2",
    "Q3": "q3",
    "Raw Total": "raw_total",
    "Risk Score (1-5)": "risk_score",
    "Risk Label": "risk_label",
    "Trend": "trend",
    "Evidence Vintage": "evidence_vintage",
    "Override Applied": "override_applied",
    "Bloc Deviation / Basis": "bloc_deviation",
    "Sector Concentration Flag": "sector_flag",
    "IMF Article IV (revision 2)": "imf_report",
    "IMF exchange-system finding": "imf_finding",
    "Override bar (1) - Article VIII restriction present": "override_bar",
    "Revision 2 change": "revision_change",
    "Basis (verbatim)": "basis",
}

_TEXT_COLUMNS = {"bloc", "q1", "q2", "q3", "risk_label", "trend",
                 "evidence_vintage", "override_applied", "bloc_deviation",
                 "sector_flag", "imf_report", "imf_finding", "override_bar",
                 "revision_change", "basis"}


def _clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) else None


def _header_row(ws, first_column: str) -> int:
    for row in range(1, 12):
        if any(str(c.value or "").strip() == first_column for c in ws[row]):
            return row
    raise ValueError(f"No header row containing {first_column!r} in {ws.title!r}")


def read_detail(path: Path, countries: Dict[str, str]) -> Dict[str, Any]:
    """{as_of, revision, assessments, questions, sources, unmatched}.

    `countries` is {iso: register name}. A scope the register does not know is
    kept with country_code None - the bloc rows are exactly that, and so is a
    market the register has not added yet.
    """
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    as_of = _prepared_date(wb) or datetime.date.today()
    by_key = {_key(name): iso for iso, name in countries.items()}
    by_key.update(NAME_ALIASES)

    def iso_for(scope: Optional[str]) -> Optional[str]:
        return by_key.get(_key(scope)) if scope else None

    # ---- Master Summary: one row per market -----------------------------
    ws = wb["Master Summary"]
    head = _header_row(ws, "Country")
    columns = {str(c.value).strip(): i for i, c in enumerate(ws[head]) if c.value}
    assessments, unmatched = [], []
    for values in ws.iter_rows(min_row=head + 1, values_only=True):
        name = _clean(values[columns["Country"]]) if "Country" in columns else None
        if not name:
            continue
        iso = iso_for(name)
        if iso is None:
            unmatched.append(name)
            continue
        row: Dict[str, Any] = {"country_code": iso,
                               "as_of_date": as_of.isoformat(),
                               "revision": path.name}
        for heading, column in SUMMARY_COLUMNS.items():
            index = columns.get(heading)
            value = values[index] if index is not None and index < len(values) else None
            row[column] = (_clean(value) if column in _TEXT_COLUMNS
                           else _number(value) if column == "raw_total"
                           else int(value) if isinstance(value, (int, float)) else None)
        assessments.append(row)

    # ---- Country Detail: three questions per scope ----------------------
    ws = wb["Country Detail"]
    head = _header_row(ws, "Country / Scope")
    columns = {str(c.value).strip(): i for i, c in enumerate(ws[head]) if c.value}
    questions = []
    scope = None
    for values in ws.iter_rows(min_row=head + 1, values_only=True):
        # The workbook writes the scope once and leaves it blank on the rows
        # beneath, so it is carried down rather than read as missing.
        scope = _clean(values[columns["Country / Scope"]]) or scope
        question = _clean(values[columns["Question"]])
        if not scope or not question:
            continue
        questions.append({
            "scope": scope, "country_code": iso_for(scope), "question": question,
            "score": _clean(values[columns["Score"]]),
            "assessment": _clean(values[columns["Assessment"]]),
            "revision": path.name})

    # ---- Sources: what each scope was decided on ------------------------
    ws = wb["Sources"]
    head = _header_row(ws, "Country / Scope")
    columns = {str(c.value).strip(): i for i, c in enumerate(ws[head]) if c.value}
    sources, scope = [], None
    for values in ws.iter_rows(min_row=head + 1, values_only=True):
        scope = _clean(values[columns["Country / Scope"]]) or scope
        source = _clean(values[columns["Source"]])
        if not scope or not source:
            continue
        sources.append({
            "scope": scope, "country_code": iso_for(scope),
            "supports": _clean(values[columns["What it supports"]]),
            "source": source,
            "source_date": _clean(values[columns["Date"]]),
            "url": _clean(values[columns["URL"]]),
            "revision": path.name})

    return {"as_of": as_of, "revision": path.name, "assessments": assessments,
            "questions": questions, "sources": sources,
            "unmatched": sorted(set(unmatched))}


def import_detail(conn, path: Path = DEFAULT_PATH) -> Dict[str, Any]:
    """Read the workbook into the three tables. Returns what it wrote."""
    with conn.cursor() as cur:
        cur.execute("SELECT iso_code, name FROM countries;")
        countries = {iso: name for iso, name in cur.fetchall()}

    detail = read_detail(Path(path), countries)

    def upsert(table: str, rows: List[Dict[str, Any]], keys: List[str]) -> None:
        if not rows:
            return
        names = list(rows[0])
        updates = ", ".join(f"{n} = excluded.{n}" for n in names if n not in keys)
        sql = (f"INSERT INTO {table} ({', '.join(names)}) "
               f"VALUES ({', '.join('?' for _ in names)}) "
               f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {updates};")
        with conn.cursor() as cur:
            cur.executemany(sql, [tuple(r[n] for n in names) for r in rows])

    upsert("repatriation_assessments", detail["assessments"], ["country_code"])
    upsert("repatriation_questions", detail["questions"], ["scope", "question"])
    upsert("repatriation_sources", detail["sources"], ["scope", "source", "supports"])
    conn.commit()
    return {"as_of": detail["as_of"], "revision": detail["revision"],
            "assessments": len(detail["assessments"]),
            "questions": len(detail["questions"]),
            "sources": len(detail["sources"]),
            "unmatched": detail["unmatched"]}


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def assessment_for(conn, iso: str) -> Optional[Dict[str, Any]]:
    rows = _rows(conn, "SELECT * FROM repatriation_assessments WHERE country_code = ?;",
                 (iso,))
    return rows[0] if rows else None


# The three sheets spell a scope three ways - "UEMOA BLOC BASELINE" in Country
# Detail, "UEMOA bloc" in Sources, "UEMOA / XOF" in the summary's Bloc column -
# and some rows cover several markets at once ("Benin / Cote d'Ivoire / Togo",
# "Kenya / Tanzania / Uganda"). Matching on the exact string would silently show
# a member none of its bloc's evidence, which is most of it.
_SCOPE_ALIASES = {"car": "CAF", "congo rep": "COG", "congo dem rep": "COD",
                  "cote d ivoire": "CIV", "drc": "COD"}


def _scope_matches(scope: str, iso: str, name: str, bloc: Optional[str],
                   by_key: Dict[str, str]) -> bool:
    """Does a workbook scope cover this market?"""
    for part in str(scope).split("/"):
        key = _key(part)
        if not key:
            continue
        if by_key.get(key) == iso or _SCOPE_ALIASES.get(key) == iso or key == _key(name):
            return True
    if bloc and "bloc" in scope.lower():
        # "UEMOA / XOF" -> uemoa, matched against "UEMOA BLOC BASELINE".
        token = _key(str(bloc).split("/")[0])
        return bool(token) and token in _key(scope)
    return False


def _for_market(conn, iso: str, table: str, order: str) -> List[Dict[str, Any]]:
    assessment = assessment_for(conn, iso) or {}
    with conn.cursor() as cur:
        cur.execute("SELECT iso_code, name FROM countries;")
        countries = {row[0]: row[1] for row in cur.fetchall()}
    by_key = {_key(n): i for i, n in countries.items()}
    by_key.update(NAME_ALIASES)
    name = countries.get(iso, iso)
    rows = [r for r in _rows(conn, f"SELECT * FROM {table} ORDER BY {order};")
            if r["country_code"] == iso
            or _scope_matches(r["scope"], iso, name, assessment.get("bloc"), by_key)]
    # A market's own rows first, then the ones it shares with its bloc.
    for row in rows:
        row["is_bloc"] = row["country_code"] != iso
    return sorted(rows, key=lambda r: (r["is_bloc"],))


def questions_for(conn, iso: str) -> List[Dict[str, Any]]:
    """The market's own question rows, then the ones it inherits, in order.

    Both, because that is how the assessment reads: a bloc baseline is what a
    member inherits unless its own row says otherwise.
    """
    return _for_market(conn, iso, "repatriation_questions", "question")


def sources_for(conn, iso: str) -> List[Dict[str, Any]]:
    """Every source behind this market's assessment, its bloc's included."""
    return _for_market(conn, iso, "repatriation_sources", "source")

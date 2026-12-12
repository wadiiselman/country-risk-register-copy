"""Fill the supervisor's Run workbook from the platform.

    python -m backend.exports.run_workbook [template.xlsx] [--tag=suffix]

Template: her v2 workbook (references/..._Run_2026-09_v2.xlsx, received
2026-09-17), which already carries the cumulative 36-month depreciation (Raw
Data Q, Lookups 3b and 7b) and her currency limb (Scoring I). The template is
never touched; two copies are written to references/updated/, each marked FILLED IN:

    <template>_FILLED_IN_national.xlsx    every market on its own national
                                          figures - the scores match the
                                          dashboard
    <template>_FILLED_IN_union_rule.xlsx  her monetary-union rule kept: XOF /
                                          XAF rows read the union inputs on
                                          Lookups, Eswatini, Lesotho and
                                          Namibia read South Africa's row

Only Raw Data is filled (plus, for the union copy, the union depreciation
inputs on Lookups; her union reserve figures stay as she entered them). Her
formulas are left exactly as she built them. Two display columns are added at
the end of Raw Data: the three-year annualised volatility (shown, not scored,
as she decided) and where each reserve figure comes from.

Values are written with openpyxl (the template carries no extension features
it would drop); Excel itself then recalculates and saves. Needs Microsoft
Excel and pywin32 - a local tool, not part of the dashboard.

The "Filled in - check" sheet then carries:
  1. every filled value verified against the raw source data
     (backend/exports/verify_sources.py), problems first, with every blank
     and its reason;
  2. the Scoring sheet as Excel recalculated it, against the dashboard.

LIC-DSA (Raw Data K) comes from the IMF's published list, saved in references/
and imported by backend/imports/lic_dsa.py. The expropriation flag and its
precedent (Raw Data U and V) are filled from 2026-09-18, once the register held
sourced precedents; before that they were blank on purpose. Left blank still:
the Cockpit context the platform does not hold.
"""
from __future__ import annotations

import datetime
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ["DEFAULT_TEMPLATE", "raw_data_rows", "fill"]

DEFAULT_TEMPLATE = (Path(__file__).resolve().parents[2] / "references"
                    / "AfricInvest_Register30_Country_Risk_Run_2026-09_v2.xlsx")

# Raw Data columns of her v2 template (row 2 headers), plus two added.
COLS = {"F": 6, "G": 7, "H": 8, "I": 9, "J": 10, "K": 11, "L": 12, "M": 13, "N": 14,
        "O": 15, "P": 16, "Q": 17, "R": 18, "S": 19, "T": 20, "U": 21, "V": 22,
        "W": 23, "X": 24, "Y": 25, "Z": 26, "AA": 27, "AB": 28,
        "AC": 29, "AD": 30}
ADDED_HEADERS = {
    "AC": "Annualised volatility,\n3 years, % (shown,\nnot scored)",
    "AD": "Reserve cover - source,\nbasis and status",
}
# Scoring columns of her v2 template, and what the dashboard calls them.
SCORING_FIELDS = {"Sovereign": 5, "Currency": 9, "External & currency": 10,
                  "Convertibility & transfer": 11, "Regulatory": 14, "Composite": 16,
                  "Trend": 22, "Appetite tier": 23}
# Union rows: (reserve cover input, 3-month input, 36-month input) on Lookups.
UNION_ZONES = {"WAEMU-XOF": ("B42", "B44", "B59"), "CEMAC-XAF": ("B43", "B45", "B60")}
CMA_ZONE = "CMA-ZAR"
CMA_ANCHOR = "ZAF"
# Her union reserve figures, as entered and verified on 2026-09-17.
UNION_RESERVES_SOURCES = {
    "WAEMU-XOF": ("BCEAO reserves about USD 33bn at end-October 2025, six months of regional "
                  "imports: Fitch Ratings, reported by Ecofin Agency on 15 December 2025 "
                  "(ecofinagency.com). Confirmed. A later IMF statement (2026 WAEMU discussions) "
                  "gives 7.8 months in February 2026, but of PROSPECTIVE imports - a different "
                  "basis, not substituted."),
    "CEMAC-XAF": ("BEAC import cover of 4.12 months for 2025 - BEAC's own July 2026 programming "
                  "(CFA 6,203bn at 31 October 2025), reported by The Rio Times. Confirmed. BEAC "
                  "projects 4.72 months at end-2026."),
}

_BASIS_TEXT = {
    "RECENT_WINDOW": "weakest current agency rating",
    "VINTAGE_POOL": "weakest current agency rating",
    "ANALYST": "analyst entry",
}


def _month(ym):
    if not ym:
        return ""
    return datetime.date(int(ym[:4]), int(ym[5:7]), 1).strftime("%b %Y")



def _precedent_text(components: Dict[str, Any]) -> Optional[str]:
    """Raw Data V: every recorded precedent as event, year, sector and source.

    A flag with no precedent is not valid under rule 5, and the workbook should
    say so rather than leave a Y standing on nothing.
    """
    events = components.get("precedent_events") or []
    if not events:
        if components.get("flag"):
            return ("Flag Y with NO recorded precedent in the window - not valid under rule 5, "
                    "and it does not cap the composite.")
        if components.get("flag") is None:
            # U is blank for these, and a blank cell should say what it means:
            # nobody has answered the question, which is not the same as "no".
            return "Not assessed - no expropriation flag recorded for this market."
        return "Assessed N - no precedent recorded in the window."
    parts = []
    for e in events:
        year = str(e.get("event_date") or "")[:4]
        source = str(e.get("source_citation") or "").split(":")[0].strip()
        parts.append(f"{e.get('instrument')} ({year}; {e.get('sector')}) - {source}")
    return " | ".join(parts)

def raw_data_rows(gathered: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{iso: {Raw Data column letter: value}} from gather_all's output."""
    out = {}
    for iso, g in gathered.items():
        c, t = g["components"], g["trend"]
        r, res, dep = c["rating"], c["reserves"], c["depreciation"]
        d36 = c.get("depreciation_36m") or {}
        ps, rq, rl = (c["political_stability"] or {}, c["regulatory_quality"] or {},
                      c["rule_of_law"] or {})
        m = t["markers"]
        wgi_years = {str(d.get("as_of_date"))[:4] for d in (ps, rq, rl) if d.get("as_of_date")}
        rep = c.get("repatriation") or {}
        notes: List[str] = []
        if r["basis"] == "LIC_DSA":
            notes.append(f"No agency rating within 36 months - scored on the IMF LIC-DSA ({r['value']}, "
                         f"published {r['as_of_date']}), rule 2.")
        if c.get("rating_gap") == "NO_RATING":
            notes.append("No current rating and no IMF DSA - sovereign scored on political stability alone (rule 2).")
        if res.get("status") == "FALLBACK":
            notes.append(f"Reserve cover from a fallback source ({res.get('source')}), a different basis.")
        if res.get("status") == "STALE_FALLBACK":
            notes.append(f"Reserve cover OUT OF DATE ({res.get('as_of_date')}) - last resort, indicative only.")
        if res.get("pool"):
            notes.append(f"National reserve estimate; reserves pooled at the {res['pool']}.")
        if rep.get("floor") and c.get("k_source") == "REPATRIATION_SHEET":
            notes.append("Convertibility & transfer score is a FLOOR - Q2 not confirmed.")
        if d36.get("value") is None:
            notes.append("No exchange rate 36 months back - currency scored on the 3-month depreciation alone.")

        if c.get("k_source") == "REPATRIATION_SHEET":
            evidence = rep.get("justification")
        elif c.get("k_source") == "RUBRIC":
            evidence = f"Rubric judgement, {c.get('k_as_of')}"
        else:
            evidence = None

        periods = []
        if dep.get("value") is not None:
            periods.append(f"3-month: worst window {_month(dep['start_month'])} to {_month(dep['end_month'])}, "
                           f"12 months to {_month(dep['end_month'])}")
        if d36.get("value") is not None:
            periods.append(f"36-month: {_month(d36['start_month'])} to {_month(d36['end_month'])}")
        source = dep.get("source") or d36.get("source")

        out[iso] = {
            "F": res.get("value"),
            "G": int(str(res["as_of_date"])[:4]) if res.get("as_of_date") else None,
            # Her Scoring!C takes H when present, else K: so H holds only a CURRENT
            # rating (agency within 36 months, or an analyst entry) and K the IMF DSA.
            "H": r["value"] if r["basis"] != "LIC_DSA" else None,
            "I": (f"{r['agency'] or ''} {r['as_of_date'] or ''} - {_BASIS_TEXT.get(r['basis'], r['basis'])}"
                  .strip(" -") if r["value"] and r["basis"] != "LIC_DSA" else None),
            "J": (m["rating"]["outlook_now"] or "None") if r["value"] and r["basis"] != "LIC_DSA" else None,
            "K": (c.get("lic_dsa") or {}).get("value"),
            "L": ps.get("value"), "M": rq.get("value"), "N": rl.get("value"),
            "O": int(max(wgi_years)) if wgi_years else None,
            "P": dep.get("value"),
            "Q": d36.get("value"),
            "R": ("; ".join(periods) + f" - month-end rates, {source}, % of value lost") if periods else None,
            "S": g["K"],
            "T": evidence,
            # Rule 5: the flag, and "the event, year, sector and source" beside it.
            # Left blank until 2026-09-18 because the register held no sourced
            # precedent; it holds them now, so the columns carry what it holds.
            "U": ("Y" if c.get("flag") else "N") if c.get("flag") is not None else None,
            "V": _precedent_text(c),
            "W": m["rating"]["score_then"],
            "X": (m["rating"]["outlook_then"] or "None") if m["rating"]["then"] else None,
            "Y": m["reserves"]["then"],
            "Z": m["currency"]["then"],
            "AA": (t.get("override") or {}).get("value"),
            "AB": " ".join(notes) or None,
            "AC": (c.get("volatility") or {}).get("value"),
            "AD": (f"{res.get('source')} {str(res.get('as_of_date'))[:10]} - {res.get('basis')} - {res.get('status')}"
                   if res.get("value") is not None else "no figure from any source"),
        }
    return out


def _retry(action, attempts=40):
    """Excel answers "call rejected" while it is busy; wait and try again."""
    import time
    import pywintypes

    for i in range(attempts):
        try:
            return action()
        except pywintypes.com_error as exc:
            if exc.args[0] != -2147418111 or i == attempts - 1:
                raise
            time.sleep(0.5)


def _recalculate_in_excel(path: Path) -> None:
    """Open in Excel, recalculate every formula, save. Nothing else is touched."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    excel = win32com.client.DispatchEx("Excel.Application")
    try:
        _retry(lambda: setattr(excel, "DisplayAlerts", False), attempts=400)
        wb = _retry(lambda: excel.Workbooks.Open(str(path.resolve())), attempts=400)
        _retry(lambda: excel.CalculateFull(), attempts=400)
        _retry(lambda: wb.Save(), attempts=400)
        _retry(lambda: wb.Close(False), attempts=400)
    finally:
        try:
            _retry(lambda: excel.Quit(), attempts=60)
        except Exception:
            pass
        pythoncom.CoUninitialize()


def _add_display_columns(wb, last_row: int) -> None:
    from copy import copy

    raw = wb["Raw Data"]

    def style_like(cell, model):
        cell.font, cell.fill, cell.border = copy(model.font), copy(model.fill), copy(model.border)
        cell.alignment, cell.number_format = copy(model.alignment), model.number_format

    for letter, header in ADDED_HEADERS.items():
        col = COLS[letter]
        style_like(raw.cell(2, col), raw["R2"])
        raw.cell(2, col).value = header
        for r in range(3, last_row + 1):
            style_like(raw.cell(r, col), raw.cell(r, COLS["R"]))
        raw.column_dimensions[raw.cell(2, col).column_letter].width = 16 if letter == "AC" else 44


def fill(template: Path, out_path: Path, gathered: Dict[str, Dict[str, Any]], *,
         union_rule: bool):
    """Write one filled copy, have Excel recalculate it, verify it.

    Returns (scoring checks, source verification).
    """
    import openpyxl
    from openpyxl.styles import Font

    from backend.db import get_db_connection
    from backend.exports.verify_sources import verify
    from backend.imports.repatriation_sheet import DEFAULT_PATH as REPATRIATION_PATH

    shutil.copyfile(template, out_path)
    rows = raw_data_rows(gathered)
    wb = openpyxl.load_workbook(out_path)
    if "Filled in - check" in wb.sheetnames:            # her copy carried an earlier one
        del wb["Filled in - check"]
    raw, lookups = wb["Raw Data"], wb["Lookups"]
    template_36m = {}

    row_of, zone_of = {}, {}
    r = 3
    while raw.cell(r, 1).value:
        iso = raw.cell(r, 1).value
        row_of[iso], zone_of[iso] = r, raw.cell(r, 5).value
        q = raw.cell(r, COLS["Q"]).value
        if isinstance(q, (int, float)):
            template_36m[iso] = q
        r += 1
    _add_display_columns(wb, r - 1)

    union_values: Dict[str, Dict[str, list]] = {}
    for iso, values in rows.items():
        if iso not in row_of:
            continue
        rr, zone = row_of[iso], zone_of[iso]
        for letter, col in COLS.items():
            if union_rule and zone in UNION_ZONES and letter in ("F", "G", "P", "Q", "Y", "Z"):
                continue          # her formulas to Lookups kept; Z filled below
            if union_rule and zone == CMA_ZONE and letter in ("F", "G", "P", "Q"):
                continue          # her formulas to South Africa's row kept
            value = values[letter]
            if union_rule and zone == CMA_ZONE and letter in ("Y", "Z"):
                value = rows[CMA_ANCHOR][letter]
            raw.cell(rr, col).value = value
        if zone in UNION_ZONES:
            for letter in ("P", "Q", "Z"):
                if values[letter] is not None:
                    union_values.setdefault(zone, {}).setdefault(letter, []).append(values[letter])

    notes = [
        "36-month depreciation: measured as the share of value LOST, 1 - rate 36 months earlier / "
        "latest rate, on complete month-ends - the same convention as the 3-month figure and the "
        "loss a dollar-based investor actually bears. The v2 template's prefilled figures read as "
        "the RISE in the dollar rate (Ethiopia 193.2 against 65.7 lost), on dates to mid-September; "
        "they are replaced. On table 3b this places Egypt and Nigeria in the 30-60 band, not 60+.",
    ]
    if union_rule:
        for zone, (res_cell, dep_cell, dep36_cell) in UNION_ZONES.items():
            vals = union_values.get(zone, {})
            for letter, cell in (("P", dep_cell), ("Q", dep36_cell)):
                figures = vals.get(letter, [])
                # One currency, one exchange rate: the members' figures must agree.
                if figures and max(figures) - min(figures) < 1e-6:
                    lookups[cell] = figures[0]
                elif figures:
                    notes.append(f"{zone}: members' {letter} figures disagree - Lookups {cell} left as it was.")
            then = vals.get("Z", [])
            for iso, rr in row_of.items():
                if zone_of[iso] == zone:
                    raw.cell(rr, COLS["Z"]).value = then[0] if then else None
            notes.append(f"{zone} union reserve cover (Lookups {res_cell} = {lookups[res_cell].value}), as she "
                         f"entered it. Verified: {UNION_RESERVES_SOURCES[zone]}")

    cockpit = wb["Cockpit Data"]
    r = 3
    while cockpit.cell(r, 1).value:
        iso = cockpit.cell(r, 1).value
        if iso in rows:
            cockpit.cell(r, 7).value = rows[iso]["F"]    # national reserve cover, context
        r += 1
    wb.save(out_path)

    _recalculate_in_excel(out_path)

    conn = get_db_connection()
    try:
        verification = verify(conn, gathered, rows, REPATRIATION_PATH)
    finally:
        conn.close()
    for v in verification:
        if v["field"] == "Cumulative 36-month depreciation" and v["iso"] in template_36m:
            v["detail"] += f" The template held {template_36m[v['iso']]} (rise in the dollar rate)."

    values_wb = openpyxl.load_workbook(out_path, data_only=True)
    scoring = values_wb["Scoring"]
    checks = []
    for iso, rr in row_of.items():
        g = gathered.get(iso)
        if g is None:
            continue
        platform = {"Sovereign": g["I"], "Currency": g["components"]["currency"],
                    "External & currency": g["J"], "Convertibility & transfer": g["K"],
                    "Regulatory": g["L"],
                    # The supervisor's workbook implements the Operating Reference
                    # formula: always the DEFAULT composite, whatever configuration
                    # a market is on (docs/configuration_panel.md, problem 7).
                    "Composite": (g.get("default_composite") or g["composite"])["value"],
                    "Trend": g["trend"]["value"], "Appetite tier": g["appetite_tier"]}
        sheet = {f: scoring.cell(rr, col).value for f, col in SCORING_FIELDS.items()}
        diffs = [(f, sheet[f], platform[f]) for f in SCORING_FIELDS if not _same(sheet[f], platform[f])]
        checks.append({"iso": iso, "zone": zone_of[iso], "sheet": sheet,
                       "platform": platform, "differences": diffs})

    wb = openpyxl.load_workbook(out_path)
    ws = wb.create_sheet("Filled in - check")
    bold = Font(bold=True)
    ws["A1"] = (f"FILLED IN from the Country Risk Register platform on {datetime.date.today().isoformat()} - "
                + ("union rule kept: XOF / XAF rows read the union inputs on Lookups, Eswatini, "
                   "Lesotho and Namibia read South Africa's row" if union_rule
                   else "national figures for every market (matches the dashboard)"))
    ws["A1"].font = bold
    counts: Dict[str, int] = {}
    for v in verification:
        counts[v["verdict"]] = counts.get(v["verdict"], 0) + 1
    agree = sum(1 for ch in checks if not ch["differences"])
    ws["A2"] = ("Summary: " + ", ".join(f"{counts.get(k, 0)} {k}" for k in ("VERIFIED", "CHECK", "MISMATCH", "BLANK"))
                + f". Scoring agrees with the dashboard for {agree} of {len(checks)} markets. "
                  "VERIFIED = re-derived from the raw source data and equal. CHECK = true to its source "
                  "but worth a look (out of date, calculated, floor, aggregators disagree). MISMATCH = "
                  "does not match its source. BLANK = not filled, with the reason.")
    line = 3
    for n in notes:
        ws.cell(line, 1).value = n
        line += 1
    line += 1

    def section(title, headers, table):
        nonlocal line
        ws.cell(line, 1).value = title
        ws.cell(line, 1).font = bold
        line += 1
        for i, h in enumerate(headers, start=1):
            ws.cell(line, i).value = h
            ws.cell(line, i).font = bold
        line += 1
        for row in table:
            for i, v in enumerate(row, start=1):
                ws.cell(line, i).value = v
            line += 1
        line += 1

    order = {"MISMATCH": 0, "CHECK": 1, "BLANK": 2, "VERIFIED": 3}
    section("1. Every filled value, verified against the raw source data (problems first)",
            ["ISO3", "Field", "Value", "Verdict", "Detail"],
            [[v["iso"], v["field"], v["value"], v["verdict"], v["detail"]]
             for v in sorted(verification, key=lambda v: (order[v["verdict"]], v["iso"], v["field"]))])
    section("2. The Scoring sheet as recalculated by Excel, compared with the dashboard",
            ["ISO3", "Currency zone", "Field", "Sheet", "Dashboard", "Agrees"],
            [[ch["iso"], ch["zone"], f, ch["sheet"][f], ch["platform"][f],
              "yes" if _same(ch["sheet"][f], ch["platform"][f]) else "NO"]
             for ch in checks for f in SCORING_FIELDS])
    for col, width in zip("ABCDEF", (8, 30, 18, 12, 120, 8)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A3"
    wb.active = 0
    wb.save(out_path)
    # Saved by openpyxl, the formulas carry no cached results; one more Excel
    # pass stores them so the file shows its scores everywhere.
    _recalculate_in_excel(out_path)
    return checks, verification


def _same(sheet_value, platform_value) -> bool:
    blank_sheet = sheet_value in (None, "")
    if platform_value is None:
        return blank_sheet
    if blank_sheet:
        return False
    try:
        return abs(float(sheet_value) - float(platform_value)) < 1e-9
    except (TypeError, ValueError):
        return str(sheet_value) == str(platform_value)


if __name__ == "__main__":
    from backend.db import get_db_connection
    from backend.operating_reference_inputs import gather_all

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    # --tag=x writes ..._FILLED_IN_national_x.xlsx: for when earlier copies are
    # open in Excel and cannot be overwritten.
    tag = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--tag=")), "")
    # --out=final writes into references/final/ instead of references/updated/.
    out_name = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--out=")), "updated")
    template = Path(args[0]) if args else DEFAULT_TEMPLATE
    conn = get_db_connection()
    try:
        gathered = gather_all(conn)
    finally:
        conn.close()
    for union_rule, suffix in ((False, "national"), (True, "union_rule")):
        # Written beside - never over - the template: references/updated/, or the folder --out names
        # (references/final/ for the delivered copies) [instruction 2026-09-17].
        out_dir = template.parent / out_name
        out_dir.mkdir(exist_ok=True)
        out = out_dir / f"{template.stem}_FILLED_IN_{suffix}{'_' + tag if tag else ''}.xlsx"
        checks, verification = fill(template, out, gathered, union_rule=union_rule)
        diffs = [c for c in checks if c["differences"]]
        tally: Dict[str, int] = {}
        for v in verification:
            tally[v["verdict"]] = tally.get(v["verdict"], 0) + 1
        print(f"\n{out.name}: {len(checks) - len(diffs)} of {len(checks)} markets agree with the dashboard; "
              f"source verification {tally}")
        for c in diffs:
            print(f"  {c['iso']} ({c['zone']}): " + "; ".join(
                f"{f} sheet={s!r} dashboard={p!r}" for f, s, p in c["differences"]))

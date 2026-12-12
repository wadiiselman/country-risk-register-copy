"""Before/after for the sovereign rating rule - an Excel file for the risk function.

[user, 2026-12-12] SPEC section 3 scores only actions from the last 90 days
when there are any, so ratings age in and out of the selection and move scores
with no agency acting (Tunisia, Cameroon, Mozambique). Changing it moves scores,
so it is the risk function's decision; this file is what they decide from.

Three rules, every market:

  CURRENT     the rule in force (backend/operating_reference_inputs.rating_at).
  WEAKEST     the weakest of ALL current agency ratings - acted on within
              RATING_CURRENT_MONTHS (seed) - with no 90-day filter. Recommended.
  MIDDLE      the middle of three, or the lower of two - the Basel / EU CRR
              convention for multiple external ratings. Less conservative.

Where the current rule does not score on an agency (an analyst rating, the IMF
LIC-DSA substitute, no rating at all), every rule keeps it: only the choice
AMONG agency ratings is being compared. Everything else in the composite (J, K,
L, the expropriation cap) is held as it is, so a difference is the rule's alone.

Run:  python -m backend.exports.rating_rule_comparison
"""
from __future__ import annotations

import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
AGENCIES = ("S&P", "Moody's", "Fitch")
AGENCY_BASES = ("RECENT_WINDOW", "VINTAGE_POOL")


def months_before(day: datetime.date, months: int) -> datetime.date:
    y, m = day.year, day.month - months
    while m <= 0:
        m += 12
        y -= 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return datetime.date(y, m, min(day.day, last))


def weakest(ratings: Sequence[Tuple[int, str, str]]) -> Optional[Tuple[int, str, str]]:
    """The lowest notch. `ratings` are (notch, rating, agency)."""
    return min(ratings) if ratings else None


def middle(ratings: Sequence[Tuple[int, str, str]]) -> Optional[Tuple[int, str, str]]:
    """Basel / CRR: with three ratings the middle one; with two the lower."""
    if not ratings:
        return None
    ordered = sorted(ratings)
    if len(ordered) >= 3:
        return ordered[len(ordered) // 2] if len(ordered) % 2 else ordered[len(ordered) // 2 - 1]
    return ordered[0]


def compare(conn, as_of: Optional[datetime.date] = None) -> Dict[str, pd.DataFrame]:
    """{sheet name: frame} - the whole comparison, as data."""
    from backend.operating_reference_inputs import gather_all
    from backend.score_snapshots import band_for
    from backend.scoring.operating_reference import composite, dimension_i

    as_of = as_of or datetime.date.today()
    version = conn.execute(
        "SELECT m.version FROM methodologies m WHERE EXISTS (SELECT 1 FROM tier_thresholds t "
        "WHERE t.methodology_version = m.version) ORDER BY m.created_at DESC LIMIT 1;"
    ).fetchone()[0]
    months = conn.execute("SELECT value FROM methodology_parameters WHERE name = "
                          "'RATING_CURRENT_MONTHS' ORDER BY methodology_version DESC LIMIT 1;"
                          ).fetchone()
    months = int(months[0]) if months else 36
    floor = months_before(as_of, months).isoformat()
    notch = {r[0]: r[1] for r in conn.execute("SELECT rating, notch FROM sovereign_rating_scale;")}
    # A rating band table is CATEGORICAL - a lookup, not a range. The numeric
    # band scorer skips categorical rows, which is why it is not used here.
    rating_score = {r[0]: r[1] for r in conn.execute(
        "SELECT b.input_value_exact, b.score FROM methodology_indicator_bands b "
        "JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id "
        "WHERE c.indicator_code = 'SOVEREIGN_RISK' AND b.input_value_exact IS NOT NULL;")}
    names = dict(conn.execute("SELECT iso_code, name FROM countries;").fetchall())
    current: Dict[str, List[Tuple[int, str, str, str]]] = {}
    for iso, agency, rating, day in conn.execute(
            "SELECT country_code, agency, rating, as_of_date FROM v_latest_sovereign_ratings "
            "WHERE as_of_date >= ? AND as_of_date <= ?;", (floor, as_of.isoformat())):
        if agency in AGENCIES and rating in notch:
            current.setdefault(iso, []).append((notch[rating], rating, agency, str(day)[:10]))

    gathered = gather_all(conn, as_of)
    rows, agency_rows = [], []
    for iso in sorted(gathered, key=lambda i: names.get(i, i)):
        rec = gathered[iso]
        c = rec.get("components") or {}
        r = c.get("rating") or {}
        ps = (c.get("political_stability") or {}).get("score")
        flag = c.get("flag_validity")
        held = current.get(iso, [])
        for n, rating, agency, day in sorted(held, key=lambda t: AGENCIES.index(t[2])):
            agency_rows.append({"Market": names.get(iso, iso), "Agency": agency,
                                "Rating": rating, "Action date": day})
        row = {"Market": names.get(iso, iso),
               "Current agency ratings": ", ".join(f"{a} {rt} ({d})" for _, rt, a, d in held),
               "Now - rating used": r.get("value"), "Now - basis": r.get("basis"),
               "Now - rating score": r.get("score"), "Now - Sovereign (I)": rec.get("I"),
               "Now - composite": (rec.get("composite") or {}).get("value"),
               "Now - band": band_for(conn, version, (rec.get("composite") or {}).get("value"))}
        for label, pick in (("Weakest of all current", weakest), ("Middle of three", middle)):
            chosen = pick([(n, rt, a) for n, rt, a, _ in held])
            if r.get("basis") in AGENCY_BASES and chosen is not None:
                score = rating_score.get(chosen[1])
                rating_text = f"{chosen[2]} {chosen[1]}"
            else:                       # analyst, LIC-DSA or no rating: unchanged
                score, rating_text = r.get("score"), r.get("value")
            i = dimension_i(score, ps)["score"]
            n = composite(i, rec.get("J"), rec.get("K"), rec.get("L"), flag_validity=flag)["value"]
            row.update({f"{label} - rating used": rating_text,
                        f"{label} - rating score": score,
                        f"{label} - Sovereign (I)": i,
                        f"{label} - composite": n,
                        f"{label} - band": band_for(conn, version, n)})
        rows.append(row)
    by_market = pd.DataFrame(rows)

    def _moved(col_now, col_alt):
        return int((by_market[col_now].fillna(-1) != by_market[col_alt].fillna(-1)).sum())

    summary_rows = []
    for label in ("Weakest of all current", "Middle of three"):
        summary_rows.append({
            "Rule": label,
            "Markets whose rating used changes": int(
                (by_market["Now - rating used"].fillna("").astype(str)
                 != by_market[f"{label} - rating used"].fillna("").astype(str)
                 .str.split(" ").str[-1]).sum()),
            "Rating score changes": _moved("Now - rating score", f"{label} - rating score"),
            "Sovereign (I) changes": _moved("Now - Sovereign (I)", f"{label} - Sovereign (I)"),
            "Composite changes": _moved("Now - composite", f"{label} - composite"),
            "Band changes": _moved("Now - band", f"{label} - band"),
        })
    about = pd.DataFrame({"": [
        f"Sovereign rating rule - before / after, as of {as_of.isoformat()}.",
        "NOW: the rule in force (SPEC section 3). If any agency acted in the last 90 days, only "
        "those recent actions count; otherwise the weakest of all current ratings. Ratings age "
        "in and out of the 90 days, so scores can move with no agency acting.",
        f"WEAKEST OF ALL CURRENT (recommended): the weakest agency rating acted on within the "
        f"last {months} months, no 90-day filter. Scores move only when an agency acts or a "
        f"rating becomes older than {months} months.",
        "MIDDLE OF THREE: the Basel / EU CRR convention - the middle of three ratings, or the "
        "lower of two. Less conservative than the weakest.",
        "Only the choice among AGENCY ratings is compared. An analyst rating, the IMF LIC-DSA "
        "substitute and markets with no current rating are unchanged under every rule; J, K, L "
        "and the expropriation cap are held as they are.",
        "Source: the Country Risk Register, backend/exports/rating_rule_comparison.py.",
    ]})
    return {"About": about, "Summary": pd.DataFrame(summary_rows),
            "By market": by_market, "Agency ratings": pd.DataFrame(agency_rows)}


def excel(frames: Dict[str, pd.DataFrame]) -> bytes:
    """Several styled sheets in one workbook - the dashboard's Excel styling."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in frames.items():
            frame.to_excel(writer, index=False, sheet_name=name[:31])
            ws = writer.sheets[name[:31]]
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E79")
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            ws.freeze_panes = "A2"
            if len(frame):
                ws.auto_filter.ref = ws.dimensions
            for pos, col in enumerate(frame.columns, start=1):
                width = max([len(str(col))] + [len(str(v)) for v in frame[col].tolist()])
                ws.column_dimensions[get_column_letter(pos)].width = min(max(10, width + 2), 110)
    return buffer.getvalue()


def main():
    from backend.db import get_db_connection
    conn = get_db_connection()
    try:
        frames = compare(conn)
    finally:
        conn.close()
    out = ROOT / "references" / "updated" / f"Rating_rule_comparison_{datetime.date.today()}.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(excel(frames))
    print(out)
    print(frames["Summary"].to_string(index=False))


if __name__ == "__main__":
    main()

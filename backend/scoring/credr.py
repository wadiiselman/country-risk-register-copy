"""
Oxford Economics CREDR <-> agency rating conversion.

CREDR is Oxford's "Credit rating, average" (units "AAA=20"): a 20-point
scale, higher = better credit, averaged across Moody's, S&P and Fitch. This
module converts between it and the agency ratings the register already holds,
so Oxford's view can sit beside S&P's and Moody's on one axis.

WHY NOT "EPRE". Oxford publishes a glossary entry headed "Sovereign Credit
Rating (CREDR_EPRE)" with a 1-10 conversion table (AAA=1 ... D=10). That table
does not describe the CREDR_EPRE series this subscription returns. Checked
against the agency ratings in this database, it converts Ethiopia - a
sovereign in selective default - to "BB+/BB", Senegal at S&P CC to "BBB/BBB-",
and every one of the 27 markets to a rating better than the agencies assign.
The series' own IndicatorName is "Sovereign RISK, EPRE score"; EPRE is
Oxford's Economic & Political Risk Evaluation product, not a rating
conversion. CREDR is the series that behaves like an agency rating, and it is
the one used here.

Two properties shape the code:

  * IT IS FRACTIONAL. Averaging three agencies gives 5.58, 11.75, 4.92. A
    letter needs a whole score, so round_credr is explicit about how - and
    deliberately not Python's round(), which is banker's rounding and would
    send 4.5 down while sending 5.5 up.
  * IT IS MOSTLY ONE-TO-ONE, unlike EPRE. Oxford's 20 points line up with
    this register's notch scale down to CCC-, so a score usually yields a
    single rating. Only the bottom is a band: Oxford collapses CC, C and
    every default variant into 1, where the register keeps them apart.

No I/O and no band values (SPEC.md on both counts): the scale is read from
sovereign_rating_scale and passed in. Callers fetch it; these stay pure.

A methodology caveat, recorded because it is not a coding decision: Oxford
AVERAGES the three agencies, while SPEC.md section 3 scores the WEAKEST. A
country rated AAA/AAA/CCC is weakest-CCC under section 3 and average-A under
Oxford. The average is systematically the more optimistic, so an Oxford
rating must never silently substitute for the agency selection in scoring -
that swap is a methodology decision and has to be visible on screen whenever
it is active.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

def scale_bounds(scale: List[Dict[str, Any]]) -> Tuple[int, int]:
    """The ends of Oxford's scale, READ FROM THE SEEDED TABLE.

    Not constants. The scale lives in db/seed.sql (derived there from notch),
    so its ends are a property of that data - hardcoding 1 and 20 here would
    put a second, silently divergent copy of the scale in Python, which is
    exactly what SPEC.md forbids. If the seed ever changes, this follows.
    """
    scores = [r["credr_score"] for r in scale if r.get("credr_score") is not None]
    if not scores:
        raise ValueError(
            "sovereign_rating_scale has no credr_score values. Run db/bootstrap.py."
        )
    return min(scores), max(scores)


def rating_to_credr(rating: str, agency_scale: str,
                    scale: List[Dict[str, Any]]) -> Optional[int]:
    """An agency rating -> its Oxford CREDR score, or None if unmapped.

    Keyed by (agency_scale, rating) rather than rating alone because 'C' is a
    real rating on BOTH the S&P and Moody's scales.
    """
    if not rating:
        return None
    wanted = rating.strip()
    for row in scale:
        if row["agency_scale"] == agency_scale and row["rating"] == wanted:
            return row["credr_score"]
    return None


def _band_for(score: int, scale: List[Dict[str, Any]],
              column: str) -> Optional[Dict[str, List[str]]]:
    """Every rating carrying `score` in `column`, per agency scale.

    The mechanics are shared with epre.py, which looks the same lookup up in
    epre_score instead of credr_score. Two Oxford scales exist and they run
    in opposite directions over different ranges; giving each its own copy
    of this loop would give them separate opportunities to drift.
    """
    def _for(agency: str) -> List[str]:
        rows = [r for r in scale
                if r["agency_scale"] == agency and r.get(column) == score]
        # Descending notch = best credit first, so a band reads in the order
        # a rating scale is normally written.
        rows.sort(key=lambda r: (-(r.get("notch") or 0), r["rating"]))
        return [r["rating"] for r in rows]

    sp, moodys = _for("S&P"), _for("Moody's")
    if not sp and not moodys:
        return None
    return {"sp": sp, "moodys": moodys}


def round_half_up(score: Optional[float]) -> Optional[int]:
    """Round HALF-UP, unclamped. Shared by both Oxford scales.

    Not Python's round(), which is banker's rounding: it sends 4.5 to 4 and
    5.5 to 6, so two averages equidistant from their boundary round in
    opposite directions. On a risk scale that is indefensible.
    """
    if score is None:
        return None
    return int(math.floor(float(score) + 0.5))


def credr_to_rating_band(score: Optional[int],
                         scale: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A CREDR score -> the rating(s) that carry it, per agency scale.

    Usually one rating per score. The exception is 1, which covers CC, C and
    every default variant, and renders as a range.
    """
    low, high = scale_bounds(scale)
    if score is None or not (low <= score <= high):
        return None

    band = _band_for(score, scale, "credr_score")
    if band is None:
        return None
    return {"credr": score, "sp": band["sp"], "moodys": band["moodys"],
            "label": _label(band["sp"])}


def _label(ratings: List[str]) -> str:
    """Render a score readably: "BBB-" for one, "CC to SD" for the bottom band."""
    if not ratings:
        return ""
    if len(ratings) == 1:
        return ratings[0]
    if len(ratings) == 2:
        return "/".join(ratings)
    return f"{ratings[0]} to {ratings[-1]}"


def round_credr(score: Optional[float],
                scale: Optional[List[Dict[str, Any]]] = None) -> Optional[int]:
    """A fractional CREDR -> the whole score whose rating it names.

    HALF-UP, not Python's round(). round() is banker's rounding: 4.5 goes to
    4 and 5.5 to 6, so two averages equidistant from their boundary round in
    opposite directions. Clamped to Oxford's published range so an
    out-of-range input cannot name a rating that does not exist.
    """
    rounded = round_half_up(score)
    if rounded is None or scale is None:
        return rounded          # unclamped; the caller has no scale to clamp to
    low, high = scale_bounds(scale)
    return max(low, min(high, rounded))


def load_scale(conn) -> List[Dict[str, Any]]:
    """Read sovereign_rating_scale. The one I/O helper, kept out of the
    conversion functions so those stay pure (SPEC.md: no I/O in scoring)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT agency_scale, rating, notch, sp_equivalent, credr_score "
            "FROM sovereign_rating_scale;"
        )
        columns = [d[0] for d in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]

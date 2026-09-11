"""
Oxford EPRE <-> agency rating conversion.

EPRE is Oxford's sovereign risk score for the CREDR_EPRE series: 1-10, where
1 is the LOWEST risk. Oxford publishes a conversion table for it (AAA/AA+ = 1
through CCC-/CC/C/D = 10), which is seeded into
sovereign_rating_scale.epre_score.

This is a SECOND Oxford scale, not a replacement for the one in credr.py:

    epre_score   1-10,  1 = lowest risk   series CREDR_EPRE
    credr_score  0-20, 20 = lowest risk   series CREDR

They run in opposite directions over different ranges and are not
interchangeable. Both are conversions of the same kind of lookup, so the
mechanics live once in credr.py and this module supplies the column name -
duplicating the band logic would give the two scales separate opportunities
to drift.

A caveat that belongs with the data, not the code: Oxford's published EPRE
table does NOT describe the values this series actually returns. Checked
against observed agency ratings across the register, Ethiopia - in selective
default - comes back around 6, which that table calls BB+/BB. CREDR is the
Oxford series that tracks the agencies. The conversion here is offered
because it is what Oxford publishes, and the UI labels it as Oxford's own
equivalence rather than as a rating.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from backend.scoring.credr import _band_for, _label, round_half_up

# Oxford's published range for this series. Read from the seeded table
# wherever possible; these are only the fallback for an empty scale.
EPRE_COLUMN = "epre_score"


def scale_bounds(scale: List[Dict[str, Any]]) -> Tuple[int, int]:
    """The ends of the EPRE scale, read from the seeded table, not hardcoded."""
    scores = [r[EPRE_COLUMN] for r in scale if r.get(EPRE_COLUMN) is not None]
    if not scores:
        raise ValueError(
            "sovereign_rating_scale has no epre_score values. Run db/bootstrap.py."
        )
    return min(scores), max(scores)


def rating_to_epre(rating: str, agency_scale: str,
                   scale: List[Dict[str, Any]]) -> Optional[int]:
    """An agency rating -> its Oxford EPRE score, or None if unmapped.

    Keyed by (agency_scale, rating) rather than rating alone: 'C' is a real
    rating on BOTH the S&P and Moody's scales.
    """
    if not rating:
        return None
    wanted = rating.strip()
    for row in scale:
        if row["agency_scale"] == agency_scale and row["rating"] == wanted:
            return row.get(EPRE_COLUMN)
    return None


def epre_to_rating_band(score: Optional[int],
                        scale: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """An EPRE score -> every rating that carries it, per agency scale.

    MANY-TO-ONE by construction: two ratings share each score (AAA and AA+
    are both 1), and 10 covers CCC- through every default variant. So this
    returns a BAND and its label never names a single rating - doing so
    would invent precision Oxford does not publish.
    """
    low, high = scale_bounds(scale)
    if score is None or not (low <= score <= high):
        return None
    band = _band_for(score, scale, EPRE_COLUMN)
    if band is None:
        return None
    return {"epre": score, "sp": band["sp"], "moodys": band["moodys"],
            "label": _label(band["sp"])}


def round_epre(score: Optional[float],
               scale: Optional[List[Dict[str, Any]]] = None) -> Optional[int]:
    """A fractional EPRE -> the whole score whose band it falls in.

    Oxford publishes 3.8, 4.1, 5.4 for this series because it averages three
    agencies, so a letter needs a whole score. HALF-UP, and clamped to the
    published range when a scale is supplied.
    """
    rounded = round_half_up(score)
    if rounded is None or scale is None:
        return rounded
    low, high = scale_bounds(scale)
    return max(low, min(high, rounded))


def load_scale(conn) -> List[Dict[str, Any]]:
    """Read sovereign_rating_scale. The one I/O helper; the conversions above
    stay pure (SPEC.md: no I/O in scoring)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT agency_scale, rating, notch, sp_equivalent, epre_score, "
            "credr_score FROM sovereign_rating_scale;"
        )
        columns = [d[0] for d in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]

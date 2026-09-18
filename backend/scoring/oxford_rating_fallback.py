"""
Oxford's rating equivalence: what it is worth for DISPLAY, and what it is
worth for SCORING - which are not the same thing.

Two Oxford series convert to agency ratings, and the register shows both:

    CREDR       "Credit rating, average", units AAA=20, 0-20, 20 = best
    CREDR_EPRE  "Sovereign risk, EPRE score", 1-10, 1 = best

Only CREDR may score. Checked across the whole register against observed
agency ratings:

    Ethiopia   S&P selective default   EPRE 6.2 -> "BB+/BB"    CREDR 1.0 -> CC/C/D
    Senegal    S&P CC                  EPRE 5.2 -> "BBB/BBB-"  CREDR 2.0 -> CCC range
    Angola     Fitch B-                EPRE 5.2 -> "BBB"       CREDR 5.0 -> B range

Oxford's published EPRE conversion table therefore does not describe the
series this subscription returns; it rates a defaulted sovereign four bands
too high, which is precisely the "plausible but wrong" number this register
exists to eliminate. EPRE is shown on the profile as Oxford's own published
equivalence, labelled as such, and is never scored. [Decision 2026-09-14.]

TWO FURTHER CONSERVATISMS, both deliberate:

  * The WEAKEST rating of the equivalent band is taken, never the middle or
    the best. CREDR averages three agencies while SPEC §3 scores the
    weakest, so the average is systematically the more optimistic of the
    two; reading its band optimistically as well would compound that.
  * A FORECAST value is refused. Oxford's annual series run years ahead and
    every one of them ends on a projection - scoring a market on a number
    describing next year is not a measurement at all.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from backend.scoring.credr import credr_to_rating_band, round_credr
# load_scale comes from epre because that one selects BOTH score columns;
# credr's selects only credr_score, and a scale loaded from it silently
# fails the EPRE conversion with "the scale has no epre_score values".
from backend.scoring.epre import epre_to_rating_band, load_scale, round_epre
from backend.scoring.sovereign_selection import OxfordFallback

__all__ = ["CREDR_SERIES", "EPRE_SERIES", "build_fallback", "equivalence",
           "load_scale", "weakest_rating"]

CREDR_SERIES = "CREDR"
EPRE_SERIES = "CREDR_EPRE"


def equivalence(value: Optional[float], scale: List[Dict[str, Any]],
                series: str = CREDR_SERIES) -> Optional[Dict[str, Any]]:
    """Oxford score -> the agency ratings it stands for, for DISPLAY.

    Returns {'series', 'value', 'rounded', 'sp', 'moodys', 'label'} or None
    where the value is missing or off the scale. Works for either series;
    the caller decides which may score.
    """
    if value is None:
        return None
    if series == EPRE_SERIES:
        rounded = round_epre(value, scale)
        band = epre_to_rating_band(rounded, scale)
    else:
        rounded = round_credr(value, scale)
        band = credr_to_rating_band(rounded, scale)
    if not band:
        return None
    sp = band.get("sp") or []
    moodys = band.get("moodys") or []
    return {
        "series": series,
        "value": float(value),
        "rounded": rounded,
        "sp": sp,
        "moodys": moodys,
        "label": _label(sp),
    }


def _label(ratings: List[str]) -> str:
    """'B+ to B-' for a range, 'B-' for a single rating, '' for none."""
    if not ratings:
        return ""
    if len(ratings) == 1:
        return ratings[0]
    return f"{ratings[0]} to {ratings[-1]}"


def weakest_rating(sp_ratings: List[str]) -> Optional[str]:
    """The weakest rating of an equivalence band.

    The scale rows list ratings best-first, so the weakest is the last. See
    the module docstring for why the weakest rather than the midpoint.
    """
    return sp_ratings[-1] if sp_ratings else None


def build_fallback(value: Optional[float], scale: List[Dict[str, Any]], *,
                   as_of_date: Optional[date] = None,
                   is_forecast: bool = False,
                   max_age_days: Optional[int] = None,
                   today: Optional[date] = None) -> Optional[OxfordFallback]:
    """The scoring fallback for SPEC §3, from CREDR only.

    None - meaning "no fallback at all" - when the value is missing, off the
    scale, or a projection.

    A figure OLDER than the gate is not refused: it is returned marked
    `is_stale`, and the selection uses it only as a last resort, flagged on
    screen [instruction, 2026-09-14: "when no data is found in any of the
    sources ... you can use old data but flag it, this is done only in
    extreme cases"]. The gate still matters, because a stale figure must
    never quietly stand in for a current one: Algeria's newest MEASURED
    CREDR is 2020, Libya's and Sudan's are 2016.

    An undated value counts as stale whenever a gate is set - an age that
    cannot be checked is not a fresh one.
    """
    if value is None or is_forecast:
        return None
    stale = False
    if max_age_days is not None:
        stale = (as_of_date is None
                 or (today or date.today()) - as_of_date
                 > timedelta(days=max_age_days))
    eq = equivalence(value, scale, CREDR_SERIES)
    if not eq:
        return None
    rating = weakest_rating(eq["sp"])
    if not rating:
        return None
    return OxfordFallback(
        series=CREDR_SERIES,
        value=float(value),
        rating=rating,
        band_label=eq["label"],
        as_of_date=as_of_date,
        is_forecast=False,
        is_stale=stale,
    )

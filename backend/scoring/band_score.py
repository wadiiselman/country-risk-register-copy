"""
One band lookup, and one way of writing a band table down for the screen.

Every scored indicator in the register maps a number to 1-5 through rows in
methodology_indicator_bands. The lookup was written once for FX volatility;
reserves cover needs exactly the same rule, and a second copy is how two band
tables come to disagree about which side of 6.00 months belongs to which
score. Both now call `score_from_bands`.

The convention, which the bands in db/seed.sql are written to:

    LOWER-INCLUSIVE, UPPER-EXCLUSIVE.  A NULL bound is unbounded.

So 6.00 months of cover scores 4 and only 4. An inclusive-both-ends reading
is how a value silently scores twice, or falls between two rows and scores
not at all.

No band value appears here: they are seed data (SPEC.md), and this module
only reads whatever rows it is handed.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _absent(bound: Any) -> bool:
    """True for an unbounded end, however it arrived.

    A NULL bound is None straight from sqlite3 but **NaN** once the rows have
    been through pandas, which is how the dashboard reads them. Testing only
    for None let NaN through: the comparisons below silently answer False for
    NaN (so the score stayed right), but the band table printed "8 to nan
    months" on screen.
    """
    if bound is None:
        return True
    try:
        return math.isnan(float(bound))
    except (TypeError, ValueError):
        return False


def score_from_bands(value: Optional[float],
                     bands: Sequence[Dict[str, Any]]) -> Optional[float]:
    """A measured value -> its 1-5 score, or None if no band covers it.

    None in, None out: a missing measurement has no score, and must never be
    given the nearest one.
    """
    if value is None:
        return None
    for band in bands:
        lower, upper = band.get("lower_bound"), band.get("upper_bound")
        if _absent(lower) and _absent(upper) and band.get("input_value_exact") is not None:
            continue                      # categorical row, not a range
        if not _absent(lower) and value < lower:
            continue
        if not _absent(upper) and value >= upper:
            continue
        return band["score"]
    return None


def interval_text(band: Dict[str, Any], unit: str = "") -> str:
    """One band row as readable interval text: '6 to 8 months', 'over 8 months'.

    The wording keeps the upper-exclusive convention honest: a row reading
    "6 to 8" means 6.00 scores here and 8.00 does not.
    """
    exact = band.get("input_value_exact")
    if exact is not None and not _absent(exact):
        return str(exact)
    lower, upper = band.get("lower_bound"), band.get("upper_bound")
    suffix = f" {unit}" if unit else ""
    if _absent(lower) and _absent(upper):
        return "any value"
    if _absent(lower):
        return f"under {_n(upper)}{suffix}"
    if _absent(upper):
        return f"{_n(lower)}{suffix} or more"
    return f"{_n(lower)} to {_n(upper)}{suffix}"


def band_rows(bands: Sequence[Dict[str, Any]],
              unit: str = "") -> List[Tuple[str, str]]:
    """The whole table as (score, interval) pairs, best score first.

    Intended for the 'About these indicators' panels: the intervals a reader
    needs in order to check a score are the ones the code actually used.
    """
    ordered = sorted(bands, key=lambda b: float(b["score"]), reverse=True)
    return [(f"{float(b['score']):.0f}", interval_text(b, unit)) for b in ordered]


def _n(value: Any) -> str:
    """Trim a float that is really an integer: 8.0 -> '8', 2.5 -> '2.5'."""
    number = float(value)
    return f"{number:g}"

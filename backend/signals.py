"""What moved, and whether that is good or bad news.

[user, 2026-09-28] "if an extraction is done and one indicator deteriorated or
improved significantly the analyst will be aware of it."

So a signal is about the PRESENT: the newest measured value of an indicator
against what the register held a window earlier. Two things raise one:

  * A MOVE past the seeded threshold for that indicator, in either direction -
    red when it is a deterioration, green when it is an improvement. What counts
    as a deterioration is the indicator's own `direction`: reserves rising is
    good, an exchange rate rising is a depreciation, and an EPRE score rising is
    a worse risk score.
  * A BAND CHANGE, where the indicator has a band table and the move crossed a
    boundary - even a small move. That is the move that changes the composite,
    and a 3.1 -> 2.9 months of cover is worth more of the analyst's attention
    than a 4.9 -> 4.1 that changes nothing.

THE COMPARISON FOLLOWS EACH INDICATOR'S OWN RHYTHM (`window_days` in the seed).
Comparing a daily exchange rate with yesterday is noise; comparing an annual
governance score with "a month ago" compares it with itself, because the
register holds one value a year and the same figure is repeated. The comparison
point is the newest observation at least `window_days` older than the latest
one, within `tolerance_days` - and where no such observation exists there is no
signal rather than a comparison against whatever happened to be nearest.

Pure: every threshold, band table and value is passed in. backend/signal_feed.py
does the I/O.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.scoring.band_score import score_from_bands

__all__ = ["RED", "GREEN", "UP_GOOD", "UP_BAD", "change_for", "classify",
           "comparison_point", "describe", "is_current", "signal_for"]

RED, GREEN = "RED", "GREEN"
UP_GOOD, UP_BAD = "UP_GOOD", "UP_BAD"


def _number(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def comparison_point(points: Sequence[Tuple[str, Any]], window_days: int,
                     tolerance_days: int) -> Optional[Tuple[str, float]]:
    """The observation to compare the latest one against, or None.

    `points` is (as_of_date, value) oldest first. The target is
    `latest - window_days`; the nearest observation to it is taken, and only if
    it lands inside the tolerance. Outside it there is NO signal: a "year on
    year" move measured against a figure eighteen months old is not the thing
    the threshold was set for.
    """
    usable = [(d, _number(v)) for d, v in points if _number(v) is not None]
    if len(usable) < 2:
        return None
    latest_date = datetime.date.fromisoformat(str(usable[-1][0])[:10])
    target = latest_date - datetime.timedelta(days=window_days)
    best, best_gap = None, None
    for day, value in usable[:-1]:
        gap = abs((datetime.date.fromisoformat(str(day)[:10]) - target).days)
        if best_gap is None or gap < best_gap:
            best, best_gap = (day, value), gap
    if best is None or best_gap > tolerance_days:
        return None
    return best


def change_for(previous: float, latest: float, measure: str) -> Optional[float]:
    """The size of the move, signed, in the measure's own terms."""
    if measure == "PCT":
        if previous == 0:
            return None
        return (latest - previous) / abs(previous) * 100.0
    return latest - previous


def classify(change: Optional[float], direction: str, red_move: Optional[float],
             green_move: Optional[float]) -> Optional[str]:
    """RED, GREEN or None for a signed change.

    `red_move` and `green_move` are sizes, always positive; `direction` decides
    which sign is a deterioration. A NULL threshold means that side is not
    signalled at all, which is how an indicator can raise only bad news.
    """
    if change is None:
        return None
    worse = -change if direction == UP_GOOD else change
    if red_move is not None and worse >= red_move:
        return RED
    better = -worse
    if green_move is not None and better >= green_move:
        return GREEN
    return None


def signal_for(rule: Dict[str, Any], points: Sequence[Tuple[str, Any]],
               bands: Optional[Sequence[Dict[str, Any]]] = None,
               ) -> Optional[Dict[str, Any]]:
    """One indicator's signal for one market, or None if nothing moved enough.

    The returned dict carries everything the page shows: what it was, what it
    is, the size of the move, the dates compared, whether a scoring band changed
    and which way, and the reason in one phrase.
    """
    usable = [(d, _number(v)) for d, v in points if _number(v) is not None]
    if len(usable) < 2:
        return None
    latest_date, latest = usable[-1]
    earlier = comparison_point(usable, int(rule["window_days"]),
                               int(rule["tolerance_days"]))
    if earlier is None:
        return None
    earlier_date, previous = earlier

    change = change_for(previous, latest, rule["measure"])
    verdict = classify(change, rule["direction"], rule.get("red_move"),
                       rule.get("green_move"))

    # A band crossing counts even where the move itself is under the threshold:
    # it is the change that moves the score.
    band_from = band_to = None
    if bands and rule.get("watch_bands"):
        band_from = score_from_bands(previous, bands)
        band_to = score_from_bands(latest, bands)
        if band_from is not None and band_to is not None and band_from != band_to:
            verdict = verdict or (RED if band_to < band_from else GREEN)

    if verdict is None:
        return None

    return {
        "indicator_code": rule["indicator_code"],
        "verdict": verdict,
        "latest": latest,
        "latest_date": str(latest_date)[:10],
        "previous": previous,
        "previous_date": str(earlier_date)[:10],
        "change": change,
        "measure": rule["measure"],
        "direction": rule["direction"],
        "band_from": band_from,
        "band_to": band_to,
        "band_changed": (band_from is not None and band_to is not None
                         and band_from != band_to),
        "role": rule.get("role", "context"),
        "window_days": int(rule["window_days"]),
        "note": rule.get("note"),
    }


def describe(signal: Dict[str, Any], unit: str = "") -> str:
    """The move in one phrase: "-1.4 months, Jun 2025 -> Jun 2026"."""
    if signal["measure"] == "PCT":
        size = f"{signal['change']:+.1f}%"
    else:
        size = f"{signal['change']:+.2f}".rstrip("0").rstrip(".") + (f" {unit}" if unit else "")
    text = f"{size}, {signal['previous_date']} → {signal['latest_date']}"
    if signal["band_changed"]:
        text += f" · band {signal['band_from']:.0f} → {signal['band_to']:.0f}"
    return text

def is_current(latest_date: Any, as_of: datetime.date, window_days: int,
               tolerance_days: int) -> bool:
    """Is the newest value recent enough for its move to be news?

    Zimbabwe is why this exists: its latest measured inflation is 2022, so the
    "year on year" comparison found a move from 2021 to 2022 and reported it as
    something that just happened. A move is present-tense only while the newest
    value is itself no older than one window plus the tolerance - after that the
    series has stopped, which is a staleness problem and is reported as one on
    the register's worklist, not as an alert.
    """
    try:
        day = datetime.date.fromisoformat(str(latest_date)[:10])
    except (TypeError, ValueError):
        return False
    return (as_of - day).days <= window_days + tolerance_days

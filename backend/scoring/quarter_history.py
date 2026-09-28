"""Quarters, the countdown to the next one, and the trend the scores make.

The trend used to be a vote of three markers - rating, reserve cover, currency -
each compared with its own value a year earlier. That answers "did the inputs
move?", which is not the same question as "did this market's risk score move?".

Replaced 2026-09-27 [user]: the trend is read from the SCORE, quarter by
quarter. The register keeps the last four quarters INCLUDING the one running
now, whose value is simply the most recent calculation made inside it.

THE VERDICT TAKES THE MOST RECENT CHANGE. If the current quarter differs from
the one before, that is the trend. If it is unchanged, step back and look again
until something moves or the history runs out - a market sitting at 2.8 for two
quarters after falling from 3.1 is still a market that fell, and reading it as
"Stable" would hide the only thing that happened.

Pure: no database, no clock of its own - the day is always passed in.
backend/score_history.py does the I/O.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = ["IMPROVING", "STABLE", "DETERIORATING", "QUARTERS", "URGENT_DAYS",
           "quarter_end", "quarter_start", "previous_quarter_end",
           "quarter_key", "quarter_label", "recent_quarters", "countdown",
           "trend_from_history"]

# Same three words the register used before, so nothing downstream has to learn
# a new vocabulary: the seeded appetite-tier rules read "Deteriorating" by name.
IMPROVING, STABLE, DETERIORATING = "Improving", "Stable", "Deteriorating"

# How many quarters the history carries, the current one included.
QUARTERS = 4

# Below this many days left in the quarter, the countdown turns red: the window
# for refreshing the sources before this quarter is written into history.
URGENT_DAYS = 15


def quarter_start(day: datetime.date) -> datetime.date:
    return datetime.date(day.year, ((day.month - 1) // 3) * 3 + 1, 1)


def quarter_end(day: datetime.date) -> datetime.date:
    """The last day of the quarter `day` falls in."""
    month = ((day.month - 1) // 3) * 3 + 3
    if month == 12:
        return datetime.date(day.year, 12, 31)
    return datetime.date(day.year, month + 1, 1) - datetime.timedelta(days=1)


def previous_quarter_end(day: datetime.date) -> datetime.date:
    """The quarter-end before the quarter `day` falls in."""
    return quarter_start(day) - datetime.timedelta(days=1)


def quarter_key(day: datetime.date) -> str:
    """2026-05-17 -> '2026Q2'. Sortable as text, which is why it is stored."""
    return f"{day.year}Q{(day.month - 1) // 3 + 1}"


def quarter_label(day: datetime.date) -> str:
    """2026-06-30 -> 'Q2 2026'."""
    return f"Q{(day.month - 1) // 3 + 1} {day.year}"


def recent_quarters(today: datetime.date,
                    count: int = QUARTERS) -> List[Dict[str, Any]]:
    """The current quarter and the ones before it, oldest first.

    The current quarter is IN the history [user]: its score is whatever was last
    calculated inside it, which is the score on screen. A quarter that has ended
    is closed - its row is never recomputed, which is what makes it history.

    Rolls forward by itself: on 1 January 2027 the current quarter is Q1 2027
    and Q1 2026 drops off the end. Nothing is dated in code.
    """
    out: List[Dict[str, Any]] = []
    cursor = today
    for step in range(count):
        end = quarter_end(cursor)
        out.append({"key": quarter_key(cursor), "label": quarter_label(cursor),
                    "start": quarter_start(cursor), "end": end,
                    "current": step == 0,
                    # What date the data is read at: the quarter's own end for a
                    # closed quarter, today for the one still running - there is
                    # no data yet for the days it has left.
                    "as_of": today if step == 0 else end})
        cursor = previous_quarter_end(cursor)
    return list(reversed(out))


def countdown(today: datetime.date,
              urgent_days: int = URGENT_DAYS) -> Dict[str, Any]:
    """How long the current quarter has left, and whether that is urgent.

    Always forward-looking: the day after a quarter closes this answers about
    the new one, including across a year boundary.
    """
    end = quarter_end(today)
    days_left = (end - today).days
    return {"label": quarter_label(today), "end": end, "days_left": days_left,
            "urgent": days_left <= urgent_days,
            "next_label": quarter_label(end + datetime.timedelta(days=1))}


def trend_from_history(points: Sequence[Tuple[Any, Optional[float]]],
                       ) -> Dict[str, Any]:
    """{trend, from, to, change, compared_with} for a series ending at now.

    `points` is oldest first, each (label, composite). The last entry is the
    current quarter. A quarter with no composite is skipped rather than treated
    as a change - the register not holding a score is not the score moving.
    """
    known = [(label, float(value)) for label, value in points if value is not None]
    blank = {"trend": None, "from": None, "to": None, "change": None,
             "compared_with": None}
    if not known:
        return blank
    _now_label, now = known[-1]
    # Walk back to the most recent quarter whose score DIFFERS. Equal quarters
    # in between are passed over, not read as stability.
    for label, value in reversed(known[:-1]):
        if value != now:
            return {"trend": IMPROVING if now > value else DETERIORATING,
                    "from": value, "to": now, "change": round(now - value, 1),
                    "compared_with": label}
    if len(known) == 1:
        return blank                     # nothing to compare against yet
    return {"trend": STABLE, "from": known[0][1], "to": now, "change": 0.0,
            "compared_with": known[0][0]}

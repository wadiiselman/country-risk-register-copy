"""What counts as an undone entry.

One function, because getting it wrong silently disables undo.

The Change Log reads the four analyst-writable tables into DataFrames and walks
them with `row.to_dict()`. That call turns a SQL NULL into `float('nan')` - not
into `None` - and **`bool(float('nan'))` is True**. So the obvious test,

    voided = bool(row["voided_at"])          # WRONG

marks every ACTIVE entry as undone: the row renders with the undone marker and
offers Redo instead of Undo, and undo becomes unreachable for the whole
register. Found 2026-09-18 from a report that undo "did not work" - Niger
showed five entries, all five active in the database, all five displayed as
undone.

An entry is undone when `voided_at` holds an actual timestamp. Anything that
means "no value" - None, NaN, NaT, an empty or whitespace string, and the
strings pandas and SQLite drivers produce for those - means it still stands.
"""
from __future__ import annotations

from typing import Any

__all__ = ["has_value", "is_voided"]

# What a missing timestamp can look like by the time it reaches the renderer.
_EMPTY = {"", "none", "nan", "nat", "null", "<na>"}


def is_voided(value: Any) -> bool:
    """True only where `voided_at` carries a real timestamp."""
    if value is None:
        return False
    # NaN is the only value that is not equal to itself; this catches
    # float('nan') and numpy.nan without importing either.
    if isinstance(value, float) and value != value:
        return False
    return str(value).strip().lower() not in _EMPTY


def has_value(value: Any) -> bool:
    """True where a column actually carries something to show.

    The same NaN trap as `is_voided`, one column over: an entry with no previous
    value rendered as "`nan` -> 3" instead of "set to 3", because `row.to_dict()`
    turns the NULL into float('nan') and the guard only tested for None.
    """
    return is_voided(value)

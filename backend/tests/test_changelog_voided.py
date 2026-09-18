"""Undo must be reachable: an active entry must never read as undone.

Reported 2026-09-18 - undo "did not work". The Change Log walks DataFrames with
row.to_dict(), which turns a SQL NULL into float('nan'), and bool(nan) is True,
so every live entry rendered as undone and offered Redo instead of Undo. Niger
had five entries, all five active in the database, all five shown as undone.
"""
import pandas as pd
import pytest

from backend.changelog import is_voided


@pytest.mark.parametrize("value", [
    None,
    float("nan"),
    "",
    "   ",
    "None",
    "nan",
    "NaT",
    "null",
    pd.NA,
    pd.NaT,
])
def test_an_entry_with_no_timestamp_is_not_undone(value):
    assert is_voided(value) is False


@pytest.mark.parametrize("value", [
    "2026-09-18T06:12:44.123Z",
    "2026-09-18 06:12:44",
    pd.Timestamp("2026-09-18T06:12:44"),
])
def test_an_entry_with_a_timestamp_is_undone(value):
    assert is_voided(value) is True


def test_the_dataframe_round_trip_that_caused_it():
    """The exact path: a NULL column read by pandas, then row.to_dict()."""
    frame = pd.DataFrame([{"id": "a", "value": "3", "voided_at": None},
                          {"id": "b", "value": "4", "voided_at": None}])
    rows = [row.to_dict() for _, row in frame.iterrows()]
    # This is what the renderer used to do, and why undo disappeared.
    assert all(bool(r["voided_at"]) for r in rows), "the trap itself has changed"
    # This is what it does now.
    assert not any(is_voided(r["voided_at"]) for r in rows)

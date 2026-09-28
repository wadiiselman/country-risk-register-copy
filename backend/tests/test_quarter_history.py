"""The trend is read from the score's own history, by quarter.

[user, 2026-09-27] "if the score changed for the last calculation then prioritize
this trend, however if the score is the same compare to the last score of the
last quarter - that's why we need to divide the scores into quarters and store
them".

The rule these pin: the verdict takes the MOST RECENT CHANGE, not the most
recent comparison. Two flat quarters after a fall still read Deteriorating,
because the fall is the only thing that happened and calling it Stable would
hide it.
"""
import datetime

import pytest

from backend.scoring.quarter_history import (
    DETERIORATING,
    IMPROVING,
    STABLE,
    countdown,
    previous_quarter_end,
    quarter_end,
    quarter_key,
    quarter_label,
    recent_quarters,
    trend_from_history,
)


@pytest.mark.parametrize("day,expected", [
    (datetime.date(2026, 1, 1), datetime.date(2026, 3, 31)),
    (datetime.date(2026, 5, 17), datetime.date(2026, 6, 30)),
    (datetime.date(2026, 9, 27), datetime.date(2026, 9, 30)),
    (datetime.date(2026, 12, 31), datetime.date(2026, 12, 31)),
])
def test_quarter_end_lands_on_the_right_day(day, expected):
    assert quarter_end(day) == expected


def test_a_leap_year_february_is_not_special_cased():
    assert quarter_end(datetime.date(2024, 2, 29)) == datetime.date(2024, 3, 31)
    assert previous_quarter_end(datetime.date(2024, 4, 1)) == datetime.date(2024, 3, 31)


def test_the_history_includes_the_quarter_running_now():
    """[user] Q4 2025 and the three quarters of 2026, the current one last."""
    quarters = recent_quarters(datetime.date(2026, 9, 27), 4)
    assert [q["label"] for q in quarters] == ["Q4 2025", "Q1 2026",
                                              "Q2 2026", "Q3 2026"]
    assert [q["key"] for q in quarters] == ["2025Q4", "2026Q1", "2026Q2", "2026Q3"]
    assert [q["current"] for q in quarters] == [False, False, False, True]


def test_a_closed_quarter_reads_its_data_at_its_own_end_the_current_one_today():
    today = datetime.date(2026, 9, 27)
    quarters = recent_quarters(today, 2)
    assert quarters[0]["as_of"] == datetime.date(2026, 6, 30)
    assert quarters[-1]["as_of"] == today


def test_the_window_rolls_across_a_year_boundary_by_itself():
    quarters = recent_quarters(datetime.date(2027, 1, 3), 4)
    assert [q["label"] for q in quarters] == ["Q2 2026", "Q3 2026",
                                              "Q4 2026", "Q1 2027"]


def test_the_countdown_is_always_about_the_quarter_running_now():
    early = countdown(datetime.date(2026, 9, 1))
    assert early["label"] == "Q3 2026" and early["days_left"] == 29
    assert early["urgent"] is False
    late = countdown(datetime.date(2026, 9, 27))
    assert late["days_left"] == 3 and late["urgent"] is True
    assert late["next_label"] == "Q4 2026"
    # The day after a quarter closes it answers about the new one, across a
    # year boundary without being told.
    rolled = countdown(datetime.date(2027, 1, 1))
    assert rolled["label"] == "Q1 2027" and rolled["next_label"] == "Q2 2027"


def test_the_quarter_key_sorts_as_text():
    keys = [quarter_key(d) for d in (datetime.date(2025, 12, 31),
                                     datetime.date(2026, 1, 1),
                                     datetime.date(2026, 10, 2))]
    assert keys == ["2025Q4", "2026Q1", "2026Q4"] == sorted(keys)


def test_a_change_at_the_last_calculation_is_the_trend():
    result = trend_from_history([("Q1", 2.5), ("Q2", 2.5), ("now", 2.8)])
    assert result["trend"] == IMPROVING
    assert result["change"] == pytest.approx(0.3)
    assert result["compared_with"] == "Q2"


def test_an_unchanged_score_looks_back_to_the_last_quarter_that_moved():
    """Two flat quarters after a fall: still Deteriorating, and it says from where."""
    result = trend_from_history([("Q3 2025", 3.1), ("Q4 2025", 2.8),
                                 ("Q1 2026", 2.8), ("now", 2.8)])
    assert result["trend"] == DETERIORATING
    assert result["from"] == 3.1
    assert result["compared_with"] == "Q3 2025"


def test_a_score_that_never_moved_is_stable():
    result = trend_from_history([("Q1", 3.0), ("Q2", 3.0), ("now", 3.0)])
    assert result["trend"] == STABLE
    assert result["change"] == 0.0


def test_one_point_is_not_a_trend():
    assert trend_from_history([("now", 3.0)])["trend"] is None


def test_nothing_at_all_is_not_a_trend():
    assert trend_from_history([])["trend"] is None
    assert trend_from_history([("Q1", None), ("now", None)])["trend"] is None


def test_a_quarter_the_register_could_not_score_is_skipped_not_counted():
    """A missing composite is the register holding nothing, never a move."""
    result = trend_from_history([("Q1", 2.0), ("Q2", None), ("now", 2.0)])
    assert result["trend"] == STABLE
    result = trend_from_history([("Q1", 2.0), ("Q2", None), ("now", 2.4)])
    assert result["trend"] == IMPROVING
    assert result["compared_with"] == "Q1"


def test_the_current_score_alone_after_blank_quarters_is_not_a_trend():
    assert trend_from_history([("Q1", None), ("Q2", None), ("now", 3.2)])["trend"] is None

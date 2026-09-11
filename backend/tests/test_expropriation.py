import datetime
from unittest.mock import MagicMock

from backend.expropriation import _cutoff_date, compute_suggested_flag


def _make_conn(fetchone_result):
    cur = MagicMock()
    cur.fetchone.return_value = fetchone_result
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    return conn, cur


def test_cutoff_date_regular_year():
    assert _cutoff_date(datetime.date(2026, 8, 2), 10) == datetime.date(2016, 8, 2)


def test_cutoff_date_leap_day_falls_back_to_feb_28():
    # 2028 is a leap year (Feb 29 exists); 10 years earlier, 2018, is not.
    assert _cutoff_date(datetime.date(2028, 2, 29), 10) == datetime.date(2018, 2, 28)


def test_cutoff_date_leap_to_leap_keeps_feb_29():
    # 2028 -> 2024 is also a leap year, so Feb 29 is valid in both.
    assert _cutoff_date(datetime.date(2028, 2, 29), 4) == datetime.date(2024, 2, 29)


def test_compute_suggested_flag_queries_with_correct_bounds():
    conn, cur = _make_conn((True,))
    as_of = datetime.date(2026, 8, 2)

    result = compute_suggested_flag(conn, "AGO", as_of, window_years=10)

    assert result is True
    params = cur.execute.call_args[0][1]
    assert params == ("AGO", as_of, datetime.date(2016, 8, 2))


def test_compute_suggested_flag_false_when_query_finds_nothing():
    conn, cur = _make_conn((False,))
    result = compute_suggested_flag(conn, "AGO", datetime.date(2026, 8, 2))
    assert result is False


def test_compute_suggested_flag_uses_custom_window():
    conn, cur = _make_conn((True,))
    as_of = datetime.date(2026, 8, 2)

    compute_suggested_flag(conn, "AGO", as_of, window_years=5)

    params = cur.execute.call_args[0][1]
    assert params[2] == datetime.date(2021, 8, 2)

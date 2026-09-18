"""
Tests for the expropriation precedent rules - Operating Reference v1.0, rule 5.

"Set to Y where, within 25 years, the state has nationalised or confiscated
foreign-held assets ... Record the event, year, sector and source. A flag with
no recorded precedent is not valid."

Run against a real in-memory SQLite table, not a mock, because two of these
are about what the SQL itself counts:

  * A VOIDED EVENT IS NOT A PRECEDENT. Undo voids, it never deletes; before
    2026-09-17 the suggestion query ignored voided_at, so an event someone had
    undone still turned the suggestion to Y.
  * THE WINDOW IS A PARAMETER - 25 years under the Operating Reference, where
    the register used 10 - and its edges are inclusive.
"""
import datetime as dt
import sqlite3

import pytest

from backend.expropriation import (
    compute_suggested_flag,
    count_precedents,
    flag_validity,
)

TODAY = dt.date(2026, 9, 17)


class _Conn:
    """sqlite3 with the `with conn.cursor() as cur` shape backend/db.py uses."""

    def __init__(self):
        self._db = sqlite3.connect(":memory:")
        self._db.execute("""CREATE TABLE expropriation_events (
            country_code TEXT, event_date TEXT, voided_at TEXT)""")

    def add(self, iso, date, voided=None):
        self._db.execute("INSERT INTO expropriation_events VALUES (?, ?, ?)",
                         (iso, date, voided))

    def cursor(self):
        db = self._db

        class _Cur:
            def __enter__(self):
                self.c = db.cursor()
                return self.c

            def __exit__(self, *a):
                self.c.close()
        return _Cur()


@pytest.fixture
def conn():
    return _Conn()


class TestPrecedentCount:
    def test_an_event_inside_the_window_counts(self, conn):
        conn.add("BFA", "2024-08-15")
        assert count_precedents(conn, "BFA", TODAY, window_years=25) == 1

    def test_a_voided_event_is_not_a_precedent(self, conn):
        conn.add("BFA", "2024-08-15", voided="2026-09-01T10:00:00Z")
        assert count_precedents(conn, "BFA", TODAY, window_years=25) == 0
        assert compute_suggested_flag(conn, "BFA", TODAY, window_years=25) is False

    def test_twenty_five_years_reaches_what_ten_did_not(self, conn):
        # 2005: outside the old 10-year window, inside the Operating Reference's.
        conn.add("COD", "2005-03-01")
        assert count_precedents(conn, "COD", TODAY, window_years=10) == 0
        assert count_precedents(conn, "COD", TODAY, window_years=25) == 1

    def test_the_window_edge_is_inclusive(self, conn):
        conn.add("GHA", "2001-09-17")          # exactly 25 years before
        conn.add("GHA", "2001-09-16")          # one day outside
        assert count_precedents(conn, "GHA", TODAY, window_years=25) == 1

    def test_a_future_dated_event_is_not_a_precedent(self, conn):
        conn.add("MLI", "2027-01-01")
        assert count_precedents(conn, "MLI", TODAY, window_years=25) == 0

    def test_other_countries_do_not_count(self, conn):
        conn.add("GAB", "2020-01-01")
        assert count_precedents(conn, "MLI", TODAY, window_years=25) == 0


class TestFlagValidity:
    def test_a_y_flag_with_a_precedent_is_valid(self):
        assert flag_validity(True, precedents=1) == "VALID"

    def test_a_y_flag_without_a_precedent_is_not_valid(self):
        # Burkina Faso, DR Congo, Ghana and Mali on 2026-09-17.
        assert flag_validity(True, precedents=0) == "NOT_VALID_NO_PRECEDENT"

    def test_an_n_flag_needs_no_precedent(self):
        assert flag_validity(False, precedents=0) == "NOT_FLAGGED"
        # A precedent with an N flag is a disagreement, not an invalid flag -
        # the officer may know the programme has ended.
        assert flag_validity(False, precedents=2) == "NOT_FLAGGED"

    def test_no_flag_recorded_at_all(self):
        assert flag_validity(None, precedents=3) == "NO_FLAG"

"""Storing a quarter: computed once, the current one rewritten, inputs kept.

The pure quarter maths is in test_quarter_history.py. What matters here is the
storage contract:

  * a CLOSED quarter is computed once and never again - the data it reads is
    append-only and dated, so recomputing it costs ten seconds to get the same
    number, and a quarter that could change was never history;
  * the CURRENT quarter is rewritten by whatever calculation happens last inside
    it [user: "it always takes the last calculated score of that quarter"];
  * the row carries the INPUTS, not just the score, because the History page's
    question is "what did the register know when it scored this quarter?";
  * a quarter the register could not score is stored as no score, for the same
    reason a computed one is stored.
"""
import datetime

from backend.score_history import (
    CARRIED,
    COLUMNS,
    ensure_history,
    read_points,
    read_quarter,
    record_quarter,
    stored_quarters,
    trend_for_all,
)

VERSION = "v2.0.0-operating-reference"
TODAY = datetime.date(2026, 9, 27)


def rows(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def test_every_market_gets_a_row_per_quarter_even_where_it_cannot_be_scored(seeded_db):
    """The seed carries no observations, so nothing scores - and that is stored."""
    built = ensure_history(seeded_db, VERSION, TODAY)
    assert built == ["2025Q4", "2026Q1", "2026Q2", "2026Q3"]

    markets = rows(seeded_db, "SELECT COUNT(*) FROM countries;")[0][0]
    assert rows(seeded_db, "SELECT COUNT(*) FROM quarterly_scores;")[0][0] == \
        markets * len(built)
    assert rows(seeded_db, "SELECT COUNT(*) FROM quarterly_scores "
                           "WHERE composite IS NOT NULL;")[0][0] == 0


def test_a_second_call_computes_nothing(seeded_db):
    ensure_history(seeded_db, VERSION, TODAY)
    assert ensure_history(seeded_db, VERSION, TODAY) == []


def test_each_row_names_what_was_held_at_its_current_value(seeded_db):
    ensure_history(seeded_db, VERSION, TODAY)
    assert {r[0] for r in rows(seeded_db, "SELECT DISTINCT carried FROM "
                                          "quarterly_scores;")} == {CARRIED}


def test_a_closed_quarter_reads_its_own_end_and_the_current_one_reads_today(seeded_db):
    ensure_history(seeded_db, VERSION, TODAY)
    held = dict(rows(seeded_db, "SELECT quarter, as_of_date FROM quarterly_scores "
                                "WHERE country_code = 'EGY';"))
    assert held["2026Q2"] == "2026-06-30"
    assert held["2026Q3"] == TODAY.isoformat()


def test_recording_the_current_quarter_replaces_it_and_leaves_the_rest(seeded_db):
    ensure_history(seeded_db, VERSION, TODAY)
    before = dict(rows(seeded_db, "SELECT quarter, calculated_at FROM "
                                  "quarterly_scores WHERE country_code = 'EGY';"))

    gathered = {"EGY": {"I": 3, "J": 3, "K": 3, "L": 3,
                        "composite": {"value": 3.0, "uncapped": 3.0,
                                      "capped": False, "missing": []},
                        "components": {}}}
    assert record_quarter(seeded_db, VERSION, gathered, TODAY) == "2026Q3"

    after = dict(rows(seeded_db, "SELECT quarter, composite FROM quarterly_scores "
                                 "WHERE country_code = 'EGY';"))
    assert after["2026Q3"] == 3.0
    assert after["2026Q2"] is None                      # untouched
    assert set(before) == set(after)                    # no quarter added


def test_the_row_carries_the_inputs_the_score_was_built_from(seeded_db):
    gathered = {"EGY": {"I": 2, "J": 3, "K": 4, "L": 3,
                        "composite": {"value": 3.0, "uncapped": 3.0,
                                      "capped": False, "missing": []},
                        "components": {
                            "rating": {"value": "B", "score": 3,
                                       "basis": "RECENT_WINDOW"},
                            "reserves": {"value": 4.2, "score": 4,
                                         "source": "OXFORD_ECONOMICS",
                                         "status": "PRIMARY"},
                            "depreciation": {"value": 1.5},
                            "depreciation_36m": {"value": 9.0},
                            "currency": 4,
                            "political_stability": {"value": 41.0},
                            "regulatory_quality": {"value": 38.0},
                            "rule_of_law": {"value": 36.0},
                            "flag": True, "flag_validity": "VALID",
                            "k_source": "REPATRIATION_SHEET"}}}
    record_quarter(seeded_db, VERSION, gathered, TODAY)
    row = read_quarter(seeded_db, VERSION, "2026Q3")[0]
    assert row["rating"] == "B" and row["rating_score"] == 3
    assert row["reserves_months"] == 4.2 and row["reserves_source"] == "OXFORD_ECONOMICS"
    assert row["depreciation_36m"] == 9.0 and row["currency_score"] == 4
    assert row["expropriation_flag"] == 1 and row["flag_validity"] == "VALID"
    # Every column the History page renders is present on the row it renders.
    for column, _heading in COLUMNS:
        assert column in row


def test_read_points_comes_back_oldest_first_and_labelled(seeded_db):
    ensure_history(seeded_db, VERSION, TODAY)
    points = read_points(seeded_db, VERSION, TODAY)["EGY"]
    assert [label for label, _ in points] == ["Q4 2025", "Q1 2026",
                                              "Q2 2026", "Q3 2026"]


def test_a_quarter_outside_the_window_is_not_read_back(seeded_db):
    ensure_history(seeded_db, VERSION, TODAY)
    assert "2020Q1" not in stored_quarters(seeded_db, VERSION)
    with seeded_db.cursor() as cur:
        cur.execute("INSERT INTO quarterly_scores (country_code, quarter, "
                    "quarter_end, methodology_version, as_of_date, composite) "
                    "VALUES ('EGY', '2020Q1', '2020-03-31', ?, '2020-03-31', 4.0);",
                    (VERSION,))
    seeded_db.commit()
    assert len(read_points(seeded_db, VERSION, TODAY)["EGY"]) == 4
    assert "2020Q1" in stored_quarters(seeded_db, VERSION)


def test_the_current_quarters_point_is_the_score_on_screen(seeded_db):
    """The stored row and the header come from one calculation; if a newer one
    has run since, the screen's number wins rather than the stored one."""
    ensure_history(seeded_db, VERSION, TODAY)
    gathered = {"EGY": {"composite": {"value": 2.5}}}
    trend = trend_for_all(seeded_db, VERSION, gathered, TODAY)["EGY"]
    assert trend["points"][-1] == ("Q3 2026", 2.5)
    # Every earlier quarter is blank on a seed-only database, so there is
    # nothing to compare against and the card says nothing rather than "Stable".
    assert trend["trend"] is None


def test_quarters_accumulate_and_nothing_is_dropped(seeded_db):
    """A register running for years keeps every quarter it ever scored.

    The trend reads a four-quarter window; the History page reads all of them,
    and the two must not be confused - [user] "in the future if we are in a new
    quarter in 2028 will the history include all the past quarters as well?".
    """
    from backend.score_history import all_points

    day = TODAY
    while day < datetime.date(2028, 7, 1):
        ensure_history(seeded_db, VERSION, day)
        day += datetime.timedelta(days=95)

    held = stored_quarters(seeded_db, VERSION)
    assert held[0] == "2028Q2" and held[-1] == "2025Q4"
    assert len(held) == len(set(held)) > 10          # nothing dropped, no repeats
    assert held == sorted(held, reverse=True)

    # The trend still looks at four; the page looks at everything.
    window = read_points(seeded_db, VERSION, datetime.date(2028, 6, 30))["EGY"]
    assert [label for label, _ in window] == ["Q3 2027", "Q4 2027",
                                              "Q1 2028", "Q2 2028"]
    assert len(all_points(seeded_db, VERSION)["EGY"]) == len(held)


def test_a_new_quarter_is_added_the_first_time_the_register_runs_inside_it(seeded_db):
    ensure_history(seeded_db, VERSION, datetime.date(2026, 12, 31))
    assert "2026Q4" in stored_quarters(seeded_db, VERSION)
    # Same quarter again: nothing new.
    assert ensure_history(seeded_db, VERSION, datetime.date(2026, 12, 31)) == []
    # One day later is a new quarter, and it is added.
    assert ensure_history(seeded_db, VERSION, datetime.date(2027, 1, 1)) == ["2027Q1"]


def test_a_rebuild_recomputes_closed_quarters_a_plain_call_does_not(seeded_db):
    """A source that starts publishing a finer series BACKFILLS: it adds points
    dated inside quarters already recorded. Normal runs leave a closed quarter
    alone; an ingestion asks for the rebuild, because the history is a
    reconstruction from dated data and has to follow it [2026-09-28]."""
    ensure_history(seeded_db, VERSION, TODAY)
    with seeded_db.cursor() as cur:
        cur.execute("UPDATE quarterly_scores SET composite = 9.9 WHERE quarter = '2026Q1';")
    seeded_db.commit()

    # A plain call sees every quarter present and changes nothing.
    assert ensure_history(seeded_db, VERSION, TODAY) == []
    with seeded_db.cursor() as cur:
        cur.execute("SELECT composite FROM quarterly_scores WHERE quarter='2026Q1' LIMIT 1;")
        assert cur.fetchone()[0] == 9.9

    # A rebuild recomputes them all.
    assert ensure_history(seeded_db, VERSION, TODAY, rebuild=True) == \
        ["2025Q4", "2026Q1", "2026Q2", "2026Q3"]
    with seeded_db.cursor() as cur:
        cur.execute("SELECT composite FROM quarterly_scores WHERE quarter='2026Q1' LIMIT 1;")
        assert cur.fetchone()[0] is None          # the seed alone scores nothing

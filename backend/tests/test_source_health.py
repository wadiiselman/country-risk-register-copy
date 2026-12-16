"""Source health: is each feed still delivering?

[user, 2026-12-12: "will these fixes be sustainable for a year at least? the
analyst will have the dashboard running". The honest answer for scraped
sources is that they WILL break again; what can be guaranteed is that a break
is visible the same day. The audit page showed each source's LAST run, which
says nothing about how long a source has been failing; this reads the last
SUCCESSFUL run too.]

Thresholds live in seed data (data_sources.refresh_expected_days), retirement
too (data_sources.retired_on), so neither is a typed number on the page.
"""
import datetime

from backend.source_health import source_health

NOW = datetime.datetime(2026, 12, 12, 12, 0)


def _src(code, expected=31, retired=None, name=None):
    return {"code": code, "name": name or code,
            "refresh_expected_days": expected, "retired_on": retired}


def _run(code, status, when):
    return {"source_code": code, "status": status, "retrieved_at": when}


def _one(sources, runs):
    (row,) = source_health(sources, runs, NOW)
    return row


def test_a_fresh_success_is_ok():
    row = _one([_src("FRED")], [_run("FRED", "SUCCESS", "2026-12-10T08:00:00Z")])
    assert row["state"] == "OK"
    assert row["days_since_success"] == 2


def test_a_failed_last_run_is_failing_and_says_since_when():
    """Failing since the first failure AFTER the last success, not the latest one."""
    row = _one([_src("TE")], [
        _run("TE", "SUCCESS", "2026-09-29T12:00:00Z"),
        _run("TE", "FAILED", "2026-11-01T12:00:00Z"),
        _run("TE", "FAILED", "2026-12-12T12:00:00Z"),
    ])
    assert row["state"] == "FAILING"
    assert row["failing_since"] == "2026-11-01"
    assert row["last_success"] == "2026-09-29"
    assert "2026-09-29" in row["message"]


def test_failing_beats_overdue():
    """A source that failed today is a stronger statement than one not run lately."""
    row = _one([_src("TE", expected=31)], [
        _run("TE", "SUCCESS", "2026-01-01T00:00:00Z"),
        _run("TE", "FAILED", "2026-12-12T00:00:00Z"),
    ])
    assert row["state"] == "FAILING"


def test_an_old_success_is_overdue():
    row = _one([_src("WB", expected=31)],
               [_run("WB", "SUCCESS", "2026-10-01T00:00:00Z")])
    assert row["state"] == "OVERDUE"
    assert row["days_since_success"] == 72


def test_the_threshold_is_the_sources_own():
    """An annual source refreshed 72 days ago is fine."""
    row = _one([_src("WGI", expected=120)],
               [_run("WGI", "SUCCESS", "2026-10-01T00:00:00Z")])
    assert row["state"] == "OK"


def test_no_threshold_means_never_overdue():
    row = _one([_src("X", expected=None)],
               [_run("X", "SUCCESS", "2020-01-01T00:00:00Z")])
    assert row["state"] == "OK"


def test_never_run():
    row = _one([_src("NEW")], [])
    assert row["state"] == "NEVER_RUN"
    assert row["last_success"] is None


def test_never_succeeded_but_tried():
    row = _one([_src("NEW")], [_run("NEW", "FAILED", "2026-12-12T00:00:00Z")])
    assert row["state"] == "FAILING"
    assert row["last_success"] is None
    assert "never" in row["message"].lower()


def test_a_retired_source_is_retired_whatever_its_runs_say():
    """TheGlobalEconomy: its last run FAILED, but it is not something to fix."""
    row = _one([_src("TGE", retired="2026-12-12")], [
        _run("TGE", "SUCCESS", "2026-09-29T12:00:00Z"),
        _run("TGE", "FAILED", "2026-12-12T12:00:00Z"),
    ])
    assert row["state"] == "RETIRED"
    assert row["last_success"] == "2026-09-29"
    assert "2026-09-29" in row["message"]


def test_a_stale_running_row_is_an_interrupted_run():
    """A run that died leaves RUNNING; a day later it is not still going."""
    row = _one([_src("OX")], [
        _run("OX", "SUCCESS", "2026-12-01T00:00:00Z"),
        _run("OX", "RUNNING", "2026-12-10T00:00:00Z"),
    ])
    assert row["state"] == "FAILING"


def test_a_running_row_from_today_is_not_a_failure():
    row = _one([_src("OX")], [
        _run("OX", "SUCCESS", "2026-12-01T00:00:00Z"),
        _run("OX", "RUNNING", "2026-12-12T09:00:00Z"),
    ])
    assert row["state"] == "OK"


def test_runs_arrive_in_any_order():
    row = _one([_src("TE")], [
        _run("TE", "FAILED", "2026-12-12T12:00:00Z"),
        _run("TE", "SUCCESS", "2026-09-29T12:00:00Z"),
    ])
    assert row["state"] == "FAILING"


def test_worst_first():
    rows = source_health(
        [_src("A"), _src("B"), _src("C", retired="2026-12-12")],
        [_run("A", "SUCCESS", "2026-12-11T00:00:00Z"),
         _run("B", "FAILED", "2026-12-11T00:00:00Z")],
        NOW)
    assert [r["code"] for r in rows] == ["B", "A", "C"]


# ------------------------------------------------------------------ the seed
def test_seed_sets_a_threshold_for_every_live_source(seeded_db):
    rows = seeded_db.execute(
        "SELECT code, refresh_expected_days, retired_on FROM data_sources").fetchall()
    live_without = [c for c, d, r in rows if r is None and d is None]
    # Sources that have no ingestor of their own (the workbook) may carry none;
    # every source an ingestor runs must.
    from backend.ingestion.registry import SOURCES
    run_codes = {s.code for s in SOURCES}
    assert not (run_codes & set(live_without)), live_without


def test_seed_retires_theglobaleconomy(seeded_db):
    (retired,) = seeded_db.execute(
        "SELECT retired_on FROM data_sources WHERE code = 'THEGLOBALECONOMY'").fetchone()
    assert retired == "2026-12-12"


def test_no_retired_source_is_still_run(seeded_db):
    from backend.ingestion.registry import SOURCES
    retired = {c for (c,) in seeded_db.execute(
        "SELECT code FROM data_sources WHERE retired_on IS NOT NULL")}
    assert retired, "the seed retires at least TheGlobalEconomy"
    assert not (retired & {s.code for s in SOURCES})


def test_nulls_read_through_pandas_are_not_values():
    """to_dict() turns NULL into NaN, and bool(nan) is True. Read through a
    DataFrame, a live source must not come back RETIRED or never-overdue."""
    import pandas as pd
    df = pd.DataFrame([
        {"code": "FRED", "name": "FRED", "refresh_expected_days": 45, "retired_on": None},
        {"code": "WB", "name": "WB", "refresh_expected_days": None, "retired_on": None},
    ])
    runs = pd.DataFrame([
        {"source_code": "FRED", "status": "SUCCESS", "retrieved_at": "2026-09-01T00:00:00Z"},
        {"source_code": "WB", "status": "SUCCESS", "retrieved_at": "2026-12-01T00:00:00Z"},
    ])
    rows = {r["code"]: r for r in source_health(
        df.to_dict("records"), runs.to_dict("records"), NOW)}
    assert rows["FRED"]["state"] == "OVERDUE"
    assert rows["WB"]["state"] == "OK"

"""The background refresh: what is due, one at a time, and what the page is told.

No test here reaches a source: the ingestors are replaced, the connection check
is passed in, and the register is a temporary one built from the real seed.
"""
import datetime
import subprocess
import sys
from pathlib import Path

import pytest

from backend import refresh
from backend.db import connect
from backend.ingestion.registry import BY_CODE, SOURCES

NOW = datetime.datetime(2026, 12, 15, 12, 0, tzinfo=datetime.timezone.utc)


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("OE_API_KEY", "x")
    monkeypatch.setenv("FRED_API_KEY", "x")


def ran(conn, code, days_ago, status="SUCCESS", hours=0):
    stamp = (NOW - datetime.timedelta(days=days_ago, hours=hours)
             ).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    conn.execute("INSERT INTO ingestion_runs (source_code, status, retrieved_at) "
                 "VALUES (?, ?, ?);", (code, status, stamp))
    conn.commit()


def due(conn):
    return {s.code for s in refresh.due_sources(conn, NOW)}


# ---- The list and the intervals --------------------------------------------

def test_every_source_has_an_interval_in_the_seed(seeded_db):
    every = dict(seeded_db.execute(
        "SELECT code, refresh_every_days FROM data_sources;").fetchall())
    for source in SOURCES:
        assert every[source.code] and every[source.code] >= 1, source.code


def test_a_source_is_refreshed_well_before_it_counts_as_overdue(seeded_db):
    for every, expected in seeded_db.execute(
            "SELECT refresh_every_days, refresh_expected_days FROM data_sources "
            "WHERE refresh_every_days IS NOT NULL;"):
        assert every < expected


def test_every_registered_ingestor_exists():
    import importlib
    for s in SOURCES:
        assert hasattr(getattr(importlib.import_module(s.module), s.cls), "run_sync")
        assert s.writes in ("observations", "ratings")


def test_the_same_day_is_not_due_and_the_next_morning_is(seeded_db):
    for s in SOURCES:
        ran(seeded_db, s.code, 0)
    assert due(seeded_db) == set()
    seeded_db.execute("DELETE FROM ingestion_runs;")
    for s in SOURCES:
        ran(seeded_db, s.code, 1)
    daily = {r[0] for r in seeded_db.execute(
        "SELECT code FROM data_sources WHERE refresh_every_days = 1;")}
    assert due(seeded_db) == daily


def test_what_moves_daily_is_refreshed_first(seeded_db):
    every = dict(seeded_db.execute(
        "SELECT code, refresh_every_days FROM data_sources;").fetchall())
    days = [every[s.code] for s in refresh.due_sources(seeded_db, NOW)]
    assert len(days) == len(SOURCES) and days == sorted(days)


def test_a_failure_is_retried_but_not_at_once(seeded_db):
    for s in SOURCES:
        ran(seeded_db, s.code, 0, hours=3)
    ran(seeded_db, "WIKIPEDIA", 2)                       # an older good run
    seeded_db.execute("DELETE FROM ingestion_runs WHERE source_code = 'WIKIPEDIA' "
                      "AND retrieved_at > '2026-12-14';")
    ran(seeded_db, "WIKIPEDIA", 0, "FAILED")
    assert "WIKIPEDIA" not in due(seeded_db)
    seeded_db.execute("DELETE FROM ingestion_runs WHERE status = 'FAILED';")
    ran(seeded_db, "WIKIPEDIA", 0, "FAILED", hours=2)
    assert "WIKIPEDIA" in due(seeded_db)


def test_an_interrupted_source_is_still_due(seeded_db):
    ran(seeded_db, "WIKIPEDIA", 0, "RUNNING")
    assert "WIKIPEDIA" in due(seeded_db)


def test_a_source_without_its_key_is_not_asked(seeded_db, monkeypatch):
    monkeypatch.delenv("OE_API_KEY")
    assert "OXFORD_ECONOMICS" not in due(seeded_db)
    assert refresh.run_source(BY_CODE["OXFORD_ECONOMICS"])["status"] == "SKIPPED"


# ---- An existing register is upgraded by itself -----------------------------

def test_a_database_from_before_is_prepared(seeded_db):
    seeded_db.execute("DROP TABLE refresh_runs;")
    seeded_db.execute("ALTER TABLE data_sources DROP COLUMN refresh_every_days;")
    seeded_db.execute("UPDATE data_sources SET refresh_expected_days = 99 "
                      "WHERE code = 'FRED';")
    seeded_db.commit()
    assert refresh.latest(seeded_db) is None
    assert refresh.has_work(seeded_db)
    refresh.prepare(seeded_db)
    assert refresh.latest(seeded_db) is None
    assert seeded_db.execute("SELECT refresh_every_days, refresh_expected_days FROM "
                             "data_sources WHERE code = 'FRED';").fetchone() == (7, 99), \
        "only the new column may be seeded; everything else is left as it stands"


# ---- One at a time ----------------------------------------------------------

def test_two_refreshes_cannot_run_together(tmp_path):
    a, b = (refresh.RefreshLock(tmp_path / "x.lock") for _ in range(2))
    assert a.acquire(wait=0)
    assert not b.acquire(wait=0)
    a.release()
    assert b.acquire(wait=0)
    b.release()


def test_a_killed_refresh_leaves_no_lock(tmp_path):
    """The window is closed mid-refresh: the next opening must be able to start."""
    path = tmp_path / "x.lock"
    child = subprocess.Popen(
        [sys.executable, "-c",
         "import sys, time; from backend.refresh import RefreshLock; "
         f"l = RefreshLock({str(path)!r}); print(l.acquire(wait=0), flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE, text=True, cwd=Path(refresh.PROJECT_ROOT))
    try:
        assert child.stdout.readline().strip() == "True"
        assert not refresh.RefreshLock(path).acquire(wait=0)
    finally:
        child.kill()
        child.wait()
    again = refresh.RefreshLock(path)
    assert again.acquire(wait=3)
    again.release()


# ---- The whole run ----------------------------------------------------------

@pytest.fixture
def register(seeded_db, tmp_path, monkeypatch):
    """`run` against a temporary register, with every ingestor replaced."""
    path = tmp_path / "seeded.db"
    monkeypatch.setattr(refresh, "get_db_connection", lambda: connect(str(path)))
    monkeypatch.setattr(refresh, "lock_path", lambda: tmp_path / "seeded.refresh.lock")
    calls = []

    def fake(source, everything=True):
        calls.append(source.code)
        ok = source.code != "WIKIPEDIA"
        c = connect(str(path))
        c.execute("INSERT INTO ingestion_runs (source_code, status) VALUES (?, ?);",
                  (source.code, "SUCCESS" if ok else "FAILED"))
        c.commit()
        c.close()
        return {"code": source.code, "label": source.label, "detail": "",
                "status": "SUCCESS" if ok else "FAILED", "added": 1}
    monkeypatch.setattr(refresh, "run_source", fake)
    monkeypatch.setattr(refresh, "recalculate", lambda conn: {"changed": 2})
    return seeded_db, calls


def test_one_failed_source_does_not_stop_the_rest(register):
    conn, calls = register
    out = refresh.run("TEST", everything=True, connection_check=lambda: True)
    assert calls == [s.code for s in SOURCES]
    assert out["status"] == "DONE" and out["done"] == out["total"] == len(SOURCES)
    assert out["scores_changed"] == 2
    said = refresh.notice(out, running=False, seen=0)
    assert said["kind"] == "ready" and "The update is done" in said["text"]
    assert "Wikipedia ratings" in said["text"] and "2 markets" in said["text"]


def test_no_connection_records_no_failed_source(register):
    conn, calls = register
    out = refresh.run("TEST", connection_check=lambda: False)
    assert out["status"] == "OFFLINE" and calls == []
    assert conn.execute("SELECT COUNT(*) FROM ingestion_runs;").fetchone()[0] == 0
    assert refresh.notice(out, False, 0)["kind"] == "problem"


def test_a_crash_is_recorded_and_releases_the_lock(register, monkeypatch):
    def broken(conn):
        raise RuntimeError("no")
    monkeypatch.setattr(refresh, "recalculate", broken)
    out = refresh.run("TEST", everything=True, connection_check=lambda: True)
    assert out["status"] == "FAILED"
    assert not refresh.is_running()
    assert refresh.notice(out, False, 0)["kind"] == "problem"


def test_missed_scores_are_calculated_at_the_next_opening(register):
    """Closed between the last source and the calculation: nothing is due, but the
    stored scores describe data older than the register holds."""
    conn, calls = register
    for s in SOURCES:
        conn.execute("INSERT INTO ingestion_runs (source_code, status) VALUES (?, 'SUCCESS');",
                     (s.code,))
    conn.commit()
    assert refresh.due_sources(conn) == []
    assert refresh.scores_behind(conn) and refresh.has_work(conn)
    out = refresh.run("TEST", connection_check=lambda: True)
    assert calls == [] and out["status"] == "DONE"


# ---- What the page says -----------------------------------------------------

def row(**k):
    return {"id": 5, "status": "DONE", "total": 2, "done": 2, "step": None,
            "results": [{"label": "FRED", "status": "SUCCESS"}], "scores_changed": 0, **k}


def test_the_update_button_waits_for_the_end():
    running = row(status="RUNNING", step="FRED", done=0)
    assert refresh.notice(running, True, 0)["kind"] == "running"
    assert "FRED (1 of 2)" in refresh.notice(running, True, 0)["text"]
    assert refresh.notice(row(), False, 4)["kind"] == "ready"


def test_a_refresh_already_shown_is_not_announced_again():
    assert refresh.notice(row(), False, 5) is None
    assert refresh.notice(None, False, 0) is None


def test_an_interrupted_refresh_claims_nothing():
    assert refresh.notice(row(status="RUNNING"), False, 0) is None
    assert refresh.notice(row(status="INTERRUPTED"), False, 0) is None


# ---- Exchange rates: recent days only, once the history is held -------------

def rate(conn, iso, day, run):
    mapping = conn.execute("SELECT id FROM source_indicator_mappings "
                           "WHERE source_code = 'FRANKFURTER';").fetchone()[0]
    conn.execute("INSERT INTO quantitative_observations (source_indicator_mapping_id, "
                 "country_code, as_of_date, value, ingestion_run_id) VALUES (?, ?, ?, 1.0, ?);",
                 (mapping, iso, day, run))


def test_a_market_without_history_forces_the_full_download(seeded_db):
    from backend.ingestion.frankfurter import FrankfurterIngestor
    today = datetime.date(2026, 12, 15)
    ingestor = FrankfurterIngestor()
    assert not ingestor.history_is_held(seeded_db, today)
    ran(seeded_db, "FRANKFURTER", 3)
    run = seeded_db.execute("SELECT id FROM ingestion_runs;").fetchone()[0]
    markets = [r[0] for r in seeded_db.execute("SELECT iso_code FROM countries;")]
    for iso in markets[1:]:
        rate(seeded_db, iso, "2023-01-02", run)
    assert not ingestor.history_is_held(seeded_db, today), "one market has no history"
    rate(seeded_db, markets[0], "2023-01-02", run)
    assert ingestor.history_is_held(seeded_db, today)
    assert not ingestor.history_is_held(seeded_db, today + datetime.timedelta(days=40)), \
        "the whole history is re-read once a month"


def test_the_short_window_outlasts_the_monthly_cycle():
    from backend.ingestion import frankfurter
    assert frankfurter.RECENT_DAYS > frankfurter.FULL_HISTORY_EVERY_DAYS + 7


# ---- Signals keep a real "before" -------------------------------------------

def test_an_unchanged_calculation_is_not_a_new_snapshot(seeded_db):
    from backend.operating_reference_inputs import gather_all
    from backend.score_snapshots import record_snapshot, snapshot_stamps
    version = "v2.0.0-operating-reference"
    gathered = gather_all(seeded_db)
    assert record_snapshot(seeded_db, version, gathered, only_if_changed=True)
    assert record_snapshot(seeded_db, version, gathered, only_if_changed=True) is None
    assert len(snapshot_stamps(seeded_db, version)) == 1
    iso = next(iter(gathered))
    # A restated rate that changes no score is not a development.
    parts = gathered[iso]["components"]
    nudged = {**parts, "depreciation_36m": {**(parts.get("depreciation_36m") or {}),
                                            "value": 1.234}}
    assert record_snapshot(seeded_db, version, {**gathered, iso: {
        **gathered[iso], "components": nudged}}, only_if_changed=True) is None
    gathered[iso] = {**gathered[iso], "I": (gathered[iso].get("I") or 0) + 1}
    assert record_snapshot(seeded_db, version, gathered, only_if_changed=True)


# ---- The dashboard -----------------------------------------------------------

def test_opening_the_page_never_runs_a_source_itself():
    """The one mistake that would bring back the frozen page."""
    app = (Path(refresh.PROJECT_ROOT) / "frontend" / "app.py").read_text(encoding="utf-8")
    assert "refresh.run(" not in app and "run_sync(" not in app
    assert app.count("refresh.run_source(") == 1, "only the single-source Run button"

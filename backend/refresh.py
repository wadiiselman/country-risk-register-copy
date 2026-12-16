"""Refresh the sources while the dashboard stays in use.

[user, 2026-12-15: "everytime I run in the terminal or the analyst clicks on the
icon, in the background the sources are refreshed but she can still use the
dashboard until the refresh is complete"]

    python -m backend.refresh            # what is due, by refresh_every_days
    python -m backend.refresh --all      # every source

This runs as its OWN PROCESS, started by the dashboard when a browser tab opens
(only if something is due) and by the audit page's button (everything). Both go
through `run`, so a refresh is one thing however it was started. Opening the
dashboard never waits for it: the page is drawn from what the register holds.

What makes that safe:

  * SQLite in WAL mode: readers are never blocked by the writer, and each
    ingestor fetches first and commits per market, so a save waits moments.
  * ONE AT A TIME, by an operating-system lock on a file beside the database.
    Windows releases it when the process ends, however it ends, so a closed
    window cannot leave the register believing a refresh is still running.
  * The scores are calculated once, after the last source. The dashboard serves
    its cached figures until the analyst presses the update button.
  * Interrupted: each finished source is already committed and the rest are still
    due, so the next opening carries on. If only the calculation was missed,
    `scores_behind` notices.

Progress and outcome are a row in `refresh_runs`, which is all the dashboard reads.
"""
from __future__ import annotations

import argparse
import datetime
import importlib
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from backend.config import PROJECT_ROOT, settings
from backend.db import get_db_connection
from backend.ingestion.registry import SOURCES, Source

# A source that just failed is not asked again on every click.
RETRY_FAILED_AFTER = datetime.timedelta(hours=1)
# Any answer from any of them means there is a connection. Through the same HTTP
# client as the ingestors, so an office proxy is treated the same way.
CONNECTION_CHECKS = ("https://api.worldbank.org/v2/country/TUN?format=json",
                     "https://api.frankfurter.dev/v2/currencies",
                     "https://en.wikipedia.org/robots.txt")


# ---- One at a time ---------------------------------------------------------

def lock_path() -> Path:
    return settings.database_path.with_suffix(".refresh.lock")


class RefreshLock:
    """An exclusive lock the operating system drops when the process ends."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else lock_path()
        self._file = None

    def acquire(self, wait: float = 3.0) -> bool:
        """True if taken. Waits a little: `is_running` holds it for an instant."""
        deadline = time.monotonic() + wait
        while True:
            handle = open(self.path, "a+b")
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._file = handle
                return True
            except OSError:
                handle.close()
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def release(self) -> None:
        if self._file is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self._file.close()
            self._file = None


def is_running() -> bool:
    probe = RefreshLock()
    if probe.acquire(wait=0):
        probe.release()
        return False
    return True


# ---- What is due -----------------------------------------------------------

def prepare(conn) -> None:
    """Give a database built before 2026-12-15 what this module reads.

    The published copy is updated with `git pull`, and nobody should have to run
    a setup script for the dashboard to open. Only additions, from the same two
    files that build a new database; no score, band or weight is reseeded.
    """
    columns = {r[1] for r in conn.execute("PRAGMA table_info(data_sources);")}
    has_table = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'refresh_runs';"
                             ).fetchone()
    if has_table and "refresh_every_days" in columns and conn.execute(
            "SELECT 1 FROM data_sources WHERE refresh_every_days IS NOT NULL;").fetchone():
        return
    from db.bootstrap import SEED_PATH, _statements, apply_schema, reconcile_columns
    apply_schema(conn)
    reconcile_columns(conn)
    for statement in _statements(SEED_PATH.read_text(encoding="utf-8")):
        if "SET refresh_every_days" in statement:
            conn.execute(statement)
    conn.commit()


def _when(stamp: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))


def due_sources(conn, now: Optional[datetime.datetime] = None) -> List[Source]:
    """Sources whose last good run is `refresh_every_days` or more days ago.

    Counted in calendar days HERE, not in hours: "once a day" must mean the
    morning after, even when yesterday's run finished at six in the evening.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    today = now.astimezone().date()
    every = {r[0]: r[1] for r in conn.execute(
        "SELECT code, refresh_every_days FROM data_sources WHERE retired_on IS NULL;")}
    good, newest = {}, {}
    for code, status, stamp in conn.execute(
            "SELECT source_code, status, retrieved_at FROM ingestion_runs "
            "ORDER BY retrieved_at, rowid;"):
        newest[code] = (status, _when(stamp))
        if status == "SUCCESS":
            good[code] = _when(stamp)
    due = []
    for source in SOURCES:
        days = every.get(source.code)
        # No key: asking would only fail, and would do so at every opening.
        if days is None or not source.has_key:
            continue
        last = good.get(source.code)
        if last and (today - last.astimezone().date()).days < days:
            continue
        status, at = newest.get(source.code, (None, None))
        if status == "FAILED" and now - at < RETRY_FAILED_AFTER:
            continue
        due.append(source)
    # What moves daily first: if the window is closed early, it is already in.
    return sorted(due, key=lambda s: every[s.code])


def scores_behind(conn) -> bool:
    """Did a source deliver after the scores were last calculated?"""
    codes = [s.code for s in SOURCES]
    newest = conn.execute(
        f"SELECT MAX(retrieved_at) FROM ingestion_runs WHERE status = 'SUCCESS' "
        f"AND source_code IN ({', '.join('?' for _ in codes)});", codes).fetchone()[0]
    scored = conn.execute("SELECT MAX(calculated_at) FROM composite_scores;").fetchone()[0]
    return bool(newest) and (not scored or _when(newest) > _when(scored))


def automatic() -> bool:
    """AUTO_REFRESH=off in .env stops the refresh at opening, never the button."""
    return os.environ.get("AUTO_REFRESH", "on").strip().lower() not in (
        "off", "0", "no", "false")


# ---- Doing it --------------------------------------------------------------

def online() -> bool:
    import httpx
    for url in CONNECTION_CHECKS:
        try:
            httpx.get(url, timeout=10.0)
            return True
        except httpx.HTTPError:
            continue
    return False


def run_source(source: Source, everything: bool = True) -> Dict[str, Any]:
    """Run one ingestor and report what the run actually RECORDED.

    Success is read back from ingestion_runs, not inferred from the absence of an
    exception: the ingestors catch their own failures and write FAILED.
    """
    result = {"code": source.code, "label": source.label, "status": "FAILED",
              "added": 0, "detail": ""}
    if not source.has_key:
        return {**result, "status": "SKIPPED", "detail": f"{source.key} is not set in .env"}
    table = ("sovereign_rating_observations" if source.writes == "ratings"
             else "quantitative_observations")
    newest = ("SELECT rowid, id, status, raw_payload_ref FROM ingestion_runs "
              "WHERE source_code = ? ORDER BY rowid DESC LIMIT 1;")
    conn = get_db_connection()
    try:
        before = conn.execute(newest, (source.code,)).fetchone()
        ingestor = getattr(importlib.import_module(source.module), source.cls)()
        # A source that can be asked for its recent past only, where the rest is
        # already held (frankfurter.py: four years a day is a gigabyte a season).
        if not everything and hasattr(ingestor, "history_is_held"):
            ingestor.recent_only = ingestor.history_is_held(conn)
        ingestor.run_sync()
        after = conn.execute(newest, (source.code,)).fetchone()
        if after is None or (before and after[0] == before[0]):
            return {**result, "detail": "no ingestion run was recorded"}
        added = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE ingestion_run_id = ?;",
                             (after[1],)).fetchone()[0]
        return {**result, "status": after[2], "added": added,
                "detail": "" if after[2] == "SUCCESS" else str(after[3] or "")[:400]}
    except Exception as error:          # a missing package, a withdrawn module
        traceback.print_exc()
        return {**result, "detail": f"{type(error).__name__}: {error}"[:400]}
    finally:
        conn.close()


def recalculate(conn) -> Dict[str, Any]:
    """Every composite from what is now held, the running quarter, the history,
    and the snapshot Signals compares. The refresh's last step, all in one place."""
    from backend.operating_reference_inputs import gather_all
    from backend.score_history import ensure_history, record_quarter
    from backend.score_snapshots import read_snapshot, record_snapshot, snapshot_stamps
    from backend.scoring.engine import calculate_operating_reference

    # The dashboard's own choice: the newest methodology that can band a score.
    version = conn.execute(
        "SELECT m.version FROM methodologies m WHERE EXISTS (SELECT 1 FROM tier_thresholds t "
        "WHERE t.methodology_version = m.version) ORDER BY m.created_at DESC LIMIT 1;"
    ).fetchone()[0]
    stamps = snapshot_stamps(conn, version)
    before = read_snapshot(conn, version, stamps[0]) if stamps else {}

    today = datetime.date.today()
    engine = calculate_operating_reference(today, version, conn=conn)
    gathered = gather_all(conn)
    quarter = record_quarter(conn, version, gathered)
    # A refresh can BACKFILL points dated inside quarters already recorded, so the
    # window is recomputed rather than left describing data no longer held.
    rebuilt = ensure_history(conn, version, rebuild=True)
    record_snapshot(conn, version, gathered, only_if_changed=True)
    changed = sum(1 for iso, record in gathered.items()
                  if iso in before
                  and before[iso]["composite"] != record["composite"]["value"])
    return {"scored": len(engine["stored"]), "incomplete": len(engine["incomplete"]),
            "quarter": quarter, "rebuilt": len(rebuilt), "changed": changed}


def run(started_by: str, everything: bool = False,
        connection_check: Callable[[], bool] = online) -> Optional[Dict[str, Any]]:
    """The whole refresh. None when there was nothing to do or one is running."""
    lock = RefreshLock()
    if not lock.acquire():
        print("A refresh is already running.")
        return None
    conn = get_db_connection()
    run_id = None

    def note(**fields) -> None:
        names = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE refresh_runs SET {names} WHERE id = ?;",
                     (*fields.values(), run_id))
        conn.commit()

    def finish(status: str, **fields) -> Dict[str, Any]:
        note(status=status, step=None, finished_at=datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), **fields)
        return latest(conn)

    try:
        prepare(conn)
        chosen = list(SOURCES) if everything else due_sources(conn)
        if not chosen and not scores_behind(conn):
            print("Every source is up to date.")
            return None
        # We hold the lock, so anything still marked RUNNING was cut short.
        conn.execute("UPDATE refresh_runs SET status = 'INTERRUPTED' WHERE status = 'RUNNING';")
        run_id = conn.execute(
            "INSERT INTO refresh_runs (started_by, status, total) VALUES (?, 'RUNNING', ?) "
            "RETURNING id;", (started_by, len(chosen))).fetchone()[0]
        conn.commit()

        if chosen and not connection_check():
            return finish("OFFLINE")
        results: List[Dict[str, Any]] = []
        for n, source in enumerate(chosen):
            note(step=source.label, done=n)
            print(f"--- {source.label}", flush=True)
            results.append(run_source(source, everything))
            note(results=json.dumps(results), done=n + 1)
        if not any(r["status"] == "SUCCESS" for r in results) and not scores_behind(conn):
            return finish("NOTHING")
        note(step="scores")
        # A connection of its own: gathering pins the latest observations to the
        # connection it reads through (backend/db.py).
        scoring = get_db_connection()
        try:
            scores = recalculate(scoring)
        finally:
            scoring.close()
        print(f"Recalculated: {scores}", flush=True)
        return finish("DONE", scores_changed=scores["changed"])
    except Exception:
        traceback.print_exc()
        if run_id is not None:
            conn.rollback()
            return finish("FAILED")
        raise
    finally:
        conn.close()
        lock.release()


# ---- What the dashboard calls ----------------------------------------------

def has_work(conn) -> bool:
    """Is it worth starting the process at all?"""
    try:
        return bool(due_sources(conn)) or scores_behind(conn)
    except Exception:
        return True                     # not prepared yet: `run` sees to it


def start_in_background(started_by: str, everything: bool = False) -> None:
    """Start `run` as a separate process and return at once.

    It shares the launcher's window, so closing that window stops it with the
    dashboard, and it runs below normal priority so the page stays quick.
    """
    command = [sys.executable, "-m", "backend.refresh", "--started-by", started_by]
    if everything:
        command.append("--all")
    env = {**os.environ, "DATABASE_PATH": str(settings.database_path),
           "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
    with open(settings.database_path.with_name("refresh.log"), "wb") as log:
        subprocess.Popen(command, cwd=PROJECT_ROOT, env=env, creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)


def latest(conn) -> Optional[Dict[str, Any]]:
    """The newest refresh on record, its results read. None if there is none."""
    try:
        cur = conn.execute("SELECT * FROM refresh_runs ORDER BY id DESC LIMIT 1;")
    except Exception:
        return None                     # a database not prepared yet
    row = cur.fetchone()
    if row is None:
        return None
    out = dict(zip([d[0] for d in cur.description], row))
    out["results"] = json.loads(out["results"]) if out["results"] else []
    return out


def notice(row: Optional[Dict[str, Any]], running: bool, seen: int) -> Optional[Dict[str, str]]:
    """What the dashboard says about the refresh, or None. Pure.

    `seen` is the id of the refresh whose data the page already shows. Kinds:
    "running", "ready" (the only one that offers the update button), "problem".
    """
    if running:
        if row is None or row["status"] != "RUNNING":
            return {"kind": "running", "text": "Checking the sources in the background. "
                                               "You can keep working."}
        if row["step"] == "scores":
            doing = "calculating the scores"
        elif row["step"]:
            doing = f"{row['step']} ({min(row['done'] + 1, row['total'])} of {row['total']})"
        else:
            doing = "checking the connection"
        return {"kind": "running", "text": f"Updating the data in the background: {doing}. "
                                           "You can keep working."}
    if row is None or row["id"] <= seen:
        return None
    if row["status"] == "OFFLINE":
        return {"kind": "problem", "text": "**No internet connection, so the data was not "
                "updated.** The dashboard shows the data it already holds and tries again "
                "the next time it is opened."}
    results = row["results"]
    missed = [r["label"] for r in results if r["status"] != "SUCCESS"]
    if row["status"] == "DONE":
        text = "**The update is done.** "
        good = len(results) - len(missed)
        if results:
            text += (f"{good} source{'' if good == 1 else 's'} refreshed. " if not missed else
                     f"{good} of {len(results)} sources refreshed; not refreshed: "
                     f"{', '.join(missed)}, where the earlier data stays. ")
        n = row["scores_changed"]
        if n is not None:
            text += ("No composite score changed." if n == 0 else
                     f"The composite score changed for {n} market{'' if n == 1 else 's'}.")
        return {"kind": "ready", "text": text.strip()}
    if row["status"] in ("NOTHING", "FAILED"):
        return {"kind": "problem", "text": "**The update did not work"
                + (f": {', '.join(missed)}" if missed else "")
                + ".** The dashboard shows the data it already holds. Details are on "
                "Data Ingestion Audit."}
    return None                         # interrupted: the next opening carries on


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Refresh the register's sources.")
    parser.add_argument("--all", action="store_true", help="every source, due or not")
    parser.add_argument("--started-by", default="TERMINAL")
    arguments = parser.parse_args()
    outcome = run(arguments.started_by, everything=arguments.all)
    if outcome:
        print(f"{outcome['status']}: " + ", ".join(
            f"{r['label']} {r['status']} (+{r['added']})" for r in outcome["results"]))

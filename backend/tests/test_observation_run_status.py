"""An observation run that wrote nothing has not succeeded.

[2026-12-12: TradingEconomics rebuilt its site, the country-list pages it
read stopped carrying a table, and every market raised NotAnIndicatorPage.
The run inserted 0 observations and was recorded SUCCESS - BaseIngestor
wrote SUCCESS whatever its fetches did. A source that has stopped answering
then reads green on the audit page, which for an analyst running the
dashboard alone is the worst way for it to fail.]

The rule mirrors ratings_run_status: nothing written is a failure, and so is
every fetch raising. Individual markets failing is news about those markets
and keeps the run green, but the reason is recorded.
"""
import httpx
import pytest
import requests

from backend.db import connect
from backend.ingestion import base
from backend.ingestion.base import BaseIngestor, observation_run_status


def test_a_normal_run_succeeds():
    status, reason = observation_run_status(attempts=54, failures=0, inserted=900)
    assert status == "SUCCESS"
    assert reason == ""


def test_writing_nothing_fails_even_without_errors():
    """An API that answers HTTP 200 with an empty body for every market."""
    status, reason = observation_run_status(attempts=54, failures=0, inserted=0)
    assert status == "FAILED"
    assert "0 observations" in reason
    assert "previous observations stand" in reason


def test_every_fetch_failing_fails_the_run():
    status, reason = observation_run_status(attempts=108, failures=108, inserted=0)
    assert status == "FAILED"
    assert "every fetch failed (108 of 108)" in reason


def test_some_markets_failing_stays_green_and_says_so():
    status, reason = observation_run_status(attempts=54, failures=3, inserted=500)
    assert status == "SUCCESS"
    assert "3 of 54" in reason


def test_attempting_nothing_fails():
    status, reason = observation_run_status(attempts=0, failures=0, inserted=0)
    assert status == "FAILED"


# ---------------------------------------------------- through run_sync itself
class _Fake(BaseIngestor):
    def __init__(self, behaviour):
        super().__init__("WORLD_BANK")
        self.behaviour = behaviour

    def fetch_and_parse(self, country_code, mapping):
        return self.behaviour(country_code, mapping)


@pytest.fixture
def db_file(seeded_db, tmp_path, monkeypatch):
    path = tmp_path / "seeded.db"
    monkeypatch.setattr(base, "get_db_connection", lambda: connect(str(path)))
    return path


def _last_status(path):
    conn = connect(str(path))
    try:
        return conn.execute(
            "SELECT status, raw_payload_ref FROM ingestion_runs "
            "WHERE source_code = 'WORLD_BANK' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()


def test_run_sync_records_failed_when_every_fetch_raises(db_file):
    def boom(country_code, mapping):
        raise ValueError("no country-list table on the page")

    _Fake(boom).run_sync()
    status, log = _last_status(db_file)
    assert status == "FAILED"
    assert "every fetch failed" in log


def test_run_sync_records_failed_when_nothing_is_returned(db_file):
    _Fake(lambda c, m: ([], "empty")).run_sync()
    status, _ = _last_status(db_file)
    assert status == "FAILED"


def test_run_sync_records_success_when_data_arrives(db_file):
    _Fake(lambda c, m: ([{"as_of_date": "2024-12-31", "value": 1.0}], "ok")).run_sync()
    status, _ = _last_status(db_file)
    assert status == "SUCCESS"


@pytest.mark.parametrize("error", [
    httpx.ReadTimeout("slow"), requests.ConnectionError("down"),
    httpx.HTTPStatusError("HTTP 500", request=httpx.Request("GET", "https://x.test"),
                          response=httpx.Response(500))])
def test_a_source_that_stopped_answering_is_not_asked_for_every_market(db_file, error):
    """54 markets at a five-minute timeout is hours behind one dead source, and
    the background refresh queues everything else behind it."""
    asked = []

    def silent(country, mapping):
        asked.append((mapping["id"], country))
        raise error
    _Fake(silent).run_sync()
    series = {m for m, _c in asked}
    assert len(asked) == base.UNREACHABLE_LIMIT * len(series)
    assert len(series) > 1, "the next series must still get its chance"
    assert _last_status(db_file)[0] == "FAILED"


def test_a_market_without_data_is_not_a_dead_source(db_file):
    """Any other error is about that market: the rest are still asked."""
    asked = []

    def odd(country, mapping):
        asked.append(country)
        raise ValueError("no such country")
    _Fake(odd).run_sync()
    conn = connect(str(db_file))
    markets = conn.execute("SELECT COUNT(*) FROM countries").fetchone()[0]
    conn.close()
    assert len(set(asked)) == markets


def test_a_missing_page_is_not_a_dead_source():
    response = requests.Response()
    response.status_code = 404
    assert not base.not_answering(requests.HTTPError("404", response=response))


def test_a_key_never_reaches_the_run_log(db_file, monkeypatch):
    """FRED takes its key in the address, and an HTTP error quotes the address."""
    monkeypatch.setenv("FRED_API_KEY", "abcdef0123456789")

    def leaky(country, mapping):
        raise ValueError("500 for https://x.test/?api_key=abcdef0123456789")
    _Fake(leaky).run_sync()
    log = _last_status(db_file)[1]
    assert "abcdef0123456789" not in log and "[FRED_API_KEY]" in log

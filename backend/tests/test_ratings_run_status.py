"""A scraped ratings run that parsed nothing has not succeeded.

[user, 2026-09-29: "is the scraping code for the sources in which we used
scraping like TradingEconomics dynamic and automated, meaning that if certain
values change in the future the data is extracted correctly?"]

The scrapers find their table by its HEADERS, not its position, so a value
changing or a column moving is handled. The failure they could NOT see was the
page changing shape: `find_ratings_table` returns None, which is a real state
for an unrated sovereign, so every market returned "no table", nothing failed,
nothing was inserted, and the run was recorded SUCCESS. The register would
simply stop learning about ratings, and the first visible symptom would be
scores ageing out of their eligibility window months later.
"""
import pytest

from backend.ingestion.base import ratings_run_status


def test_a_normal_run_succeeds():
    status, reason = ratings_run_status(attempted=54, parsed=38, failures=2)
    assert status == "SUCCESS"
    assert reason == ""


def test_a_run_that_found_no_table_anywhere_fails():
    """The whole point. 54 sovereigns do not become unrated between two runs."""
    status, reason = ratings_run_status(attempted=54, parsed=0, failures=0)
    assert status == "FAILED"
    assert "no ratings table" in reason
    assert "54" in reason


def test_the_reason_says_the_old_data_still_stands():
    """A failed run must not read as 'the register has lost its ratings'."""
    _status, reason = ratings_run_status(attempted=54, parsed=0, failures=0)
    assert "previous observations stand" in reason


def test_one_market_still_parsing_is_not_a_layout_change():
    """A single sovereign genuinely losing its table is news about that
    sovereign, not about the source - the run stays green."""
    status, _ = ratings_run_status(attempted=54, parsed=1, failures=0)
    assert status == "SUCCESS"


def test_every_market_failing_fails_the_run():
    status, reason = ratings_run_status(attempted=54, parsed=0, failures=54)
    assert status == "FAILED"
    assert "every market failed" in reason


def test_attempting_nothing_is_a_failure_not_a_quiet_success():
    """If the country index came back empty, the run did not happen."""
    status, reason = ratings_run_status(attempted=0, parsed=0, failures=0)
    assert status == "FAILED"
    assert "no market was attempted" in reason


@pytest.mark.parametrize("module_path", [
    "backend.ingestion.trading_economics",
])
def test_both_ratings_scrapers_use_the_rule(module_path):
    """One rule, not two that drift. (TheGlobalEconomy's scraper was removed
    on 2026-12-12 when the site discontinued its rating pages.)"""
    import importlib
    import inspect
    source = inspect.getsource(importlib.import_module(module_path))
    assert "ratings_run_status(" in source, f"{module_path} decides its own status"

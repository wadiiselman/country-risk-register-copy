"""
Tests for analyst edits, undo, and how they resolve against source data.

Three rules decided for this register, each of which is easy to get subtly
wrong and impossible to notice from the screen:

  * AN EDIT NEVER TOUCHES AN OBSERVATION. Editing writes an
    analyst_overrides row carrying the value it replaced. The observation
    underneath stays exactly what the source published, so "what did the
    source actually say" is always answerable.
  * UNDO VOIDS, IT NEVER DELETES. voided_at is stamped and the v_latest_*
    views skip the row, so whatever it replaced becomes effective again.
    The record that the change was made survives - an audit trail that can
    be erased answers "what does it say now" but not "what did it say in
    March, and who changed it".
  * RECENCY WINS. A later source value supersedes an earlier override, and
    an analyst value dated later than anything published supersedes the
    source. This is a deliberate reversal of the older "an override must
    never be reverted by a later sync" rule, decided 2026-09-10.
"""
import datetime

import pytest


NOW = "2026-09-10T12:00:00.000Z"


def _mapping_id(db, indicator="GDP_GROWTH"):
    return db.execute(
        "SELECT id FROM source_indicator_mappings WHERE indicator_code = ?",
        (indicator,)).fetchone()[0]


def _run_id(db):
    return db.execute(
        "INSERT INTO ingestion_runs (source_code, status) "
        "VALUES ('WORLD_BANK', 'SUCCESS') RETURNING id").fetchone()[0]


def _observe(db, country, date, value, indicator="GDP_GROWTH"):
    db.execute(
        "INSERT INTO quantitative_observations "
        "(source_indicator_mapping_id, country_code, as_of_date, value, "
        " source_vintage, ingestion_run_id) VALUES (?, ?, ?, ?, 'test', ?)",
        (_mapping_id(db, indicator), country, date, value, _run_id(db)))


def _override(db, country, date, value, was=None, indicator="GDP_GROWTH"):
    return db.execute(
        "INSERT INTO analyst_overrides "
        "(country_code, indicator_code, as_of_date, override_value, "
        " overridden_value, justification, analyst_id) "
        "VALUES (?, ?, ?, ?, ?, 'test reason', 'test-analyst') RETURNING id",
        (country, indicator, date, str(value),
         None if was is None else str(was))).fetchone()[0]


def _effective(db, country, date, indicator="GDP_GROWTH"):
    row = db.execute(
        "SELECT effective_value, source_type FROM v_effective_observations "
        "WHERE country_code = ? AND indicator_code = ? AND as_of_date = ?",
        (country, indicator, date)).fetchone()
    return row if row else (None, None)


def _latest(db, country, indicator="GDP_GROWTH"):
    """The value the register currently asserts: newest as-of date."""
    return db.execute(
        "SELECT as_of_date, effective_value, source_type "
        "FROM v_effective_observations "
        "WHERE country_code = ? AND indicator_code = ? "
        "ORDER BY as_of_date DESC LIMIT 1",
        (country, indicator)).fetchone()


# --------------------------------------------------------- an edit applies

def test_an_override_becomes_the_effective_value(seeded_db):
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "3.0"

    _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    value, source = _effective(seeded_db, "TUN", "2026-03-31")
    assert value == "4.5"
    assert source == "OVERRIDE"


def test_the_observation_underneath_is_untouched(seeded_db):
    """The source said 3.0 and must go on saying 3.0 forever."""
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    raw = seeded_db.execute(
        "SELECT value FROM quantitative_observations "
        "WHERE country_code = 'TUN' AND as_of_date = '2026-03-31'").fetchone()[0]
    assert raw == 3.0


def test_an_override_records_what_it_replaced(seeded_db):
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    was = seeded_db.execute(
        "SELECT overridden_value FROM analyst_overrides "
        "WHERE country_code = 'TUN'").fetchone()[0]
    assert was == "3.0", "the change log cannot explain itself without this"


# ------------------------------------------------------------------- undo

def test_voiding_an_override_restores_the_source_value(seeded_db):
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    override_id = _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "4.5"

    seeded_db.execute("UPDATE analyst_overrides SET voided_at = ?, voided_by = ? "
                      "WHERE id = ?", (NOW, "test-analyst", override_id))
    value, source = _effective(seeded_db, "TUN", "2026-03-31")
    assert value == "3.0", "undo must restore what the override replaced"
    assert source == "QUANTITATIVE"


def test_a_voided_override_is_still_on_the_record(seeded_db):
    """Undo must not be able to erase that the change happened."""
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    override_id = _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    seeded_db.execute("UPDATE analyst_overrides SET voided_at = ?, voided_by = ? "
                      "WHERE id = ?", (NOW, "test-analyst", override_id))
    row = seeded_db.execute(
        "SELECT override_value, justification, voided_by FROM analyst_overrides "
        "WHERE id = ?", (override_id,)).fetchone()
    assert row == ("4.5", "test reason", "test-analyst")


def test_voiding_an_assessment_restores_the_observation(seeded_db):
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    assessment_id = seeded_db.execute(
        "INSERT INTO analyst_assessments "
        "(country_code, indicator_code, as_of_date, value, justification, analyst_id) "
        "VALUES ('TUN', 'GDP_GROWTH', '2026-03-31', '9.9', 'x', 'a') RETURNING id"
    ).fetchone()[0]
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "9.9"

    seeded_db.execute("UPDATE analyst_assessments SET voided_at = ? WHERE id = ?",
                      (NOW, assessment_id))
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "3.0"


def test_undo_falls_back_to_an_earlier_override_not_straight_to_source(seeded_db):
    """Two overrides on the same date: undoing the newer leaves the older."""
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    _override(seeded_db, "TUN", "2026-03-31", 4.0, was=3.0)
    newer = _override(seeded_db, "TUN", "2026-03-31", 5.0, was=4.0)
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "5.0"

    seeded_db.execute("UPDATE analyst_overrides SET voided_at = ? WHERE id = ?",
                      (NOW, newer))
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "4.0"


# -------------------------------------------------------------- recency wins

def test_a_newer_source_value_supersedes_an_older_override(seeded_db):
    """By instruction (2026-09-10). The override still stands for ITS date -
    it is not erased, it is simply no longer the newest thing known."""
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    _observe(seeded_db, "TUN", "2026-06-30", 3.7)

    date, value, source = _latest(seeded_db, "TUN")
    assert (date, value, source) == ("2026-06-30", "3.7", "QUANTITATIVE")
    assert _effective(seeded_db, "TUN", "2026-03-31")[0] == "4.5"


def test_an_analyst_value_dated_later_than_the_source_wins(seeded_db):
    """The other half of the same rule: research newer than the feed stands."""
    _observe(seeded_db, "TUN", "2026-06-30", 3.7)
    _override(seeded_db, "TUN", "2026-08-31", 2.1, was=None)

    date, value, source = _latest(seeded_db, "TUN")
    assert (date, value, source) == ("2026-08-31", "2.1", "OVERRIDE")


def test_an_override_on_a_date_the_source_never_covered_is_visible(seeded_db):
    """Gap filling. v_effective_observations builds its key set from
    observations, assessments AND overrides; leaving overrides out meant a
    value could be written and then never appear anywhere."""
    _override(seeded_db, "TUN", "2027-01-31", 8.8, was=None)
    date, value, source = _latest(seeded_db, "TUN")
    assert (date, value, source) == ("2027-01-31", "8.8", "OVERRIDE")


# ------------------------------------------------------- no duplicate rows

def test_one_effective_row_per_key_after_an_edit(seeded_db):
    """Two mappings feed some indicators; an override must not fan out."""
    _observe(seeded_db, "TUN", "2026-03-31", 3.0)
    _override(seeded_db, "TUN", "2026-03-31", 4.5, was=3.0)
    n = seeded_db.execute(
        "SELECT COUNT(*) FROM v_effective_observations "
        "WHERE country_code = 'TUN' AND indicator_code = 'GDP_GROWTH' "
        "AND as_of_date = '2026-03-31'").fetchone()[0]
    assert n == 1

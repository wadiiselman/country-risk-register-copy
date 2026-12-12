"""Rating alerts: one row per action, and "new" means first seen.

[2026-12-12, user: "check pls"] Every run, and every source, stores the same
rating action again. With the copies left in, the last two rows of an agency's
history could be the SAME action and the alert compared it with itself: Kenya's
Moody's upgrade, two Mozambique downgrades and Zambia's S&P upgrade were all
missing from the list. And "new" read the latest retrieval, so after any
refresh every alert said it had just arrived.
"""
import datetime

from backend.signal_feed import _rating_signals


def _run(db, when):
    return db.execute("INSERT INTO ingestion_runs (source_code, status, retrieved_at) "
                      "VALUES ('TRADING_ECONOMICS', 'SUCCESS', ?) RETURNING id", (when,)
                      ).fetchone()[0]


def _action(db, run, rating, day):
    db.execute("INSERT INTO sovereign_rating_observations (country_code, agency, rating, "
               "as_of_date, source_code, ingestion_run_id) VALUES ('KEN', 'S&P', ?, ?, "
               "'TRADING_ECONOMICS', ?)", (rating, day, run))


def test_copies_of_one_action_do_not_hide_the_move(seeded_db):
    old = _run(seeded_db, "2026-09-01T00:00:00Z")
    new = _run(seeded_db, "2026-12-12T00:00:00Z")
    _action(seeded_db, old, "B-", "2025-03-01")
    _action(seeded_db, old, "B", "2026-08-01")      # the upgrade, first seen in September
    _action(seeded_db, new, "B-", "2025-03-01")      # both re-read in December
    _action(seeded_db, new, "B", "2026-08-01")
    (sig,) = _rating_signals(seeded_db, "KEN", datetime.date(2026, 12, 12))
    assert sig["headline"].startswith("B- → B")
    assert str(sig["retrieved_at"])[:10] == "2026-09-01"      # first seen, not re-read

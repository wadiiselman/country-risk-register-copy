"""
The scoring engine against a real database, end to end.

Every other test in this suite is either pure (band tables, date arithmetic)
or mocked. This one exercises the path the dashboard actually runs: view
cascade -> band lookup -> imputation -> weighted composite -> audit rows,
with SQL that has to be valid, not just plausible.

It also pins the two behaviours the SQLite migration could plausibly have
broken without any test failing: DATE columns come back as strings now, and
composite_score_inputs must still record which historical date an LOCF value
was carried from.
"""
import datetime

import pytest

from backend.scoring.engine import ScoringEngine

AS_OF = datetime.date(2026, 6, 1)
METHODOLOGY = "v1.0.0-draft"

# Seeded for KEN as of 2026-06-01 (workbook-transcribed), plus the two
# quantitative indicators this test supplies:
#   SOVEREIGN_RISK        'B-'       -> 3    weight 0.1665
#   REGULATORY_RISK       'Elevated' -> 3    weight 0.1667
#   TRANSFER_REPATRIATION '3'        -> 3    weight 0.1667
#   FX_CONVERTIBILITY     'Low'      -> 5    weight 0.1667  (fx_convertibility_regimes)
#   GDP_GROWTH            5.0        -> 5    weight 0.1667  (band: >= 4.0)
#   INFLATION             2.0        -> 5    weight 0.1667  (band: 0.0 - 3.0)
EXPECTED_INPUT_SCORES = {3.0: 3, 5.0: 3}  # three 3s and three 5s


def _add_observations(conn, country="KEN", as_of=AS_OF, gdp=5.0, inflation=2.0):
    """Insert one ingestion run plus GDP/inflation observations for it."""
    run_id = conn.execute(
        "INSERT INTO ingestion_runs (source_code, status) VALUES ('WORLD_BANK', 'SUCCESS') RETURNING id"
    ).fetchone()[0]
    for indicator, value in (("GDP_GROWTH", gdp), ("INFLATION", inflation)):
        mapping_id = conn.execute(
            "SELECT id FROM source_indicator_mappings WHERE source_code='WORLD_BANK' AND indicator_code=?",
            (indicator,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO quantitative_observations "
            "(source_indicator_mapping_id, country_code, as_of_date, value, source_vintage, ingestion_run_id) "
            "VALUES (?, ?, ?, ?, 'TEST', ?)",
            (mapping_id, country, as_of, value, run_id),
        )
    conn.commit()
    return run_id


def test_composite_is_the_weighted_average_of_its_inputs(seeded_db):
    _add_observations(seeded_db)
    engine = ScoringEngine(METHODOLOGY)
    score_id = engine.calculate_country_score(seeded_db, "KEN", AS_OF)

    inputs = seeded_db.execute(
        "SELECT normalized_value, weight_applied FROM composite_score_inputs WHERE composite_score_id = ?",
        (score_id,),
    ).fetchall()
    assert len(inputs) == 6, "one audit row per configured indicator"

    expected = round(
        sum(score * weight for score, weight in inputs) / sum(w for _, w in inputs), 1
    )
    stored = seeded_db.execute(
        "SELECT overall_score FROM composite_scores WHERE id = ?", (score_id,)
    ).fetchone()[0]
    assert stored == expected == 4.0


def test_every_input_is_attributed_to_its_source(seeded_db):
    _add_observations(seeded_db)
    score_id = ScoringEngine(METHODOLOGY).calculate_country_score(seeded_db, "KEN", AS_OF)

    rows = seeded_db.execute(
        """
        SELECT raw_value, normalized_value,
               quantitative_observation_id IS NOT NULL,
               analyst_assessment_id IS NOT NULL,
               analyst_override_id IS NOT NULL
        FROM composite_score_inputs WHERE composite_score_id = ?
        """,
        (score_id,),
    ).fetchall()

    raw_values = {r[0] for r in rows}
    assert {"B-", "Elevated", "3", "Low"} <= raw_values, "categorical values stored verbatim"

    # Three assessments, two observations, one FX regime (which has no FK
    # back to composite_score_inputs - a known gap, asserted so it is a
    # decision on record rather than a surprise).
    assert sum(r[3] for r in rows) == 3
    assert sum(r[2] for r in rows) == 2
    assert sum(1 for r in rows if not (r[2] or r[3] or r[4])) == 1


def test_locf_records_the_date_it_carried_forward_from(seeded_db):
    # Observations a year earlier than the scoring date: LOCF must find them
    # and say so. This is the assertion that would have caught DATE columns
    # coming back as strings.
    earlier = datetime.date(2025, 6, 1)
    _add_observations(seeded_db, as_of=earlier)
    score_id = ScoringEngine(METHODOLOGY).calculate_country_score(seeded_db, "KEN", AS_OF)

    imputed = seeded_db.execute(
        "SELECT imputation_applied FROM composite_score_inputs "
        "WHERE composite_score_id = ? AND is_imputed = 1",
        (score_id,),
    ).fetchall()
    assert len(imputed) == 2, "GDP_GROWTH and INFLATION carried forward"
    assert all(note[0] == "LOCF (Lookback from 2025-06-01)" for note in imputed)


def test_strict_indicator_with_no_data_fails_loudly(seeded_db):
    # A month after the seeded as-of date: every LOCF indicator still
    # resolves by carrying forward, but TRANSFER_REPATRIATION is STRICT and
    # has no assessment on that exact date. It must raise rather than drop
    # itself from the composite and let the remaining weights rescale - a
    # silently-five-input composite is the spreadsheet failure mode.
    _add_observations(seeded_db)
    with pytest.raises(ValueError, match="TRANSFER_REPATRIATION"):
        ScoringEngine(METHODOLOGY).calculate_country_score(
            seeded_db, "KEN", datetime.date(2026, 7, 1)
        )


def test_recalculating_the_same_date_replaces_rather_than_duplicates(seeded_db):
    _add_observations(seeded_db)
    engine = ScoringEngine(METHODOLOGY)
    first = engine.calculate_country_score(seeded_db, "KEN", AS_OF)
    second = engine.calculate_country_score(seeded_db, "KEN", AS_OF)

    assert first == second, "upsert on (country, date, methodology) returns the same row"
    assert seeded_db.execute(
        "SELECT COUNT(*) FROM composite_score_inputs WHERE composite_score_id = ?", (first,)
    ).fetchone()[0] == 6, "stale inputs cleared, not appended to"


def test_an_override_beats_the_assessment_it_replaces(seeded_db):
    _add_observations(seeded_db)
    engine = ScoringEngine(METHODOLOGY)
    before = seeded_db.execute(
        "SELECT overall_score FROM composite_scores WHERE id = ?",
        (engine.calculate_country_score(seeded_db, "KEN", AS_OF),),
    ).fetchone()[0]

    # 'Elevated' (3) -> 'Low' (5) on one of six roughly equal weights.
    seeded_db.execute(
        "INSERT INTO analyst_overrides "
        "(country_code, indicator_code, as_of_date, override_value, overridden_value, justification, analyst_id) "
        "VALUES ('KEN', 'REGULATORY_RISK', '2026-06-01', 'Low', 'Elevated', 'test', 'x')"
    )
    score_id = engine.calculate_country_score(seeded_db, "KEN", AS_OF)
    after = seeded_db.execute(
        "SELECT overall_score FROM composite_scores WHERE id = ?", (score_id,)
    ).fetchone()[0]

    assert after > before
    assert seeded_db.execute(
        "SELECT COUNT(*) FROM composite_score_inputs "
        "WHERE composite_score_id = ? AND analyst_override_id IS NOT NULL",
        (score_id,),
    ).fetchone()[0] == 1

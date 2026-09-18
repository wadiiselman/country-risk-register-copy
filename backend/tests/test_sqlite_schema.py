"""
Guards on db/schema.sql itself.

These exist because SQLite is permissive where Postgres was not, in two ways
that would fail silently rather than loudly:

  - foreign keys are ignored unless a per-connection pragma is set, so a
    forgotten pragma turns every REFERENCES clause into a comment;
  - a non-STRICT table stores 'oops' in a REAL column without complaint.

Both are the "derived value quietly drifts from its own rule" failure this
project exists to prevent, so they get tests rather than trust.
"""
import json
import sqlite3

import pytest


def test_foreign_keys_are_enforced_on_every_connection(seeded_db):
    assert seeded_db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_foreign_key_violation_is_rejected(empty_db):
    with pytest.raises(sqlite3.IntegrityError):
        empty_db.execute(
            "INSERT INTO analyst_assessments "
            "(country_code, indicator_code, as_of_date, value, justification, analyst_id) "
            "VALUES ('XXX', 'SOVEREIGN_RISK', '2026-06-01', 'BBB', 'no such country', 'x')"
        )


def test_strict_tables_reject_a_string_in_a_numeric_column(empty_db):
    # Without STRICT, SQLite stores this happily and the score silently
    # becomes the text 'not-a-number'.
    empty_db.execute("INSERT INTO countries (iso_code, name, region) VALUES ('KEN', 'Kenya', 'East Africa / KES')")
    empty_db.execute("INSERT INTO methodologies (version, name) VALUES ('v', 'v')")
    with pytest.raises(sqlite3.IntegrityError):
        empty_db.execute(
            "INSERT INTO composite_scores (country_code, as_of_date, methodology_version, overall_score) "
            "VALUES ('KEN', '2026-06-01', 'v', 'not-a-number')"
        )


def test_boolean_columns_reject_values_outside_0_1(empty_db):
    empty_db.execute("INSERT INTO countries (iso_code, name, region) VALUES ('KEN', 'Kenya', 'East Africa / KES')")
    with pytest.raises(sqlite3.IntegrityError):
        empty_db.execute(
            "INSERT INTO expropriation_flags (country_code, flag, as_of_date, created_by) "
            "VALUES ('KEN', 7, '2026-06-01', 'x')"
        )


def test_db_generated_ids_are_uuid4_shaped(empty_db):
    empty_db.execute("INSERT INTO data_sources (code, name) VALUES ('WB', 'World Bank')")
    row = empty_db.execute(
        "INSERT INTO ingestion_runs (source_code, status) VALUES ('WB', 'SUCCESS') RETURNING id"
    ).fetchone()
    new_id = row[0]
    assert len(new_id) == 36
    assert new_id[14] == "4", "version nibble"
    assert new_id[19] in "89ab", "variant nibble"


@pytest.mark.parametrize("view,columns", [
    ("v_latest_quantitative_observations",
     {"id", "source_indicator_mapping_id", "country_code", "as_of_date", "value",
      "source_vintage", "is_forecast", "ingestion_run_id", "retrieved_at",
      # [2026-09-11] the observation's unit and frequency AS PUBLISHED, for
      # sources whose unit varies by market (TradingEconomics).
      "unit", "frequency"}),
    ("v_latest_analyst_assessments",
     {"id", "country_code", "indicator_code", "as_of_date", "value", "justification",
      "analyst_id", "created_at"}),
    ("v_latest_analyst_overrides",
     {"id", "country_code", "indicator_code", "as_of_date", "override_value",
      "overridden_value", "justification", "analyst_id", "created_at"}),
    ("v_latest_expropriation_flags",
     {"id", "country_code", "flag", "notes", "as_of_date", "created_by", "created_at"}),
    ("v_effective_observations",
     {"country_code", "indicator_code", "as_of_date", "effective_value", "active_override_id",
      "active_assessment_id", "active_quantitative_observation_id", "source_type"}),
])
def test_view_exposes_expected_columns(seeded_db, view, columns):
    cur = seeded_db.execute(f"SELECT * FROM {view} LIMIT 1")
    assert {d[0] for d in cur.description} == columns


def test_effective_observations_prefers_override_then_assessment(seeded_db):
    # KEN/REGULATORY_RISK has a seeded assessment ('Elevated'). Adding an
    # override for the same key must win, and must record what it replaced -
    # the Override > Assessment > Observation cascade the engine depends on.
    before = seeded_db.execute(
        "SELECT effective_value, source_type FROM v_effective_observations "
        "WHERE country_code='KEN' AND indicator_code='REGULATORY_RISK' AND as_of_date='2026-06-01'"
    ).fetchone()
    assert before == ("Elevated", "ASSESSMENT")

    seeded_db.execute(
        "INSERT INTO analyst_overrides "
        "(country_code, indicator_code, as_of_date, override_value, overridden_value, justification, analyst_id) "
        "VALUES ('KEN', 'REGULATORY_RISK', '2026-06-01', 'Low', 'Elevated', 'test', 'x')"
    )
    after = seeded_db.execute(
        "SELECT effective_value, source_type FROM v_effective_observations "
        "WHERE country_code='KEN' AND indicator_code='REGULATORY_RISK' AND as_of_date='2026-06-01'"
    ).fetchone()
    assert after == ("Low", "OVERRIDE")


def test_reseeding_is_idempotent(seeded_db):
    """
    seed.sql is applied on every bootstrap. Re-applying it must not duplicate
    rows - the band table in particular has no plain UNIQUE constraint that
    could catch it (its uniqueness is a NULL-safe expression index), and it
    silently duplicated on every reseed for a while under Postgres.
    """
    from backend.tests.conftest import SEED_SQL

    tables = ["countries", "methodology_indicator_bands", "analyst_assessments",
              "tier_thresholds", "expropriation_flags", "fx_convertibility_regimes"]
    before = {t: seeded_db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    seeded_db.executescript(SEED_SQL)
    after = {t: seeded_db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    assert before == after


SOVEREIGN_CONFIG_ID = "a0000000-0000-0000-0000-000000000007"

# SPEC §3 band values that are outcomes of the rule, not agency ratings, so
# they have no place on a notch scale.
NON_RATING_BAND_VALUES = {"Old", "NA"}


def test_every_banded_agency_rating_has_a_notch(seeded_db):
    """
    The two seeded tables have to agree on their vocabulary. A rating that
    bands to a score but has no notch cannot be plotted or compared, and the
    UI would silently drop the action.
    """
    banded = {
        r[0] for r in seeded_db.execute(
            "SELECT input_value_exact FROM methodology_indicator_bands "
            "WHERE indicator_config_id = ? AND input_value_exact IS NOT NULL",
            (SOVEREIGN_CONFIG_ID,),
        ).fetchall()
    } - NON_RATING_BAND_VALUES
    scaled = {r[0] for r in seeded_db.execute(
        "SELECT rating FROM sovereign_rating_scale").fetchall()}
    assert banded - scaled == set(), "banded ratings with no notch"


def test_notch_order_never_contradicts_band_score(seeded_db):
    """
    The scale orders ratings *within* a band; it must never reorder them
    across bands. If a higher notch ever carried a worse band score, the
    chart and the register would be telling opposite stories.
    """
    contradictions = seeded_db.execute(
        """
        WITH scored AS (
            SELECT s.rating, s.notch, b.score
            FROM sovereign_rating_scale s
            JOIN methodology_indicator_bands b ON b.input_value_exact = s.rating
            WHERE b.indicator_config_id = ?
        )
        SELECT a.rating, a.notch, a.score, b.rating, b.notch, b.score
        FROM scored a JOIN scored b
          ON a.notch > b.notch AND a.score < b.score
        """,
        (SOVEREIGN_CONFIG_ID,),
    ).fetchall()
    assert contradictions == []


def test_the_two_agency_scales_align_where_spec_says_they_do(seeded_db):
    # SPEC.md §3: "Aaa=AAA, Ba1=BB+, B1=B+, Caa1=CCC+".
    for moodys, sp in (("Aaa", "AAA"), ("Ba1", "BB+"), ("B1", "B+"), ("Caa1", "CCC+")):
        row = seeded_db.execute(
            "SELECT notch, sp_equivalent FROM sovereign_rating_scale "
            "WHERE agency_scale = ? AND rating = ?", ("Moody's", moodys)).fetchone()
        sp_notch = seeded_db.execute(
            "SELECT notch FROM sovereign_rating_scale "
            "WHERE agency_scale = ? AND rating = ?", ("S&P", sp)).fetchone()[0]
        assert row[0] == sp_notch, f"{moodys} should sit at the same notch as {sp}"
        assert row[1] == sp, f"{moodys} should carry sp_equivalent {sp}"


def test_c_is_a_distinct_rating_on_each_scale(seeded_db):
    # 'C' exists on both scales, which is why the table is keyed by
    # (agency_scale, rating) rather than rating alone.
    rows = seeded_db.execute(
        "SELECT agency_scale FROM sovereign_rating_scale WHERE rating = 'C' "
        "ORDER BY agency_scale").fetchall()
    assert [r[0] for r in rows] == ["Moody's", "S&P"]


def test_duplicate_band_definition_is_rejected(seeded_db):
    config_id = seeded_db.execute(
        "SELECT id FROM methodology_indicator_configs WHERE indicator_code = 'GDP_GROWTH'"
    ).fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        seeded_db.execute(
            "INSERT INTO methodology_indicator_bands "
            "(indicator_config_id, lower_bound, upper_bound, input_value_exact, score) "
            "VALUES (?, 4.0, NULL, NULL, 1.0)",
            (config_id,),
        )


# --- is_forecast / source_params, added for Oxford Economics ingestion -----

def _one_observation(conn, **overrides):
    """Insert a minimal observation, returning its row. Helper for the two below."""
    mapping_id = conn.execute(
        "SELECT id FROM source_indicator_mappings WHERE indicator_code = 'GDP_GROWTH'"
    ).fetchone()[0]
    run_id = conn.execute(
        "INSERT INTO ingestion_runs (source_code, status) VALUES ('WORLD_BANK', 'SUCCESS') "
        "RETURNING id"
    ).fetchone()[0]
    columns = {
        "source_indicator_mapping_id": mapping_id,
        "country_code": "TUN",
        "as_of_date": "2026-03-31",
        "value": 4.61,
        "source_vintage": "test",
        "ingestion_run_id": run_id,
    }
    columns.update(overrides)
    names = ", ".join(columns)
    conn.execute(
        f"INSERT INTO quantitative_observations ({names}) "
        f"VALUES ({', '.join('?' * len(columns))})",
        tuple(columns.values()),
    )
    return conn.execute(
        "SELECT is_forecast FROM quantitative_observations WHERE ingestion_run_id = ?",
        (run_id,),
    ).fetchone()


def test_an_observation_is_measured_unless_it_says_otherwise(seeded_db):
    # World Bank and WGI never set this column; their rows must not become
    # forecasts by omission.
    assert _one_observation(seeded_db)[0] == 0


def test_is_forecast_rejects_anything_but_0_or_1(seeded_db):
    with pytest.raises(sqlite3.IntegrityError):
        _one_observation(seeded_db, is_forecast=2)


def test_oxford_request_codes_live_in_seed_data_not_in_python(seeded_db):
    # SPEC.md: no indicator mnemonics hardcoded. The databank and product
    # type that identify the series must be readable off the mapping row.
    params = seeded_db.execute(
        "SELECT source_params FROM source_indicator_mappings "
        "WHERE source_code = 'OXFORD_ECONOMICS' AND indicator_code = 'RESERVES_MONTHS_IMPORT'"
    ).fetchone()[0]
    parsed = json.loads(params)
    assert parsed["DatabankCode"] == "WDMacro"
    assert parsed["ProductTypeCode"] == "WMC"
    assert parsed["MeasureCode"] == "L"
    # Oxford files DR Congo under ZAR, the retired Zaire code. Requesting
    # COD returns nothing, with no error - so this override is what keeps
    # that country in the register rather than silently absent.
    assert parsed["RegionCodeOverrides"]["COD"] == "ZAR"


def test_reserves_are_no_longer_a_transcribed_assessment(seeded_db):
    # Superseded by real ingestion. If these came back, v_effective_observations
    # would rank the hand-typed value above the observed one.
    count = seeded_db.execute(
        "SELECT COUNT(*) FROM analyst_assessments "
        "WHERE indicator_code = 'RESERVES_MONTHS_IMPORT'"
    ).fetchone()[0]
    assert count == 0


# --- FX volatility bands live outside the scored methodology ---------------

def test_fx_volatility_bands_are_not_in_the_scored_methodology(seeded_db):
    """The bands must exist in seed data (SPEC.md: no band values in
    Python) WITHOUT being scored. backend/scoring/engine.py scores every
    indicator with a methodology_indicator_configs row for the active
    version, so a row under v1.0.0-draft would silently add a sixth input
    and move every country's composite."""
    scored = seeded_db.execute(
        "SELECT COUNT(*) FROM methodology_indicator_configs "
        "WHERE methodology_version = 'v1.0.0-draft' AND indicator_code = 'FX_VOLATILITY'"
    ).fetchone()[0]
    assert scored == 0

    parked = seeded_db.execute(
        "SELECT COUNT(*) FROM methodology_indicator_bands b "
        "JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id "
        "WHERE c.indicator_code = 'FX_VOLATILITY'"
    ).fetchone()[0]
    assert parked == 5, "the five volatility bands must be seeded"


def test_a_band_only_methodology_is_not_offered_for_scoring(seeded_db):
    """The dashboard picks a methodology by "has tier thresholds", because a
    methodology that cannot turn a composite into a band cannot score.

    Without this the FX volatility version sorted newest-first, became the
    default, and every country rendered with a null composite.
    """
    offered = [r[0] for r in seeded_db.execute(
        "SELECT m.version FROM methodologies m WHERE EXISTS ("
        "  SELECT 1 FROM tier_thresholds t WHERE t.methodology_version = m.version)"
    )]
    # The Operating Reference holds the composite bands since 2026-09-17;
    # v1.0.0-draft keeps its configs and history but no longer scores.
    assert "v2.0.0-operating-reference" in offered
    assert "v1.0.0-draft" not in offered
    assert "v1.1.0-fx-volatility-draft" not in offered


def test_the_scored_methodology_still_has_exactly_six_inputs(seeded_db):
    """A canary. Every new indicator is a chance to add a composite input by
    accident; this fails loudly when the count moves."""
    n = seeded_db.execute(
        "SELECT COUNT(*) FROM methodology_indicator_configs "
        "WHERE methodology_version = 'v1.0.0-draft'"
    ).fetchone()[0]
    assert n == 6


def test_reserves_and_fx_indicators_are_not_scored(seeded_db):
    """Everything added for cross-verification is display-only."""
    for code in ("RESERVES_MONTHS_IMPORT", "RESERVES_FX_USD",
                 "FX_RATE_USD", "SOVEREIGN_RATING_CREDR"):
        n = seeded_db.execute(
            "SELECT COUNT(*) FROM methodology_indicator_configs "
            "WHERE methodology_version = 'v1.0.0-draft' AND indicator_code = ?",
            (code,),
        ).fetchone()[0]
        assert n == 0, f"{code} must not be a composite input"

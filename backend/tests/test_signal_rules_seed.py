"""Every signal rule must name a real indicator and a legible threshold.

Seeded thresholds are only as trustworthy as the seed: a rule pointing at an
indicator that does not exist is a silent no-op, and a rule with no threshold on
either side can never fire. This is also what caught SOVEREIGN_RATING_EPRE - the
live register held the indicator for weeks while db/seed.sql never created it,
so a fresh clone would have skipped the series entirely.
"""
import pytest

from backend.signals import UP_BAD, UP_GOOD


def rows(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def test_the_seed_carries_rules(seeded_db):
    assert len(rows(seeded_db, "SELECT * FROM signal_rules;")) >= 15


def test_every_rule_points_at_an_indicator_the_seed_defines(seeded_db):
    missing = rows(seeded_db, """
        SELECT r.indicator_code FROM signal_rules r
        LEFT JOIN indicator_definitions d ON d.code = r.indicator_code
        WHERE d.code IS NULL;""")
    assert missing == []


def test_every_rule_can_actually_fire(seeded_db):
    for rule in rows(seeded_db, "SELECT * FROM signal_rules;"):
        assert rule["red_move"] is not None or rule["green_move"] is not None, rule
        assert rule["window_days"] > 0
        assert rule["tolerance_days"] >= 0
        assert rule["direction"] in (UP_GOOD, UP_BAD), rule
        assert rule["measure"] in ("PCT", "ABS", "CATEGORY", "NOTCH"), rule
        assert rule["role"] in ("scored", "context"), rule


def test_thresholds_are_positive_sizes_not_signed(seeded_db):
    """Direction decides the sign; a negative threshold would invert a rule."""
    for rule in rows(seeded_db, "SELECT * FROM signal_rules;"):
        for side in ("red_move", "green_move"):
            assert rule[side] is None or rule[side] > 0, (rule["indicator_code"], side)


def test_the_composite_inputs_are_all_watched(seeded_db):
    """Anything the score is built from must be able to raise an alert."""
    watched = {r["indicator_code"] for r in rows(seeded_db, "SELECT indicator_code FROM signal_rules;")}
    for code in ("RESERVES_MONTHS_IMPORT", "POLITICAL_STABILITY_WGI",
                 "REGULATORY_QUALITY_WGI", "RULE_OF_LAW_WGI", "FX_RATE_USD",
                 "REPATRIATION_RISK_SCORE"):
        assert code in watched, code


def test_a_rule_that_watches_bands_has_a_band_table(seeded_db):
    for rule in rows(seeded_db, """
            SELECT indicator_code, band_indicator FROM signal_rules
            WHERE watch_bands = 1;"""):
        code = rule["band_indicator"] or rule["indicator_code"]
        bands = rows(seeded_db, f"""
            SELECT b.score FROM methodology_indicator_bands b
            JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
            WHERE c.indicator_code = '{code}';""")
        assert bands, f"{rule['indicator_code']} watches bands that do not exist ({code})"


def test_the_three_governance_scores_share_one_band_table(seeded_db):
    """SPEC.md: one table for political stability, regulatory quality and rule
    of law, so governance is banded the same way wherever it is read."""
    named = {r["indicator_code"]: r["band_indicator"] for r in rows(
        seeded_db, "SELECT indicator_code, band_indicator FROM signal_rules;")}
    for code in ("POLITICAL_STABILITY_WGI", "REGULATORY_QUALITY_WGI", "RULE_OF_LAW_WGI"):
        assert named[code] == "WGI_GOVERNANCE_SCORE"

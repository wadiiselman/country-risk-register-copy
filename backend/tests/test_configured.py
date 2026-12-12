"""The configuration panel's scoring rules - docs/configuration_panel.md.

[user, 2026-12-12] Default stays the Operating Reference formula; a custom
configuration is a weighted average with an 80% coverage floor; the
expropriation cap always applies; weights in basis points summing to 10000.
"""
import datetime
import json

import pytest

from backend.configurations import assign, assignments_at, catalogue, create_configuration
from backend.scoring.configured import (
    TOTAL_BP, default_weights, dimension_totals, governance_share, indicator_scores,
    validate_weights, weighted_composite,
)

W = {"political_stability": 5000, "rule_of_law": 5000}


# ------------------------------------------------------------ the arithmetic
def test_weighted_average_rounded_half_up():
    r = weighted_composite({"political_stability": 3, "rule_of_law": 4},
                           {"political_stability": 7500, "rule_of_law": 2500}, 0.8, None)
    assert r["value"] == 3.3                  # 3.25 -> 3.3, Excel's ROUND
    assert r["coverage"] == 1.0 and r["partial"] is False


def test_partial_above_the_floor_spreads_the_missing_weight():
    w = {"a": 4250, "b": 4250, "c": 1500}
    r = weighted_composite({"a": 4, "b": 2, "c": None}, w, 0.8, None)
    assert r["value"] == 3.0 and r["partial"] is True
    assert r["missing"] == ["c"] and r["coverage"] == pytest.approx(0.85)


def test_below_the_floor_there_is_no_composite():
    r = weighted_composite({"a": 4, "b": None}, {"a": 7000, "b": 3000}, 0.8, None)
    assert r["value"] is None and r["missing"] == ["b"]


def test_the_expropriation_cap_applies_outside_the_weights():
    r = weighted_composite({"political_stability": 5, "rule_of_law": 5}, W, 0.8, "VALID")
    assert r["value"] == 2.5 and r["uncapped"] == 5.0 and r["capped"] is True


def test_a_flag_without_a_precedent_does_not_cap():
    r = weighted_composite({"political_stability": 5, "rule_of_law": 5}, W, 0.8,
                           "NOT_VALID_NO_PRECEDENT")
    assert r["value"] == 5.0


def test_indicator_scores_read_what_the_gatherer_scored():
    record = {"K": 3, "components": {"rating": {"score": 2}, "reserves": {"score": 4},
                                     "volatility_12m": {"score": 5},
                                     "control_of_corruption": {"score": float("nan")}}}
    s = indicator_scores(record)
    assert (s["sovereign_rating"], s["reserve_cover"], s["repatriation"],
            s["fx_volatility_12m"]) == (2, 4, 3, 5)
    assert s["control_of_corruption"] is None          # NaN from pandas is missing


# ------------------------------------------------------------ validation
CAT = [{"score_key": "a", "label": "A", "eligible": 1},
       {"score_key": "b", "label": "B", "eligible": 1},
       {"score_key": "g", "label": "GDP", "eligible": 0, "note": "no bands"}]


def test_weights_must_total_exactly_100_percent():
    errs = validate_weights({"a": 5000, "b": 4000}, CAT)
    assert errs and "10.00% is unassigned" in errs[0]
    errs = validate_weights({"a": 6000, "b": 5000}, CAT)
    assert "10.00% too much" in errs[0]
    assert validate_weights({"a": 5000, "b": 5000}, CAT) == []


def test_an_ineligible_indicator_is_refused():
    errs = validate_weights({"a": 5000, "g": 5000}, CAT)
    assert any("GDP cannot be weighted" in e for e in errs)


def test_nothing_selected():
    assert validate_weights({}, CAT)


# ------------------------------------------------------------ the seed
def test_default_weights_are_the_operating_reference_equivalent(seeded_db):
    cat = catalogue(seeded_db)
    w = default_weights(cat)
    assert sum(w.values()) == TOTAL_BP
    assert dimension_totals(w, cat) == {"I": 2500, "J": 2500, "K": 2500, "L": 2500}
    assert w["depreciation_3m"] == w["depreciation_36m"] == 625
    assert governance_share(w, cat) == 3750          # PS + RQ + RL
    assert validate_weights(w, cat) == []


def test_every_catalogue_key_is_one_the_scorer_reads(seeded_db):
    readable = set(indicator_scores({}))
    for c in catalogue(seeded_db):
        if c["eligible"]:
            assert c["score_key"] in readable, c["score_key"]


def test_every_eligible_indicator_has_a_seeded_band_table(seeded_db):
    for c in catalogue(seeded_db):
        if c["eligible"]:
            n = seeded_db.execute(
                "SELECT COUNT(*) FROM methodology_indicator_configs WHERE indicator_code = ?",
                (c["band_table"],)).fetchone()[0]
            assert n, f"{c['score_key']}: no band table {c['band_table']}"


def test_the_expropriation_flag_is_not_weightable(seeded_db):
    assert not any("exprop" in c["score_key"] for c in catalogue(seeded_db))


# ------------------------------------------------------------ assignments
TODAY = datetime.date(2026, 12, 12)


def _config(db):
    cid = create_configuration(db, "Test", {"political_stability": 5000, "rule_of_law": 5000},
                               "testing", "analyst")
    db.commit()
    return cid


def test_an_assignment_holds_from_its_date(seeded_db):
    cid = _config(seeded_db)
    assign(seeded_db, ["EGY"], cid, "trial", "analyst", TODAY)
    seeded_db.commit()
    assert assignments_at(seeded_db, TODAY).get("EGY") == cid
    assert "EGY" not in assignments_at(seeded_db, TODAY - datetime.timedelta(days=1))


def test_reset_to_default_and_undo_of_the_reset(seeded_db):
    cid = _config(seeded_db)
    assign(seeded_db, ["EGY"], cid, "trial", "analyst", TODAY)
    assign(seeded_db, ["EGY"], None, "back to default", "analyst", TODAY)
    seeded_db.commit()
    assert assignments_at(seeded_db, TODAY)["EGY"] is None          # the default
    seeded_db.execute("UPDATE configuration_assignments SET voided_at = 'x' "
                      "WHERE configuration_id IS NULL")
    assert assignments_at(seeded_db, TODAY)["EGY"] == cid           # undone: custom again


def test_an_invalid_configuration_is_never_stored(seeded_db):
    with pytest.raises(ValueError, match="unassigned"):
        create_configuration(seeded_db, "Bad", {"political_stability": 4000}, "x", "a")
    with pytest.raises(ValueError, match="reason"):
        create_configuration(seeded_db, "No reason",
                             {"political_stability": 10000}, "  ", "a")


def test_no_assignment_means_the_default_formula(seeded_db):
    from backend.operating_reference_inputs import gather_all
    for record in gather_all(seeded_db, TODAY).values():
        assert record["configuration"] is None
        assert record["composite"] == record["default_composite"]


# ------------------------------------------------------------ restatement
def test_a_reweighting_is_split_from_what_happened_in_the_country(seeded_db):
    """[user] "what happens when the analyst changes the indicators and weights?"
    The earlier inputs are re-scored under the new configuration: the data
    effect is graded, the method effect is reported apart."""
    from backend.score_snapshots import restate
    from backend.severity import compare_snapshots
    cid = _config(seeded_db)
    version = "v2.0.0-operating-reference"
    scores = {"political_stability": 3, "rule_of_law": 3}
    before = {"EGY": {"composite": 3.5, "band": "Good", "appetite_tier": "Standard",
                      "configuration": "operating-reference",
                      "inputs": json.dumps({"scores": scores, "flag_validity": None})}}
    after = {"EGY": {"composite": 3.0, "band": "Moderate", "appetite_tier": None,
                     "configuration": cid}}
    restated, effects = restate(seeded_db, version, before, after)
    assert restated["EGY"]["composite"] == 3.0         # same data under the new weights
    assert effects[0]["composite_before"] == 3.5 and effects[0]["restated"] == 3.0
    assert compare_snapshots(restated, after, {}) == []   # nothing happened in Egypt

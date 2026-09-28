"""A value that stands on a weaker basis must say so.

The register flagged this for reserves only. These tests pin the same treatment
for every dimension, and - the point of the exercise - pin what is NOT flagged:
a market scored the ordinary way must not appear on the worklist, or the
worklist stops being read.
"""
from backend.attention import REASONS, attention_reasons, needs_attention


def record(**over):
    """A market with nothing wrong: every dimension on its usual basis."""
    base = {
        "I": 3, "J": 3, "K": 3, "L": 3,
        "composite": {"value": 3.0, "missing": []},
        "components": {
            "reserves": {"flag": "OK", "value": 4.2},
            "rating": {"basis": "RECENT_WINDOW", "value": "B+"},
            "rating_gap": None,
            "depreciation": {"score": 4},
            "depreciation_36m": {"score": 4},
            "repatriation": {"floor": False},
            "k_source": "REPATRIATION_SHEET",
            "flag_validity": None,
        },
    }
    base["components"].update(over.pop("components", {}))
    base.update(over)
    return base


def test_a_market_on_the_usual_basis_is_not_flagged():
    assert attention_reasons(record()) == []
    assert needs_attention(record()) is False


def test_reserves_keep_the_two_states_the_register_already_had():
    assert attention_reasons(record(components={"reserves": {"flag": "INPUT_NEEDED"}})) \
        == ["RESERVES_INPUT"]
    assert attention_reasons(record(components={"reserves": {"flag": "REVIEW"}})) \
        == ["RESERVES_FALLBACK"]


def test_a_sovereign_scored_on_the_dsa_is_flagged():
    assert attention_reasons(record(components={"rating": {"basis": "LIC_DSA"}})) \
        == ["SOVEREIGN_DSA"]


def test_a_sovereign_with_neither_rating_nor_dsa_is_flagged():
    assert attention_reasons(record(components={"rating_gap": "NO_RATING"})) \
        == ["SOVEREIGN_NONE"]


def test_a_currency_limb_measured_on_one_leg_is_flagged():
    """Zimbabwe: the ZiG series does not reach 36 months back, so the limb is
    the 3-month figure alone."""
    assert attention_reasons(record(components={"depreciation_36m": {"score": None}})) \
        == ["CURRENCY_ONE_LIMB"]


def test_no_depreciation_at_all_is_not_a_one_limb_flag():
    """Nothing to measure is the composite's problem, not a weaker basis."""
    reasons = attention_reasons(record(
        components={"depreciation": {"score": None}, "depreciation_36m": {"score": None}}))
    assert "CURRENCY_ONE_LIMB" not in reasons


def test_a_floor_convertibility_score_is_flagged_and_a_missing_one_differently():
    assert attention_reasons(record(components={"repatriation": {"floor": True}})) \
        == ["CONVERTIBILITY_FLOOR"]
    assert attention_reasons(record(K=None, composite={"value": None, "missing": ["K"]})) \
        == ["CONVERTIBILITY_NONE", "COMPOSITE_INCOMPLETE"]


def test_a_flag_without_a_precedent_is_flagged():
    assert attention_reasons(record(
        components={"flag_validity": "NOT_VALID_NO_PRECEDENT"})) == ["EXPROPRIATION_NOT_VALID"]


def test_reasons_come_back_in_a_fixed_order():
    every = record(
        K=None,
        composite={"value": None, "missing": ["K"]},
        components={"reserves": {"flag": "REVIEW"}, "rating": {"basis": "LIC_DSA"},
                    "rating_gap": "NO_RATING", "depreciation_36m": {"score": None},
                    "flag_validity": "NOT_VALID_NO_PRECEDENT"})
    reasons = attention_reasons(every)
    assert reasons == [k for k in REASONS if k in set(reasons)]
    # reserves, both sovereign states, the currency limb, no convertibility,
    # the invalid flag, and the incomplete composite that follows from it.
    assert len(reasons) == 7


def test_an_empty_record_asks_for_nothing_rather_than_raising():
    assert attention_reasons({}) == ["CONVERTIBILITY_NONE"]


# ---- Per indicator, the shape the filters use ---------------------------

from backend.attention import INPUT, OK, REVIEW, indicator_status, status_text


def test_a_clean_market_is_OK_on_every_indicator():
    assert set(indicator_status(record()).values()) == {OK}
    assert status_text(record()) == ""


def test_each_indicator_reports_its_own_state():
    statuses = indicator_status(record(
        components={"reserves": {"flag": "INPUT_NEEDED"},
                    "rating": {"basis": "LIC_DSA"},
                    "repatriation": {"floor": True}}))
    assert statuses["reserves"] == INPUT
    assert statuses["sovereign"] == REVIEW
    assert statuses["convertibility"] == REVIEW
    assert statuses["currency"] == OK


def test_no_figure_at_all_beats_a_weaker_basis():
    """INPUT over REVIEW: "there is nothing" is the stronger statement."""
    statuses = indicator_status(record(
        components={"depreciation": {"score": None},
                    "depreciation_36m": {"score": None}}))
    assert statuses["currency"] == INPUT


def test_one_limb_is_review_not_input():
    assert indicator_status(record(
        components={"depreciation_36m": {"score": None}}))["currency"] == REVIEW


def test_a_stale_rating_needs_review():
    assert indicator_status(record(
        components={"rating": {"basis": "RECENT_WINDOW", "stale": True}}))["sovereign"] == REVIEW


def test_status_text_names_only_what_is_not_ok():
    text = status_text(record(components={"reserves": {"flag": "REVIEW"}}))
    assert text.startswith("Reserves cover: needs review")
    assert "Sovereign" not in text

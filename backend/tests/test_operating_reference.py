"""Operating Reference v1.0 composite formula - section 3 of the document."""
import math

import pytest

from backend.scoring.operating_reference import (
    EXPROPRIATION_CAP, composite, currency_score, dimension_i, dimension_j, dimension_l,
    round_half_up, rounddown_average)


# ---- ROUNDDOWN(AVERAGE(a, b), 0) -----------------------------------------
@pytest.mark.parametrize("a, b, expected", [
    (5, 5, 5), (5, 4, 4), (4, 3, 3), (2, 1, 1), (1, 1, 1), (3, 5, 4),
])
def test_pair_average_takes_the_lower_level(a, b, expected):
    assert rounddown_average([a, b]) == expected


@pytest.mark.parametrize("a, b", [(None, 4), (4, None), (None, None), (float("nan"), 3)])
def test_pair_average_is_strict_about_a_missing_input(a, b):
    # Excel's AVERAGE would skip the blank and score on the other input alone.
    assert rounddown_average([a, b]) is None


def test_j_and_l_are_the_same_rounddown_rule():
    assert dimension_j(3, 4) == 3
    assert dimension_l(2, 5) == 3
    assert dimension_j(3, None) is None
    assert dimension_l(None, 2) is None


# ---- Currency limb: the supervisor's v2 workbook [2026-09-17] ------------------
# Scoring!I = IF(AND(G="",H=""),"",IF(G="",H,IF(H="",G,ROUNDDOWN(AVERAGE(G,H),0))))
@pytest.mark.parametrize("d3, d36, expected", [
    (5, 5, 5),
    (5, 2, 3),        # Nigeria: calm quarter (5), 42.8 % lost over 36 months (2)
    (4, 5, 4),        # CFA franc: (4 + 5) / 2 = 4.5 -> 4
    (2, 4, 3), (1, 1, 1), (3, 2, 2),
])
def test_currency_is_the_rounded_down_average_of_the_two_depreciations(d3, d36, expected):
    assert currency_score(d3, d36) == expected


def test_one_missing_limb_uses_the_other_as_her_workbook_does():
    # Zimbabwe: no rate 36 months back (the ZWG replaced the ZWL in 2024).
    assert currency_score(4, None) == 4
    assert currency_score(None, 3) == 3


def test_both_missing_leaves_currency_missing():
    assert currency_score(None, None) is None


def test_j_keeps_reserves_as_half_of_the_dimension():
    assert dimension_j(5, currency_score(5, 2)) == 4    # Nigeria: (5 + 3) / 2
    assert dimension_j(1, currency_score(4, 5)) == 2    # Gabon: (1 + 4) / 2


# ---- Dimension I and rule 2 ----------------------------------------------
def test_i_averages_rating_and_political_stability():
    assert dimension_i(4, 3) == {"score": 3, "gap": None}


def test_i_is_missing_when_the_rating_exists_but_political_stability_does_not():
    assert dimension_i(4, None) == {"score": None, "gap": None}


def test_rule_2_no_rating_scores_i_on_political_stability_alone():
    assert dimension_i(None, 2) == {"score": 2, "gap": "NO_RATING"}


def test_rule_2_with_nothing_at_all_leaves_i_missing_and_records_the_gap():
    assert dimension_i(None, None) == {"score": None, "gap": "NO_RATING"}


# ---- ROUND half-up --------------------------------------------------------
@pytest.mark.parametrize("value, expected", [
    (3.25, 3.3), (2.45, 2.5), (4.45, 4.5), (3.24, 3.2), (2.5, 2.5), (1.75, 1.8),
])
def test_round_is_excel_half_up_not_bankers(value, expected):
    assert round_half_up(value, 1) == expected


def test_python_round_is_wrong_on_a_band_edge():
    # 3.25 is where banker's rounding and Excel part company.
    assert round(3.25, 1) == 3.2
    assert round_half_up(3.25, 1) == 3.3


# ---- N ----------------------------------------------------------------------
def test_n_is_the_rounded_mean_of_four_dimensions():
    # (4 + 3 + 3 + 3) / 4 = 3.25 -> 3.3 half-up
    n = composite(4, 3, 3, 3, flag_validity="NO_FLAG")
    assert n == {"value": 3.3, "uncapped": 3.3, "capped": False, "missing": []}


@pytest.mark.parametrize("scores, value", [
    ((5, 5, 5, 5), 5.0), ((1, 1, 1, 1), 1.0), ((5, 4, 4, 4), 4.3), ((2, 3, 2, 3), 2.5),
])
def test_n_values(scores, value):
    assert composite(*scores, flag_validity=None)["value"] == value


def test_valid_flag_caps_n_at_2_5():
    n = composite(4, 4, 4, 4, flag_validity="VALID")
    assert n["value"] == EXPROPRIATION_CAP
    assert n["uncapped"] == 4.0
    assert n["capped"] is True


def test_valid_flag_never_raises_a_score_below_the_cap():
    n = composite(2, 2, 1, 2, flag_validity="VALID")
    assert n["value"] == 1.8
    assert n["capped"] is False


@pytest.mark.parametrize("validity", ["NOT_VALID_NO_PRECEDENT", "NOT_FLAGGED", "NO_FLAG", None])
def test_only_a_valid_flag_caps(validity):
    assert composite(4, 4, 4, 4, flag_validity=validity)["value"] == 4.0


def test_no_composite_until_all_four_exist():
    n = composite(4, None, 3, None, flag_validity="VALID")
    assert n["value"] is None
    assert n["missing"] == ["J", "L"]


def test_nan_counts_as_missing():
    assert composite(4, 4, math.nan, 4, flag_validity=None)["missing"] == ["K"]


def test_every_possible_n_lands_on_a_tenth():
    import itertools
    for combo in itertools.product(range(1, 6), repeat=4):
        v = composite(*combo, flag_validity=None)["value"]
        assert v == round_half_up(v, 1)
        assert 1.0 <= v <= 5.0

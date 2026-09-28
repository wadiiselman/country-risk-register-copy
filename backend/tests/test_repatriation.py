"""Three answers to one score, and "not confirmed" is not a zero.

The assessment counts concerns: 0 is the best answer and 2 the worst, the
opposite direction to every other band table in the register. These pin that,
and pin the floor - the case the workbook writes "n/c" for, where practice could
not be confirmed and the total is the lowest it could be rather than a finding.
"""
import pytest

from backend.scoring.repatriation import (
    ANSWERS,
    QUESTIONS,
    assess,
    parse_answer,
    raw_total,
    score_for,
)

# The seeded table, as db/seed.sql writes it: lower-inclusive, upper-exclusive.
BANDS = [
    {"lower_bound": 0.0, "upper_bound": 1.0, "input_value_exact": None, "score": 5.0},
    {"lower_bound": 1.0, "upper_bound": 2.0, "input_value_exact": None, "score": 4.0},
    {"lower_bound": 2.0, "upper_bound": 4.0, "input_value_exact": None, "score": 3.0},
    {"lower_bound": 4.0, "upper_bound": 5.0, "input_value_exact": None, "score": 2.0},
    {"lower_bound": 5.0, "upper_bound": None, "input_value_exact": None, "score": 1.0},
]


@pytest.mark.parametrize("total,score", [(0, 5), (1, 4), (2, 3), (3, 3), (4, 2),
                                         (5, 1), (6, 1)])
def test_every_raw_total_converts_the_way_the_framework_bands_it(total, score):
    assert score_for(total, BANDS) == score


def test_the_worst_answers_give_the_worst_score():
    assert assess(2, 2, 2, BANDS)["score"] == 1
    assert assess(0, 0, 0, BANDS)["score"] == 5


@pytest.mark.parametrize("value,expected", [
    (0, 0), (1, 1), (2, 2), ("1", 1), (" 2 ", 2), (1.0, 1),
    ("n/c", None), ("N/C", None), ("", None), (None, None), ("-", None),
    (3, None), (-1, None), ("yes", None),
])
def test_an_answer_is_read_or_refused_never_guessed(value, expected):
    assert parse_answer(value) == expected


def test_not_confirmed_makes_the_total_a_floor():
    result = raw_total(1, "n/c", 1)
    assert result["total"] == 2          # the lowest it could be
    assert result["floor"] is True
    assert result["answered"] == [1, None, 1]


def test_a_complete_answer_is_not_a_floor():
    assert raw_total(1, 0, 1)["floor"] is False


def test_a_floor_still_scores_so_the_market_is_not_blank():
    """The register shows the best case and flags it - it does not go silent."""
    result = assess(2, "n/c", 2, BANDS)
    assert result["score"] == 2 and result["floor"] is True


def test_every_question_has_an_answer_map_and_every_answer_reads_as_words():
    assert [key for key, _label, _ask in QUESTIONS] == list(ANSWERS)
    for key, answers in ANSWERS.items():
        assert sorted(answers) == [0, 1, 2]
        assert all(text and text.startswith(str(n)) for n, text in answers.items())


def test_no_bands_means_no_score_rather_than_a_guess():
    assert score_for(3, []) is None

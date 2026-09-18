"""
Tests for the shared band lookup and the band tables printed from it.

Two things these protect:

  * THE BOUNDARY RULE. Bands are lower-inclusive and upper-exclusive, so
    exactly 6.00 months of cover scores 4 and only 4. An inclusive-both-ends
    reading is how a value silently scores twice, or falls between two rows
    and scores not at all.
  * NULL BOUNDS SURVIVE PANDAS. A NULL bound is None from sqlite3 but NaN
    once the rows have been through a DataFrame, which is how the dashboard
    reads them. Testing only for None left the score right and printed
    "8 to nan months" on screen - found in Chrome, not by a unit test, which
    is why it is pinned here now.
"""
import math

import pytest

from backend.scoring.band_score import (
    band_rows,
    interval_text,
    score_from_bands,
)

# The reserves table as seeded - Operating Reference v1.0, 16 September 2026:
# 6 and above = 5, 4 to under 6 = 4, 3 to under 4 = 3, 2 to under 3 = 2,
# under 2 = 1. (It replaced an 8/6/4/2 table on 2026-09-17.)
RESERVES = [
    {"lower_bound": None, "upper_bound": 2.0, "input_value_exact": None, "score": 1.0},
    {"lower_bound": 2.0, "upper_bound": 3.0, "input_value_exact": None, "score": 2.0},
    {"lower_bound": 3.0, "upper_bound": 4.0, "input_value_exact": None, "score": 3.0},
    {"lower_bound": 4.0, "upper_bound": 6.0, "input_value_exact": None, "score": 4.0},
    {"lower_bound": 6.0, "upper_bound": None, "input_value_exact": None, "score": 5.0},
]

# The same rows after pandas: NULL has become NaN.
NAN = float("nan")
RESERVES_VIA_PANDAS = [
    {**band,
     "lower_bound": NAN if band["lower_bound"] is None else band["lower_bound"],
     "upper_bound": NAN if band["upper_bound"] is None else band["upper_bound"]}
    for band in RESERVES
]


class TestScoring:
    @pytest.mark.parametrize("months,score", [
        (12.0, 5), (6.0, 5),          # 6.00 belongs to the top band
        (5.99, 4), (4.0, 4),
        (3.99, 3), (3.0, 3),
        (2.99, 2), (2.0, 2),
        (1.99, 1), (0.0, 1),
    ])
    def test_bounds_are_lower_inclusive_upper_exclusive(self, months, score):
        assert score_from_bands(months, RESERVES) == score

    @pytest.mark.parametrize("months,score", [(12.0, 5), (6.0, 5), (0.5, 1)])
    def test_the_same_holds_for_nan_bounds(self, months, score):
        assert score_from_bands(months, RESERVES_VIA_PANDAS) == score

    def test_a_missing_measurement_has_no_score(self):
        # Never the nearest band: no figure is not a low figure.
        assert score_from_bands(None, RESERVES) is None

    def test_a_value_no_band_covers_scores_nothing(self):
        assert score_from_bands(5.0, [RESERVES[0]]) is None

    def test_categorical_rows_are_not_treated_as_ranges(self):
        bands = [{"lower_bound": None, "upper_bound": None,
                  "input_value_exact": "Low", "score": 5.0}]
        assert score_from_bands(3.0, bands) is None


class TestTable:
    def test_unbounded_ends_read_as_words_not_nan(self):
        rows = dict((score, text) for score, text in band_rows(RESERVES, "months"))
        assert rows["5"] == "6 months or more"
        assert rows["1"] == "under 2 months"
        assert rows["4"] == "4 to 6 months"

    def test_unbounded_ends_survive_pandas(self):
        rendered = " ".join(t for _, t in band_rows(RESERVES_VIA_PANDAS, "months"))
        assert "nan" not in rendered.lower()

    def test_the_table_is_ordered_best_score_first(self):
        assert [s for s, _ in band_rows(RESERVES)] == ["5", "4", "3", "2", "1"]

    def test_whole_numbers_lose_their_decimal(self):
        assert interval_text(RESERVES[4], "months") == "6 months or more"

    def test_a_categorical_row_prints_its_own_value(self):
        assert interval_text({"lower_bound": None, "upper_bound": None,
                              "input_value_exact": "Moderate", "score": 4.0}) == "Moderate"

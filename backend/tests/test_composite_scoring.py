"""
Tests for SPEC.md §6 (composite = arithmetic mean of the four dimension
scores, one decimal; band table), written against SPEC, not the current
implementation. backend/scoring/composite.py does not exist yet.

The current calculate_country_score() in backend/scoring/engine.py
computes a DB-configured WEIGHTED average over however many indicators
happen to be in methodology_indicator_configs (5, currently: GDP_GROWTH,
INFLATION, TRANSFER_REPATRIATION, REGULATORY_RISK,
FX_CONVERTIBILITY_RISK) - not an unweighted mean of exactly SPEC's four
named dimensions (sovereign risk, FX regime, transfer & repatriation,
regulatory change). These tests describe what SPEC actually specifies,
independent of what engine.py currently does.

Composite-score test cases are chosen so mean(scores) lands exactly on a
1-decimal value with no floating-point rounding-tie ambiguity (i.e. the
sum of the four scores is never 1 or 3 mod 4, which would land on an
x.x5 value at the 2nd decimal and make "round to 1 decimal" implementation-
dependent) - that's a test-hygiene choice, not part of SPEC.
"""
import pytest

try:
    from backend.scoring.composite import composite_score, band_for_composite
except ImportError:
    composite_score = None
    band_for_composite = None


@pytest.mark.parametrize("dimension_scores,expected_composite", [
    ([5, 5, 5, 5], 5.0),
    ([1, 1, 1, 1], 1.0),
    ([5, 4, 4, 3], 4.0),
    ([5, 4, 3, 2], 3.5),
    ([3, 3, 2, 2], 2.5),
    ([2, 2, 1, 1], 1.5),
])
@pytest.mark.xfail(reason="standalone composite functions not implemented yet (SPEC.md Part B, Known issues)", strict=False)
def test_composite_score_is_the_mean_of_four_dimensions(dimension_scores, expected_composite):
    if composite_score is None:
        pytest.fail("backend.scoring.composite.composite_score does not exist yet (SPEC.md section 6)")
    assert composite_score(dimension_scores) == expected_composite


@pytest.mark.parametrize("score,expected_band", [
    (5.0, "Excellent"),
    (4.5, "Excellent"),
    (4.4, "Good"),
    (3.5, "Good"),
    (3.4, "Moderate"),
    (2.6, "Moderate"),
    (2.5, "High risk"),
    (1.0, "High risk"),
])
@pytest.mark.xfail(reason="standalone composite functions not implemented yet (SPEC.md Part B, Known issues)", strict=False)
def test_band_for_composite(score, expected_band):
    if band_for_composite is None:
        pytest.fail("backend.scoring.composite.band_for_composite does not exist yet (SPEC.md section 6)")
    assert band_for_composite(score) == expected_band

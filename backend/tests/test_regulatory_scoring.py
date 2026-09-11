"""
Tests for SPEC.md §4 (WGI Regulatory Quality: percentile band table, and
the label->score step it feeds into).

Two halves, two different states:

1. label->score (Low/Moderate/Elevated/High/Very High -> 5..1): now REAL.
   REGULATORY_RISK's bands were switched from credit-rating letters to
   these WGI labels in 20260801000000_register_27_countries.sql - the
   register workbook's own "Regulatory risk assessement" column uses this
   exact vocabulary. Tested here against the real engine
   (ScoringEngine.map_value_to_score()), with a bands fixture matching
   what that migration seeds - not a hardcoded Python dict per SPEC.md
   ("band values... live in seed data").

2. percentile->label (World Bank WGI API, raw percentile -> Low..Very
   High): still NOT implemented - no indicator anywhere stores a raw WGI
   percentile, since the real World Bank WGI ingestion doesn't exist yet.
   These tests stay written against a hypothetical
   backend.scoring.regulatory.wgi_percentile_to_score and correctly keep
   failing until that ingestion exists.

SPEC §4 marks the label->score mapping [PROVISIONAL] - the workbook
confirms percentile->label bands and applies label->score consistently,
but never documents that second step explicitly. Tested here as SPEC's
own stated table, not presented as more settled than SPEC itself claims.

Boundary interpretation (percentile->label only): SPEC states "≥60"->5 and
"45-60"->4 etc. Read literally, both ranges include 60. Since "≥60" is the
explicit, unambiguous marker, boundaries here are treated as
lower-inclusive / upper-exclusive (45<=x<60, etc.) so the table partitions
cleanly instead of overlapping - this test file's own resolution of that
reading, not something SPEC spells out.
"""
import pytest

from backend.scoring.engine import ScoringEngine

try:
    from backend.scoring.regulatory import wgi_percentile_to_score
except ImportError:
    wgi_percentile_to_score = None


# SPEC.md §4 label->score table. Same data as the rebanded REGULATORY_RISK
# rows in 20260801000000_register_27_countries.sql.
LABEL_TO_SCORE = {
    "Low": 5,
    "Moderate": 4,
    "Elevated": 3,
    "High": 2,
    "Very High": 1,
}

REGULATORY_BANDS = [
    {"lower_bound": None, "upper_bound": None, "input_value_exact": label, "score": score}
    for label, score in LABEL_TO_SCORE.items()
]


@pytest.mark.parametrize("label,expected_score", sorted(LABEL_TO_SCORE.items()))
def test_label_to_score(label, expected_score):
    engine = ScoringEngine("test")
    assert engine.map_value_to_score(label, REGULATORY_BANDS, "REGULATORY_RISK") == expected_score


@pytest.mark.parametrize("percentile,expected_score", [
    (100, 5), (75, 5), (60, 5),      # >= 60 -> Low -> 5
    (59.9, 4), (50, 4), (45, 4),     # 45-60 -> Moderate -> 4
    (44.9, 3), (37.5, 3), (30, 3),   # 30-45 -> Elevated -> 3
    (29.9, 2), (22.5, 2), (15, 2),   # 15-30 -> High -> 2
    (14.9, 1), (5, 1), (0, 1),       # < 15 -> Very High -> 1
])
@pytest.mark.xfail(reason="WGI percentile-to-label function not implemented yet (SPEC.md Part B, Known issues)", strict=False)
def test_wgi_percentile_to_score(percentile, expected_score):
    if wgi_percentile_to_score is None:
        pytest.fail("backend.scoring.regulatory.wgi_percentile_to_score does not exist yet (SPEC.md section 4) - no WGI percentile ingestion exists")
    assert wgi_percentile_to_score(percentile) == expected_score

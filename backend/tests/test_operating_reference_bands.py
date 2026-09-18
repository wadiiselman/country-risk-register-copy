"""
The band tables in db/seed.sql must say what the Operating Reference says.

The register exists because a spreadsheet's stated rules and its numbers
drifted apart. Band tables live in seed data precisely so they can be edited
without code - which also means nothing but a test notices if one is edited
wrongly. These read the seed itself and hold each table to the supervisor's
document (Operating Reference v1.0, 16 September 2026), then check a value on
every boundary scores the way the document's wording ("4 to under 6") means.
"""
import re
from pathlib import Path

import pytest

from backend.scoring.band_score import score_from_bands

SEED = Path(__file__).resolve().parents[2] / "db" / "seed.sql"

RESERVES_CONFIG = "b0000000-0000-0000-0000-000000000002"
GOVERNANCE_CONFIG = "b0000000-0000-0000-0000-000000000005"
DEPRECIATION_CONFIG = "b0000000-0000-0000-0000-000000000006"
DEPRECIATION_36M_CONFIG = "b0000000-0000-0000-0000-000000000008"
VOLATILITY_CONFIG = "b0000000-0000-0000-0000-000000000001"

_ROW = re.compile(
    r"\('(?P<cfg>b0000000-[0-9a-f-]+)',\s*(?P<lo>NULL|-?[\d.]+),\s*(?P<hi>NULL|-?[\d.]+),"
    r"\s*NULL,\s*(?P<score>[\d.]+)\)")


def seeded_bands(config_id):
    text = SEED.read_text(encoding="utf-8")
    bands = []
    for m in _ROW.finditer(text):
        if m.group("cfg") != config_id:
            continue
        num = lambda v: None if v == "NULL" else float(v)
        bands.append({"lower_bound": num(m.group("lo")), "upper_bound": num(m.group("hi")),
                      "input_value_exact": None, "score": float(m.group("score"))})
    return bands


def as_table(bands):
    """(lower, upper, score) rows ordered by score - score is never None, so
    the order is total even though the open-ended bounds are."""
    return sorted(((b["lower_bound"], b["upper_bound"], b["score"]) for b in bands),
                  key=lambda row: row[2])


class TestReserves:
    """Operating Reference: 6 and above = 5, 4 to under 6 = 4, 3 to under 4 = 3,
    2 to under 3 = 2, under 2 = 1."""

    def test_the_seeded_table_is_the_documents(self):
        expected = [(None, 2.0, 1.0), (2.0, 3.0, 2.0), (3.0, 4.0, 3.0),
                    (4.0, 6.0, 4.0), (6.0, None, 5.0)]
        assert as_table(seeded_bands(RESERVES_CONFIG)) == sorted(expected, key=str) or \
            sorted(as_table(seeded_bands(RESERVES_CONFIG)), key=str) == sorted(expected, key=str)

    @pytest.mark.parametrize("months,score", [
        (6.0, 5), (5.99, 4), (4.0, 4), (3.99, 3), (3.0, 3), (2.99, 2), (2.0, 2), (1.99, 1)])
    def test_every_boundary_scores_as_worded(self, months, score):
        assert score_from_bands(months, seeded_bands(RESERVES_CONFIG)) == score


class TestGovernance:
    """Operating Reference: 75 and above = 5, 50 to under 75 = 4, 30 to under 50 = 3,
    15 to under 30 = 2, under 15 = 1 - applied to the absolute WGI score."""

    def test_the_seeded_table_is_the_documents(self):
        expected = [(None, 15.0, 1.0), (15.0, 30.0, 2.0), (30.0, 50.0, 3.0),
                    (50.0, 75.0, 4.0), (75.0, None, 5.0)]
        assert as_table(seeded_bands(GOVERNANCE_CONFIG)) == expected

    @pytest.mark.parametrize("score_0_100,score", [
        (75.0, 5), (74.99, 4), (50.0, 4), (49.99, 3), (30.0, 3), (29.99, 2), (15.0, 2), (14.99, 1)])
    def test_every_boundary_scores_as_worded(self, score_0_100, score):
        assert score_from_bands(score_0_100, seeded_bands(GOVERNANCE_CONFIG)) == score

    def test_real_world_values_from_the_2024_release(self):
        # Burkina Faso, as ingested from the World Bank API.
        bands = seeded_bands(GOVERNANCE_CONFIG)
        assert score_from_bands(33.3312021, bands) == 3     # political stability
        assert score_from_bands(46.5739404, bands) == 3     # regulatory quality
        assert score_from_bands(41.7528823, bands) == 3     # rule of law


class TestDepreciation:
    """Operating Reference: under 2% = 5, 2% to under 5% = 4, 5% to under 10% = 3,
    10% to under 20% = 2, 20% and above = 1 - the worst rolling three-month
    depreciation, % of value lost. Note the direction: MORE depreciation, LOWER
    score, the reverse of the reserves and governance tables."""

    def test_the_seeded_table_is_the_documents(self):
        expected = [(20.0, None, 1.0), (10.0, 20.0, 2.0), (5.0, 10.0, 3.0),
                    (2.0, 5.0, 4.0), (None, 2.0, 5.0)]
        assert as_table(seeded_bands(DEPRECIATION_CONFIG)) == expected

    @pytest.mark.parametrize("pct,score", [
        (-8.0, 5), (0.0, 5), (1.99, 5), (2.0, 4), (4.99, 4), (5.0, 3), (9.99, 3),
        (10.0, 2), (19.99, 2), (20.0, 1), (60.0, 1)])
    def test_every_boundary_scores_as_worded(self, pct, score):
        # Appreciation (negative) is "under 2%" and scores 5.
        assert score_from_bands(pct, seeded_bands(DEPRECIATION_CONFIG)) == score


class TestCumulativeDepreciation:
    """Supervisor's table 3b [2026-09-17]: cumulative thirty-six-month depreciation,
    % of value lost - below 0 = 5, below 15 = 4, below 30 = 3, below 60 = 2,
    60 and above = 1."""

    def test_the_seeded_table_is_the_supervisors(self):
        expected = [(60.0, None, 1.0), (30.0, 60.0, 2.0), (15.0, 30.0, 3.0),
                    (0.0, 15.0, 4.0), (None, 0.0, 5.0)]
        assert as_table(seeded_bands(DEPRECIATION_36M_CONFIG)) == expected

    @pytest.mark.parametrize("pct,score", [
        (-6.6, 5), (-0.01, 5), (0.0, 4), (14.99, 4), (15.0, 3), (29.99, 3),
        (30.0, 2), (59.99, 2), (60.0, 1), (82.2, 1)])
    def test_every_boundary_scores_as_worded(self, pct, score):
        # "Below 0" is appreciation: a currency that GAINED value scores 5,
        # and no change at all (0 %) is already the 4 band.
        assert score_from_bands(pct, seeded_bands(DEPRECIATION_36M_CONFIG)) == score


class TestVolatility:
    """The volatility table already on the dashboard, now scored inside the
    currency sub-score: under 5 = 5, 5-10 = 4, 10-15 = 3, 15-25 = 2, 25+ = 1."""

    @pytest.mark.parametrize("pct,score", [
        (4.99, 5), (5.0, 4), (9.99, 4), (10.0, 3), (14.99, 3), (15.0, 2), (24.99, 2), (25.0, 1)])
    def test_every_boundary(self, pct, score):
        assert score_from_bands(pct, seeded_bands(VOLATILITY_CONFIG)) == score


def test_no_table_is_seeded_twice():
    # Two INSERTs for one config would leave overlapping rows, and a value
    # would score on whichever matched first.
    for config in (RESERVES_CONFIG, GOVERNANCE_CONFIG, DEPRECIATION_CONFIG,
                   DEPRECIATION_36M_CONFIG, VOLATILITY_CONFIG):
        assert len(seeded_bands(config)) == 5


# ---------------------------------------------------------- composite bands
_TIER = re.compile(
    r"\('v2\.0\.0-operating-reference',\s*'(?P<name>[^']+)',\s*(?P<lo>[\d.]+),\s*(?P<hi>[\d.]+),\s*"
    r"'(?P<text>[^']+)'\)")


def seeded_tiers():
    return [(m.group("name"), float(m.group("lo")), float(m.group("hi")), m.group("text"))
            for m in _TIER.finditer(SEED.read_text(encoding="utf-8"))]


class TestCompositeBands:
    """Operating Reference: N >= 4.5 Excellent, >= 3.5 Good, >= 2.6 Moderate,
    otherwise High risk - FOUR bands, each with its qualitative assessment.
    The old fifth band, "Severe", is an appetite tier there, not a band."""

    def test_the_four_bands_and_their_cut_points(self):
        tiers = {name: (lo, hi) for name, lo, hi, _ in seeded_tiers()}
        assert tiers == {"High risk": (1.0, 2.5), "Moderate": (2.6, 3.4),
                         "Good": (3.5, 4.4), "Excellent": (4.5, 5.0)}

    def test_every_band_carries_its_assessment(self):
        assert all(text.strip() for *_, text in seeded_tiers())

    def test_every_one_decimal_composite_lands_in_exactly_one_band(self):
        # The composite is rounded to one decimal (engine and Operating
        # Reference alike), so inclusive tenths ranges are "at or above" -
        # provided no value falls between two bands or inside two.
        tiers = seeded_tiers()
        for tenths in range(10, 51):
            n = tenths / 10
            matches = [name for name, lo, hi, _ in tiers if lo <= n <= hi]
            assert len(matches) == 1, (n, matches)

    @pytest.mark.parametrize("n,band", [(4.5, "Excellent"), (4.4, "Good"), (3.5, "Good"),
                                        (3.4, "Moderate"), (2.6, "Moderate"),
                                        (2.5, "High risk"), (1.0, "High risk")])
    def test_the_documents_boundaries(self, n, band):
        assert [name for name, lo, hi, _ in seeded_tiers() if lo <= n <= hi] == [band]

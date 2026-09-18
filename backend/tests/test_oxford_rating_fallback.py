"""
Tests for the Oxford rating fallback - SPEC §3's last resort, added
2026-09-14.

The rule these protect: Oxford may score a market ONLY when no agency rating
clears the eligibility floor, only from CREDR, never from a projection, and
never silently.

The sharpest case is Ethiopia, and it is why the series matters more than the
mechanism. With S&P holding it in selective default:

    CREDR 1.0  -> CC to SD   -> score 1     (what the agencies say)
    EPRE  6.2  -> BB+ to BB  -> score 4     (Oxford's published conversion)

A register that scored the second would report a defaulted sovereign as
sub-investment-but-stable. `build_fallback` reads CREDR and nothing else;
the EPRE conversion exists for display and is asserted here to stay out of
scoring.
"""
from datetime import date, timedelta

import pytest

from backend.scoring.oxford_rating_fallback import (
    CREDR_SERIES,
    EPRE_SERIES,
    build_fallback,
    equivalence,
    weakest_rating,
)
from backend.scoring.sovereign_selection import (
    AgencyRating,
    select_sovereign_rating,
    vintage_floor_for,
)

# The three columns the conversions read, best rating first - the shape
# db/seed.sql gives sovereign_rating_scale.
SCALE = [
    {"agency_scale": "S&P", "rating": "AAA", "notch": 22, "sp_equivalent": "AAA",
     "credr_score": 20, "epre_score": 1},
    {"agency_scale": "S&P", "rating": "AA-", "notch": 19, "sp_equivalent": "AA-",
     "credr_score": 17, "epre_score": 2},
    {"agency_scale": "S&P", "rating": "A+", "notch": 18, "sp_equivalent": "A+",
     "credr_score": 16, "epre_score": 2},
    {"agency_scale": "S&P", "rating": "BBB-", "notch": 13, "sp_equivalent": "BBB-",
     "credr_score": 11, "epre_score": 4},
    {"agency_scale": "S&P", "rating": "BB+", "notch": 12, "sp_equivalent": "BB+",
     "credr_score": 10, "epre_score": 6},
    {"agency_scale": "S&P", "rating": "BB", "notch": 11, "sp_equivalent": "BB",
     "credr_score": 9, "epre_score": 6},
    {"agency_scale": "S&P", "rating": "B-", "notch": 7, "sp_equivalent": "B-",
     "credr_score": 5, "epre_score": 8},
    {"agency_scale": "S&P", "rating": "CCC+", "notch": 6, "sp_equivalent": "CCC+",
     "credr_score": 4, "epre_score": 9},
    {"agency_scale": "S&P", "rating": "CC", "notch": 3, "sp_equivalent": "CC",
     "credr_score": 1, "epre_score": 10},
    {"agency_scale": "S&P", "rating": "SD", "notch": 1, "sp_equivalent": "SD",
     "credr_score": 1, "epre_score": 10},
]

RATING_TO_SCORE = {"AAA": 5, "AA-": 5, "A+": 5, "BBB-": 5, "BB+": 4, "BB": 4,
                   "B-": 3, "CCC+": 2, "CC": 1, "SD": 1, "Old": 1, "NA": 1}
BANDS = [{"lower_bound": None, "upper_bound": None, "input_value_exact": r,
          "score": s} for r, s in RATING_TO_SCORE.items()]

TODAY = date(2026, 9, 14)


def agency(name, rating, d):
    return AgencyRating(agency=name, rating=rating, outlook=None, as_of_date=d)


# ------------------------------------------------------------ the floor
class TestVintageFloor:
    @pytest.mark.parametrize("today,floor", [
        (date(2026, 9, 14), date(2025, 1, 1)),
        (date(2026, 1, 1), date(2025, 1, 1)),
        (date(2027, 6, 30), date(2026, 1, 1)),
        (date(2030, 12, 31), date(2029, 1, 1)),
    ])
    def test_floor_is_january_of_last_year_and_moves(self, today, floor):
        # A fixed 2025-01-01 would still admit a 2025 rating as current in
        # 2030. The floor moves with the calendar instead.
        assert vintage_floor_for(today) == floor


# ------------------------------------------------------- the equivalence
class TestEquivalence:
    def test_credr_converts_to_its_rating_band(self):
        eq = equivalence(5.0, SCALE, CREDR_SERIES)
        assert eq["sp"] == ["B-"] and eq["label"] == "B-"

    def test_epre_and_credr_disagree_on_a_defaulted_sovereign(self):
        # Ethiopia's real values. This is the whole reason only one of them
        # may score - see the module docstring.
        credr = equivalence(1.0, SCALE, CREDR_SERIES)
        epre = equivalence(6.2, SCALE, EPRE_SERIES)
        assert credr["sp"][-1] in ("CC", "SD")
        assert epre["sp"][0].startswith("BB")

    def test_missing_value_has_no_equivalence(self):
        assert equivalence(None, SCALE) is None

    def test_weakest_of_the_band_is_taken_never_the_best(self):
        assert weakest_rating(["BB+", "BB", "BB-"]) == "BB-"
        assert weakest_rating([]) is None


# ---------------------------------------------------------- the fallback
class TestBuildFallback:
    def test_built_from_credr_and_scores_the_weakest_of_the_band(self):
        fb = build_fallback(1.0, SCALE, as_of_date=date(2025, 12, 31))
        assert fb.series == CREDR_SERIES
        assert fb.rating in ("CC", "SD")
        assert fb.as_of_date == date(2025, 12, 31)

    def test_a_projection_is_refused(self):
        # Every Oxford annual series ends on a forecast; scoring a market on
        # next year's projection is not a measurement.
        assert build_fallback(5.0, SCALE, is_forecast=True) is None

    def test_missing_value_is_refused(self):
        assert build_fallback(None, SCALE) is None

    def test_a_stale_oxford_figure_is_marked_not_discarded(self):
        # Algeria's newest MEASURED CREDR is 2020, Libya's and Sudan's 2016.
        # The figure is kept - it is the only evidence there is - but marked,
        # so the selection can put it last and the screen can say so.
        fb = build_fallback(5.0, SCALE, as_of_date=date(2020, 12, 31),
                            max_age_days=730, today=TODAY)
        assert fb is not None and fb.is_stale and fb.rating == "B-"

    def test_a_fresh_oxford_figure_passes_the_gate(self):
        fb = build_fallback(5.0, SCALE, as_of_date=date(2025, 12, 31),
                            max_age_days=730, today=TODAY)
        assert fb is not None and fb.rating == "B-" and not fb.is_stale

    def test_an_undated_figure_counts_as_stale_when_a_gate_is_set(self):
        # An age that cannot be checked is not a fresh one.
        assert build_fallback(5.0, SCALE, max_age_days=730, today=TODAY).is_stale
        # With no gate configured, nothing is judged stale.
        assert not build_fallback(5.0, SCALE).is_stale

    def test_the_boundary_belongs_to_the_gate(self):
        exactly = date(2026, 9, 14) - timedelta(days=730)
        assert not build_fallback(5.0, SCALE, as_of_date=exactly,
                                  max_age_days=730, today=TODAY).is_stale
        assert build_fallback(5.0, SCALE, as_of_date=exactly - timedelta(days=1),
                              max_age_days=730, today=TODAY).is_stale


# ------------------------------------------------- selection integration
class TestSelectionUsesFallbackLast:
    FALLBACK = None

    def setup_method(self):
        self.FALLBACK = build_fallback(5.0, SCALE, as_of_date=date(2025, 12, 31))

    def select(self, ratings, fallback=True):
        return select_sovereign_rating(
            ratings, BANDS, today=TODAY,
            oxford_fallback=self.FALLBACK if fallback else None)

    def test_a_current_agency_rating_always_wins(self):
        out = self.select([agency("Fitch", "CCC+", date(2026, 5, 1))])
        assert out.basis != "OXFORD_FALLBACK"
        assert (out.value, out.score) == ("CCC+", 2)
        assert out.oxford_fallback is None

    def test_oxford_scores_when_every_rating_is_stale(self):
        out = self.select([agency("S&P", "BB", date(2023, 4, 1))])
        assert out.basis == "OXFORD_FALLBACK" and out.is_oxford_fallback
        assert (out.value, out.score) == ("B-", 3)
        assert out.agency is None            # not an agency rating, and says so
        assert "not an agency rating" in out.rationale
        assert out.excluded_stale == ("S&P",)

    def test_oxford_scores_when_nothing_was_ever_rated(self):
        out = self.select([])
        assert out.basis == "OXFORD_FALLBACK"
        assert out.value == "B-"

    def test_without_a_fallback_the_stale_agency_rating_stands_in(self):
        out = self.select([agency("S&P", "BB", date(2023, 4, 1))], fallback=False)
        assert (out.basis, out.value, out.score) == ("STALE_AGENCY", "BB", 4)
        assert out.is_stale

    def test_a_stale_agency_rating_outranks_a_stale_oxford_figure(self):
        # A rating judges THIS sovereign; Oxford averages three agencies.
        stale_oxford = build_fallback(1.0, SCALE, as_of_date=date(2016, 12, 31),
                                      max_age_days=730, today=TODAY)
        out = select_sovereign_rating(
            [agency("S&P", "BB", date(2023, 4, 1))], BANDS,
            today=TODAY, oxford_fallback=stale_oxford)
        assert (out.basis, out.value) == ("STALE_AGENCY", "BB")

    def test_an_out_of_date_oxford_figure_is_the_last_resort(self):
        # Algeria: no agency rating at all, and Oxford's newest is 2020.
        stale_oxford = build_fallback(5.0, SCALE, as_of_date=date(2020, 12, 31),
                                      max_age_days=730, today=TODAY)
        out = select_sovereign_rating([], BANDS, today=TODAY,
                                      oxford_fallback=stale_oxford)
        assert out.basis == "OXFORD_FALLBACK_STALE"
        assert out.is_stale and out.is_oxford_fallback
        assert "out of date" in out.rationale

    def test_refusing_stale_data_leaves_the_market_unscored(self):
        stale_oxford = build_fallback(5.0, SCALE, as_of_date=date(2020, 12, 31),
                                      max_age_days=730, today=TODAY)
        out = select_sovereign_rating([], BANDS, today=TODAY,
                                      oxford_fallback=stale_oxford,
                                      use_stale=False)
        assert (out.basis, out.value) == ("NA", "NA")

    def test_an_unbandable_fallback_is_never_scored_from_the_nearest_row(self):
        # Never invent a score: with no agency rating at all and a fallback
        # whose equivalent rating is missing from the band table, the market
        # stays unscored rather than borrowing a neighbouring band.
        bands = [b for b in BANDS if b["input_value_exact"] in ("BB", "NA")]
        out = select_sovereign_rating([], bands, today=TODAY,
                                      oxford_fallback=self.FALLBACK)
        assert (out.basis, out.value) == ("NA", "NA")

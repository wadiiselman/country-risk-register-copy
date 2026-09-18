"""
Tests for the reserves-cover resolver: which figure a market's reserves cover
rests on, and whether an analyst needs to look at it.

THE RULE BEING PINNED (agreed 2026-09-11)
-----------------------------------------
Basis first, freshness second, the analyst always able to override:

  1. The PRIMARY source (Oxford's goods-basis ratio), if measured recently
     enough.
  2. Else the next source in order (FRED / IMF AFRREO, goods AND services),
     flagged REVIEW because it is a different measure - on 2024 data it put
     14 of 32 markets in a different SPEC section-5 band from Oxford.
  3. [Until 2026-09-14] A market whose reserves are POOLED at a bank (BCEAO,
     BEAC) has no national figure to resolve. SPEC section 5: show "pooled",
     never a fabricated national number. Flagged REVIEW.
  4. Nothing usable: INPUT_NEEDED, so the analyst is asked.

An analyst entry follows SPEC.md's newest-as-of-date-wins rule like any
other value: it beats a source it is newer than, and loses to one newer than
it - it is not erased, just no longer the latest thing known.

The freshness window is seed data (methodology_indicator_configs), never a
constant in Python, so every test passes it explicitly.
"""
import datetime

import pytest

from backend.scoring.reserves_resolver import resolve_reserves_cover

TODAY = datetime.date(2026, 9, 11)
WINDOW = 730                                  # the seeded 24-month gate


def cand(source, as_of, value, basis="goods"):
    return {"source": source, "as_of_date": as_of, "value": value, "basis": basis}


OXF = lambda d, v: cand("OXFORD_ECONOMICS", d, v, "goods")
FRED = lambda d, v: cand("FRED", d, v, "goods and services")
CALC = lambda d, v: cand("TRADING_ECONOMICS_CALC", d, v, "goods (calculated)")
WDI = lambda d, v: cand("WORLD_BANK", d, v, "total reserves over goods and services")


def resolve(candidates, analyst=None, pool=None):
    # The primary source is part of the rule, supplied like the window: a
    # market Oxford does not publish arrives with Oxford absent from the
    # list, so position alone cannot say which candidate is the primary.
    return resolve_reserves_cover(candidates, analyst=analyst, pool=pool,
                                  today=TODAY, max_age_days=WINDOW,
                                  primary_source="OXFORD_ECONOMICS")


# -------------------------------------------------------------- primary
class TestPrimary:
    def test_fresh_primary_is_used_and_needs_nothing(self):
        r = resolve([OXF("2026-06-30", 3.68), FRED("2025-12-31", 4.1)])
        assert r["status"] == "PRIMARY"
        assert r["flag"] == "OK"
        assert r["value"] == 3.68
        assert r["source"] == "OXFORD_ECONOMICS"

    def test_primary_wins_even_when_the_fallback_is_newer(self):
        """Basis first: a fresher figure on a DIFFERENT measure does not win.

        Letting freshness pick the source would switch a market's basis
        whenever the two publishers' calendars crossed - the same defect as
        splicing two FX feeds - and on 2024 data that moves 14 of 32 markets
        across a band.
        """
        r = resolve([OXF("2024-12-31", 7.26), FRED("2025-12-31", 5.61)])
        assert r["source"] == "OXFORD_ECONOMICS"

    def test_primary_just_inside_the_window_counts(self):
        edge = (TODAY - datetime.timedelta(days=WINDOW)).isoformat()
        assert resolve([OXF(edge, 2.0)])["status"] == "PRIMARY"


# ------------------------------------------------------------- fallback
class TestFallback:
    def test_no_primary_falls_back_and_flags_review(self):
        r = resolve([FRED("2025-12-31", 0.25)])
        assert r["status"] == "FALLBACK"
        assert r["flag"] == "REVIEW"
        assert r["value"] == 0.25
        assert r["basis"] == "goods and services"

    def test_stale_primary_falls_back(self):
        r = resolve([OXF("2023-12-31", 1.1), FRED("2025-12-31", 2.3)])
        assert r["status"] == "FALLBACK"
        assert r["source"] == "FRED"

    def test_the_stale_primary_is_reported_not_silently_dropped(self):
        r = resolve([OXF("2023-12-31", 1.1), FRED("2025-12-31", 2.3)])
        verdicts = {c["source"]: c["verdict"] for c in r["considered"]}
        assert verdicts["OXFORD_ECONOMICS"] == "stale"
        assert verdicts["FRED"] == "used"

    def test_the_reason_names_the_basis_difference(self):
        r = resolve([FRED("2025-12-31", 0.25)])
        assert "goods and services" in r["reason"]

    def test_primary_absent_from_the_list_is_still_a_fallback(self):
        """Malawi: Oxford publishes nothing, so FRED is first in the list -
        and still not the primary. Position must not promote it."""
        r = resolve([FRED("2025-12-31", 0.25)])
        assert r["status"] == "FALLBACK"
        assert "not published for this market" in r["reason"]

    def test_stale_primary_is_named_as_too_old(self):
        r = resolve([OXF("2023-12-31", 1.1), FRED("2025-12-31", 2.3)])
        assert "too old to count" in r["reason"]


class TestNewestFallback:
    """Decision 2026-09-17: one primary source for comparability; when it
    cannot stand, the NEWEST usable fallback wins, whatever its position."""

    def test_the_newest_fallback_wins(self):
        r = resolve([OXF("2023-12-31", 0.8), FRED("2025-12-31", 0.95), CALC("2026-06-30", 1.59)])
        assert (r["status"], r["source"], r["value"]) == ("FALLBACK", "TRADING_ECONOMICS_CALC", 1.59)

    def test_a_fresh_primary_still_beats_a_newer_fallback(self):
        r = resolve([OXF("2025-12-31", 3.0), CALC("2026-06-30", 4.0)])
        assert r["source"] == "OXFORD_ECONOMICS"

    def test_order_breaks_a_tie_on_date(self):
        r = resolve([FRED("2025-12-31", 1.0), WDI("2025-12-31", 2.0)])
        assert r["source"] == "FRED"

    def test_a_fresh_fallback_beats_a_stale_one(self):
        r = resolve([WDI("2024-12-31", 0.85), FRED("2018-12-31", 3.4)])
        assert (r["status"], r["source"]) == ("FALLBACK", "WORLD_BANK")

    def test_stale_last_resort_takes_the_newest(self):
        r = resolve([FRED("2018-12-31", 3.38), WDI("2000-12-31", 0.85)])
        assert (r["status"], r["source"], r["value"]) == ("STALE_FALLBACK", "FRED", 3.38)

    def test_a_stale_primary_is_the_last_resort_like_any_other(self):
        r = resolve([OXF("2021-12-31", 3.41), WDI("2019-12-31", 1.6)])
        assert (r["status"], r["source"]) == ("STALE_FALLBACK", "OXFORD_ECONOMICS")

    def test_a_newer_analyst_entry_beats_a_stale_last_resort(self):
        r = resolve([WDI("2017-12-31", 0.19)], analyst={"as_of_date": "2026-01-31", "value": 1.2})
        assert r["status"] == "ANALYST"


# ------------------------------------------------------- input needed
class TestInputNeeded:
    def test_no_source_at_all(self):
        r = resolve([])
        assert r["status"] == "INPUT_NEEDED"
        assert r["flag"] == "INPUT_NEEDED"
        assert r["value"] is None

    def test_every_source_too_old_uses_the_newest_flagged(self):
        """Eritrea: FRED stops in 2018. Out of date is not current - but since
        2026-09-17 the newest figure known is used as a last resort, flagged,
        rather than leaving the market with nothing (as ratings already do)."""
        r = resolve([FRED("2018-12-31", 3.0)])
        assert r["status"] == "STALE_FALLBACK"
        assert r["flag"] == "REVIEW"
        assert r["value"] == 3.0
        assert "out of date" in r["reason"].lower()

    def test_one_day_outside_the_window_is_stale(self):
        edge = (TODAY - datetime.timedelta(days=WINDOW + 1)).isoformat()
        assert resolve([OXF(edge, 2.0)])["status"] == "STALE_FALLBACK"

    def test_a_missing_value_is_not_a_usable_candidate(self):
        r = resolve([OXF("2026-06-30", None), FRED("2025-12-31", 2.0)])
        assert r["source"] == "FRED"

    def test_an_unparseable_date_is_not_a_usable_candidate(self):
        r = resolve([OXF("sometime", 3.0)])
        assert r["status"] == "INPUT_NEEDED"


# --------------------------------------------------------------- pooled
class TestPooled:
    def test_pooled_market_resolves_like_any_other(self):
        """Changed 2026-09-14 by instruction.

        A BCEAO member used to resolve to POOLED with no value, on the SPEC
        section 5 reasoning that a national figure for a union member is not
        a national fact. The published figure is now shown and scored, and
        that reasoning travels with it as a note on the page instead.
        """
        r = resolve([OXF("2025-12-31", 2.54)], pool="BCEAO")
        assert r["status"] == "PRIMARY"
        assert r["value"] == 2.54
        assert r["pool"] == "BCEAO"      # what the note is built from

    def test_the_pool_is_still_reported_so_the_page_can_say_so(self):
        # The caveat is not dropped, only moved: withholding the number hid
        # data the source does publish.
        r = resolve([OXF("2025-12-31", 2.54)], pool="BEAC")
        assert r["pool"] == "BEAC"
        assert r["considered"][0]["verdict"] == "used"

    def test_a_pooled_market_with_no_source_still_asks_the_analyst(self):
        r = resolve([], pool="BCEAO")
        assert r["status"] == "INPUT_NEEDED"
        assert r["pool"] == "BCEAO"

    def test_analyst_union_figure_resolves_a_pooled_market(self):
        r = resolve([OXF("2025-12-31", 2.54)], pool="BCEAO",
                    analyst={"as_of_date": "2026-06-30", "value": 5.1})
        assert r["status"] == "ANALYST"
        assert r["flag"] == "OK"
        assert r["value"] == 5.1


# -------------------------------------------------------------- analyst
class TestAnalyst:
    def test_analyst_fills_a_market_with_no_source(self):
        r = resolve([], analyst={"as_of_date": "2026-07-31", "value": 1.9})
        assert r["status"] == "ANALYST"
        assert r["flag"] == "OK"
        assert r["value"] == 1.9
        assert r["source"] == "ANALYST"

    def test_newer_analyst_entry_beats_the_source(self):
        r = resolve([OXF("2026-03-31", 4.6)],
                    analyst={"as_of_date": "2026-08-31", "value": 4.2})
        assert r["status"] == "ANALYST"

    def test_older_analyst_entry_loses_to_a_newer_source(self):
        """Newest as-of date wins, whoever produced it (SPEC.md, 2026-09-10)."""
        r = resolve([OXF("2026-06-30", 3.68)],
                    analyst={"as_of_date": "2026-01-31", "value": 4.0})
        assert r["status"] == "PRIMARY"
        assert r["superseded_analyst"] is not None

    def test_same_day_analyst_entry_wins_the_tie(self):
        r = resolve([OXF("2026-06-30", 3.68)],
                    analyst={"as_of_date": "2026-06-30", "value": 3.5})
        assert r["status"] == "ANALYST"

    def test_analyst_entry_clears_a_fallback_flag(self):
        r = resolve([FRED("2025-12-31", 0.25)],
                    analyst={"as_of_date": "2026-06-30", "value": 0.4})
        assert r["flag"] == "OK"

    def test_stale_analyst_entry_does_not_count(self):
        """The gate applies to a judgement as much as to a publication."""
        r = resolve([], analyst={"as_of_date": "2020-12-31", "value": 3.0})
        assert r["status"] == "INPUT_NEEDED"


# ------------------------------------------------------------- contract
class TestContract:
    def test_window_must_be_supplied_by_the_caller(self):
        with pytest.raises(TypeError):
            resolve_reserves_cover([], today=TODAY)          # no max_age_days

    def test_every_result_has_the_same_keys(self):
        keys = None
        for r in (resolve([]), resolve([OXF("2026-06-30", 3.0)]),
                  resolve([FRED("2025-12-31", 1.0)]),
                  resolve([OXF("2025-12-31", 1.0)], pool="BEAC")):
            assert keys is None or set(r) == keys
            keys = set(r)

    @pytest.mark.parametrize("status,flag", [
        ("PRIMARY", "OK"), ("ANALYST", "OK"), ("FALLBACK", "REVIEW"),
        ("STALE_FALLBACK", "REVIEW"), ("INPUT_NEEDED", "INPUT_NEEDED")])
    def test_flag_follows_status(self, status, flag):
        cases = {
            "PRIMARY": resolve([OXF("2026-06-30", 3.0)]),
            "ANALYST": resolve([], analyst={"as_of_date": "2026-06-30", "value": 1}),
            "FALLBACK": resolve([FRED("2025-12-31", 1.0)]),
            "STALE_FALLBACK": resolve([FRED("2018-12-31", 1.0)]),
            "INPUT_NEEDED": resolve([]),
        }
        assert cases[status]["flag"] == flag

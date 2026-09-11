"""
Tests for backend/scoring/rating_history.py - classifying agency rating
actions into upgrades, downgrades and outlook changes.

The direction of a rating action is a DERIVED value (SPEC.md: "Anything the
methodology says is derived must be computed in code and covered by a test"),
and the thing that makes it derivable is notch order, not band score: B+ -> B
is a real downgrade that band score cannot see, because both band to 3. Most
of these cases exist to pin exactly that.

Written against the SPEC §3 scale as seeded in db/seed.sql
(sovereign_rating_scale), with notch ascending to 22 = AAA/Aaa.
"""
import datetime

import pytest

from backend.scoring.rating_history import (
    AgencyAction,
    DOWNGRADE,
    INITIAL,
    OUTLOOK_CHANGE,
    UPGRADE,
    AFFIRMATION,
    classify_transitions,
)

D = datetime.date

# Enough of the seeded scale to exercise the rules, in the same shape
# db/seed.sql stores it.
SCALE = [
    {"agency_scale": "S&P", "rating": "BB+", "notch": 12, "sp_equivalent": "BB+"},
    {"agency_scale": "S&P", "rating": "BB", "notch": 11, "sp_equivalent": "BB"},
    {"agency_scale": "S&P", "rating": "BB-", "notch": 10, "sp_equivalent": "BB-"},
    {"agency_scale": "S&P", "rating": "B+", "notch": 9, "sp_equivalent": "B+"},
    {"agency_scale": "S&P", "rating": "B", "notch": 8, "sp_equivalent": "B"},
    {"agency_scale": "S&P", "rating": "B-", "notch": 7, "sp_equivalent": "B-"},
    {"agency_scale": "S&P", "rating": "CCC+", "notch": 6, "sp_equivalent": "CCC+"},
    {"agency_scale": "S&P", "rating": "SD", "notch": 1, "sp_equivalent": "SD"},
    {"agency_scale": "Moody's", "rating": "Ba3", "notch": 10, "sp_equivalent": "BB-"},
    {"agency_scale": "Moody's", "rating": "B1", "notch": 9, "sp_equivalent": "B+"},
    {"agency_scale": "Moody's", "rating": "B2", "notch": 8, "sp_equivalent": "B"},
    {"agency_scale": "Moody's", "rating": "Caa1", "notch": 6, "sp_equivalent": "CCC+"},
]


def action(agency, rating, iso_date, outlook="Stable"):
    return AgencyAction(agency=agency, rating=rating, outlook=outlook,
                        as_of_date=D.fromisoformat(iso_date))


def test_a_move_up_the_scale_is_an_upgrade():
    got = classify_transitions(
        [action("S&P", "B", "2021-03-01"), action("S&P", "B+", "2022-06-01")], SCALE)
    assert [t.kind for t in got] == [INITIAL, UPGRADE]
    assert got[1].from_rating == "B" and got[1].to_rating == "B+"
    assert got[1].notches == 1


def test_a_move_down_within_one_band_is_still_a_downgrade():
    # B+ and B both band to 3 under SPEC §3. Band score cannot see this move;
    # notch order can, and this is the whole reason the scale table exists.
    got = classify_transitions(
        [action("S&P", "B+", "2021-03-01"), action("S&P", "B", "2022-06-01")], SCALE)
    assert got[1].kind == DOWNGRADE
    assert got[1].notches == -1


def test_multi_notch_moves_report_their_size():
    got = classify_transitions(
        [action("S&P", "B-", "2020-02-01"), action("S&P", "SD", "2020-09-01")], SCALE)
    assert got[1].kind == DOWNGRADE
    assert got[1].notches == -6


def test_same_rating_with_a_new_outlook_is_an_outlook_change():
    got = classify_transitions([
        action("S&P", "B", "2021-03-01", outlook="Stable"),
        action("S&P", "B", "2022-06-01", outlook="Negative"),
    ], SCALE)
    assert got[1].kind == OUTLOOK_CHANGE
    assert got[1].notches == 0
    assert (got[1].from_outlook, got[1].to_outlook) == ("Stable", "Negative")


def test_same_rating_and_same_outlook_is_an_affirmation():
    got = classify_transitions([
        action("S&P", "B", "2021-03-01", outlook="Stable"),
        action("S&P", "B", "2022-06-01", outlook="Stable"),
    ], SCALE)
    assert got[1].kind == AFFIRMATION


def test_first_observed_action_for_an_agency_is_initial_not_an_upgrade():
    got = classify_transitions([action("S&P", "B", "2021-03-01")], SCALE)
    assert [t.kind for t in got] == [INITIAL]
    assert got[0].from_rating is None and got[0].notches == 0


def test_agencies_are_classified_independently():
    # Interleaved dates: S&P goes up while Moody's goes down. Comparing
    # against the previous action overall, rather than per agency, would
    # invent transitions that never happened.
    got = classify_transitions([
        action("S&P", "B", "2021-01-01"),
        action("Moody's", "B1", "2021-06-01"),
        action("S&P", "B+", "2022-01-01"),
        action("Moody's", "B2", "2022-06-01"),
    ], SCALE)
    by_agency = {}
    for t in got:
        by_agency.setdefault(t.agency, []).append(t.kind)
    assert by_agency["S&P"] == [INITIAL, UPGRADE]
    assert by_agency["Moody's"] == [INITIAL, DOWNGRADE]


def test_moodys_and_sp_are_compared_on_the_same_notch_scale():
    # SPEC §3: "Moody's converted to S&P-equivalent ... B1=B+". A Moody's
    # B1 -> B2 move is the same one-notch step as S&P B+ -> B.
    moodys = classify_transitions(
        [action("Moody's", "B1", "2021-01-01"), action("Moody's", "B2", "2022-01-01")], SCALE)
    sp = classify_transitions(
        [action("S&P", "B+", "2021-01-01"), action("S&P", "B", "2022-01-01")], SCALE)
    assert moodys[1].kind == sp[1].kind == DOWNGRADE
    assert moodys[1].notches == sp[1].notches == -1
    assert moodys[1].to_sp_equivalent == sp[1].to_sp_equivalent == "B"


def test_actions_are_returned_in_date_order_regardless_of_input_order():
    got = classify_transitions([
        action("S&P", "B+", "2022-06-01"),
        action("S&P", "B", "2021-03-01"),
    ], SCALE)
    assert [t.as_of_date for t in got] == [D(2021, 3, 1), D(2022, 6, 1)]
    assert got[1].kind == UPGRADE


class TestSinceWindow:
    """`since` filters what is REPORTED without losing the comparison anchor."""

    ACTIONS = [
        action("S&P", "BB-", "2018-05-01"),   # before the window
        action("S&P", "B+", "2021-02-01"),    # first in-window action
        action("S&P", "B", "2023-08-01"),
    ]

    def test_actions_before_the_window_are_not_reported(self):
        got = classify_transitions(self.ACTIONS, SCALE, since=D(2020, 1, 1))
        assert [t.as_of_date for t in got] == [D(2021, 2, 1), D(2023, 8, 1)]

    def test_the_first_in_window_action_is_classified_against_the_one_before_it(self):
        # Without the out-of-window anchor this would be reported as INITIAL,
        # silently hiding a real 2021 downgrade from BB-.
        got = classify_transitions(self.ACTIONS, SCALE, since=D(2020, 1, 1))
        assert got[0].kind == DOWNGRADE
        assert got[0].from_rating == "BB-"
        assert got[0].notches == -1

    def test_an_agency_whose_first_ever_action_is_in_window_stays_initial(self):
        got = classify_transitions(
            [action("Moody's", "B1", "2021-04-01")], SCALE, since=D(2020, 1, 1))
        assert got[0].kind == INITIAL


def test_a_rating_missing_from_the_scale_is_reported_not_guessed():
    # An unmappable rating must not silently become notch 0 (which would read
    # as a catastrophic downgrade). It is excluded, and named.
    got = classify_transitions([
        action("S&P", "B", "2021-01-01"),
        action("S&P", "NR", "2022-01-01"),
    ], SCALE)
    assert [t.kind for t in got] == [INITIAL]
    assert classify_transitions.__doc__  # sanity: the rule is documented


def test_unmappable_ratings_are_returned_for_the_caller_to_surface():
    from backend.scoring.rating_history import split_unmappable

    mappable, unmappable = split_unmappable(
        [action("S&P", "B", "2021-01-01"), action("S&P", "NR", "2022-01-01")], SCALE)
    assert [a.rating for a in mappable] == ["B"]
    assert [a.rating for a in unmappable] == ["NR"]


def test_fitch_is_scored_on_the_sp_scale():
    # SPEC §3 groups "S&P / Fitch" in one column; the scale table has no
    # separate Fitch rows, so Fitch actions must resolve against S&P's.
    got = classify_transitions([
        action("Fitch", "B+", "2021-01-01"),
        action("Fitch", "B", "2022-01-01"),
    ], SCALE)
    assert got[1].kind == DOWNGRADE


def test_no_actions_yields_no_transitions():
    assert classify_transitions([], SCALE) == []

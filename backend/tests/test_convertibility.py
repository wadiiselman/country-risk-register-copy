"""
Tests for dimension K - convertibility and transfer, Operating Reference v1.0.

"The one judgement score. Take the level of whichever is weaker: the ability
to convert local currency into hard currency, or the ability to transfer the
proceeds out." Plus standing rule 4: "Where the jurisdiction requires the
investment to be registered with the central bank at entry as a precondition
of repatriation, K cannot exceed 4."

K is DERIVED from the two recorded judgements and the registration fact, never
entered as a number of its own - so the weaker-limb rule and the cap are
applied the same way every time, and cannot drift from what was recorded.
"""
import pytest

from backend.scoring.convertibility import ENTRY_REGISTRATION_CAP, k_score


class TestWeakerLimbGoverns:
    @pytest.mark.parametrize("convertibility,transfer,k", [
        (5, 5, 5), (5, 2, 2), (2, 5, 2), (3, 4, 3), (1, 1, 1)])
    def test_the_weaker_of_the_two_is_the_score(self, convertibility, transfer, k):
        assert k_score(convertibility, transfer, entry_registration_required=False) == k

    def test_string_levels_as_stored_are_read(self):
        # analyst_assessments.value is TEXT; the stored "4" must score as 4.
        assert k_score("4", "3", entry_registration_required=False) == 3


class TestEntryRegistrationCap:
    def test_registration_caps_a_five_at_four(self):
        assert k_score(5, 5, entry_registration_required=True) == ENTRY_REGISTRATION_CAP == 4

    def test_the_cap_never_raises_a_lower_score(self):
        assert k_score(5, 2, entry_registration_required=True) == 2

    def test_an_unknown_registration_requirement_applies_no_cap(self):
        # Not recorded is not "required": the cap is a rule about a fact, and
        # an absent fact cannot trigger it.
        assert k_score(5, 5, entry_registration_required=None) == 5


class TestNothingIsInvented:
    @pytest.mark.parametrize("convertibility,transfer", [
        (None, 4), (4, None), (None, None)])
    def test_one_missing_limb_gives_no_score(self, convertibility, transfer):
        # "The weaker of the two" cannot be read from one - scoring on the
        # limb that exists would report the stronger half as the whole.
        assert k_score(convertibility, transfer, entry_registration_required=False) is None

    @pytest.mark.parametrize("bad", [0, 6, "x", "", 3.5])
    def test_a_level_off_the_rubric_gives_no_score(self, bad):
        assert k_score(bad, 4, entry_registration_required=False) is None

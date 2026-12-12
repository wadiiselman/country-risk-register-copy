"""The before/after for the rating rule - its selection rules."""
import datetime

from backend.exports.rating_rule_comparison import middle, months_before, weakest

R = [(8, "B", "S&P"), (6, "Caa1", "Moody's"), (7, "B-", "Fitch")]


def test_weakest_of_all_current():
    assert weakest(R)[1] == "Caa1"


def test_middle_of_three_is_the_basel_convention():
    assert middle(R)[1] == "B-"


def test_with_two_ratings_the_lower():
    assert middle(R[:2])[1] == "Caa1"


def test_one_rating_and_none():
    assert middle(R[:1])[1] == "B" and middle([]) is None and weakest([]) is None


def test_months_before_handles_month_ends():
    assert months_before(datetime.date(2026, 12, 31), 36) == datetime.date(2023, 12, 31)
    assert months_before(datetime.date(2026, 3, 31), 1) == datetime.date(2026, 2, 28)

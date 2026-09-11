"""
Tests for the TradingEconomics months-of-cover calculation.

    months of cover = foreign-currency reserves / monthly imports of goods

which is the user's formula, reserves / (annual imports / 12), written for
the monthly figure TradingEconomics actually publishes. Worked example from
the user, Egypt, both in US$ millions: 57,220 / 12,432 = 4.60.

WHAT MAKES THIS HARDER THAN THE FORMULA
---------------------------------------
TradingEconomics publishes each market in ITS OWN terms:

  * currency - Nigeria in NGN, Tunisia in TND, Mali in XOF; only some in USD;
  * scale    - "Million", "Billion", "Thousand" and, for Gambia, "Thousands";
  * period   - monthly for most, QUARTERLY for Mali and Gambia.

So the value is stored as published, and turned into US$ millions per month
here, at read time, in pure code whose every step is shown on screen. A
number converted at ingestion and stored as if TradingEconomics had
published it would be exactly what SPEC.md forbids.

Anything the code cannot convert with confidence - an unknown unit, a
currency it holds no rate for, a negative import figure - yields None and a
reason, never a guess.
"""
import pytest

from backend.scoring.te_cover import (
    IMPLAUSIBLE_FACTOR,
    calculate_te_cover,
    end_of_period_rate,
    monthly_equivalent,
    parse_unit,
    period_average_rate,
    plausibility,
    to_usd_millions,
)


# ------------------------------------------------------------------ units
class TestParseUnit:
    @pytest.mark.parametrize("unit,expected", [
        ("USD Million", ("USD", 1e6)),
        ("USD Billion", ("USD", 1e9)),
        ("TND Thousand", ("TND", 1e3)),
        ("GMD Thousands", ("GMD", 1e3)),       # Gambia's plural, verbatim
        ("XOF Billion", ("XOF", 1e9)),
        ("NGN Million", ("NGN", 1e6)),
        ("  mwk   billion ", ("MWK", 1e9)),     # case and spacing
    ])
    def test_known_units(self, unit, expected):
        assert parse_unit(unit) == expected

    @pytest.mark.parametrize("unit", ["", None, "percent", "USD", "Million",
                                      "USD Trillions of units", "US$ Million"])
    def test_anything_else_is_refused_not_guessed(self, unit):
        assert parse_unit(unit) is None


# ---------------------------------------------------------------- periods
class TestMonthlyEquivalent:
    def test_monthly_is_unchanged(self):
        assert monthly_equivalent(12432.0, "Monthly") == 12432.0

    def test_quarterly_is_divided_by_three(self):
        """Mali: 1,048.2 bn XOF for Q1 2026 is 349.4 bn a month."""
        assert monthly_equivalent(1048.2, "Quarterly") == pytest.approx(349.4)

    def test_yearly_is_divided_by_twelve(self):
        assert monthly_equivalent(1200.0, "Yearly") == pytest.approx(100.0)

    def test_unknown_frequency_is_refused(self):
        assert monthly_equivalent(100.0, "Weekly") is None
        assert monthly_equivalent(100.0, None) is None


# ---------------------------------------------------------- exchange rates
RATES = [("2026-03-30", 600.0), ("2026-03-31", 610.0),
         ("2026-02-15", 590.0), ("2026-01-10", 580.0),
         ("2025-12-31", 575.0)]


class TestRates:
    def test_period_average_covers_the_whole_quarter(self):
        # Q1 2026: Jan, Feb, Mar quotes; December excluded.
        r = period_average_rate(RATES, "2026-03-31", "Quarterly")
        assert r == pytest.approx((600 + 610 + 590 + 580) / 4)

    def test_period_average_covers_only_the_month(self):
        r = period_average_rate(RATES, "2026-03-31", "Monthly")
        assert r == pytest.approx((600 + 610) / 2)

    def test_period_with_no_quotes_has_no_rate(self):
        assert period_average_rate(RATES, "2024-06-30", "Monthly") is None

    def test_end_of_period_takes_the_last_quote_on_or_before(self):
        assert end_of_period_rate(RATES, "2026-03-31") == 610.0

    def test_end_of_period_accepts_a_weekend_gap(self):
        # No quote on the 31st? The last trading day before it stands.
        assert end_of_period_rate([("2026-01-29", 580.0)], "2026-01-31") == 580.0

    def test_end_of_period_refuses_a_stale_quote(self):
        assert end_of_period_rate([("2025-11-01", 560.0)], "2026-03-31") is None


class TestToUsdMillions:
    def test_usd_needs_no_rate(self):
        assert to_usd_millions(57220.0, "USD Million", None) == 57220.0

    def test_usd_billions_scale_to_millions(self):
        assert to_usd_millions(1.5, "USD Billion", None) == pytest.approx(1500.0)

    def test_local_currency_is_converted(self):
        # 25,549,077 thousand TND at 3.0 TND per USD = 8,516.4 US$ mn.
        assert to_usd_millions(25_549_077.0, "TND Thousand", 3.0) == pytest.approx(8516.359)

    def test_local_currency_without_a_rate_is_refused(self):
        assert to_usd_millions(100.0, "TND Thousand", None) is None

    def test_unknown_unit_is_refused(self):
        assert to_usd_millions(100.0, "percent", 3.0) is None


# ----------------------------------------------------------- the calculation
def te(value, unit, freq, as_of):
    return {"value": value, "unit": unit, "frequency": freq, "as_of_date": as_of}


class TestCalculateCover:
    def test_the_users_egypt_example(self):
        """57,220 / 12,432 = 4.60 - the figure the user calculated by hand."""
        r = calculate_te_cover(
            reserves=te(57220.0, "USD Million", "Monthly", "2026-08-31"),
            imports=te(12432.0, "USD Million", "Monthly", "2026-06-30"),
            currency="EGP", rates=[])
        assert r["value"] == pytest.approx(4.60, abs=0.005)
        assert r["reason"] is None

    def test_quarterly_local_currency_imports(self):
        """Mali-shaped: XOF billions per quarter, converted and made monthly."""
        r = calculate_te_cover(
            reserves={"value": 5000.0, "unit": "USD Million", "frequency": None,
                      "as_of_date": "2026-03-31", "source": "OXFORD_ECONOMICS"},
            imports=te(1048.2, "XOF Billion", "Quarterly", "2026-03-31"),
            currency="XOF", rates=[("2026-01-15", 600.0), ("2026-03-15", 600.0)])
        # 1,048.2 bn XOF / 3 / 600 = 582.33 US$ mn a month; 5,000 / 582.33.
        assert r["imports_monthly_usd_mn"] == pytest.approx(582.333, rel=1e-4)
        assert r["value"] == pytest.approx(8.586, rel=1e-3)

    def test_the_steps_are_returned_for_display(self):
        r = calculate_te_cover(
            reserves=te(57220.0, "USD Million", "Monthly", "2026-08-31"),
            imports=te(12432.0, "USD Million", "Monthly", "2026-06-30"),
            currency="EGP", rates=[])
        for key in ("reserves_usd_mn", "imports_monthly_usd_mn", "imports_rate",
                    "reserves_rate", "reserves_as_of", "imports_as_of"):
            assert key in r

    def test_negative_imports_are_refused_not_flipped(self):
        """Guinea-Bissau publishes -288: a debit sign. Flipping it would be a
        guess about a source's convention; refusing it is not."""
        r = calculate_te_cover(
            reserves=te(1000.0, "USD Million", "Monthly", "2026-06-30"),
            imports=te(-288.0, "XOF Million", "Monthly", "2025-12-31"),
            currency="XOF", rates=[("2025-12-15", 600.0)])
        assert r["value"] is None
        assert "negative" in r["reason"]

    def test_zero_imports_are_refused(self):
        r = calculate_te_cover(
            reserves=te(1000.0, "USD Million", "Monthly", "2026-06-30"),
            imports=te(0.0, "USD Million", "Monthly", "2026-06-30"),
            currency="USD", rates=[])
        assert r["value"] is None

    def test_currency_it_holds_no_rate_for_is_refused(self):
        """A local-currency figure in a currency other than the market's own
        cannot be converted with the market's exchange-rate series."""
        r = calculate_te_cover(
            reserves=te(1000.0, "USD Million", "Monthly", "2026-06-30"),
            imports=te(500.0, "EUR Million", "Monthly", "2026-06-30"),
            currency="XOF", rates=[("2026-06-15", 600.0)])
        assert r["value"] is None
        assert "EUR" in r["reason"]

    def test_missing_rate_for_the_period_is_refused(self):
        r = calculate_te_cover(
            reserves=te(1000.0, "USD Million", "Monthly", "2026-06-30"),
            imports=te(500.0, "NGN Million", "Monthly", "2026-06-30"),
            currency="NGN", rates=[])
        assert r["value"] is None
        assert "rate" in r["reason"]

    def test_missing_reserves_is_refused(self):
        r = calculate_te_cover(
            reserves=None, imports=te(500.0, "USD Million", "Monthly", "2026-06-30"),
            currency="USD", rates=[])
        assert r["value"] is None
        assert "reserves" in r["reason"]

    def test_local_currency_reserves_use_the_end_of_period_rate(self):
        """Reserves are a STOCK at a date, imports a FLOW over a period: the
        stock converts at the rate on its date, the flow at the average."""
        r = calculate_te_cover(
            reserves=te(3_000_000.0, "TND Thousand", "Monthly", "2026-07-31"),
            imports=te(9000.0, "TND Million", "Monthly", "2026-07-31"),
            currency="TND",
            rates=[("2026-07-01", 2.8), ("2026-07-31", 3.2)])
        assert r["reserves_rate"] == 3.2            # the 31st, not the average
        assert r["imports_rate"] == pytest.approx(3.0)
        # 3,000,000k TND / 3.2 = 937.5 mn; 9,000 mn TND / 3.0 = 3,000 mn.
        assert r["value"] == pytest.approx(937.5 / 3000.0)


# ------------------------------------------------------------ plausibility
class TestPlausibility:
    """The calculation checked against every PUBLISHED ratio for the market.

    Audit of 2026-09-11: of the 38 markets the calculation ran for, 35 sat
    within 1.7x of at least one published ratio (Oxford, FRED / IMF AFRREO,
    IMF ARA). The other three were 11x, 35x and 160x off - Malawi's imports
    labelled "USD Million" at a level only a kwacha figure could reach. That
    is a unit mislabel at the source, and showing 0.00 months as a finding
    would be worse than showing nothing.
    """

    def test_egypt_agrees(self):
        verdict, nearest = plausibility(4.60, [3.68, 4.89])
        assert verdict == "ok"
        assert nearest == pytest.approx(4.89 / 4.60, rel=1e-3)

    def test_nearest_published_ratio_decides(self):
        # Angola: 10.44 against Oxford 10.10 and FRED 7.08 - Oxford is near.
        assert plausibility(10.44, [10.10, 7.08])[0] == "ok"

    def test_malawi_unit_mislabel_is_implausible(self):
        assert plausibility(0.0016, [0.25])[0] == "implausible"

    def test_liberia_is_implausible(self):
        verdict, nearest = plausibility(0.08, [2.63])
        assert verdict == "implausible"
        assert nearest == pytest.approx(32.875)

    def test_too_high_is_implausible_too(self):
        assert plausibility(30.0, [2.0])[0] == "implausible"

    def test_exactly_the_factor_is_still_ok(self):
        # Strictly beyond the factor: a boundary case is given the benefit.
        assert plausibility(IMPLAUSIBLE_FACTOR * 2.0, [2.0])[0] == "ok"

    def test_no_published_ratio_means_unchecked_not_ok(self):
        assert plausibility(4.0, []) == ("unchecked", None)

    def test_no_value_is_unchecked(self):
        assert plausibility(None, [3.0]) == ("unchecked", None)

    def test_a_zero_cover_against_published_ratios_is_implausible(self):
        assert plausibility(0.0, [3.0])[0] == "implausible"

    def test_non_positive_references_are_ignored(self):
        assert plausibility(4.0, [0.0, -1.0, None]) == ("unchecked", None)

    def test_the_factor_separates_the_audited_groups(self):
        """1.7x (the worst plausible case) must pass, 11x (the mildest
        implausible one) must not."""
        assert 1.7 < IMPLAUSIBLE_FACTOR < 11.0

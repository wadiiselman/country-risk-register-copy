"""
Tests for the Oxford Economics ingestor's parsing.

The fixture in fixtures/oxford_reserves_quarterly.json is a VERBATIM capture
of a real response for RES$M (Nigeria + Tunisia, quarterly, 2024-2026),
trimmed only of the author contact fields. Testing against a real captured
response rather than a hand-written one is the point: the shape below -
"YYYYQQ" string keys, an empty AnnualData when quarterly was requested,
per-country metadata - is what the API actually does, not what the docs say.

The forecast boundary is the load-bearing case. Both countries carry
HistoricalEndYear 2026, but Nigeria's HistoricalEndQuarter is 2 and
Tunisia's is 1, so Nigeria has two projected quarters and Tunisia three.
Nothing in the values themselves reveals that, and a register that renders a
projection as a measurement is the failure this project exists to prevent.

No network: every test here drives parse_country / build_body directly.
"""
import json
from pathlib import Path

import pytest

from backend.ingestion.oxford_economics import (
    START_YEAR,
    MissingApiKey,
    OxfordEconomicsIngestor,
)

FIXTURE = Path(__file__).parent / "fixtures" / "oxford_reserves_quarterly.json"

MAPPING = {
    "id": "test-mapping-id",
    "indicator_code": "RESERVES_MONTHS_IMPORT",
    "source_indicator_code": "RES$M",
    "frequency": "QUARTERLY",
    "unit": "Months",
    "source_params": '{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", "MeasureCode": "L"}',
}


@pytest.fixture
def payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def entries(payload):
    return {e["LocationCode"]: e for e in payload["value"]}


@pytest.fixture
def ingestor():
    # An explicit dummy key, so the test never depends on (or reads) the
    # real OE_API_KEY in the environment.
    return OxfordEconomicsIngestor(api_key="test-key-not-real")


# ------------------------------------------------------------- quarter keys

@pytest.mark.parametrize("key, expected", [
    ("202401", "2024-03-31"),
    ("202402", "2024-06-30"),
    ("202403", "2024-09-30"),
    ("202404", "2024-12-31"),
])
def test_quarter_key_becomes_quarter_end_date(key, expected):
    """'202401' is 2024 Q1, dated its last day - not 2024-01-01."""
    assert OxfordEconomicsIngestor.period_end_date(key, "QUARTERLY") == expected


@pytest.mark.parametrize("key, expected", [
    ("202401", "2024-01-31"),
    ("202402", "2024-02-29"),      # 2024 is a leap year
    ("202409", "2024-09-30"),
    ("202412", "2024-12-31"),
    ("202502", "2025-02-28"),
])
def test_month_key_becomes_month_end_date(key, expected):
    assert OxfordEconomicsIngestor.period_end_date(key, "MONTHLY") == expected


def test_the_same_key_means_different_things_at_different_frequencies():
    """The load-bearing ambiguity: '202402' is six digits either way.

    Read as a quarter it is June; read as a month it is February. Only the
    requested frequency separates them, so getting this wrong silently
    misdates the whole series rather than raising.
    """
    assert OxfordEconomicsIngestor.period_end_date("202402", "QUARTERLY") == "2024-06-30"
    assert OxfordEconomicsIngestor.period_end_date("202402", "MONTHLY") == "2024-02-29"


def test_period_end_dates_sort_chronologically():
    """The schema stores dates as TEXT and relies on lexicographic ordering."""
    keys = ["202401", "202406", "202511", "202601", "202612"]
    dates = [OxfordEconomicsIngestor.period_end_date(k, "MONTHLY") for k in keys]
    assert dates == sorted(dates)


def test_rejects_a_key_that_is_not_a_quarter():
    with pytest.raises(ValueError):
        OxfordEconomicsIngestor.period_end_date("202405", "QUARTERLY")


def test_rejects_a_key_that_is_not_a_month():
    with pytest.raises(ValueError):
        OxfordEconomicsIngestor.period_end_date("202413", "MONTHLY")


# ------------------------------------------------------------ series parsing

def test_parses_every_quarter_in_the_series(ingestor, entries):
    observations, _ = ingestor.parse_country(entries["NGA"], "QUARTERLY")
    assert len(observations) == 12
    assert observations[0]["as_of_date"] == "2024-03-31"
    assert observations[0]["value"] == pytest.approx(9.056347)
    assert observations[-1]["as_of_date"] == "2026-12-31"


def test_observations_come_back_in_date_order(ingestor, entries):
    """Sorted here, not left to dict order, so the chart never zigzags."""
    observations, _ = ingestor.parse_country(entries["TUN"], "QUARTERLY")
    dates = [o["as_of_date"] for o in observations]
    assert dates == sorted(dates)


def test_vintage_is_per_country_not_per_run(ingestor, entries):
    """LastUpdate differs between countries in the same response."""
    nga, _ = ingestor.parse_country(entries["NGA"], "QUARTERLY")
    tun, _ = ingestor.parse_country(entries["TUN"], "QUARTERLY")
    assert {o["source_vintage"] for o in nga} == {"03 September 2026"}
    assert {o["source_vintage"] for o in tun} == {"10 March 2026"}


def test_annual_request_reads_annual_data_and_finds_none(ingestor, entries):
    """A quarterly response has an EMPTY AnnualData - it must not fall back."""
    observations, _ = ingestor.parse_country(entries["NGA"], "ANNUAL")
    assert observations == []


def test_null_values_are_skipped_not_stored_as_zero(ingestor, entries):
    entry = dict(entries["NGA"])
    entry["QuarterlyData"] = {"202401": 9.05, "202402": None, "202403": 12.2}
    observations, _ = ingestor.parse_country(entry, "QUARTERLY")
    assert [o["as_of_date"] for o in observations] == ["2024-03-31", "2024-09-30"]


# --------------------------------------------------------- forecast boundary

def test_nigeria_last_two_quarters_are_forecast(ingestor, entries):
    """HistoricalEndQuarter 2 of 2026: Q3 and Q4 are projections."""
    observations, _ = ingestor.parse_country(entries["NGA"], "QUARTERLY")
    forecast_dates = [o["as_of_date"] for o in observations if o["is_forecast"]]
    assert forecast_dates == ["2026-09-30", "2026-12-31"]


def test_tunisia_last_three_quarters_are_forecast(ingestor, entries):
    """HistoricalEndQuarter 1 of 2026 - a different boundary, same response."""
    observations, _ = ingestor.parse_country(entries["TUN"], "QUARTERLY")
    forecast_dates = [o["as_of_date"] for o in observations if o["is_forecast"]]
    assert forecast_dates == ["2026-06-30", "2026-09-30", "2026-12-31"]


def test_the_historical_end_quarter_itself_is_not_forecast(ingestor, entries):
    """Nigeria's 2026 Q2 IS measured. An off-by-one here mislabels real data."""
    observations, _ = ingestor.parse_country(entries["NGA"], "QUARTERLY")
    q2 = next(o for o in observations if o["as_of_date"] == "2026-06-30")
    assert q2["is_forecast"] == 0


def test_quarter_is_compared_not_just_year():
    """2026 Q3 is after 2026 Q2 - comparing years alone calls both historical."""
    metadata = {"HistoricalEndYear": 2026, "HistoricalEndQuarter": 2}
    assert OxfordEconomicsIngestor.is_forecast("202603", metadata) is True
    assert OxfordEconomicsIngestor.is_forecast("202602", metadata) is False


def test_missing_historical_end_marks_everything_forecast():
    """If Oxford does not say where actuals stop, do not assert that they did."""
    assert OxfordEconomicsIngestor.is_forecast("202401", {}) is True


def test_is_forecast_is_stored_as_int_for_a_strict_table():
    """quantitative_observations is STRICT with CHECK (is_forecast IN (0,1))."""
    ing = OxfordEconomicsIngestor(api_key="x")
    observations, _ = ing.parse_country(
        json.loads(FIXTURE.read_text(encoding="utf-8"))["value"][0], "QUARTERLY")
    assert all(o["is_forecast"] in (0, 1) for o in observations)
    assert all(isinstance(o["is_forecast"], int) for o in observations)


# -------------------------------------------------------------- missing data

def test_a_country_absent_from_the_response_yields_no_rows(ingestor, entries):
    """COD was requested and not returned. That is coverage, not an error."""
    ingestor._cache[MAPPING["id"]] = entries
    observations, raw = ingestor.fetch_and_parse("COD", MAPPING)
    assert observations == []
    assert "no data returned" in raw


def test_a_present_country_reports_its_split_in_the_raw_log(ingestor, entries):
    """The audit trail has to say how much of what it stored was projected."""
    ingestor._cache[MAPPING["id"]] = entries
    _, raw = ingestor.fetch_and_parse("NGA", MAPPING)
    assert "10 historical, 2 forecast" in raw


# ------------------------------------------------------------- request body

def test_body_takes_its_codes_from_seed_data_not_from_python(ingestor):
    """The mnemonics must come off the mapping row (SPEC.md hard constraint)."""
    body = ingestor.build_body(MAPPING, ["TUN", "NGA"])
    assert body["DatabankCode"] == "WDMacro"
    assert body["Variables"][0]["VariableCode"] == "RES$M"
    assert body["Variables"][0]["ProductTypeCode"] == "WMC"


def test_body_requests_every_country_in_one_call(ingestor):
    countries = ["TUN", "NGA", "COD", "KEN"]
    body = ingestor.build_body(MAPPING, countries)
    assert [r["RegionCode"] for r in body["Regions"]] == countries


def test_body_frequency_follows_the_mapping(ingestor):
    assert ingestor.build_body(MAPPING, ["TUN"])["Frequency"] == "Quarterly"
    annual = dict(MAPPING, frequency="ANNUAL")
    assert ingestor.build_body(annual, ["TUN"])["Frequency"] == "Annual"


def test_body_starts_at_the_configured_year(ingestor):
    body = ingestor.build_body(MAPPING, ["TUN"])
    assert body["StartYear"] == START_YEAR["QUARTERLY"]
    assert body["EndYear"] >= START_YEAR["QUARTERLY"]


def test_the_annual_window_reaches_further_back(ingestor):
    """Three annual points is not a history, and for DR Congo it is none:
    its measured data ends in 2023, so a 2024 start returns no actuals."""
    annual = ingestor.build_body(MAPPING, ["TUN"], "ANNUAL")
    assert annual["StartYear"] == START_YEAR["ANNUAL"]
    assert START_YEAR["ANNUAL"] < START_YEAR["MONTHLY"]


def test_an_unsupported_frequency_is_refused(ingestor):
    with pytest.raises(ValueError, match="frequency"):
        ingestor.build_body(MAPPING, ["TUN"], "WEEKLY")


def test_a_mapping_without_source_params_fails_loudly(ingestor):
    """Better than silently posting a body with no databank."""
    with pytest.raises(ValueError, match="source_params"):
        ingestor.build_body(dict(MAPPING, source_params=None), ["TUN"])


# ------------------------------------------------------------------ api key

def test_absent_api_key_raises_instead_of_posting_unauthenticated():
    ing = OxfordEconomicsIngestor(api_key="")
    with pytest.raises(MissingApiKey):
        ing._fetch_all_countries(MAPPING)


def test_the_key_is_never_a_module_level_literal():
    """SPEC.md: no secrets in code, not even temporarily."""
    source = Path(
        __file__).resolve().parents[1] / "ingestion" / "oxford_economics.py"
    text = source.read_text(encoding="utf-8")
    assert "OE_API_KEY" in text          # it is read...
    assert "os.environ" in text          # ...from the environment


# ------------------------------------------------------------- envelope

def test_wrapped_envelope_is_unpacked(payload):
    """{"value": [...], "Count": n} - what a 3-country request returned."""
    entries = OxfordEconomicsIngestor.entries_of(payload)
    assert [e["LocationCode"] for e in entries] == ["NGA", "TUN"]


def test_bare_array_envelope_is_accepted(payload):
    """A 27-country request returned a bare array on the same endpoint.

    Handling only the wrapped form made the ingestor store nothing at all
    while reporting a successful run.
    """
    entries = OxfordEconomicsIngestor.entries_of(payload["value"])
    assert [e["LocationCode"] for e in entries] == ["NGA", "TUN"]


def test_an_unexpected_envelope_yields_no_entries():
    assert OxfordEconomicsIngestor.entries_of(None) == []
    assert OxfordEconomicsIngestor.entries_of({"unexpected": 1}) == []


# ------------------------------------------------- region codes / coverage

MAPPING_WITH_OVERRIDE = dict(
    MAPPING,
    source_params='{"DatabankCode": "WDMacro", "ProductTypeCode": "WMC", '
                  '"MeasureCode": "L", "RegionCodeOverrides": {"COD": "ZAR"}}',
)


def test_dr_congo_is_requested_under_oxfords_own_code(ingestor):
    """Oxford files DR Congo as ZAR. Asking for COD returns nothing, silently."""
    body = ingestor.build_body(MAPPING_WITH_OVERRIDE, ["TUN", "COD", "NGA"])
    assert [r["RegionCode"] for r in body["Regions"]] == ["TUN", "ZAR", "NGA"]


def test_countries_without_an_override_are_requested_unchanged(ingestor):
    codes = OxfordEconomicsIngestor.region_codes(MAPPING_WITH_OVERRIDE, ["TUN", "COD"])
    assert codes == {"TUN": "TUN", "COD": "ZAR"}


def test_a_mapping_with_no_overrides_still_works(ingestor):
    assert OxfordEconomicsIngestor.region_codes(MAPPING, ["TUN"]) == {"TUN": "TUN"}


def test_frequency_can_be_overridden_for_the_annual_retry(ingestor):
    """The retry re-asks annually without touching the mapping's own value."""
    assert ingestor.build_body(MAPPING, ["TUN"], "ANNUAL")["Frequency"] == "Annual"
    assert ingestor.build_body(MAPPING, ["TUN"])["Frequency"] == "Quarterly"
    monthly = dict(MAPPING, frequency="MONTHLY")
    assert ingestor.build_body(monthly, ["TUN"])["Frequency"] == "Monthly"


def test_annual_series_dates_to_year_end(ingestor):
    """An annual-only country's points land on 31 December, still sortable."""
    entry = {
        "AnnualData": {"2024": 2.94, "2025": 5.89, "2026": 5.58},
        "QuarterlyData": {},
        "Metadata": {"HistoricalEndYear": 2024, "LastUpdate": "15 April 2026"},
    }
    observations, _ = ingestor.parse_country(entry, "ANNUAL")
    assert [o["as_of_date"] for o in observations] == [
        "2024-12-31", "2025-12-31", "2026-12-31"]
    # HistoricalEndYear 2024 with no quarter: 2024 is measured, later years
    # are Oxford's projection.
    assert [o["is_forecast"] for o in observations] == [0, 1, 1]


# ----------------------------------------------------------------- monthly
#
# A second verbatim capture, requested at Frequency "Monthly": Nigeria
# (quarterly underneath), Benin (annual underneath) and DR Congo, which comes
# back under Oxford's ZAR code.

MONTHLY_FIXTURE = Path(__file__).parent / "fixtures" / "oxford_reserves_monthly.json"
MONTHLY_MAPPING = dict(MAPPING, frequency="MONTHLY")


@pytest.fixture
def monthly_entries():
    payload = json.loads(MONTHLY_FIXTURE.read_text(encoding="utf-8"))
    return {e["LocationCode"]: e for e in payload["value"]}


def test_monthly_returns_a_point_per_month(ingestor, monthly_entries):
    observations, _ = ingestor.parse_country(monthly_entries["NGA"], "MONTHLY")
    assert len(observations) == 36
    assert observations[0]["as_of_date"] == "2024-01-31"
    assert observations[-1]["as_of_date"] == "2026-12-31"


def test_monthly_keys_are_not_read_as_quarters(ingestor, monthly_entries):
    """Every month appears once. Read as quarters, 8 of 12 keys would raise
    and the rest would land on the wrong dates."""
    observations, _ = ingestor.parse_country(monthly_entries["NGA"], "MONTHLY")
    months_2024 = [o["as_of_date"] for o in observations if o["as_of_date"].startswith("2024")]
    assert len(months_2024) == 12
    assert months_2024[1] == "2024-02-29"


def test_monthly_forecast_boundary_is_the_end_of_the_historical_quarter(
        ingestor, monthly_entries):
    """There is no HistoricalEndMonth. Nigeria ends 2026 Q2, so June 2026 is
    measured and July is not."""
    observations, metadata = ingestor.parse_country(monthly_entries["NGA"], "MONTHLY")
    assert metadata["HistoricalEndQuarter"] == 2
    by_date = {o["as_of_date"]: o["is_forecast"] for o in observations}
    assert by_date["2026-06-30"] == 0
    assert by_date["2026-07-31"] == 1


def test_annual_underlying_series_marks_whole_years_forecast(
        ingestor, monthly_entries):
    """Benin ends 2024 Q4: every month of 2025 and 2026 is projection."""
    observations, _ = ingestor.parse_country(monthly_entries["BEN"], "MONTHLY")
    by_date = {o["as_of_date"]: o["is_forecast"] for o in observations}
    assert by_date["2024-12-31"] == 0
    assert by_date["2025-01-31"] == 1


# ------------------------------------------------------- native resolution

def test_monthly_request_does_not_produce_monthly_measurement(
        ingestor, monthly_entries):
    """Oxford up-samples by repeating each period's value. Nigeria's monthly
    series is its QUARTERLY figures carried across three months each - four
    distinct numbers per year, not twelve."""
    observations, _ = ingestor.parse_country(monthly_entries["NGA"], "MONTHLY")
    values_2024 = {round(o["value"], 6) for o in observations
                   if o["as_of_date"].startswith("2024")}
    assert len(values_2024) == 4
    assert ingestor.native_resolution(observations) == "quarterly"


def test_an_annual_series_repeated_monthly_is_detected_as_annual(
        ingestor, monthly_entries):
    """Benin holds one number across all twelve months of 2024."""
    observations, _ = ingestor.parse_country(monthly_entries["BEN"], "MONTHLY")
    values_2024 = {round(o["value"], 6) for o in observations
                   if o["as_of_date"].startswith("2024")}
    assert len(values_2024) == 1
    assert ingestor.native_resolution(observations) == "annual"


def test_a_genuinely_monthly_series_is_detected_as_monthly(ingestor):
    entry = {
        "MonthlyData": {f"2024{m:02d}": 1.0 + m / 10 for m in range(1, 13)},
        "Metadata": {"HistoricalEndYear": 2024, "HistoricalEndQuarter": 4,
                     "LastUpdate": "01 January 2026"},
    }
    observations, _ = ingestor.parse_country(entry, "MONTHLY")
    assert ingestor.native_resolution(observations) == "monthly"


def test_dr_congo_comes_back_under_zar_in_a_monthly_response(monthly_entries):
    """Oxford answers with ITS region code; storage translates back to COD."""
    assert "ZAR" in monthly_entries
    assert "COD" not in monthly_entries


# ---- picking a frequency per market ------------------------------------
#
# [user, 2026-09-28] "I need always the most recent data from all APIs, so the
# frequency matters." Frequency is a property of the MARKET's series: Oxford
# publishes South Africa's sovereign risk monthly to 2026-06 and Chad's
# annually to 2024, and asking one frequency for everyone either loses markets
# or loses months.

def entry(annual=None, quarterly=None, monthly=None, end_year=2026, end_quarter=2):
    return {
        "LocationCode": "TUN",
        "Metadata": {"HistoricalEndYear": end_year, "HistoricalEndQuarter": end_quarter,
                     "LastUpdate": "22 September 2026"},
        "AnnualData": annual or {},
        "QuarterlyData": quarterly or {},
        "MonthlyData": monthly or {},
    }


def test_the_freshest_frequency_wins():
    """Monthly reaches 2026-06; annual stops at 2025-12. Take monthly."""
    ing = OxfordEconomicsIngestor()
    replies = {
        "MONTHLY": entry(monthly={f"2026{m:02d}": 4.0 for m in range(1, 7)}),
        "ANNUAL": entry(annual={"2024": 4.1, "2025": 4.0}),
    }
    assert ing.pick_frequency(replies, ["MONTHLY", "QUARTERLY", "ANNUAL"]) == "MONTHLY"


def test_on_a_tie_the_coarsest_wins():
    """Oxford UP-SAMPLES: where it holds one annual figure it repeats that
    figure across the months. Keeping the monthly series there would store
    twelve copies of one number and draw a staircase that reads as data."""
    ing = OxfordEconomicsIngestor()
    replies = {
        "MONTHLY": entry(monthly={f"2025{m:02d}": 4.0 for m in range(1, 13)},
                         end_year=2025, end_quarter=4),
        "ANNUAL": entry(annual={"2024": 4.1, "2025": 4.0}, end_year=2025, end_quarter=4),
    }
    assert ing.pick_frequency(replies, ["MONTHLY", "QUARTERLY", "ANNUAL"]) == "ANNUAL"


def test_a_finer_series_that_really_moves_beats_the_coarser_one_on_a_tie():
    """The tie-break is not "coarsest" but "coarsest of those that say the
    same amount" [user, 2026-09-29].

    Egypt's exchange-rate risk is the live case: Oxford's quarterly series moves
    almost every quarter from 2020Q1 through the devaluations to 2024Q4, where
    the annual series shows one point a year. Both end on 2024-12-31, so the old
    rule stored the annual one and the register lost every move inside a year
    without gaining a day of recency.
    """
    ing = OxfordEconomicsIngestor()
    replies = {
        "QUARTERLY": entry(quarterly={"20243": 4.1, "20244": 4.1, "20251": 4.1,
                                      "20252": 4.3, "20253": 4.5, "20254": 4.6},
                           end_year=2025, end_quarter=4),
        "ANNUAL": entry(annual={"2024": 4.1, "2025": 4.6}, end_year=2025, end_quarter=4),
    }
    assert ing.pick_frequency(replies, ["QUARTERLY", "ANNUAL"]) == "QUARTERLY"


def test_an_up_sampled_series_does_not_count_as_moving_more():
    """The same annual figures asked for quarterly: four copies of each, so the
    series takes exactly as many steps and the coarser one still wins. This is
    what stops the new rule from undoing the old one."""
    ing = OxfordEconomicsIngestor()
    replies = {
        "QUARTERLY": entry(quarterly={"20241": 4.1, "20242": 4.1, "20243": 4.1,
                                      "20244": 4.1, "20251": 4.6, "20252": 4.6,
                                      "20253": 4.6, "20254": 4.6},
                           end_year=2025, end_quarter=4),
        "ANNUAL": entry(annual={"2024": 4.1, "2025": 4.6}, end_year=2025, end_quarter=4),
    }
    assert ing.pick_frequency(replies, ["QUARTERLY", "ANNUAL"]) == "ANNUAL"


def test_recency_still_beats_resolution():
    """A fresher series wins even if it moves less - the first rule is the
    point of the whole mechanism."""
    ing = OxfordEconomicsIngestor()
    replies = {
        "QUARTERLY": entry(quarterly={"20251": 4.0, "20252": 4.0, "20253": 4.0,
                                      "20254": 4.0, "20261": 4.0, "20262": 4.0},
                           end_year=2026, end_quarter=2),
        "ANNUAL": entry(annual={"2023": 3.0, "2024": 4.1, "2025": 4.6},
                        end_year=2025, end_quarter=4),
    }
    assert ing.pick_frequency(replies, ["QUARTERLY", "ANNUAL"]) == "QUARTERLY"


def test_steps_counts_moves_not_distinct_values():
    """A value that falls and returns has moved twice, not once."""
    ing = OxfordEconomicsIngestor()
    there_and_back = entry(annual={"2022": 4.0, "2023": 3.0, "2024": 4.0},
                           end_year=2024, end_quarter=4)
    assert ing.steps(there_and_back, "ANNUAL") == 2
    flat = entry(annual={"2022": 4.0, "2023": 4.0, "2024": 4.0},
                 end_year=2024, end_quarter=4)
    assert ing.steps(flat, "ANNUAL") == 0


def test_a_projection_does_not_count_towards_resolution():
    """Oxford's forecast tail moves; it must not decide which series is kept."""
    ing = OxfordEconomicsIngestor()
    e = entry(annual={"2024": 4.0, "2025": 4.0, "2026": 5.0, "2027": 6.0},
              end_year=2025, end_quarter=4)
    assert ing.steps(e, "ANNUAL") == 0


def test_the_stored_row_carries_the_resolution_it_was_read_at():
    """So the page can state it instead of counting points to guess."""
    ing = OxfordEconomicsIngestor()
    observations, _ = ing.parse_country(
        entry(quarterly={"20251": 4.0, "20252": 4.1}, end_year=2025, end_quarter=4),
        "QUARTERLY")
    assert {o["frequency"] for o in observations} == {"Quarterly"}


def test_a_coarser_frequency_can_be_the_fresher_one():
    """Botswana and Mozambique: their monthly reserve series stops before their
    annual one does."""
    ing = OxfordEconomicsIngestor()
    replies = {
        "MONTHLY": entry(monthly={"202506": 3.0}, end_year=2025, end_quarter=2),
        "ANNUAL": entry(annual={"2025": 3.2}, end_year=2025, end_quarter=4),
    }
    assert ing.pick_frequency(replies, ["MONTHLY", "QUARTERLY", "ANNUAL"]) == "ANNUAL"


def test_a_series_with_nothing_measured_is_not_chosen():
    ing = OxfordEconomicsIngestor()
    only_projection = entry(annual={"2026": 4.0}, end_year=2024, end_quarter=4)
    assert ing.pick_frequency({"ANNUAL": only_projection}, ["ANNUAL"]) is None


def test_the_order_starts_at_the_mapping_and_adds_the_coarser_ones():
    """The seed still says what a series is published at; the chain only adds
    the fallbacks beneath it, so a quarterly mapping never asks for monthly."""
    ing = OxfordEconomicsIngestor()
    assert ing.frequency_order({"frequency": "MONTHLY"}) == ["MONTHLY", "QUARTERLY", "ANNUAL"]
    assert ing.frequency_order({"frequency": "QUARTERLY"}) == ["QUARTERLY", "ANNUAL"]
    assert ing.frequency_order({"frequency": "ANNUAL"}) == ["ANNUAL"]


def test_newest_measured_ignores_a_period_that_has_not_ended():
    """A 2026 annual point is a projection until 2026 ends, whatever the
    source's own metadata says."""
    ing = OxfordEconomicsIngestor()
    e = entry(annual={"2025": 4.0, "2026": 4.2}, end_year=2026, end_quarter=4)
    assert ing.newest_measured(e, "ANNUAL") == "2025-12-31"


# ---- a new quarter, when it arrives -------------------------------------
#
# [user, 2026-09-29] "when a new quarter value is available does the ingestor
# extract it automatically? for example the value of Q3 of 2026 is available,
# then this value is taken into consideration where relevant and applicable?"
#
# Yes, on the next ingestion run, and these pin the two halves of why: the
# request asks every frequency every time, so nothing has to be reconfigured
# when a series starts publishing further; and what counts as MEASURED follows
# Oxford's own historical-end marker - tightened by the calendar, so a quarter
# that has not finished is never measured however the source labels it.

def test_a_new_quarter_is_measured_as_soon_as_oxford_marks_it_historical():
    """The same payload, one quarter further along its historical end. Nothing
    else changes - no seed edit, no code change."""
    ing = OxfordEconomicsIngestor()
    series = {"20251": 5.4, "20252": 5.5, "20253": 5.6, "20254": 5.6,
              "20261": 5.6, "20262": 5.7}
    was = entry(quarterly=series, end_year=2026, end_quarter=1)
    now = entry(quarterly=series, end_year=2026, end_quarter=2)
    assert ing.newest_measured(was, "QUARTERLY") == "2026-03-31"
    assert ing.newest_measured(now, "QUARTERLY") == "2026-06-30"


def test_the_new_quarter_wins_the_frequency_choice_by_itself():
    """A market whose annual series stops in December and whose quarterly one
    has just published June must switch to quarterly on its own."""
    ing = OxfordEconomicsIngestor()
    replies = {
        "QUARTERLY": entry(quarterly={"20254": 5.6, "20261": 5.6, "20262": 5.7},
                           end_year=2026, end_quarter=2),
        "ANNUAL": entry(annual={"2024": 5.4, "2025": 5.6}, end_year=2025, end_quarter=4),
    }
    assert ing.pick_frequency(replies, ["QUARTERLY", "ANNUAL"]) == "QUARTERLY"


def test_a_quarter_that_has_not_ENDED_is_not_measured_whatever_oxford_says():
    """The calendar overrules the source. Oxford marks a quarter historical
    before it closes; the register does not call a period measured until it
    has actually happened, so Q3 becomes an actual on 1 October, not before."""
    ing = OxfordEconomicsIngestor()
    far_future = entry(quarterly={"20304": 9.9}, end_year=2030, end_quarter=4)
    assert ing.newest_measured(far_future, "QUARTERLY") is None

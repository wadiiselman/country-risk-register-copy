"""
Tests for the FRED ingestor and the derived months-of-cover calculation.

fixtures/fred_series.json is a VERBATIM capture of the live API for the three
series this register uses - the /series metadata and the full /series/
observations payload for each. No test here touches the network.

Three things about FRED would be silent failures in production, and each has
its own tests:

  * PERIOD STAMPING. FRED dates a period by its FIRST day. An annual value
    for 2025 arrives as "2025-01-01". Stored unchanged it would sit eleven
    months ahead of every other source's 2025 figure, and - worse - would
    pass a naive freshness check.
  * PROJECTIONS ARE UNMARKED. Nothing in the payload says a value is a
    forecast. Two of these three series end on one anyway. The only signal
    is that the period had not finished when the series was last updated.
  * SCALE. FRED returns raw USD (8,681,000,000); the register stores US$
    millions. The factor lives in seed data. Get it wrong and Tunisia's
    reserves differ from the IMF's by a factor of a million.

The derived-ratio tests exist because the ratio is exactly the sort of thing
SPEC.md says must be computed and covered rather than hand-entered.
"""
import json
from pathlib import Path

import pytest

from backend.ingestion.fred import FredIngestor, MissingApiKey
from backend.scoring.reserves_cover import (
    derive_series,
    latest_measured,
    months_of_cover,
)

FIXTURE = Path(__file__).parent / "fixtures" / "fred_series.json"


@pytest.fixture(scope="module")
def captured():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def payload_of(captured, series_id):
    return {"observations": captured[series_id]["observations"]}


def updated_of(captured, series_id):
    return captured[series_id]["series"]["last_updated"]


# --------------------------------------------------------------- period end
class TestPeriodEnd:
    """FRED's period-start stamp must become the period's last day."""

    def test_annual_moves_to_31_december(self):
        assert FredIngestor.period_end("2025-01-01", "A") == "2025-12-31"

    def test_monthly_moves_to_end_of_that_month(self):
        assert FredIngestor.period_end("2025-04-01", "M") == "2025-04-30"

    def test_february_in_a_leap_year_is_the_29th(self):
        # A hand-written table of month lengths gets this wrong, and the
        # error survives three years out of four.
        assert FredIngestor.period_end("2024-02-01", "M") == "2024-02-29"

    def test_february_in_a_common_year_is_the_28th(self):
        assert FredIngestor.period_end("2025-02-01", "M") == "2025-02-28"

    def test_quarterly_q4_carries_into_december(self):
        assert FredIngestor.period_end("2025-10-01", "Q") == "2025-12-31"

    def test_quarterly_q1(self):
        assert FredIngestor.period_end("2025-01-01", "Q") == "2025-03-31"

    def test_daily_is_already_a_single_day(self):
        assert FredIngestor.period_end("2025-04-17", "D") == "2025-04-17"

    def test_unparseable_date_is_returned_untouched(self):
        assert FredIngestor.period_end("not-a-date", "A") == "not-a-date"


# ------------------------------------------------------------ forecast rule
class TestForecastDetection:
    """A period that had not ended when the series was published is a forecast."""

    def test_period_ending_after_last_update_is_a_forecast(self):
        assert FredIngestor.is_forecast_observation("2026-12-31", "2026-01-22") is True

    def test_period_ended_before_last_update_is_measured(self):
        assert FredIngestor.is_forecast_observation("2025-12-31", "2026-01-22") is False

    def test_period_ending_on_the_update_day_is_measured(self):
        # Strictly after, not on or after: a series published on 31 December
        # can carry that day's figure.
        assert FredIngestor.is_forecast_observation("2025-12-31", "2025-12-31") is False

    def test_fred_timestamp_with_a_utc_offset_parses(self):
        # last_updated arrives as "2026-01-22 15:11:46-06", which
        # date.fromisoformat rejects whole.
        assert FredIngestor.is_forecast_observation(
            "2025-12-31", "2026-01-22 15:11:46-06") is False

    def test_missing_last_updated_is_treated_as_a_forecast(self):
        # Unanswerable, so the answer that cannot overstate is taken.
        assert FredIngestor.is_forecast_observation("2020-12-31", None) is True

    def test_garbled_last_updated_is_treated_as_a_forecast(self):
        assert FredIngestor.is_forecast_observation("2020-12-31", "sometime") is True

    def test_senegal_2026_is_a_projection_despite_its_january_stamp(self, captured):
        """The case that motivated the period-end rule.

        SENBRASSMIMH was updated 2026-01-22 and carries a value dated
        2026-01-01. Comparing raw dates, 1 January precedes 22 January and
        the value reads as measured; it in fact describes a year that was
        three weeks old.
        """
        rows = FredIngestor.parse_observations(
            payload_of(captured, "SENBRASSMIMH"),
            updated_of(captured, "SENBRASSMIMH"), "A", 1.0)
        by_date = {r["as_of_date"]: r for r in rows}
        assert by_date["2026-12-31"]["is_forecast"] == 1
        assert by_date["2025-12-31"]["is_forecast"] == 0

    def test_tunisia_last_two_years_are_projections(self, captured):
        """TUNFAFARUSD stopped being updated in November 2024 but runs to 2025."""
        rows = FredIngestor.parse_observations(
            payload_of(captured, "TUNFAFARUSD"),
            updated_of(captured, "TUNFAFARUSD"), "A", 0.000001)
        by_date = {r["as_of_date"]: r for r in rows}
        assert by_date["2025-12-31"]["is_forecast"] == 1
        assert by_date["2024-12-31"]["is_forecast"] == 1   # year not yet over
        assert by_date["2023-12-31"]["is_forecast"] == 0

    def test_every_series_here_ends_on_a_projection(self, captured):
        """Taking the last point as the current reading would be wrong for all three."""
        for sid, scale in (("SENBRASSMIMH", 1.0), ("TUNFAFARUSD", 1e-6),
                           ("TUNBMUSD", 1e-6)):
            rows = FredIngestor.parse_observations(
                payload_of(captured, sid), updated_of(captured, sid), "A", scale)
            assert rows[-1]["is_forecast"] == 1, sid


# ------------------------------------------------------------------- parse
class TestParseObservations:
    def test_senegal_parses_every_point(self, captured):
        rows = FredIngestor.parse_observations(
            payload_of(captured, "SENBRASSMIMH"),
            updated_of(captured, "SENBRASSMIMH"), "A", 1.0)
        assert len(rows) == 27
        assert rows[-1]["as_of_date"] == "2026-12-31"
        assert rows[-1]["value"] == pytest.approx(4.5476, abs=1e-3)

    def test_rows_come_back_in_date_order(self, captured):
        rows = FredIngestor.parse_observations(
            payload_of(captured, "TUNBMUSD"), updated_of(captured, "TUNBMUSD"),
            "A", 1e-6)
        assert [r["as_of_date"] for r in rows] == sorted(
            r["as_of_date"] for r in rows)

    def test_scale_converts_raw_usd_to_millions(self, captured):
        """8,681,000,000 USD must store as 8,681 - not as 8.681e9."""
        rows = FredIngestor.parse_observations(
            payload_of(captured, "TUNFAFARUSD"),
            updated_of(captured, "TUNFAFARUSD"), "A", 0.000001)
        latest = rows[-1]
        # Tunisia's reserves are single-digit billions, so in millions the
        # figure belongs in the thousands. A missing scale lands in the
        # billions and every IMF comparison becomes nonsense.
        assert 1_000 < latest["value"] < 100_000

    def test_unscaled_would_be_a_million_times_larger(self, captured):
        scaled = FredIngestor.parse_observations(
            payload_of(captured, "TUNFAFARUSD"),
            updated_of(captured, "TUNFAFARUSD"), "A", 0.000001)[-1]["value"]
        raw = FredIngestor.parse_observations(
            payload_of(captured, "TUNFAFARUSD"),
            updated_of(captured, "TUNFAFARUSD"), "A", 1.0)[-1]["value"]
        assert raw == pytest.approx(scaled * 1_000_000)

    def test_missing_values_are_dropped_not_zeroed(self):
        """FRED writes a gap as '.'; float('.') raises, but a lazier parser
        that reached for `or 0` would store a zero-reserves country."""
        rows = FredIngestor.parse_observations(
            {"observations": [
                {"date": "2020-01-01", "value": "5.0"},
                {"date": "2021-01-01", "value": "."},
                {"date": "2022-01-01", "value": "6.0"},
            ]}, "2026-01-01", "A", 1.0)
        assert [r["as_of_date"] for r in rows] == ["2020-12-31", "2022-12-31"]

    def test_empty_string_value_is_dropped(self):
        rows = FredIngestor.parse_observations(
            {"observations": [{"date": "2020-01-01", "value": ""}]},
            "2026-01-01", "A", 1.0)
        assert rows == []

    def test_non_numeric_value_is_dropped(self):
        rows = FredIngestor.parse_observations(
            {"observations": [{"date": "2020-01-01", "value": "n/a"}]},
            "2026-01-01", "A", 1.0)
        assert rows == []

    def test_empty_payload_yields_no_rows(self):
        assert FredIngestor.parse_observations({}, "2026-01-01", "A", 1.0) == []

    def test_vintage_records_the_series_publication_date(self, captured):
        rows = FredIngestor.parse_observations(
            payload_of(captured, "TUNBMUSD"), updated_of(captured, "TUNBMUSD"),
            "A", 1e-6)
        assert rows[0]["source_vintage"] == "2024-11-06"


# ------------------------------------------------------------ configuration
class TestMappingConfiguration:
    def test_missing_source_params_is_an_error_not_a_silent_skip(self):
        with pytest.raises(ValueError, match="SeriesByCountry"):
            FredIngestor._params_of({"indicator_code": "X", "source_params": None})

    def test_source_params_accepts_a_json_string(self):
        params = FredIngestor._params_of(
            {"source_params": '{"SeriesByCountry": {"SEN": "SENBRASSMIMH"}}'})
        assert params["SeriesByCountry"]["SEN"] == "SENBRASSMIMH"

    def test_no_api_key_raises_rather_than_sending_an_unkeyed_request(self):
        with pytest.raises(MissingApiKey):
            FredIngestor(api_key="")._get("series", series_id="X")

    def test_unmapped_country_returns_no_rows_and_says_so(self):
        """Most of the register has no FRED series, which is normal, not a failure."""
        ing = FredIngestor(api_key="dummy")
        mapping = {"id": "m1", "indicator_code": "RESERVES_MONTHS_IMPORT_GS"}
        ing._cache["m1"] = {"SEN": [{"as_of_date": "2025-12-31", "value": 1.0,
                                     "is_forecast": 0, "source_vintage": "x"}]}
        rows, note = ing.fetch_and_parse("NGA", mapping)
        assert rows == []
        assert "no FRED series mapped" in note


# ------------------------------------------------------------ derived ratio
class TestMonthsOfCover:
    def test_the_definition(self):
        # 12,000mn of reserves against 24,000mn of annual imports is six
        # months of cover: 24,000/12 = 2,000 a month.
        assert months_of_cover(12_000, 24_000) == pytest.approx(6.0)

    def test_tunisia_2023_against_its_published_inputs(self, captured):
        """The rebuilt ratio, checked end to end on real captured values."""
        res = {o["date"]: float(o["value"]) for o in
               captured["TUNFAFARUSD"]["observations"]}
        imp = {o["date"]: float(o["value"]) for o in
               captured["TUNBMUSD"]["observations"]}
        cover = months_of_cover(res["2023-01-01"], imp["2023-01-01"])
        # Goods AND services basis, so below Oxford's goods-only reading -
        # the point of keeping them as separate indicators.
        assert 2.0 < cover < 8.0

    def test_zero_imports_is_undefined_not_infinite(self):
        # float('inf') would pass straight through a band lookup and score
        # as the safest possible country.
        assert months_of_cover(1_000, 0) is None

    def test_negative_imports_is_undefined(self):
        assert months_of_cover(1_000, -5) is None

    def test_missing_input_is_undefined(self):
        assert months_of_cover(None, 100) is None
        assert months_of_cover(100, None) is None


class TestDeriveSeries:
    def test_pairs_only_on_matching_dates(self):
        reserves = [("2023-12-31", 12_000, 0), ("2024-12-31", 13_000, 0)]
        imports = [("2023-12-31", 24_000, 0)]
        out = derive_series(reserves, imports)
        assert [r["as_of_date"] for r in out] == ["2023-12-31"]

    def test_a_stock_is_never_paired_with_another_years_flow(self):
        """Off-by-one here would be invisible: the ratio still looks plausible."""
        out = derive_series([("2024-12-31", 12_000, 0)],
                            [("2023-12-31", 24_000, 0)])
        assert out == []

    def test_forecast_propagates_from_either_input(self):
        measured_res = [("2024-12-31", 12_000, 0)]
        forecast_imp = [("2024-12-31", 24_000, 1)]
        assert derive_series(measured_res, forecast_imp)[0]["is_forecast"] == 1

    def test_both_measured_gives_a_measured_ratio(self):
        out = derive_series([("2024-12-31", 12_000, 0)],
                            [("2024-12-31", 24_000, 0)])
        assert out[0]["is_forecast"] == 0

    def test_both_inputs_are_carried_through_for_display(self):
        out = derive_series([("2024-12-31", 12_000, 0)],
                            [("2024-12-31", 24_000, 0)])
        assert out[0]["reserves"] == 12_000
        assert out[0]["imports"] == 24_000
        assert out[0]["derived"] is True
        assert out[0]["basis"] == "goods and services"

    def test_output_is_date_ordered(self):
        out = derive_series(
            [("2024-12-31", 1, 0), ("2022-12-31", 1, 0), ("2023-12-31", 1, 0)],
            [("2024-12-31", 12, 0), ("2022-12-31", 12, 0), ("2023-12-31", 12, 0)])
        assert [r["as_of_date"] for r in out] == [
            "2022-12-31", "2023-12-31", "2024-12-31"]

    def test_a_year_with_zero_imports_is_skipped_not_stored(self):
        out = derive_series([("2024-12-31", 12_000, 0)],
                            [("2024-12-31", 0, 0)])
        assert out == []

    def test_tunisia_end_to_end_from_the_fixture(self, captured):
        ing = FredIngestor(api_key="dummy")
        res = [(r["as_of_date"], r["value"], r["is_forecast"])
               for r in ing.parse_observations(
                   payload_of(captured, "TUNFAFARUSD"),
                   updated_of(captured, "TUNFAFARUSD"), "A", 1e-6)]
        imp = [(r["as_of_date"], r["value"], r["is_forecast"])
               for r in ing.parse_observations(
                   payload_of(captured, "TUNBMUSD"),
                   updated_of(captured, "TUNBMUSD"), "A", 1e-6)]
        series = derive_series(res, imp)
        assert len(series) > 15
        # Every ratio is a plausible number of months, which a scale error on
        # one input but not the other would destroy.
        assert all(0 < r["value"] < 40 for r in series)


class TestLatestMeasured:
    def test_skips_the_trailing_projections(self):
        series = [{"as_of_date": "2023-12-31", "value": 5.0, "is_forecast": 0},
                  {"as_of_date": "2024-12-31", "value": 4.5, "is_forecast": 1},
                  {"as_of_date": "2025-12-31", "value": 4.2, "is_forecast": 1}]
        assert latest_measured(series)["as_of_date"] == "2023-12-31"

    def test_all_forecast_returns_nothing_rather_than_the_last_point(self):
        assert latest_measured([{"as_of_date": "2025-12-31", "is_forecast": 1}]) is None

    def test_empty_series(self):
        assert latest_measured([]) is None

    def test_tunisias_headline_is_not_its_last_point(self, captured):
        ing = FredIngestor(api_key="dummy")
        res = [(r["as_of_date"], r["value"], r["is_forecast"])
               for r in ing.parse_observations(
                   payload_of(captured, "TUNFAFARUSD"),
                   updated_of(captured, "TUNFAFARUSD"), "A", 1e-6)]
        imp = [(r["as_of_date"], r["value"], r["is_forecast"])
               for r in ing.parse_observations(
                   payload_of(captured, "TUNBMUSD"),
                   updated_of(captured, "TUNBMUSD"), "A", 1e-6)]
        series = derive_series(res, imp)
        assert latest_measured(series)["as_of_date"] == "2023-12-31"
        assert series[-1]["as_of_date"] == "2025-12-31"


def test_an_error_names_the_series_and_never_the_key(monkeypatch):
    import httpx
    import pytest as _pytest
    from backend.ingestion import fred
    monkeypatch.setattr(fred.httpx, "get", lambda *a, **k: httpx.Response(
        500, request=httpx.Request("GET", "https://x.test/?api_key=SECRETKEY")))
    ingestor = fred.FredIngestor(api_key="SECRETKEY")
    with _pytest.raises(httpx.HTTPStatusError) as caught:
        ingestor._get("series", series_id="TUNBMUSD")
    assert "TUNBMUSD" in str(caught.value) and "SECRETKEY" not in str(caught.value)


def _fred_with(answers, markets):
    """An ingestor whose series answer as given: rows, or an exception to raise."""
    import json
    from backend.ingestion import fred
    ingestor = fred.FredIngestor(api_key="x")
    asked = []

    def read(series_id, scale):
        asked.append(series_id)
        answer = answers(series_id)
        if isinstance(answer, Exception):
            raise answer
        return answer
    ingestor._read_series = read
    mapping = {"id": "m", "indicator_code": "I", "source_params": json.dumps(
        {"SeriesByCountry": {iso: f"{iso}S" for iso in markets}})}
    return ingestor, mapping, asked


ROW = [{"as_of_date": "2024-12-31", "value": 1.0, "is_forecast": 0, "source_vintage": "v"}]


def _server_error():
    import httpx
    return httpx.HTTPStatusError("HTTP 500", request=httpx.Request("GET", "https://x.test"),
                                 response=httpx.Response(500))


def test_one_failing_series_costs_one_market():
    import pytest as _pytest
    ingestor, mapping, asked = _fred_with(
        lambda s: _server_error() if s == "DZAS" else ROW, ["AGO", "DZA", "TUN"])
    assert ingestor.fetch_and_parse("AGO", mapping)[0] == ROW
    with _pytest.raises(RuntimeError, match="DZAS"):
        ingestor.fetch_and_parse("DZA", mapping)
    assert ingestor.fetch_and_parse("TUN", mapping)[0] == ROW
    assert asked == ["AGOS", "DZAS", "TUNS"], "every series is asked exactly once"


def test_when_fred_is_down_it_is_not_asked_for_every_market():
    markets = [f"M{n:02d}" for n in range(20)]
    ingestor, mapping, asked = _fred_with(lambda s: _server_error(), markets)
    import pytest as _pytest
    for iso in markets:
        with _pytest.raises(RuntimeError):
            ingestor.fetch_and_parse(iso, mapping)
    assert len(asked) == 3

"""
Tests for the styled Excel download offered under every table.

What matters here is not that a file appears, but that it is USABLE: the
people who asked for it open the workbook to filter and sort. So each test
reads the produced bytes back with openpyxl and asserts the properties that
make that possible - a frozen header, a filter spanning the data, readable
column widths, and numbers that are numbers rather than text.

The export must also carry exactly what is on screen. A file that silently
differs from the table above it is worse than no file, so the column names
and row count are asserted against the frame handed in.
"""
from io import BytesIO

import pandas as pd
import pytest
from openpyxl import load_workbook

from backend.excel_export import excel_bytes

FRAME = pd.DataFrame({
    "Country": ["Egypt", "Angola", "Côte d'Ivoire"],
    "Composite": [2.8, None, 3.456],
    "Rating": ["B", "B-", "BB"],
    "Reserves (mo)": [3.68, 1.2, 12.0],
})


@pytest.fixture(scope="module")
def sheet():
    return load_workbook(BytesIO(excel_bytes(FRAME, "Register"))).active


class TestContent:
    def test_the_file_carries_what_the_screen_shows(self, sheet):
        header = [c.value for c in sheet[1]]
        assert header == list(FRAME.columns)
        assert sheet.max_row == len(FRAME) + 1

    def test_numbers_stay_numbers(self, sheet):
        # Written as text, a column cannot be sorted or summed in Excel -
        # which is most of why the file was asked for.
        assert isinstance(sheet["B2"].value, float)
        assert sheet["B2"].value == pytest.approx(2.8)

    def test_missing_values_stay_empty_rather_than_becoming_nan(self, sheet):
        assert sheet["B3"].value is None

    def test_non_ascii_names_survive(self, sheet):
        assert sheet["A4"].value == "Côte d'Ivoire"

    def test_the_sheet_is_named(self):
        book = load_workbook(BytesIO(excel_bytes(FRAME, "Register")))
        assert book.sheetnames == ["Register"]

    def test_an_over_long_sheet_name_is_trimmed_not_rejected(self):
        # Excel refuses a sheet name over 31 characters outright.
        book = load_workbook(BytesIO(excel_bytes(FRAME, "A" * 40)))
        assert len(book.sheetnames[0]) == 31


class TestUsable:
    def test_the_header_row_is_frozen(self, sheet):
        assert sheet.freeze_panes == "A2"

    def test_the_filter_spans_the_header_and_the_rows(self, sheet):
        # Covering the header alone gives no dropdowns at all.
        assert sheet.auto_filter.ref == sheet.dimensions
        assert sheet.auto_filter.ref.endswith(str(len(FRAME) + 1))

    def test_the_header_is_styled(self, sheet):
        assert sheet["A1"].font.bold

    def test_columns_are_wide_enough_to_read(self, sheet):
        widths = {k: v.width for k, v in sheet.column_dimensions.items()}
        assert widths["A"] >= len("Côte d'Ivoire")
        assert all(10 <= w <= 42 for w in widths.values())

    def test_numbers_are_formatted_to_two_decimals(self, sheet):
        assert sheet["B4"].number_format == "0.00"


class TestEdges:
    def test_an_empty_frame_still_produces_a_readable_file(self):
        empty = pd.DataFrame(columns=["Country", "Composite"])
        book = load_workbook(BytesIO(excel_bytes(empty, "Empty")))
        assert [c.value for c in book.active[1]] == ["Country", "Composite"]
        # No rows, so no filter range to set - and no crash setting one.
        assert book.active.max_row == 1

    def test_one_row_works(self):
        book = load_workbook(BytesIO(excel_bytes(FRAME.head(1), "One")))
        assert book.active.max_row == 2

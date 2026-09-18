"""
One styled Excel sheet, built in memory.

Every table on the dashboard downloads through here, so they all look the
same and a table added later gets the same treatment by calling one function:
bold header on a dark fill, frozen header row, an autofilter across every
column, widths sized to the content, and two decimals on every number.

openpyxl rather than the default writer because the styling is the point: the
people who asked for this open the file to filter and sort it, and a bare grid
with unreadable column widths does not survive that.

Pure: no Streamlit, no I/O. It takes a DataFrame and returns bytes.
"""
from __future__ import annotations

from io import BytesIO

import pandas as pd


def excel_bytes(frame, sheet_name="Data"):
    """One styled sheet, in memory: header, freeze, autofilter, widths.

    openpyxl rather than the default writer because the styling is the point:
    the people who asked for this open the file to filter and sort it, and a
    bare grid with unreadable column widths does not survive that.
    """
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    sheet = (sheet_name or "Data")[:31]
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name=sheet)
        worksheet = writer.sheets[sheet]

        for cell in worksheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E79")
            cell.alignment = Alignment(vertical="center", wrap_text=True)

        worksheet.freeze_panes = "A2"
        if len(frame):
            # The filter spans the header AND the rows; Excel offers no
            # dropdowns if it covers the header alone.
            worksheet.auto_filter.ref = worksheet.dimensions

        for position, column in enumerate(frame.columns, start=1):
            # str(v), not len(v): under pandas 3 a missing value survives
            # .astype(str) as a float rather than becoming "nan", so
            # iterating a converted column still yields the odd float.
            sample = frame[column].astype(str).head(200)
            longest = max([len(str(column))] + [len(str(v)) for v in sample]) + 2
            worksheet.column_dimensions[get_column_letter(position)].width = \
                min(max(longest, 10), 42)

        # Two decimals wherever a real number landed, matching the screen.
        for row in worksheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, float):
                    cell.number_format = "0.00"

    return buffer.getvalue()

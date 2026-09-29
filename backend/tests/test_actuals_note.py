"""The note under an Oxford chart must be READ from the rows it sits under.

[user, 2026-09-29: "you started projections (dashed line) starting from January
2026 ... you missed 2 recent quarters that are present as actual data"]. Nothing
had been missed - Oxford's historical end is per SERIES and per MARKET, and the
two series on that chart end at 2025Q4 while the sovereign risk score beside
them runs to 2026Q2 - but the page did not say so, and a dashed line leaving
December 2025 for December 2026 is indistinguishable from a register two
quarters behind.

The note is therefore built from the plotted frame, never written down: a series
whose actuals reach further next month says so without anyone editing a caption.

The helper is imported from frontend/app.py the way the app defines it, so these
run against the real function rather than a copy.
"""
import ast
import datetime
from pathlib import Path

import pandas as pd
import pytest

APP = Path(__file__).resolve().parents[2] / "frontend" / "app.py"


@pytest.fixture(scope="module")
def actuals_note():
    """_actuals_note, lifted out of app.py without importing Streamlit.

    It depends only on _period_of, which is lifted with it.
    """
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    wanted = {"_actuals_note", "_period_of"}
    picked = [n for n in tree.body
              if isinstance(n, ast.FunctionDef) and n.name in wanted]
    assert {n.name for n in picked} == wanted, "app.py no longer defines both"
    # _period_of formats a month from the module-level table; lift that too,
    # rather than restating twelve month names a second time.
    picked += [n for n in tree.body if isinstance(n, ast.Assign)
               and any(getattr(t, "id", None) == "_MONTH_NAMES" for t in n.targets)]
    picked.sort(key=lambda n: n.lineno)
    namespace = {"pd": pd, "datetime": datetime}
    exec(compile(ast.Module(body=picked, type_ignores=[]), "<app>", "exec"), namespace)
    return namespace["_actuals_note"]


def frame(rows):
    return pd.DataFrame(rows, columns=["indicator_code", "as_of_date",
                                       "is_forecast", "frequency"])


def test_each_series_reports_its_own_last_actual(actuals_note):
    """The whole point: one chart, two series, two different historical ends."""
    note = actuals_note(frame([
        ("TRADE_CREDIT_RISK", "2025-12-31", 0, "Annual"),
        ("TRADE_CREDIT_RISK", "2026-12-31", 1, "Annual"),
        ("FX_RISK_EPRE", "2026-06-30", 0, "Quarterly"),
        ("FX_RISK_EPRE", "2026-09-30", 1, "Quarterly"),
    ]), {"TRADE_CREDIT_RISK": "Trade credit", "FX_RISK_EPRE": "Exchange rate risk"})
    assert "Trade credit**: actual to Dec 2025, annual, projected after" in note
    assert "Exchange rate risk**: actual to Jun 2026, quarterly, projected after" in note


def test_a_series_with_no_projection_does_not_claim_one(actuals_note):
    note = actuals_note(frame([("CREDR", "2025-12-31", 0, "Annual")]),
                        {"CREDR": "Rating average"})
    assert "projected after" not in note


def test_a_series_that_is_all_projection_says_so(actuals_note):
    """Never leave a forecast reading as the latest actual."""
    note = actuals_note(frame([("CREDR", "2026-12-31", 1, "Annual")]),
                        {"CREDR": "Rating average"})
    assert "no measured value" in note


def test_an_older_row_without_a_resolution_omits_it(actuals_note):
    """Rows ingested before the resolution was stored must not invent one."""
    note = actuals_note(frame([("CREDR", "2025-12-31", 0, None)]),
                        {"CREDR": "Rating average"})
    assert "actual to Dec 2025" in note
    assert "none" not in note.lower()


def test_an_empty_frame_produces_no_note(actuals_note):
    assert actuals_note(frame([])) is None
    assert actuals_note(None) is None

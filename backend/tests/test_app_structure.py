"""Decorators the dashboard cannot work without.

A Streamlit decorator carries behaviour, not decoration, and losing one fails
SILENTLY: the code still imports, the page still renders, and the feature just
stops working. That is exactly what happened on 2026-09-28 - `@st.dialog` was
removed from the edit dialog while deleting a neighbouring helper, so every Edit
button rendered its form inline for one run and the rerun on Save discarded it
before the write. An analyst typed a value, saw nothing change, and no entry
reached the Change Log.

These read frontend/app.py as a syntax tree rather than importing it, because
importing would start Streamlit.
"""
import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "frontend" / "app.py"
TREE = ast.parse(APP.read_text(encoding="utf-8"))

FUNCTIONS = {node.name: node for node in TREE.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def decorators(name):
    return [ast.unparse(d) for d in FUNCTIONS[name].decorator_list]


def test_the_edit_dialog_is_a_dialog():
    """Without @st.dialog the form renders inline and the save is lost."""
    assert "_edit_indicator_dialog" in FUNCTIONS
    assert any(d.startswith("st.dialog") for d in decorators("_edit_indicator_dialog")), \
        "the edit dialog lost its @st.dialog decorator - every Edit button silently does nothing"


@pytest.mark.parametrize("name", [
    "run_query", "_operating_reference_all", "_quarterly_trends",
    "_by_source_all", "_reserves_resolutions", "_fx_volatility_all",
])
def test_the_expensive_readers_stay_cached(name):
    """Each of these reads the whole register. Uncached, they run on every
    rerun - which is every filter click, and was ten seconds a time."""
    assert name in FUNCTIONS, f"{name} has gone missing from the dashboard"
    assert any(d.startswith("st.cache_data") for d in decorators(name)), \
        f"{name} lost its cache - the page will recompute it on every interaction"


def test_every_cache_is_cleared_by_every_write_path():
    """A cached read that a write does not clear shows the analyst her own edit
    as if it had not happened."""
    source = APP.read_text(encoding="utf-8")
    cached = [name for name, node in FUNCTIONS.items()
              if any(ast.unparse(d).startswith("st.cache_data")
                     for d in node.decorator_list)]
    for writer in ("def run_command(", "def run_commands("):
        start = source.index(writer)
        block = source[start:start + 1200]
        for name in cached:
            assert f"{name}.clear()" in block, f"{writer.strip('def (')} does not clear {name}"


# --------------------------------------------------------------- the edit SQL

def _first_query_in(name):
    """The first run_query(...) SQL literal inside a function, as text.

    Read from the tree so the test executes the query the dialog actually
    runs. A test carrying its own copy would keep passing after the dialog's
    was changed, which is the failure it exists to catch.
    """
    for node in ast.walk(FUNCTIONS[name]):
        if (isinstance(node, ast.Call)
                and getattr(node.func, "id", None) == "run_query"
                and node.args and isinstance(node.args[0], ast.Constant)):
            return node.args[0].value
    raise AssertionError(f"{name} no longer runs a literal query")


EDIT_CURRENT_SQL = _first_query_in("_edit_indicator_dialog")


def test_the_edit_dialog_offers_to_replace_a_measured_value(seeded_db):
    """Not a projection.

    The dialog says what is being REPLACED, and the register does not assert a
    value for a period that has not happened: Oxford publishes Algeria's
    reserve cover out to December 2026, so the newest row by date was a
    forecast while the card above the button scored the measured March figure.
    Two different numbers for one indicator, a click apart.
    """
    run = seeded_db.execute(
        "INSERT INTO ingestion_runs (source_code, status) "
        "VALUES ('WORLD_BANK', 'SUCCESS') RETURNING id").fetchone()[0]
    mapping = seeded_db.execute(
        "SELECT id FROM source_indicator_mappings WHERE indicator_code = 'GDP_GROWTH'"
    ).fetchone()[0]
    for date, value, forecast in (("2026-03-31", 7.6, 0), ("2026-12-31", 8.7, 1)):
        seeded_db.execute(
            "INSERT INTO quantitative_observations (source_indicator_mapping_id, "
            "country_code, as_of_date, value, is_forecast, source_vintage, "
            "ingestion_run_id) VALUES (?, 'DZA', ?, ?, ?, 'test', ?)",
            (mapping, date, value, forecast, run))
    seeded_db.commit()

    row = seeded_db.execute(EDIT_CURRENT_SQL, ("DZA", "GDP_GROWTH")).fetchone()
    assert row is not None, "the dialog found nothing to replace"
    assert row[1] == "2026-03-31", (
        f"the dialog offers to replace the {row[1]} value; the newest MEASURED "
        "one is 2026-03-31 and the later row is a projection")
    # v_effective_observations carries the value as text: overrides and
    # assessments store what was typed, so the view speaks one type.
    assert float(row[0]) == 7.6

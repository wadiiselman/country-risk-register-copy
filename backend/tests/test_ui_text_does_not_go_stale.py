"""
Guard: the dashboard must not TYPE a fact it can READ.

Raised 2026-09-14: "notes and remarks in the interface that are not dynamic
maybe irrelevant in the future ... make sure that this problem does not occur
in the future". The concern was correct and the audit found live examples:

  * "Agency ratings - S&P and Moody's, as observed" was wrong the day a
    source carrying Fitch was added.
  * "20 of 27 markets" in a source blurb, while the register holds 54 and the
    page computes real coverage in the column beside it.
  * "no more than 24 months old" in two panels, while the gate itself is
    seed data and can be edited without touching the code.

This is the same failure the whole register exists to prevent - a stated rule
and the number beside it drifting apart - so it is tested rather than trusted.
A count that is true today becomes a lie after the next ingestion run, and
nobody re-reads a caption to check.

The rule: counts of markets, "N of M" coverage claims and hardcoded month
windows do not belong in user-visible strings. Query them, or describe them
without a number.

Not covered here, deliberately: facts about a SOURCE rather than about the
data ("TradingEconomics carries no Fitch", "the World Bank revised WGI in
2025"). Those change only when someone edits the seed and the code together.
"""
import re
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
APP = FRONTEND / "app.py"
# The methodology panel is prose about how each indicator is produced, so it
# is the likeliest place for a typed band table or window to settle in.
SCANNED = [APP, FRONTEND / "methodology.py"]

# Only literal strings are examined - comments explaining WHY a number was
# chosen are for the maintainer and never reach a screen.
_STRING = re.compile(r'"([^"\n]{4,})"')

STALE_PATTERNS = [
    (re.compile(r"\b\d+\s+(?:markets|countries)\b", re.I),
     "a market count: coverage is counted live on the audit page"),
    (re.compile(r"\b\d+\s+of\s+\d+\b"),
     "an 'N of M' coverage claim: read it from the database"),
    (re.compile(r"\b(?:\d+|twelve|twenty-four)[- ]month\b", re.I),
     "a hardcoded window: read lookback_window_days from the seed"),
]

# Lines that legitimately contain such text: SQL, and the source-property
# blurbs described in the module docstring.
ALLOWED = (
    "SELECT", "INSERT", "UPDATE", "WHERE", "FROM ", "JOIN ",
)


def _visible_strings():
    """(where, text) for every user-visible string in the scanned files.

    methodology.py is one triple-quoted block per indicator rather than a file
    of short strings, so its lines are read as prose - the placeholders it
    fills from the seed carry no digits, which is the point.
    """
    for path in SCANNED:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#") or any(a in line for a in ALLOWED):
                continue
            where = f"{path.name}:{number}"
            if path.name == "methodology.py":
                yield where, line
                continue
            for match in _STRING.findall(line):
                yield where, match


@pytest.mark.parametrize("pattern,why", STALE_PATTERNS,
                         ids=[p.pattern for p, _ in STALE_PATTERNS])
def test_no_typed_facts_in_user_visible_text(pattern, why):
    offenders = [f"{where}: {text!r}"
                 for where, text in _visible_strings() if pattern.search(text)]
    assert not offenders, (
        f"User-visible text contains {why}.\n"
        + "\n".join(offenders)
        + "\n\nThis goes stale silently. Read the figure from the database, "
          "or word the sentence without it."
    )


# ---------------------------------------------------------------------------
# A caption must not explain a column the table does not have.
#
# Raised 2026-09-29: the register table was reorganised around the scoring
# inputs and two columns were renamed with it - "Reserves (mo)" became
# "Reserve cover (mo)", "Reserves status" became "Cover basis" - while the
# caption underneath went on explaining the old names. It also still told the
# reader that **Missing** names a market with no composite, three weeks after
# that label stopped existing anywhere.
#
# Same failure as a typed count, one step removed: the sentence is about the
# screen rather than about the data, and the screen moved. The names are
# READABLE - they are the keys the table is built from - so they are checked
# rather than trusted.

_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_REGISTER_CAPTION = "Click a row to open that country's profile."


def _app_source() -> str:
    return APP.read_text(encoding="utf-8")


def _register_columns(source: str) -> set:
    """The column names the register table is built from.

    Read off the dict literal that builds it, f-string keys included: a
    caption may legitimately name a column whose label carries a window
    length, and the placeholder is what makes that label dynamic.
    """
    start = source.index("display_df = pd.DataFrame({")
    end = source.index("})", start)
    return set(re.findall(r'^\s+f?"([^"]+)":', source[start:end], re.M))


def _expander_titles(source: str) -> set:
    return set(re.findall(r'st\.expander\(\s*f?"([^"\n]+)', source))


def test_the_register_caption_only_names_columns_that_exist():
    source = _app_source()
    start = source.index(_REGISTER_CAPTION)
    caption = source[start:source.index(")", source.index("below.\"", start))]

    columns = _register_columns(source)
    panels = _expander_titles(source)
    unknown = [
        name for name in _BOLD.findall(caption)
        if name not in columns
        and not any(title.startswith(name) for title in panels)
    ]
    assert not unknown, (
        f"The register caption explains {unknown}, which is neither a column of "
        "the table above it nor a panel below it.\n\n"
        "A renamed column leaves the sentence pointing at nothing, and the "
        "reader looks for a column that is not there."
    )

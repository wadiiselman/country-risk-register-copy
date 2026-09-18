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

APP = Path(__file__).resolve().parents[2] / "frontend" / "app.py"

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
    for number, line in enumerate(APP.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#") or any(a in line for a in ALLOWED):
            continue
        for match in _STRING.findall(line):
            yield number, match


@pytest.mark.parametrize("pattern,why", STALE_PATTERNS,
                         ids=[p.pattern for p, _ in STALE_PATTERNS])
def test_no_typed_facts_in_user_visible_text(pattern, why):
    offenders = [f"app.py:{n}: {text!r}"
                 for n, text in _visible_strings() if pattern.search(text)]
    assert not offenders, (
        f"User-visible text contains {why}.\n"
        + "\n".join(offenders)
        + "\n\nThis goes stale silently. Read the figure from the database, "
          "or word the sentence without it."
    )

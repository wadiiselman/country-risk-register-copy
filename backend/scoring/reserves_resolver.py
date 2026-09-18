"""
Which reserves-cover figure a market rests on, and whether an analyst should
look at it.

THE RULE (agreed 2026-09-11)
----------------------------
Basis first, freshness second, the analyst always able to override:

  1. PRIMARY  - the first candidate (Oxford's goods-basis ratio, as SPEC
                section 5 names it), if measured within the window.
  2. FALLBACK - else the next candidate in order that is fresh enough, and
                the result is flagged REVIEW: the only fallback today is
                FRED / IMF AFRREO on a goods-AND-services basis, which on
                2024 data put 14 of 32 markets in a different band.
  3. INPUT_NEEDED - nothing usable, so the analyst is asked.

AMENDED 2026-09-17 BY INSTRUCTION ("use the most suitable fallback, even the
calculated months of import; prioritise one source for comparison, and prefer
the newest figures when falling back"):

  1. PRIMARY        - unchanged: the primary source, if fresh enough.
  2. FALLBACK       - the NEWEST fresh candidate among the rest (FRED, the
                      TradingEconomics calculation, the World Bank), candidate
                      order breaking a tie on date. Flagged REVIEW.
  3. STALE_FALLBACK - nothing fresh at all: the newest figure known, however
                      old, used as a last resort and flagged REVIEW with its
                      age in the reason - as ratings already do. Before this,
                      a market with only a 2021 figure scored nothing.
  4. INPUT_NEEDED   - no figure from any source.

POOLED RESERVES, CHANGED 2026-09-14 BY INSTRUCTION
--------------------------------------------------
A member of a currency union (BCEAO, BEAC) used to resolve to POOLED with no
value at all: SPEC section 5 says a national months-of-cover figure for such a
market is not a national fact. It now resolves exactly like any other market -
the published figure is shown and scored where a source has one - and the
caveat travels with it as a NOTE on the page rather than as a withheld number.
The pool is still returned in `pool`, and it is what the note is built from.

The reasoning behind the old treatment has not gone away, only moved: a reader
who sees 5.31 months for a BCEAO member is told, beside the figure, that the
reserves backing it sit at the union. Withholding the number entirely hid data
that Oxford does publish; an analyst entry still replaces it.

  ANALYST - an analyst entry competes on as-of date like any other value
            (SPEC.md: newest wins, whoever produced it). It beats a
            source it is at least as new as, and loses to a newer one - in
            which case it is reported as superseded, not dropped.

WHY BASIS BEATS FRESHNESS
-------------------------
Picking whichever figure is newest would switch a market's MEASURE whenever
two publishers' calendars crossed. Sierra Leone reads 0.68 months on Oxford
and 2.31 on FRED for the same year; a rule that took the fresher one would
move its band on a publication date, not on its reserves. The fallback only
applies when the primary is missing or too old to count.

WHAT IT DOES NOT DO
-------------------
It does not score. It resolves which figure stands and why. Reserves feed the
FX-regime dimension only through SPEC section 5's combination grid, and the
live composite still runs on the workbook classification; wiring this in is a
methodology change that needs its own before/after comparison.

Pure: no I/O. The caller supplies the candidates (latest MEASURED point per
source, in priority order), the analyst entry, the pool, today, and the
freshness window from seed data.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

# Status -> flag. The flag is what the analyst acts on; the status says why.
FLAG_FOR = {
    "PRIMARY": "OK",
    "ANALYST": "OK",
    "FALLBACK": "REVIEW",
    "STALE_FALLBACK": "REVIEW",
    "INPUT_NEEDED": "INPUT_NEEDED",
}

SOURCE_LABEL = {
    "OXFORD_ECONOMICS": "Oxford Economics",
    "FRED": "FRED (IMF AFRREO)",
    "TRADING_ECONOMICS_CALC": "calculated from TradingEconomics",
    "WORLD_BANK": "World Bank (WDI)",
    "ANALYST": "analyst entry",
}


def _parse(date_str: Any) -> Optional[datetime.date]:
    try:
        return datetime.date.fromisoformat(str(date_str)[:10])
    except (TypeError, ValueError):
        return None


def _usable(entry: Optional[Dict[str, Any]], today: datetime.date,
            max_age_days: int) -> Optional[str]:
    """None if the entry can stand; otherwise the reason it cannot."""
    if not entry or entry.get("value") is None:
        return "no value"
    d = _parse(entry.get("as_of_date"))
    if d is None:
        return "unreadable date"
    if (today - d).days > max_age_days:
        return "stale"
    return None


def resolve_reserves_cover(
    candidates: List[Dict[str, Any]],
    *,
    max_age_days: int,
    primary_source: str,
    today: Optional[datetime.date] = None,
    analyst: Optional[Dict[str, Any]] = None,
    pool: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve one market's reserves cover.

    candidates     latest MEASURED point per source, in priority order - each
                   {source, as_of_date, value, basis}. Order IS the rule.
    max_age_days   the freshness window, from methodology_indicator_configs.
                   Keyword-only and required: the gate is methodology, and a
                   default here would be a band value hiding in Python.
    primary_source which candidate counts as PRIMARY. Required, because it
                   cannot be read off the list: a market Oxford does not
                   publish arrives with Oxford absent, and the first
                   candidate is then already a fallback.
    analyst      {as_of_date, value} for the newest active analyst entry.
    pool         'BCEAO' / 'BEAC' for a pooled member, else None.
    """
    today = today or datetime.date.today()

    considered = [{**c, "verdict": _usable(c, today, max_age_days) or "usable"}
                  for c in candidates]

    def newest(entries):
        # max() keeps the FIRST of equal dates, so candidate order breaks a tie.
        return max(entries, key=lambda c: _parse(c["as_of_date"]), default=None)

    fresh = [c for c in considered if c["verdict"] == "usable"]
    chosen = next((c for c in fresh if c["source"] == primary_source), None)
    if chosen is None:
        chosen = newest(fresh)
    stale_used = False
    if chosen is None:
        chosen = newest([c for c in considered if c["verdict"] == "stale"])
        stale_used = chosen is not None
    for c in considered:
        if c is chosen:
            c["verdict"] = "used"
        elif c["verdict"] == "usable":
            c["verdict"] = "not needed"

    # ---- the analyst, on the newest-as-of-date rule --------------------
    superseded = None
    if analyst and _usable(analyst, today, max_age_days) is None:
        a_date = _parse(analyst["as_of_date"])
        if chosen is None or a_date >= _parse(chosen["as_of_date"]):
            # Ties go to the analyst: an entry made for the same period is
            # a deliberate correction of it.
            return _result(
                "ANALYST", analyst["value"], analyst["as_of_date"],
                "ANALYST", basis="as entered",
                reason="Analyst entry, the newest value held for this market.",
                considered=considered, pool=pool)
        superseded = analyst

    if chosen is None:
        return _result(
            "INPUT_NEEDED", None, None, None, basis=None,
            reason=("No usable figure: no source publishes a measured figure for "
                    "this market. An analyst entry is needed."),
            considered=considered, pool=pool, superseded=superseded)

    if stale_used:
        label = SOURCE_LABEL.get(chosen["source"], chosen["source"])
        return _result(
            "STALE_FALLBACK", chosen["value"], chosen["as_of_date"], chosen["source"],
            basis=chosen.get("basis"),
            reason=(f"Out of date - indicative only: nothing within the freshness window "
                    f"from any source, so the newest figure known is used, {label} "
                    f"measured {str(chosen['as_of_date'])[:10]}. Confirm it, or enter a "
                    f"current figure."),
            considered=considered, pool=pool, superseded=superseded)

    # PRIMARY by identity, not by position - see primary_source above.
    status = "PRIMARY" if chosen["source"] == primary_source else "FALLBACK"
    label = SOURCE_LABEL.get(chosen["source"], chosen["source"])
    if status == "PRIMARY":
        reason = f"{label}, measured, within the freshness window."
    else:
        primary = next((c for c in considered if c["source"] == primary_source),
                       None)
        why = {"stale": "too old to count", "no value": "missing a value",
               "unreadable date": "undated"}.get(
                   primary["verdict"] if primary else "",
                   "not published for this market")
        reason = (f"Fallback to {label}: "
                  f"{SOURCE_LABEL.get(primary_source, primary_source)} is "
                  f"{why}. This figure is on a "
                  f"{chosen.get('basis', 'different')} basis, so it can sit in "
                  f"a different band from the primary measure - review it.")
    return _result(status, chosen["value"], chosen["as_of_date"],
                   chosen["source"], basis=chosen.get("basis"), reason=reason,
                   considered=considered, pool=pool, superseded=superseded)


def _result(status, value, as_of_date, source, *, basis, reason, considered,
            pool, superseded=None) -> Dict[str, Any]:
    """One shape for every outcome, so a caller never branches on keys."""
    return {
        "status": status,
        "flag": FLAG_FOR[status],
        "value": value,
        "as_of_date": as_of_date,
        "source": source,
        "basis": basis,
        "reason": reason,
        "considered": considered,
        "pool": pool,
        "superseded_analyst": superseded,
    }

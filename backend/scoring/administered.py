"""A rate that did not move is not a measurement of currency risk. Pure.

[user, 2026-12-12: Sudan - "are these correct"; then "ok" to the rule] Sudan's
official rate sat at about 600 per dollar from 2023 through a war, and on it the
pound earned the BEST currency score, lifting the composite 1.5 -> 1.8. A flat
rate for a currency that is not a declared peg is most likely ADMINISTERED: the
central bank holds the official quote while the market moves elsewhere. Scoring
it rewards the administration, not the currency.

The rule, alongside SPEC.md's "never invent data or scores" (which stands):
a currency that is NOT a declared peg (seed: fx_declared_pegs) and whose monthly
average rate stayed inside the IMF's stabilised-arrangement band
(FX_STABILISED_BAND_PCT, 2%) across the scoring window has its currency score
WITHHELD - nothing is invented, the figure simply does not score - until an
analyst reviews it (analyst_assessments, CURRENCY_RATE_REVIEW):

  * 'CONFIRMED'  the official rate is genuinely stable: score it as measured;
  * '1'..'5'     the analyst's currency score from a sourced market rate.

Monthly AVERAGES, not daily quotes: Frankfurter serves an African USD pair by
dividing two euro legs, and the noise of that division (Sudan: 552-615 daily,
within 1.5% month to month) would hide a flat official rate from a daily test.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

WITHHELD, CONFIRMED, ANALYST_SCORE = "WITHHELD", "CONFIRMED", "ANALYST_SCORE"


def _month_key(d: datetime.date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def monthly_averages(rates: Sequence[Tuple[Any, Any]], as_of: datetime.date,
                     months: int) -> List[float]:
    """The average rate of each of the last `months` COMPLETE months."""
    end_y, end_m = as_of.year, as_of.month - 1          # the last complete month
    if end_m == 0:
        end_y, end_m = end_y - 1, 12
    wanted = []
    y, m = end_y, end_m
    for _ in range(months):
        wanted.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    sums: Dict[str, List[float]] = {}
    for day, value in rates:
        try:
            v = float(value)
        except (TypeError, ValueError):
            continue
        key = str(day)[:7]
        if key in wanted and v > 0:
            sums.setdefault(key, []).append(v)
    return [sum(sums[k]) / len(sums[k]) for k in sorted(sums)]


def stabilised(averages: Sequence[float], band_pct: float,
               min_months: int) -> Tuple[bool, Optional[float]]:
    """(stayed inside the band, the range in %) - high over low, as the IMF reads it."""
    if len(averages) < min_months:
        return False, None
    spread = (max(averages) / min(averages) - 1) * 100
    return spread < band_pct, spread


def decide(is_stabilised: bool, declared_peg: bool,
           review: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What scores the currency limb. `review` is the newest CURRENCY_RATE_REVIEW
    assessment ({value, as_of_date, justification}) or None.

    {status, score_override, ...}: status None when the rule does not apply.
    """
    if not is_stabilised or declared_peg:
        return {"status": None, "score_override": None}
    value = str((review or {}).get("value") or "").strip().upper()
    if value == CONFIRMED:
        return {"status": CONFIRMED, "score_override": None, "review": review}
    if value in {"1", "2", "3", "4", "5"}:
        return {"status": ANALYST_SCORE, "score_override": int(value), "review": review}
    return {"status": WITHHELD, "score_override": None, "review": review}

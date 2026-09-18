"""
Worst rolling three-month depreciation against the USD - Operating Reference v1.0.

The supervisor's document (16 September 2026) defines the currency input of
dimension J as "the worst rolling three-month depreciation in the last 12
months", from the monthly official rate against the United States dollar, and
scores it 20% and above = 1 down to under 2% = 5. The band table is seed data;
this module only measures.

THE MEASURE, as decided on 2026-09-17
-------------------------------------
Rates are LOCAL CURRENCY PER USD, so a rising rate is a weakening currency.
For every window of `window_months` months:

    depreciation % = (1 - rate at the start / rate at the end) x 100

That is the share of its value the currency LOST - what "depreciated 20%"
ordinarily means. The alternative, the rise in the rate (end / start - 1),
reads larger for big moves and has no ceiling: a dollar going from 100 to 125
local units is a 25% rise in the rate but a 20% loss of value, and that
difference alone moves Ethiopia, South Sudan and Tanzania across a band today.
Appreciation comes out negative, which scores as "under 2%".

The worst figure is the largest depreciation among the windows ENDING in the
`lookback_months` months up to the latest complete month held. A collapse that
finished fourteen months ago is history, not "the last 12 months".

THREE RULES THAT KEEP IT HONEST
-------------------------------
* MONTH-END rates, one per calendar month - the last observation in it. A
  monthly average would smooth away the moves this exists to catch.
* COMPLETE months only. On 17 September, September's latest rate is not a
  month-end rate, and letting it anchor a window would compare a partial month
  with full ones.
* A window whose start or end month has no rate is SKIPPED, never bridged. A
  gap in a source is not a move in a currency; bridging it would let a missing
  quarter read as a three-month collapse.

The series comes from ONE source, chosen whole by the caller (Frankfurter, the
IMF as fallback) - never spliced, for the reason fx_volatility.choose_series
documents: two publishers quote slightly different levels, and a splice
manufactures a move at every join.

Pure: no I/O.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, Iterable, List, Optional, Tuple

__all__ = ["UNIT_BREAK_FACTOR", "current_unit", "depreciation", "month_end_rates",
           "rolling_depreciations", "unit_breaks", "worst_depreciation"]

# A month-on-month step this large is not a market move, it is a new unit of
# account. Zimbabwe's April 2024 ZiG replaced the ZWL at about 1:2,500 and the
# IMF series carries both under one code: measured straight through, the
# cumulative 36-month figure reads -21,341% - an "appreciation", which scores 5,
# the best band. A redenomination must never be read as a currency move.
UNIT_BREAK_FACTOR = 3.0


def depreciation(rate_then: Optional[float], rate_now: Optional[float]) -> Optional[float]:
    """Share of value lost, %, between two local-per-USD rates. None if unusable."""
    try:
        then, now = float(rate_then), float(rate_now)
    except (TypeError, ValueError):
        return None
    if then <= 0 or now <= 0:
        return None
    return (1.0 - then / now) * 100.0


def _parse_date(value: Any) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _month_is_complete(year: int, month: int, today: dt.date) -> bool:
    """True once the month's last day has passed."""
    first_of_next = dt.date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return today >= first_of_next


def month_end_rates(observations: Iterable[Tuple[Any, Any]],
                    today: Optional[dt.date] = None) -> Dict[str, Tuple[str, float]]:
    """{'YYYY-MM': (date, rate)} - the last observation in each COMPLETE month."""
    today = today or dt.date.today()
    ends: Dict[str, Tuple[str, float]] = {}
    for date_value, rate in observations:
        if rate is None:
            continue
        d = _parse_date(date_value)
        if d is None or not _month_is_complete(d.year, d.month, today):
            continue
        try:
            r = float(rate)
        except (TypeError, ValueError):
            continue
        key = f"{d.year:04d}-{d.month:02d}"
        held = ends.get(key)
        if held is None or d.isoformat() > held[0]:
            ends[key] = (d.isoformat(), r)
    return ends


def unit_breaks(month_ends: Dict[str, Tuple[str, float]], *,
                factor: float = UNIT_BREAK_FACTOR) -> List[Dict[str, Any]]:
    """Every month-on-month step too large to be a market move, oldest first.

    {from_month, to_month, from_rate, to_rate, ratio}. A redenomination shows up
    here; so would a source changing the unit it quotes in, which is the same
    problem wearing a different hat.
    """
    months = sorted(month_ends)
    out: List[Dict[str, Any]] = []
    for earlier, later in zip(months, months[1:]):
        before, after = month_ends[earlier][1], month_ends[later][1]
        if before <= 0 or after <= 0:
            continue
        ratio = after / before
        if ratio >= factor or ratio <= 1.0 / factor:
            out.append({"from_month": earlier, "to_month": later, "from_rate": before,
                        "to_rate": after, "ratio": ratio})
    return out


def current_unit(month_ends: Dict[str, Tuple[str, float]], *,
                 factor: float = UNIT_BREAK_FACTOR
                 ) -> Tuple[Dict[str, Tuple[str, float]], Optional[Dict[str, Any]]]:
    """The month-ends quoted in the CURRENT unit, and the break that started it.

    Rates from before a redenomination are not older rates for this currency,
    they are rates in a different unit - so they are dropped rather than
    measured against. The break is returned so the caller can say why a figure
    is missing instead of showing a blank.
    """
    breaks = unit_breaks(month_ends, factor=factor)
    if not breaks:
        return dict(month_ends), None
    last = breaks[-1]
    kept = {m: v for m, v in month_ends.items() if m >= last["to_month"]}
    return kept, last


def _shift(year_month: str, months_back: int) -> str:
    year, month = map(int, year_month.split("-"))
    total = year * 12 + (month - 1) - months_back
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def rolling_depreciations(month_ends: Dict[str, Tuple[str, float]], *,
                          window_months: int,
                          lookback_months: Optional[int] = None,
                          end_month: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every measurable window, oldest first: {start_month, end_month, value}.

    With `lookback_months`, only windows ending in that many months up to
    `end_month` (default: the latest complete month held) are returned; without
    it, every measurable window in the series is.
    """
    if not month_ends:
        return []
    anchor = end_month or max(month_ends)
    if lookback_months is None:
        ends = sorted(m for m in month_ends if m <= anchor)
    else:
        ends = [_shift(anchor, back) for back in range(lookback_months - 1, -1, -1)]
    windows = []
    for end in ends:
        start = _shift(end, window_months)
        if end not in month_ends or start not in month_ends:
            continue                    # a gap is skipped, never bridged
        value = depreciation(month_ends[start][1], month_ends[end][1])
        if value is not None:
            windows.append({"start_month": start, "end_month": end, "value": value})
    return windows


def worst_depreciation(month_ends: Dict[str, Tuple[str, float]], *,
                       window_months: int, lookback_months: int,
                       end_month: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The largest depreciation in the lookback, or None if nothing is measurable.

    Returns {value, start_month, end_month, anchor_month, windows}: the figure,
    the window that produced it, the month the lookback is measured back from,
    and how many windows were compared - so a figure drawn from one window is
    distinguishable from one drawn from twelve.
    """
    if not month_ends:
        return None
    anchor = end_month or max(month_ends)
    windows = rolling_depreciations(month_ends, window_months=window_months,
                                    lookback_months=lookback_months, end_month=anchor)
    if not windows:
        return None
    worst = max(windows, key=lambda w: w["value"])
    return {**worst, "anchor_month": anchor, "windows": len(windows)}

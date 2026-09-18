"""Trend (Operating Reference v1.0 section 6) and appetite tier (section 7).

A twelve-month overlay. It never moves the composite; its only mechanical
effect is to move a High risk market into Enhanced monitoring.

    Marker  Improving                              Deteriorating
    1       upgrade, or outlook revised upward     downgrade, or outlook down / watch negative
    2       reserve cover up by MORE than 1 month  down by MORE than 1 month
    3       no 3-month depreciation above 10 %,    any 3-month depreciation above 10 %
            following a prior breach

    P = Improving      if >= 2 Improving and no Deteriorating
        Deteriorating  if >= 2 Deteriorating and no Improving
        Stable         otherwise (markers pointing both ways give Stable)

A named event (a coup, a new exchange control, sanctions lifted) may override
the computed trend; the event and its date are recorded.

Edge cases follow the Run workbook's own formulas (Scoring!Q:U), where the
prose is silent: a marker with no comparison figure is blank, and the trend is
blank unless all three markers are computable. Pure - the thresholds, outlook
ranks and tier table are passed in from seed data.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence

__all__ = ["IMPROVING", "STABLE", "DETERIORATING", "normalise_outlook", "marker_rating",
           "marker_reserves", "marker_currency", "trend", "appetite_tier"]

IMPROVING, STABLE, DETERIORATING = "Improving", "Stable", "Deteriorating"


def _num(value) -> Optional[float]:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def normalise_outlook(outlook: Optional[str]) -> Optional[str]:
    """A source's outlook spelling -> the rank table's label.

    TradingEconomics writes "Negative Watch", TheGlobalEconomy "Negative
    watch"; the Operating Reference ranks "Watch negative" lowest. A positive
    watch reads as Positive. "Developing", "Under Review" and nothing at all
    carry no direction, so they rank as None.
    """
    if not outlook:
        return None
    text = str(outlook).strip().lower()
    if "neg" in text:
        return "Watch negative" if "watch" in text else "Negative"
    if "pos" in text:
        return "Positive"
    if text.startswith("stable"):
        return "Stable"
    return "None"


def marker_rating(score_now, score_then, outlook_now: Optional[str],
                  outlook_then: Optional[str], ranks: Mapping[str, int]) -> Optional[str]:
    """Marker 1. The band score decides; when it is unchanged, the outlook.

    An outlook the rank table does not know ranks as "None" - the workbook's
    IFERROR(..., 2) - so a missing outlook never reads as a revision.
    """
    now, then = _num(score_now), _num(score_then)
    if now is None or then is None:
        return None
    if now > then:
        return IMPROVING
    if now < then:
        return DETERIORATING
    if not outlook_now or not outlook_then:
        return STABLE
    default = ranks.get("None", 2)
    r_now, r_then = ranks.get(outlook_now, default), ranks.get(outlook_then, default)
    if r_now > r_then:
        return IMPROVING
    if r_now < r_then:
        return DETERIORATING
    return STABLE


def marker_reserves(cover_now, cover_then, change_months) -> Optional[str]:
    """Marker 2: a change of MORE than `change_months` months of import cover."""
    now, then = _num(cover_now), _num(cover_then)
    if now is None or then is None:
        return None
    if now - then > change_months:
        return IMPROVING
    if then - now > change_months:
        return DETERIORATING
    return STABLE


def marker_currency(worst_now, worst_then, breach_pct) -> Optional[str]:
    """Marker 3: a breach now deteriorates; recovery from a prior breach improves."""
    now, then = _num(worst_now), _num(worst_then)
    if now is None:
        return None
    if now > breach_pct:
        return DETERIORATING
    if then is not None and then > breach_pct:
        return IMPROVING
    return STABLE


def trend(markers: Sequence[Optional[str]],
          override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """P, with the computed value kept beside any override.

    Returns {value, computed, overridden, override, missing_markers}, where
    missing_markers are the 1-based numbers of the markers that could not be
    computed.
    """
    missing = [i + 1 for i, m in enumerate(markers) if m is None]
    computed = None
    if not missing:
        imp = sum(1 for m in markers if m == IMPROVING)
        det = sum(1 for m in markers if m == DETERIORATING)
        if imp >= 2 and det == 0:
            computed = IMPROVING
        elif det >= 2 and imp == 0:
            computed = DETERIORATING
        else:
            computed = STABLE
    if override and override.get("value"):
        return {"value": override["value"], "computed": computed, "overridden": True,
                "override": override, "missing_markers": missing}
    return {"value": computed, "computed": computed, "overridden": False,
            "override": None, "missing_markers": missing}


def appetite_tier(composite, trend_value: Optional[str],
                  tiers: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """Q: the first tier, in sort_order, whose ceiling and trend condition hold."""
    n = _num(composite)
    if n is None:
        return None
    for tier in sorted(tiers, key=lambda t: t["sort_order"]):
        if n <= float(tier["max_composite"]) and (
                not tier.get("requires_trend") or tier["requires_trend"] == trend_value):
            return tier["tier_name"]
    return None

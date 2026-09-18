"""The Operating Reference v1.0 composite, as arithmetic.

    I = ROUNDDOWN(AVERAGE(RatingBand, PoliticalStability), 0)
    J = ROUNDDOWN(AVERAGE(ReserveCover, Currency), 0)
        Currency = ROUNDDOWN(AVERAGE(Depreciation3m, Depreciation36m), 0),
                   or whichever of the two exists     [supervisor's v2, 2026-09-17]
    K = rubric, weaker limb governs            (backend/scoring/convertibility.py)
    L = ROUNDDOWN(AVERAGE(RegulatoryQuality, RuleOfLaw), 0)

    N = MIN(ROUND(AVERAGE(I:L), 1), IF(M = "Y", 2.5, 5))

Pure: no database, no dates. The inputs are gathered by
backend/operating_reference_inputs.py, which the scoring engine and the
dashboard share, so the stored composite and the one on screen are the same
calculation.

Two departures from what Excel would do, both deliberate:

- ROUND is HALF-UP, as in Excel. Python's round() is banker's rounding -
  round(3.25, 1) is 3.2 - and the band edges sit on exactly those halves.
- A MISSING input is missing, not skipped [decision 2026-09-17: "no composite
  until all four exist"]. Excel's AVERAGE ignores a blank cell, so a market
  with one input scores on that input alone and looks complete. The one
  exception is the document's own: rule 2, dimension I on political stability
  alone where no rating exists, and the gap is recorded.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Sequence

__all__ = ["EXPROPRIATION_CAP", "DIMENSIONS", "rounddown_average",
           "dimension_i", "currency_score", "dimension_j", "dimension_l",
           "round_half_up", "composite"]

# The composite ceiling while a VALID expropriation flag stands.
EXPROPRIATION_CAP = 2.5

# Letter and name, in the document's column order.
DIMENSIONS = (("I", "Sovereign"), ("J", "External & currency"),
              ("K", "Convertibility & transfer"), ("L", "Regulatory"))


def _number(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def rounddown_average(values: Sequence[Any]) -> Optional[int]:
    """ROUNDDOWN(AVERAGE(values), 0), strict: None if any value is missing.

    "Where a computed value falls between two levels, take the lower."
    Scores are positive, so ROUNDDOWN is floor.
    """
    nums = [_number(v) for v in values]
    if not nums or any(n is None for n in nums):
        return None
    return math.floor(sum(nums) / len(nums))


def dimension_i(rating_score: Any, political_stability: Any) -> Dict[str, Any]:
    """Dimension I, with rule 2's substitution.

    rating_score is None when NO rating is available from any source - the
    selection's NA / OLD result. Political stability then scores I alone and
    the gap is recorded (`gap`). Without political stability, I is missing.
    """
    ps = _number(political_stability)
    rating = _number(rating_score)
    if rating is None:
        return {"score": math.floor(ps) if ps is not None else None,
                "gap": "NO_RATING"}
    return {"score": rounddown_average([rating, ps]), "gap": None}


def currency_score(depreciation_3m: Any, depreciation_36m: Any) -> Optional[int]:
    """The currency limb of J - the supervisor's v2 workbook [2026-09-17].

        Scoring!I = IF(AND(G="",H=""), "",
                       IF(G="", H, IF(H="", G, ROUNDDOWN(AVERAGE(G,H), 0))))

    The worst 3-month depreciation catches a shock; the cumulative 36-month
    depreciation catches a slow one-way crawl a short window cannot see
    (Rwanda: 1.2 % over twelve months, 21 % over three years). Averaged and
    rounded down, then averaged with reserve cover for J. Where one of the two
    cannot be measured, the other stands alone - her rule, and the one
    deliberate exception to "missing stays missing" inside J. Volatility is
    shown beside them and not scored.
    """
    d3, d36 = _number(depreciation_3m), _number(depreciation_36m)
    if d3 is None and d36 is None:
        return None
    if d3 is None:
        return int(d36)
    if d36 is None:
        return int(d3)
    return rounddown_average([d3, d36])


def dimension_j(reserve_cover: Any, currency: Any) -> Optional[int]:
    """J = ROUNDDOWN(AVERAGE(reserve cover score, currency score), 0)."""
    return rounddown_average([reserve_cover, currency])


def dimension_l(regulatory_quality: Any, rule_of_law: Any) -> Optional[int]:
    return rounddown_average([regulatory_quality, rule_of_law])


def round_half_up(value: float, places: int = 1) -> float:
    """Excel's ROUND: 3.25 -> 3.3, where Python's round gives 3.2."""
    quantum = Decimal(1).scaleb(-places)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def composite(i: Any, j: Any, k: Any, l: Any, *,
              flag_validity: Optional[str]) -> Dict[str, Any]:
    """N, or why there is none.

    flag_validity is backend.expropriation.flag_validity's verdict. Only VALID
    caps: a Y with no recorded precedent "is not valid" (rule 5) and is shown,
    not applied.

    Returns {value, uncapped, capped, missing}. `value` is None whenever a
    dimension is missing; `missing` names the letters.
    """
    scores = dict(zip("IJKL", (_number(i), _number(j), _number(k), _number(l))))
    missing: List[str] = [d for d, v in scores.items() if v is None]
    if missing:
        return {"value": None, "uncapped": None, "capped": False,
                "missing": missing}
    uncapped = round_half_up(sum(scores.values()) / 4, 1)
    capped = flag_validity == "VALID" and uncapped > EXPROPRIATION_CAP
    return {"value": EXPROPRIATION_CAP if capped else uncapped,
            "uncapped": uncapped, "capped": capped, "missing": []}

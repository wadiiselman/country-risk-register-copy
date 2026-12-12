"""A custom scoring configuration: a weighted average of 1-5 band scores. Pure.

[user, 2026-12-12] docs/configuration_panel.md is the design; the rules it
fixes are implemented here and nowhere else:

  * The DEFAULT is not handled here. It stays the Operating Reference formula
    (backend/scoring/operating_reference.py), round-downs included.
  * A custom configuration is a WEIGHTED AVERAGE of the selected indicators'
    band scores, rounded half-up to one decimal like the default composite. No
    per-dimension round-down: that rule resolves the average of two EQUAL
    inputs and has no clean meaning with arbitrary weights.
  * COVERAGE FLOOR: the indicators present must carry at least `min_coverage`
    of the weight. The missing weight is spread proportionally over those
    present and the score is PARTIAL; below the floor there is no composite.
  * The EXPROPRIATION CAP applies in every configuration, outside the weights:
    a non-compensatory rule no weight may average away. Only a VALID flag caps.
  * Weights are BASIS POINTS summing to exactly 10000 (100.00%). Basis points,
    because the default's equivalent weights include 6.25%.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

from backend.changelog import has_value
from backend.scoring.operating_reference import EXPROPRIATION_CAP, round_half_up

TOTAL_BP = 10000
DEFAULT = None          # configuration id of the default: the formula itself


def _score(component: Any) -> Optional[float]:
    if isinstance(component, Mapping):
        component = component.get("score")
    if not has_value(component):
        return None
    try:
        return float(component)
    except (TypeError, ValueError):
        return None


def indicator_scores(record: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """{score_key: 1-5 band score or None} from one gathered market.

    The keys are scoring_indicators.score_key (seed). Each reads the score the
    gatherer already computed through that indicator's band table - nothing is
    re-banded here, so a configured score and the default read the same input.
    """
    c = record.get("components") or {}
    return {
        "sovereign_rating": _score(c.get("rating")),
        "political_stability": _score(c.get("political_stability")),
        "voice_accountability": _score(c.get("voice_accountability")),
        "reserve_cover": _score(c.get("reserves")),
        "depreciation_3m": _score(c.get("depreciation")),
        "depreciation_36m": _score(c.get("depreciation_36m")),
        "fx_volatility_12m": _score(c.get("volatility_12m")),
        "repatriation": _score(record.get("K")),
        "regulatory_quality": _score(c.get("regulatory_quality")),
        "rule_of_law": _score(c.get("rule_of_law")),
        "government_effectiveness": _score(c.get("government_effectiveness")),
        "control_of_corruption": _score(c.get("control_of_corruption")),
    }


def weighted_composite(scores: Mapping[str, Optional[float]],
                       weights_bp: Mapping[str, int],
                       min_coverage: float,
                       flag_validity: Optional[str]) -> Dict[str, Any]:
    """{value, uncapped, capped, missing, coverage, partial} - the default's shape
    plus coverage. `missing` names the score keys that carry weight but no score.
    """
    weights = {k: int(w) for k, w in weights_bp.items() if int(w) > 0}
    total = sum(weights.values())
    present = {k: w for k, w in weights.items() if scores.get(k) is not None}
    missing = sorted(k for k in weights if k not in present)
    covered = sum(present.values())
    coverage = covered / total if total else 0.0
    if not present or coverage + 1e-12 < min_coverage:
        return {"value": None, "uncapped": None, "capped": False,
                "missing": missing, "coverage": coverage, "partial": False}
    average = sum(float(scores[k]) * w for k, w in present.items()) / covered
    uncapped = round_half_up(average, 1)
    capped = flag_validity == "VALID" and uncapped > EXPROPRIATION_CAP
    return {"value": EXPROPRIATION_CAP if capped else uncapped,
            "uncapped": uncapped, "capped": capped, "missing": missing,
            "coverage": coverage, "partial": bool(missing)}


def validate_weights(weights_bp: Mapping[str, int],
                     catalogue: Iterable[Mapping[str, Any]]) -> List[str]:
    """Every reason these weights cannot be applied; empty when they can."""
    known = {c["score_key"]: c for c in catalogue}
    errors: List[str] = []
    chosen = {k: int(w) for k, w in weights_bp.items() if int(w) != 0}
    if not chosen:
        errors.append("No indicator is selected.")
    for key, w in chosen.items():
        if key not in known:
            errors.append(f"Unknown indicator: {key}.")
        elif not known[key].get("eligible"):
            errors.append(f"{known[key]['label']} cannot be weighted: "
                          f"{known[key].get('note') or 'no confirmed bands'}.")
        if w < 0:
            errors.append(f"A weight cannot be negative ({key}).")
    total = sum(chosen.values())
    if total != TOTAL_BP:
        gap = TOTAL_BP - total
        errors.append(
            f"Weights total {total / 100:.2f}%: "
            + (f"{gap / 100:.2f}% is unassigned - give it to an indicator already "
               f"selected, or select another and give it that weight."
               if gap > 0 else
               f"{-gap / 100:.2f}% too much - lower some weights."))
    return errors


def dimension_totals(weights_bp: Mapping[str, int],
                     catalogue: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """{dimension letter: basis points} - the preview's per-dimension view."""
    dims = {c["score_key"]: c["dimension"] for c in catalogue}
    out: Dict[str, int] = {}
    for key, w in weights_bp.items():
        if int(w) > 0 and key in dims:
            out[dims[key]] = out.get(dims[key], 0) + int(w)
    return out


def governance_share(weights_bp: Mapping[str, int],
                     catalogue: Iterable[Mapping[str, Any]],
                     governance_table: str = "WGI_GOVERNANCE_SCORE") -> int:
    """Basis points on WGI-scored indicators - the World Bank warns its six
    dimensions share sources, so weight here partly counts one body of evidence
    several times."""
    gov = {c["score_key"] for c in catalogue if c.get("band_table") == governance_table}
    return sum(int(w) for k, w in weights_bp.items() if k in gov and int(w) > 0)


def default_weights(catalogue: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """The Operating Reference's equivalent weights, from the seed."""
    return {c["score_key"]: int(c["default_weight_bp"]) for c in catalogue
            if int(c.get("default_weight_bp") or 0) > 0}

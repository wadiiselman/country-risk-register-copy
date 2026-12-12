"""What in a market's record needs a person to look at it.

The register already flagged reserves that rest on a fallback or have no figure at
all. The same thing happens elsewhere and was invisible: a sovereign scored on the
IMF DSA because no agency rates it, a currency limb measured on one leg because the
exchange-rate series does not reach back far enough, a convertibility score that is
a floor rather than a finding, an expropriation flag with no precedent behind it.
Each is a value that stands, and stands on something weaker than the usual basis.

One function, reading a gathered record (backend/operating_reference_inputs.py),
returning the reasons in a fixed order. Pure: no I/O, no database, so the register
page and the tests see the same answer.
"""
from __future__ import annotations

from typing import Any, Dict, List

__all__ = ["REASONS", "INDICATORS", "STATUS_LABELS", "OK", "REVIEW",
           "INPUT", "attention_reasons", "indicator_status",
           "needs_attention", "status_text"]

# key -> what the analyst sees. Order is the order they appear in the filter and
# on the row, which is the order of the dimensions themselves.
REASONS: Dict[str, str] = {
    "RESERVES_INPUT": "Reserves - no figure, needs analyst input",
    "RESERVES_FALLBACK": "Reserves - fallback or out-of-date basis",
    "SOVEREIGN_DSA": "Sovereign - no current rating, scored on the IMF DSA",
    "SOVEREIGN_NONE": "Sovereign - no rating and no DSA, political stability alone",
    "CURRENCY_ONE_LIMB": "Currency - no 36-month figure, one limb only",
    "CURRENCY_ADMINISTERED": "Currency - rate did not move (possibly administered), withheld until reviewed",
    "CONVERTIBILITY_FLOOR": "Convertibility - floor score, practice not confirmed",
    "CONVERTIBILITY_NONE": "Convertibility - not assessed",
    "EXPROPRIATION_NOT_VALID": "Expropriation - flag not valid, no precedent",
    "COMPOSITE_INCOMPLETE": "Composite - incomplete, a dimension is missing",
}


def attention_reasons(record: Dict[str, Any]) -> List[str]:
    """The keys of REASONS that apply to one gathered market, in REASONS order."""
    components = (record or {}).get("components") or {}
    composite = (record or {}).get("composite") or {}
    found = set()

    reserves = components.get("reserves") or {}
    if reserves.get("flag") == "INPUT_NEEDED":
        found.add("RESERVES_INPUT")
    elif reserves.get("flag") == "REVIEW":
        found.add("RESERVES_FALLBACK")

    rating = components.get("rating") or {}
    if rating.get("basis") == "LIC_DSA":
        found.add("SOVEREIGN_DSA")
    if components.get("rating_gap") == "NO_RATING":
        found.add("SOVEREIGN_NONE")

    # The currency limb averages the worst 3-month and the cumulative 36-month
    # depreciation. With only one of them the score is that one measure, which
    # is a thinner basis than the formula intends - whether the series is too
    # short or a redenomination cut it.
    if (components.get("depreciation") or {}).get("score") is not None and \
            (components.get("depreciation_36m") or {}).get("score") is None:
        found.add("CURRENCY_ONE_LIMB")

    if (components.get("currency_review") or {}).get("status") == "WITHHELD":
        found.add("CURRENCY_ADMINISTERED")

    if record.get("K") is None:
        found.add("CONVERTIBILITY_NONE")
    elif (components.get("repatriation") or {}).get("floor") and \
            components.get("k_source") == "REPATRIATION_SHEET":
        found.add("CONVERTIBILITY_FLOOR")

    if components.get("flag_validity") == "NOT_VALID_NO_PRECEDENT":
        found.add("EXPROPRIATION_NOT_VALID")

    if composite.get("missing"):
        found.add("COMPOSITE_INCOMPLETE")

    return [key for key in REASONS if key in found]


def needs_attention(record: Dict[str, Any]) -> bool:
    return bool(attention_reasons(record))


# ---- Per indicator ------------------------------------------------------
#
# The same facts, grouped the way an analyst works [user, 2026-09-27]: the
# register already had a Reserves filter reading All / Needs review / Needs
# input, and that is the shape every indicator wants. One flat "needs
# attention" list answered "is something wrong here?" where the question people
# actually bring is "which markets' RESERVES need me?".
#
# REVIEW - a value stands, on a weaker basis than usual: a fallback source, a
#          rating that is not an agency's current judgement, one limb of two, a
#          floor rather than a finding.
# INPUT  - no value at all. Somebody has to enter one.
OK, REVIEW, INPUT = "OK", "REVIEW", "INPUT"

STATUS_LABELS: Dict[str, str] = {OK: "OK", REVIEW: "Needs review", INPUT: "Needs input"}

# key -> (label for the filter, {reason key: status})
INDICATORS: Dict[str, Any] = {
    "reserves": ("Reserves cover", {"RESERVES_INPUT": INPUT,
                                    "RESERVES_FALLBACK": REVIEW}),
    "sovereign": ("Sovereign rating", {"SOVEREIGN_NONE": INPUT,
                                       "SOVEREIGN_DSA": REVIEW,
                                       "SOVEREIGN_STALE": REVIEW}),
    "currency": ("Currency", {"CURRENCY_NONE": INPUT,
                              "CURRENCY_ADMINISTERED": INPUT,
                              "CURRENCY_ONE_LIMB": REVIEW}),
    "convertibility": ("Convertibility & transfer", {"CONVERTIBILITY_NONE": INPUT,
                                                     "CONVERTIBILITY_FLOOR": REVIEW}),
}


def indicator_status(record: Dict[str, Any]) -> Dict[str, str]:
    """{indicator key: OK | REVIEW | INPUT} for one gathered market.

    INPUT wins over REVIEW where both could apply: "there is no figure" is the
    stronger statement and the one that needs doing first.
    """
    reasons = set(attention_reasons(record))
    components = (record or {}).get("components") or {}

    # Two states the flat list does not carry, because they are not "weaker
    # basis" in the same sense - they are simply nothing to score.
    depreciation = (components.get("depreciation") or {}).get("score")
    if depreciation is None and (components.get("depreciation_36m") or {}).get("score") is None:
        reasons.add("CURRENCY_NONE")
    if (components.get("rating") or {}).get("stale"):
        reasons.add("SOVEREIGN_STALE")

    out = {}
    for key, (_label, mapping) in INDICATORS.items():
        hits = {status for reason, status in mapping.items() if reason in reasons}
        out[key] = INPUT if INPUT in hits else REVIEW if REVIEW in hits else OK
    return out


def status_text(record: Dict[str, Any]) -> str:
    """"Reserves: needs review - Sovereign: needs input", for the table column."""
    statuses = indicator_status(record)
    return " · ".join(
        f"{INDICATORS[key][0]}: {STATUS_LABELS[status].lower()}"
        for key, status in statuses.items() if status != OK)

"""
Dimension K - convertibility and transfer, Operating Reference v1.0 (16 Sept 2026).

The document calls K "the one judgement score": there is no free, machine-
readable source for it. The evidence is the exchange-arrangements section of
each country's IMF Article IV staff report (PDFs) and the Group's own record
of remittances actually made, so it is entered by an analyst against the
document's five-level rubric (seeded in judgement_rubrics).

What IS a rule is how the recorded judgements become K, and that is here:

  * "Take the level of whichever is weaker": the ability to convert local
    currency into hard currency, or the ability to transfer the proceeds out.
    Both are recorded; K is the lower.
  * Standing rule 4: where the investment must be registered with the central
    bank at entry as a precondition of repatriation, "K cannot exceed 4".

K is derived at read time and never stored, so the rule cannot drift from the
judgements it is computed from.

Pure: no I/O.
"""
from __future__ import annotations

from typing import Any, Optional

__all__ = ["ENTRY_REGISTRATION_CAP", "k_score", "rubric_level"]

# Operating Reference v1.0, standing rule 4 - a rule stated as a number, kept
# beside the rule rather than in a band table, because it is not a band.
ENTRY_REGISTRATION_CAP = 4

_LEVELS = {1, 2, 3, 4, 5}


def rubric_level(value: Any) -> Optional[int]:
    """A recorded judgement as a rubric level 1-5, or None if it is not one.

    Assessments are stored as TEXT, so "4" is read as 4; anything that is not
    a whole level on the rubric (3.5, 0, 6, "x") is refused rather than
    rounded - an off-rubric value is a data error, not a judgement.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    if not number.is_integer() or int(number) not in _LEVELS:
        return None
    return int(number)


def k_score(convertibility: Any, transfer: Any, *,
            entry_registration_required: Optional[bool]) -> Optional[int]:
    """K from the two judgements and the registration fact, or None.

    None when either judgement is missing or off the rubric: the weaker of two
    cannot be read from one, and scoring on the limb that exists would report
    the stronger half as the whole. An unrecorded registration requirement
    applies no cap - the cap follows a fact, and an absent fact cannot trigger
    it.
    """
    conv, trans = rubric_level(convertibility), rubric_level(transfer)
    if conv is None or trans is None:
        return None
    k = min(conv, trans)
    if entry_registration_required:
        k = min(k, ENTRY_REGISTRATION_CAP)
    return k

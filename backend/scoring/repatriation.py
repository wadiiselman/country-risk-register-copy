"""The repatriation assessment's own arithmetic: three answers to one score.

Dimension K is the assessment's Risk Score. The assessment asks three questions,
each answered 0, 1 or 2 where LOWER IS BETTER - it counts concerns rather than
measuring a strength - and converts their total through the framework's own band
table, which is seed data (`REPATRIATION_RAW_TOTAL`).

  Q1 Legal and regulatory framework   0 low concern  1 meaningful conditions  2 high
  Q2 Practical accessibility          0 low          1 medium                 2 high
  Q3 Recent direction                 0 improving    1 stable                 2 deteriorating

"n/c" is a real answer and not a zero: where practice could not be confirmed, Q2
is left unanswered and the total is a FLOOR - the best case consistent with the
evidence - which is why `raw_total` reports whether it is complete rather than
quietly summing what it has.

Pure: no database. The bands are passed in.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from backend.scoring.band_score import score_from_bands

__all__ = ["QUESTIONS", "ANSWERS", "NOT_CONFIRMED", "parse_answer", "raw_total",
           "score_for", "assess"]

NOT_CONFIRMED = "n/c"

# Question key -> (short label, what it asks). The wording is the assessment's.
QUESTIONS = (
    ("q1", "Q1 Legal & regulatory",
     "The rules as enacted: may proceeds be converted and moved out, and on what conditions?"),
    ("q2", "Q2 Practical accessibility",
     "What actually happens - FX availability, delays, queues - corroborated by two "
     "independent sources or one authoritative source describing a systemic pattern."),
    ("q3", "Q3 Recent direction",
     "Which way it has moved recently. Direction only - a restriction already counted "
     "in Q1 or Q2 is not counted again here."),
)

# Answer -> what it means, per question. Lower is better throughout.
ANSWERS: Dict[str, Dict[int, str]] = {
    "q1": {0: "0 - low concern: transfers permitted with no material condition",
           1: "1 - meaningful conditions: approval, registration, documentation or tiering",
           2: "2 - high: capital controls, surrender requirements or transfer bans"},
    "q2": {0: "0 - low: FX available, transfers complete in the ordinary course",
           1: "1 - medium: delays or rationing reported, not systemic",
           2: "2 - high: systemic shortage, queues or blocked transfers"},
    "q3": {0: "0 - improving", 1: "1 - stable", 2: "2 - deteriorating"},
}


def parse_answer(value: Any) -> Optional[int]:
    """0, 1, 2 - or None for "n/c", a blank, or anything else.

    None means NOT ANSWERED, never zero. The workbook writes "n/c" where
    practice could not be confirmed, and reading that as a 0 would turn missing
    evidence into the best possible answer.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in (NOT_CONFIRMED, "n/a", "none", "-"):
        return None
    try:
        number = int(float(text))
    except ValueError:
        return None
    return number if 0 <= number <= 2 else None


def raw_total(q1: Any, q2: Any, q3: Any) -> Dict[str, Any]:
    """{total, answered, floor} for three answers.

    `floor` is True where any question is unanswered: the total is then the
    lowest it could be, so the score derived from it is the best case rather
    than a finding.
    """
    answers = [parse_answer(q) for q in (q1, q2, q3)]
    return {"total": sum(a for a in answers if a is not None),
            "answered": [a for a in answers],
            "floor": any(a is None for a in answers)}


def score_for(total: Optional[float],
              bands: Sequence[Dict[str, Any]]) -> Optional[float]:
    """The 1-5 register score for a raw total, from the seeded band table."""
    return score_from_bands(total, bands)


def assess(q1: Any, q2: Any, q3: Any,
           bands: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """{total, answered, floor, score} - the whole conversion in one call."""
    result = raw_total(q1, q2, q3)
    result["score"] = score_for(result["total"], bands)
    return result

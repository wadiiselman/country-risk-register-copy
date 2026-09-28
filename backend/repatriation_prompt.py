"""The prompt an analyst copies to re-check one market's repatriation score.

[user, 2026-09-27] "display a prompt that can be copied in order to help the
supervisor in the future ... the prompt should include the exact source used in
the sheet to check for updates for each country. Do not invent sources, use the
ones in the repatriation sheet."

So the prompt is BUILT FROM THE MARKET'S OWN ROWS: its question scores, its
evidence vintage, the IMF Article IV report the assessment read, and every
source that assessment cites with its date and URL. Nothing is added from
outside the register, and no institution is named that the assessment does not
name - where the market's own sources include its monetary authority the prompt
cites it, and where they do not it says to identify it rather than inventing one.

It asks for one of three answers, which are the three things that can be true:
nothing has changed, something newer exists but cannot be opened (so the file has
to be uploaded), or the evidence has moved and the scores with it.

Pure: text in, text out.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from backend.scoring.repatriation import ANSWERS, QUESTIONS, parse_answer

__all__ = ["AUTHORITY_PATTERNS", "authority_line", "build_prompt"]

# What a monetary or exchange-control authority is called, in the languages the
# assessment's sources use. Matched against the SOURCE NAMES the assessment
# itself cites - never used to look one up.
AUTHORITY_PATTERNS = (
    "central bank", "banque centrale", "banco central", "bank of", "banque du",
    "banque de", "reserve bank", "bceao", "beac", "monetary authority",
    "exchange control", "office des changes", "banco de",
)


def authority_line(country: str, sources: Sequence[Dict[str, Any]]) -> str:
    """The line telling the reader which official authority to check.

    Names an institution only where the market's own sources name one.
    """
    named = []
    for source in sources:
        text = str(source.get("source") or "")
        if any(pattern in text.lower() for pattern in AUTHORITY_PATTERNS):
            if text not in named:
                named.append(text)
    if named:
        return ("Also check the market's own monetary / exchange-control authority, "
                "which this assessment already cites: " + "; ".join(named)
                + ". Look for FX regulations, circulars or notices published since the "
                  "vintage above.")
    return (f"Also check {country}'s own central bank / exchange-control authority "
            "directly - this assessment cites none, so identify the institution first, "
            "say which one you used, and look for FX regulations, circulars or notices "
            "published since the vintage above.")


def _answer_lines(current: Dict[str, Any]) -> List[str]:
    lines = []
    for key, label, _ask in QUESTIONS:
        answer = parse_answer(current.get(key))
        meaning = (ANSWERS[key].get(answer) if answer is not None
                   else "n/c - not confirmed from reliable sources")
        lines.append(f"  {label}: {meaning}")
    return lines


def _source_lines(sources: Sequence[Dict[str, Any]]) -> List[str]:
    lines = []
    for n, source in enumerate(sources, start=1):
        parts = [str(source.get("source") or "").strip()]
        if source.get("source_date"):
            parts.append(f"({source['source_date']})")
        if source.get("supports"):
            parts.append(f"- {source['supports']}")
        if source.get("url"):
            parts.append(f"- {source['url']}")
        if source.get("is_bloc"):
            parts.append(f"[shared with {source.get('scope')}]")
        lines.append(f"  {n}. " + " ".join(p for p in parts if p))
    return lines or ["  (the assessment cites no source for this market)"]


def build_prompt(country: str, assessment: Optional[Dict[str, Any]],
                 current: Dict[str, Any], result: Dict[str, Any],
                 sources: Sequence[Dict[str, Any]]) -> str:
    """The whole prompt, ready to copy."""
    assessment = assessment or {}
    score = result.get("score")
    vintage = assessment.get("evidence_vintage") or "the date of the assessment"
    imf = assessment.get("imf_report")

    lines = [
        f"Check whether the repatriation risk assessment for {country} is still current.",
        "",
        "WHAT THE REGISTER HOLDS NOW",
        *_answer_lines(current),
        f"  Raw total {result.get('total')} of 6 (lower is better) -> risk score "
        f"{'-' if score is None else f'{score:.0f}'} of 5, where 5 is the lowest risk."
        + ("  This total is a FLOOR: a question is unanswered, so the score is the best "
           "case consistent with the evidence." if result.get("floor") else ""),
        f"  Evidence vintage: {vintage}.",
    ]
    if imf:
        lines.append(f"  IMF Article IV staff report read: {imf}.")
    if assessment.get("bloc"):
        lines.append(f"  Currency bloc: {assessment['bloc']} - its baseline applies "
                     f"unless this market's own rows say otherwise.")
    if assessment.get("basis"):
        lines.append(f"  Basis recorded: {assessment['basis']}")

    lines += [
        "",
        "THE SOURCES THIS ASSESSMENT USED - check these, and say if any is superseded",
        *_source_lines(sources),
        "",
        authority_line(country, sources),
        "",
        "HOW TO ANSWER - exactly one of these three, and nothing else:",
        "  A. NO CHANGE. The sources above are still the newest available and the "
        "evidence still supports these three scores. Say so, and give the date of the "
        "newest thing you checked.",
        "  B. A NEWER DOCUMENT EXISTS THAT YOU CANNOT OPEN. If the IMF has published a "
        "newer Article IV staff report for this market than the one above, or a source "
        "is behind a barrier you cannot pass, name it with its report number and date "
        "and ask me to upload the PDF. Do not guess what it says.",
        "  C. REVISED SCORES. If the evidence has moved, give Q1, Q2 and Q3 with one "
        "sentence each citing the source and its date, then the new raw total and the "
        "score it converts to, and say what changed since the vintage above.",
        "",
        "RULES",
        "  - Use the sources above. Where you use anything else, say so explicitly and "
        "give its URL and date - an unnamed source is not evidence.",
        "  - Q1 scores the rules as enacted; Q2 what actually happens, and needs two "
        "independent sources or one authoritative source describing a systemic pattern; "
        "Q3 scores DIRECTION over the last twelve months only and never re-counts a "
        "restriction already scored in Q1 or Q2.",
        "  - 0 is the best answer and 2 the worst on every question.",
        "  - \"n/c\" is a valid answer where practice cannot be confirmed. It is not 0: "
        "thin evidence is not low risk.",
        "  - Do not invent a figure, a report number or a date. If you cannot verify "
        "something, say that you could not.",
    ]
    return "\n".join(lines)

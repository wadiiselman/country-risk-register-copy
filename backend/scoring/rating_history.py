"""
Rating history - turning a sequence of agency actions into transitions.

Answers "what actually changed, and when": which actions were upgrades,
which were downgrades, and which moved only the outlook. That direction is
DERIVED, so it is computed here and covered by tests
(backend/tests/test_rating_history.py) rather than read off anything.

Why this cannot use band score. methodology_indicator_bands maps a rating to
1-5, and that mapping is deliberately coarse: B+, B and B- all band to 3. A
downgrade from B+ to B is a real rating action that band score cannot see. So
ordering comes from sovereign_rating_scale (seed data, SPEC.md §3's notch
equivalence), which exists for exactly this and assigns no risk score of its
own.

This module does NOT decide what the register scores - that is
backend/scoring/sovereign_selection.py, which still ranks by band score per
SPEC §3. This is reporting: what the agencies did, in order.

Pure functions, no I/O (SPEC.md). The scale is passed in, in the shape
db/seed.sql stores it, so nothing about the rating vocabulary is hardcoded.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "AgencyAction", "RatingTransition", "classify_transitions",
    "split_unmappable", "scale_index", "notch_axis",
    "UPGRADE", "DOWNGRADE", "OUTLOOK_CHANGE", "AFFIRMATION", "INITIAL",
]

UPGRADE = "UPGRADE"
DOWNGRADE = "DOWNGRADE"
OUTLOOK_CHANGE = "OUTLOOK_CHANGE"
AFFIRMATION = "AFFIRMATION"
INITIAL = "INITIAL"

# SPEC.md §3 puts S&P and Fitch in one column ("S&P / Fitch"), so Fitch
# actions resolve against the S&P rows of the scale. Anything else uses its
# own name.
_SCALE_ALIASES = {"Fitch": "S&P"}


@dataclass(frozen=True)
class AgencyAction:
    """One rating action, as observed."""
    agency: str
    rating: str
    outlook: Optional[str]
    as_of_date: date


@dataclass(frozen=True)
class RatingTransition:
    """What one action changed, relative to that agency's previous action."""
    agency: str
    as_of_date: date
    kind: str                       # UPGRADE | DOWNGRADE | OUTLOOK_CHANGE | AFFIRMATION | INITIAL
    to_rating: str
    to_outlook: Optional[str]
    to_notch: int
    to_sp_equivalent: str
    from_rating: Optional[str] = None
    from_outlook: Optional[str] = None
    from_notch: Optional[int] = None
    notches: int = 0                # signed; positive = upgrade

    @property
    def is_rating_change(self) -> bool:
        return self.kind in (UPGRADE, DOWNGRADE)


def scale_for(agency: str) -> str:
    """The scale an agency's ratings are expressed on."""
    return _SCALE_ALIASES.get(agency, agency)


def scale_index(scale: Iterable[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """(agency_scale, rating) -> scale row, for lookup."""
    return {(row["agency_scale"], row["rating"]): row for row in scale}


def _lookup(action: AgencyAction, index) -> Optional[dict[str, Any]]:
    return index.get((scale_for(action.agency), action.rating))


def split_unmappable(
    actions: Sequence[AgencyAction], scale: Sequence[dict[str, Any]]
) -> tuple[list[AgencyAction], list[AgencyAction]]:
    """Partition actions into (mappable, unmappable) against the scale.

    A rating with no notch cannot be ordered, and must not be guessed at -
    treating it as notch 0 would render as a catastrophic downgrade. Callers
    surface the unmappable ones instead of dropping them silently.
    """
    index = scale_index(scale)
    mappable, unmappable = [], []
    for a in actions:
        (mappable if _lookup(a, index) else unmappable).append(a)
    return mappable, unmappable


def classify_transitions(
    actions: Sequence[AgencyAction],
    scale: Sequence[dict[str, Any]],
    *,
    since: Optional[date] = None,
) -> list[RatingTransition]:
    """Classify each action against the previous action by the SAME agency.

    Rules, in order:
      - no previous action for that agency  -> INITIAL
      - notch increased                     -> UPGRADE
      - notch decreased                     -> DOWNGRADE
      - same notch, outlook differs         -> OUTLOOK_CHANGE
      - same notch, same outlook            -> AFFIRMATION

    Ratings absent from `scale` are excluded (see split_unmappable) rather
    than ordered by guesswork.

    `since` filters what is RETURNED, not what is compared: the last action
    before the window is still used to classify the first one inside it.
    Without that anchor a real downgrade at the start of the window would be
    reported as INITIAL, which is how a rating history quietly loses an
    action.
    """
    index = scale_index(scale)
    mappable = [a for a in actions if _lookup(a, index)]

    by_agency: dict[str, list[AgencyAction]] = {}
    for a in mappable:
        by_agency.setdefault(a.agency, []).append(a)

    transitions: list[RatingTransition] = []
    for agency, agency_actions in by_agency.items():
        # Stable ordering for same-day actions: input order decides.
        ordered = sorted(agency_actions, key=lambda a: a.as_of_date)
        previous: Optional[AgencyAction] = None

        for current in ordered:
            row = _lookup(current, index)
            notch = int(row["notch"])

            if previous is None:
                kind, from_notch, moved = INITIAL, None, 0
            else:
                from_notch = int(_lookup(previous, index)["notch"])
                moved = notch - from_notch
                if moved > 0:
                    kind = UPGRADE
                elif moved < 0:
                    kind = DOWNGRADE
                elif (current.outlook or None) != (previous.outlook or None):
                    kind = OUTLOOK_CHANGE
                else:
                    kind = AFFIRMATION

            if since is None or current.as_of_date >= since:
                transitions.append(RatingTransition(
                    agency=agency,
                    as_of_date=current.as_of_date,
                    kind=kind,
                    to_rating=current.rating,
                    to_outlook=current.outlook,
                    to_notch=notch,
                    to_sp_equivalent=row["sp_equivalent"],
                    from_rating=previous.rating if previous else None,
                    from_outlook=previous.outlook if previous else None,
                    from_notch=from_notch,
                    notches=moved,
                ))
            previous = current

    transitions.sort(key=lambda t: (t.as_of_date, t.agency))
    return transitions


def notch_axis(scale: Sequence[dict[str, Any]], present_notches: Iterable[int]):
    """Tick values and labels for a notch axis, in S&P notation.

    A rating chart plotted on bare notch numbers is unreadable; the axis has
    to say 'B+', not 9. Only notches actually present are returned, so a
    country that has never left the B range does not get 22 ticks.
    """
    labels: dict[int, str] = {}
    for row in scale:
        if row["agency_scale"] == "S&P":
            labels.setdefault(int(row["notch"]), row["sp_equivalent"])
    for row in scale:
        labels.setdefault(int(row["notch"]), row["sp_equivalent"])

    values = sorted(set(present_notches))
    return values, [labels.get(n, str(n)) for n in values]

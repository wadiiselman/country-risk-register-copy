"""
Sovereign rating selection - SPEC.md §3.

Turns several agency ratings of differing ages into the single raw value the
register scores. The band table then maps that value to 1-5; this module
never produces a score of its own beyond reading band scores to rank.

Pure functions, no I/O (SPEC.md: "backend/ - pure Python, no I/O in
scoring functions"). Bands are passed in, exactly as
ScoringEngine.map_value_to_score() takes them, so nothing about the rating
scale is hardcoded here.

The rule (SPEC.md §3, as amended - see "Recency window" there):

    1. Eligibility - drop ratings older than the vintage floor (2025-01-01).
    2. Recency window - if any eligible rating falls within 90 days, only
       those are considered.
    3. Weakest - the lowest band score in the pool wins.
    4. Tie - the more recent action wins.
    5. Nothing eligible -> 'Old'.  Nothing at all -> 'NA'.  Both band to 1.

Ranking by band score rather than by notch is deliberate: ratings sharing a
band are score-equivalent to the register, and it keeps the rating scale in
seed data where SPEC.md requires it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "AgencyRating", "SovereignSelection", "select_sovereign_rating",
    "REQUIRED_AGENCIES", "VINTAGE_FLOOR", "RECENCY_WINDOW_DAYS",
    "VALUE_OLD", "VALUE_NA",
]

# SPEC.md §3 requires the weakest across all three.
REQUIRED_AGENCIES = ("Fitch", "Moody's", "S&P")

# SPEC.md §3: "use only 2025 or 2026 ratings".
VINTAGE_FLOOR = date(2025, 1, 1)

# SPEC.md §3 "Recency window" amendment.
RECENCY_WINDOW_DAYS = 90

# Band values seeded for the two SPEC §3 special cases.
VALUE_OLD = "Old"   # no action from any agency since the floor
VALUE_NA = "NA"     # never rated

# Strings agencies/aggregators print where there is no live rating.
_PLACEHOLDERS = {"", "-", "--", "n/a", "na", "nr", "wr", "withdrawn", "none"}


@dataclass(frozen=True)
class AgencyRating:
    """One agency's most recent action, as observed from a source."""
    agency: str
    rating: str
    outlook: Optional[str]
    as_of_date: Optional[date]


@dataclass(frozen=True)
class SovereignSelection:
    """The chosen raw value plus everything needed to explain the choice."""
    value: str                          # 'B-', 'Old' or 'NA' - feeds the bands
    score: Optional[float]              # band score of `value`, for convenience
    agency: Optional[str]
    as_of_date: Optional[date]
    outlook: Optional[str]
    basis: str                          # RECENT_WINDOW | VINTAGE_POOL | OLD | NA
    rationale: str
    considered: int
    agencies_present: tuple[str, ...] = ()
    missing_agencies: tuple[str, ...] = ()
    excluded_stale: tuple[str, ...] = ()
    excluded_outside_window: tuple[str, ...] = ()
    excluded_unscorable: tuple[str, ...] = ()

    @property
    def is_incomplete(self) -> bool:
        """True when not all of S&P, Fitch and Moody's were observed.

        SPEC §3 asks for the weakest of three agencies. Selecting from fewer
        may understate risk, because the unobserved agency could be weaker.
        The register must surface this rather than present the result as a
        complete SPEC §3 answer.
        """
        return bool(self.missing_agencies)


def _band_score(value: str, bands: Iterable[dict[str, Any]]) -> Optional[float]:
    """Score for an exact categorical band value, or None if not banded."""
    if value is None:
        return None
    target = value.strip()
    for b in bands:
        exact = b.get("input_value_exact")
        if exact is not None and exact.strip() == target:
            return float(b["score"])
    return None


def _is_placeholder(rating: Optional[str]) -> bool:
    return rating is None or rating.strip().lower() in _PLACEHOLDERS


def select_sovereign_rating(
    ratings: Sequence[AgencyRating],
    bands: Sequence[dict[str, Any]],
    *,
    today: Optional[date] = None,
    vintage_floor: date = VINTAGE_FLOOR,
    recency_window_days: int = RECENCY_WINDOW_DAYS,
    required_agencies: Sequence[str] = REQUIRED_AGENCIES,
) -> SovereignSelection:
    """Pick the rating the register scores. See module docstring for the rule."""
    today = today or date.today()

    # Keep the newest action per agency, ignoring anything unscorable.
    newest: dict[str, AgencyRating] = {}
    unscorable: set[str] = set()
    for r in ratings:
        if _is_placeholder(r.rating) or r.as_of_date is None:
            continue
        if _band_score(r.rating, bands) is None:
            unscorable.add(r.agency)
            continue
        held = newest.get(r.agency)
        if held is None or r.as_of_date > held.as_of_date:
            newest[r.agency] = r

    present = tuple(sorted(newest))
    missing = tuple(a for a in sorted(required_agencies) if a not in newest)
    common = dict(
        considered=len(newest),
        agencies_present=present,
        missing_agencies=missing,
        excluded_unscorable=tuple(sorted(unscorable)),
    )

    if not newest:
        return SovereignSelection(
            value=VALUE_NA, score=_band_score(VALUE_NA, bands),
            agency=None, as_of_date=None, outlook=None, basis="NA",
            rationale="No scorable agency rating observed; scored as 'NA'.",
            **common)

    eligible = [r for r in newest.values() if r.as_of_date >= vintage_floor]
    stale = tuple(sorted(a for a, r in newest.items()
                         if r.as_of_date < vintage_floor))

    if not eligible:
        return SovereignSelection(
            value=VALUE_OLD, score=_band_score(VALUE_OLD, bands),
            agency=None, as_of_date=None, outlook=None, basis="OLD",
            rationale=(f"No agency action since {vintage_floor.isoformat()}; "
                       f"scored as 'Old'."),
            excluded_stale=stale, **common)

    cutoff = today - timedelta(days=recency_window_days)
    recent = [r for r in eligible if r.as_of_date >= cutoff]

    if recent:
        pool, basis = recent, "RECENT_WINDOW"
        outside = tuple(sorted(r.agency for r in eligible if r not in recent))
    else:
        pool, basis, outside = eligible, "VINTAGE_POOL", ()

    # Weakest first; a tie on band score goes to the more recent action.
    chosen = min(pool, key=lambda r: (_band_score(r.rating, bands),
                                      -r.as_of_date.toordinal()))
    score = _band_score(chosen.rating, bands)

    if basis == "RECENT_WINDOW":
        rationale = (
            f"{chosen.agency} {chosen.rating} ({chosen.as_of_date.isoformat()}) - "
            f"weakest rating inside the {recency_window_days}-day recency window")
    else:
        rationale = (
            f"{chosen.agency} {chosen.rating} ({chosen.as_of_date.isoformat()}) - "
            f"weakest eligible rating; none within {recency_window_days} days")
    if missing:
        rationale += f". Not observed: {', '.join(missing)}"

    return SovereignSelection(
        value=chosen.rating, score=score, agency=chosen.agency,
        as_of_date=chosen.as_of_date, outlook=chosen.outlook,
        basis=basis, rationale=rationale,
        excluded_stale=stale, excluded_outside_window=outside, **common)

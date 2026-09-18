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

    1. Eligibility - drop ratings older than the vintage floor, which is
       1 January of last year and moves with the calendar.
    2. Recency window - if any eligible rating falls within 90 days, only
       those are considered.
    3. Weakest - the lowest band score in the pool wins.
    4. Tie - the more recent action wins.
    5. Nothing eligible, and Oxford's own figure is CURRENT -> score from
       Oxford, basis OXFORD_FALLBACK, flagged on screen [2026-09-14].
    6. Nothing current anywhere - the extreme case - > use the newest thing
       known and FLAG it: the weakest STALE agency rating (basis
       STALE_AGENCY), or failing that an out-of-date Oxford figure (basis
       OXFORD_FALLBACK_STALE). A stale agency rating outranks Oxford: it
       judges this sovereign directly, where Oxford averages three agencies.
       Pass use_stale=False to refuse this tier.
    7. Otherwise -> 'Old'.  Nothing scorable at all -> 'NA'.  Both band to 1.

Discarding the only evidence that exists, and scoring 1 for it, told the
reader less than the evidence plus a warning does - so the last resort is
used and labelled rather than thrown away [instruction, 2026-09-14].

Agency ratings always win over Oxford, whatever their source: the fallback
is consulted only when NO agency rating clears the floor.

Ranking by band score rather than by notch is deliberate: ratings sharing a
band are score-equivalent to the register, and it keeps the rating scale in
seed data where SPEC.md requires it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "AgencyRating", "OxfordFallback", "SovereignSelection",
    "select_sovereign_rating", "vintage_floor_for",
    "REQUIRED_AGENCIES", "VINTAGE_FLOOR", "RECENCY_WINDOW_DAYS",
    "VALUE_OLD", "VALUE_NA",
]

# SPEC.md §3 requires the weakest across all three.
REQUIRED_AGENCIES = ("Fitch", "Moody's", "S&P")


def vintage_floor_for(today: date) -> date:
    """The oldest acceptable rating date: 1 January of LAST year.

    SPEC.md §3 used to name 2025-01-01 outright, which silently ages: in
    2028 it would still admit a 2025 rating as current. The rule is "at most
    about a year old" [instruction, 2026-09-14: "if it's 2026 then 2025 is
    the minimum"], so the floor moves with the calendar and a fixed date
    never has to be remembered and edited.
    """
    return date(today.year - 1, 1, 1)


# Kept as a module constant because the dashboard marks ratings older than
# this as "old". Recomputed per call inside select_sovereign_rating, so a
# server left running across New Year still scores on the right floor.
VINTAGE_FLOOR = vintage_floor_for(date.today())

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
class OxfordFallback:
    """Oxford's own rating equivalence, used only when no agency rating is current.

    Built by backend/scoring/oxford_rating_fallback.py from the CREDR series
    ("Credit rating, average", AAA=20), NOT from CREDR_EPRE. The distinction
    decides whether a defaulted sovereign scores 1 or 4: checked across the
    register, EPRE puts Ethiopia in selective default at "BB+/BB" and Senegal
    at CC at "BBB/BBB-", while CREDR reads 1.0 and 2.0 for the same two.
    EPRE is shown on the profile as Oxford's published equivalence; it never
    scores.

    `rating` is the WEAKEST rating in the equivalent band, matching SPEC §3's
    weakest-of-three principle: an Oxford average standing in for three
    agencies must not be read optimistically.
    """
    series: str                         # 'CREDR'
    value: float                        # as published, e.g. 5.0 on the AAA=20 scale
    rating: str                         # weakest rating of the equivalent band
    band_label: str                     # e.g. 'B+ to B-', for the screen
    as_of_date: Optional[date] = None
    is_forecast: bool = False
    # Older than the freshness gate: usable, but only as the last resort
    # below, and never without saying so on screen.
    is_stale: bool = False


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
    oxford_fallback: Optional["OxfordFallback"] = None

    @property
    def is_oxford_fallback(self) -> bool:
        """True when Oxford's equivalence scored this market, not an agency.

        The dashboard must say so wherever the score appears: an Oxford
        average standing in for three agency ratings is a different kind of
        statement, and SPEC.md forbids it substituting silently.
        """
        return self.basis in ("OXFORD_FALLBACK", "OXFORD_FALLBACK_STALE")

    @property
    def is_stale(self) -> bool:
        """True when the score rests on data nobody would call current.

        The last resort: no agency has acted since the floor and Oxford's own
        figure has aged out too, so the newest thing known is used rather
        than discarded - and flagged everywhere it appears, because an
        indicative number presented as a current one is the failure this
        register exists to prevent.
        """
        return self.basis in ("STALE_AGENCY", "OXFORD_FALLBACK_STALE")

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
    vintage_floor: Optional[date] = None,
    recency_window_days: int = RECENCY_WINDOW_DAYS,
    required_agencies: Sequence[str] = REQUIRED_AGENCIES,
    oxford_fallback: Optional[OxfordFallback] = None,
    use_stale: bool = True,
) -> SovereignSelection:
    """Pick the rating the register scores. See module docstring for the rule."""
    today = today or date.today()
    # Computed from `today`, not read from a constant fixed at import, so the
    # floor is right for the date being scored.
    vintage_floor = vintage_floor or vintage_floor_for(today)

    def _fallback_selection(reason: str, **extra) -> Optional[SovereignSelection]:
        """Oxford's equivalence, when no agency rating can answer §3.

        Returns None when there is no fallback or its rating is not banded,
        so the caller keeps the honest 'Old' / 'NA' result rather than
        inventing one.
        """
        if oxford_fallback is None:
            return None
        if oxford_fallback.is_stale and not use_stale:
            return None
        score = _band_score(oxford_fallback.rating, bands)
        if score is None:
            return None
        dated = (f" ({oxford_fallback.as_of_date.isoformat()})"
                 if oxford_fallback.as_of_date else "")
        aged = oxford_fallback.is_stale
        return SovereignSelection(
            value=oxford_fallback.rating, score=score, agency=None,
            as_of_date=oxford_fallback.as_of_date, outlook=None,
            basis="OXFORD_FALLBACK_STALE" if aged else "OXFORD_FALLBACK",
            rationale=(
                f"{reason} Scored from Oxford {oxford_fallback.series} "
                f"{oxford_fallback.value:g}{dated}, equivalent to "
                f"{oxford_fallback.band_label} - not an agency rating."
                + (" That figure is itself out of date: it is used because "
                   "nothing current exists for this market, and must be "
                   "confirmed before it is relied on." if aged else "")),
            oxford_fallback=oxford_fallback, **extra, **common)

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
        return _fallback_selection("No scorable agency rating observed.") or \
            SovereignSelection(
            value=VALUE_NA, score=_band_score(VALUE_NA, bands),
            agency=None, as_of_date=None, outlook=None, basis="NA",
            rationale="No scorable agency rating observed; scored as 'NA'.",
            **common)

    eligible = [r for r in newest.values() if r.as_of_date >= vintage_floor]
    stale = tuple(sorted(a for a, r in newest.items()
                         if r.as_of_date < vintage_floor))

    if not eligible:
        no_action = f"No agency action since {vintage_floor.isoformat()}."
        # 1. Oxford, if its own figure is current.
        if oxford_fallback is not None and not oxford_fallback.is_stale:
            fresh = _fallback_selection(no_action, excluded_stale=stale)
            if fresh is not None:
                return fresh
        if use_stale:
            # 2. The extreme case [instruction, 2026-09-14]: nothing current
            #    anywhere, so the newest thing known is used and FLAGGED
            #    rather than thrown away for a punitive 1. A stale AGENCY
            #    rating comes first - it is a direct judgement on this
            #    sovereign, where Oxford's is an average of three - and the
            #    weakest of them still wins, exactly as SPEC §3 requires of
            #    current ratings.
            scorable_stale = [r for r in newest.values()
                              if _band_score(r.rating, bands) is not None]
            if scorable_stale:
                oldest_ok = min(scorable_stale,
                                key=lambda r: (_band_score(r.rating, bands),
                                               -r.as_of_date.toordinal()))
                return SovereignSelection(
                    value=oldest_ok.rating,
                    score=_band_score(oldest_ok.rating, bands),
                    agency=oldest_ok.agency, as_of_date=oldest_ok.as_of_date,
                    outlook=oldest_ok.outlook, basis="STALE_AGENCY",
                    rationale=(
                        f"{no_action} Nothing current from any source, so the "
                        f"weakest STALE rating stands in: {oldest_ok.agency} "
                        f"{oldest_ok.rating} ({oldest_ok.as_of_date.isoformat()}). "
                        f"Out of date - treat as indicative and confirm before use."),
                    excluded_stale=stale, **common)
            # 3. No agency rating at all, only an out-of-date Oxford figure.
            if oxford_fallback is not None:
                aged = _fallback_selection(
                    f"{no_action} Nothing current from any source, and Oxford's "
                    f"own figure is out of date.", excluded_stale=stale)
                if aged is not None:
                    return aged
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

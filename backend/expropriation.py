import datetime
from typing import Optional


def _cutoff_date(as_of_date: datetime.date, window_years: int) -> datetime.date:
    """
    The earliest event_date still within `window_years` of as_of_date.
    Calendar-year subtraction, not window_years*365 days (which drifts
    across leap years).
    """
    try:
        return as_of_date.replace(year=as_of_date.year - window_years)
    except ValueError:
        # as_of_date is Feb 29 and the target year isn't a leap year.
        return as_of_date.replace(year=as_of_date.year - window_years, day=28)


def precedent_window_start(as_of_date: datetime.date, window_years: int) -> datetime.date:
    """The first date inside the precedent window - for callers that count in
    bulk, so a register-wide count and count_precedents use the same edge."""
    return _cutoff_date(as_of_date, window_years)


def count_precedents(conn, country_code: str, as_of_date: datetime.date,
                     window_years: int = 10) -> int:
    """
    Recorded expropriation precedents for `country_code` with
    cutoff_date <= event_date <= as_of_date.

    VOIDED EVENTS ARE NOT PRECEDENTS [fixed 2026-09-17]. Undo voids, it never
    deletes - the row stays on the record with voided_at set - and this query
    used to ignore that column, so an event someone had undone still counted
    as the evidence for a flag.

    The window is the caller's: the Operating Reference sets 25 years (rule 5),
    read from seed data; the default here is only the historical 10 and every
    dashboard call passes the seeded value.
    """
    cutoff_date = _cutoff_date(as_of_date, window_years)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) FROM expropriation_events
            WHERE country_code = ?
              AND event_date <= ?
              AND event_date >= ?
              AND voided_at IS NULL;
            """,
            (country_code, as_of_date, cutoff_date)
        )
        return int(cur.fetchone()[0] or 0)


def compute_suggested_flag(conn, country_code: str, as_of_date: datetime.date, window_years: int = 10) -> bool:
    """
    True if `country_code` has any recorded precedent in the window - see
    count_precedents.

    SPEC.md §7: expropriation is stored as dated events specifically so the
    lookback window is a query parameter, not a fact anyone has to
    remember. This is a suggestion for the officer to confirm or override
    (see expropriation_flags) - never written directly to the flag table.
    """
    return count_precedents(conn, country_code, as_of_date, window_years) > 0


def flag_validity(flag: Optional[bool], precedents: int) -> str:
    """
    Whether a confirmed flag stands, under Operating Reference rule 5:
    "A flag with no recorded precedent is not valid."

      VALID                    Y, with at least one precedent in the window
      NOT_VALID_NO_PRECEDENT   Y, with none - shown, never deleted, and it does
                               not cap the composite until a precedent is logged
      NOT_FLAGGED              N - a precedent alongside it is a disagreement
                               the officer may have reason for, not an invalid flag
      NO_FLAG                  nothing confirmed yet
    """
    if flag is None:
        return "NO_FLAG"
    if not flag:
        return "NOT_FLAGGED"
    return "VALID" if precedents > 0 else "NOT_VALID_NO_PRECEDENT"

import datetime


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


def compute_suggested_flag(conn, country_code: str, as_of_date: datetime.date, window_years: int = 10) -> bool:
    """
    True if `country_code` has any expropriation_events row with
    cutoff_date <= event_date <= as_of_date, where cutoff_date is
    `window_years` before as_of_date.

    SPEC.md §7: expropriation is stored as dated events specifically so the
    lookback window is a query parameter, not a fact anyone has to
    remember. This is a suggestion for the officer to confirm or override
    (see expropriation_flags) - never written directly to the flag table.
    """
    cutoff_date = _cutoff_date(as_of_date, window_years)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM expropriation_events
                WHERE country_code = ?
                  AND event_date <= ?
                  AND event_date >= ?
            );
            """,
            (country_code, as_of_date, cutoff_date)
        )
        return bool(cur.fetchone()[0])

"""Is each source still delivering? Pure - the caller reads the rows.

[user, 2026-12-12: "will these fixes be sustainable for a year at least? the
analyst will have the dashboard running"]

Scraped sources will break again - TheGlobalEconomy withdrew its rating pages
and TradingEconomics rebuilt its site in the same quarter. What can be made
certain is that a break is VISIBLE the day it happens, to someone who does not
read logs. The audit page showed each source's last run; that cannot say how
long a source has been failing, because a failed run looks the same on its
first day and its ninetieth. This reads the last SUCCESSFUL run as well.

States, strongest first:

  FAILING    the newest run did not succeed (or died and left RUNNING). Its
             earlier data still stands; nothing new is arriving.
  OVERDUE    the newest run succeeded, but longer ago than the source's own
             `refresh_expected_days` (seed data). Nothing is broken - nobody
             has refreshed it.
  NEVER_RUN  no run on record.
  OK
  RETIRED    `retired_on` is set (seed data): the source no longer exists and
             is not run. Shown so its data's provenance is still explained,
             listed last because there is nothing to do about it.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, Iterable, List, Optional

from backend.changelog import has_value

# A run left RUNNING for longer than this did not finish: the process died.
INTERRUPTED_AFTER_HOURS = 12

_ORDER = {"FAILING": 0, "OVERDUE": 1, "NEVER_RUN": 2, "OK": 3, "RETIRED": 4}


def _parse(ts: Any) -> Optional[datetime.datetime]:
    if not ts:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


def source_health(sources: Iterable[Dict[str, Any]],
                  runs: Iterable[Dict[str, Any]],
                  now: datetime.datetime) -> List[Dict[str, Any]]:
    """One row per source, worst first.

    `sources`: {code, name, refresh_expected_days, retired_on}.
    `runs`: {source_code, status, retrieved_at}, any order, any number.
    `now`: naive UTC - run timestamps are stored in UTC.
    """
    today = now.date()
    by_source: Dict[str, List[tuple]] = {}
    for r in runs:
        when = _parse(r.get("retrieved_at"))
        if when is not None:
            by_source.setdefault(r["source_code"], []).append((when, r["status"]))

    out: List[Dict[str, Any]] = []
    for s in sources:
        history = sorted(by_source.get(s["code"], []))
        successes = [w for w, st in history if st == "SUCCESS"]
        last_success = successes[-1] if successes else None
        newest = history[-1] if history else None

        def ok(entry):
            when, status = entry
            if status == "SUCCESS":
                return True
            # Still going, not failed - unless it has been "going" for half a day.
            return (status == "RUNNING"
                    and now - when < datetime.timedelta(hours=INTERRUPTED_AFTER_HOURS))

        failing_since = None
        if newest is not None and not ok(newest):
            after = [w for w, st in history
                     if last_success is None or w > last_success]
            failing_since = after[0].date().isoformat() if after else None

        days = (today - last_success.date()).days if last_success else None
        # NEVER test these for truth directly: read through pandas, a NULL
        # arrives as float('nan'), which is truthy - every source would read
        # RETIRED and every threshold as NaN (SPEC.md, the undo trap).
        expected = (float(s["refresh_expected_days"])
                    if has_value(s.get("refresh_expected_days")) else None)
        retired_on = s.get("retired_on") if has_value(s.get("retired_on")) else None
        last_s = last_success.date().isoformat() if last_success else None

        if retired_on:
            state = "RETIRED"
            message = (f"Discontinued by the source on {retired_on}; no longer "
                       f"run. Its data stays on the record"
                       + (f", last refreshed {last_s}." if last_s else "."))
        elif newest is None:
            state, message = "NEVER_RUN", "Never run."
        elif failing_since is not None:
            state = "FAILING"
            message = (f"Failing since {failing_since}. "
                       + (f"The data held is from the last good run, {last_s} "
                          f"({days} days ago)." if last_s
                          else "It has never run successfully."))
        elif expected is not None and days is not None and days > expected:
            state = "OVERDUE"
            message = (f"Last refreshed {last_s}, {days} days ago - longer than "
                       f"the {int(expected)} days expected for this source.")
        else:
            state = "OK"
            message = (f"Last refreshed {last_s}." if last_s
                       else "Running now.")

        out.append({
            "code": s["code"],
            "name": s.get("name") or s["code"],
            "state": state,
            "last_success": last_s,
            "days_since_success": days,
            "failing_since": failing_since,
            "refresh_expected_days": int(expected) if expected is not None else None,
            "message": message,
        })
    out.sort(key=lambda r: (_ORDER[r["state"]], r["name"]))
    return out

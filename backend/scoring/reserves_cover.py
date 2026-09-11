"""
Months of import cover, DERIVED from a reserves stock and an imports flow.

WHY THIS EXISTS
---------------
Oxford publishes months of cover directly for 26 of the 54 markets. Where it
does not, and where a source publishes the two ingredients separately, the
ratio can be rebuilt rather than left blank - it is the definition of the
measure, not an estimate of it:

    months = reserves / (annual imports / 12)

Tunisia is the case in hand: FRED carries TUNFAFARUSD (reserves) and
TUNBMUSD (imports of goods and services) but no ready-made ratio.

WHAT THIS IS NOT
----------------
It is NOT a replacement for RESERVES_MONTHS_IMPORT, and a derived figure is
never written into quantitative_observations. SPEC.md's rule cuts both
ways: a derived value must be computed in code rather than typed, and it
must not be stored as though a source had published it. This module returns
values for display, labelled as derived, with both inputs shown.

IT ALSO WILL NOT MATCH OXFORD, AND SHOULD NOT
---------------------------------------------
Two reasons, both structural:

  * BASIS. FRED's imports series covers goods AND SERVICES; Oxford's ratio
    is goods only. A larger denominator gives a smaller ratio - Tunisia 4.50
    against Oxford's 5.31 for 2024.
  * FORMULA. Oxford's own denominator varies by country: 3 x RES$/MG$ for
    Tunisia, 12 x Reserves/Imports for Nigeria, 12 x Reserves/(4 x Imports)
    for South Africa. There is no single Oxford formula to reproduce.

So the output carries `basis` and the register shows it next to Oxford's
figure rather than in place of it. Averaging the two, or letting priority
pick between them, would produce a series that steps whenever the winning
source changed.

PERIODS MUST MATCH EXACTLY
--------------------------
A stock is measured at a point, a flow over a period, and pairing 2024
reserves with 2023 imports silently mixes them. Only same-period pairs are
combined; an unmatched year yields nothing rather than a near-miss.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

MONTHS_PER_YEAR = 12


def months_of_cover(reserves: float, annual_imports: float) -> Optional[float]:
    """Reserves and annual imports, in the SAME unit -> months of cover.

    Both must be in one unit (this register uses US$ millions throughout);
    the ratio cancels it. A mismatch here is the classic million-fold error,
    which is why the two FRED series carry ValueScale in seed data rather
    than being normalised somewhere in Python.

    Non-positive imports return None, not infinity: a country with no
    recorded imports has an undefined cover ratio, not an unlimited one, and
    a float('inf') would sail through a band lookup and score 5.
    """
    if annual_imports is None or reserves is None:
        return None
    if annual_imports <= 0:
        return None
    return reserves / (annual_imports / MONTHS_PER_YEAR)


def derive_series(
    reserves: Sequence[Tuple[str, float, int]],
    imports: Sequence[Tuple[str, float, int]],
    basis: str = "goods and services",
) -> List[Dict[str, Any]]:
    """Two (as_of_date, value, is_forecast) series -> a derived cover series.

    Pairs strictly on as_of_date. Both feeds are annual and both are dated
    to 31 December by the ingestor, so matching years line up exactly; a
    date present in only one series is dropped.

    is_forecast propagates as OR. A ratio built on a projected denominator
    is a projection whatever the numerator was - Tunisia's 2024 pair is
    reserves-projected over imports-projected, and calling the result
    measured because one input looked recent would be the same mistake the
    period-end rule in the FRED ingestor exists to prevent.
    """
    imports_by_date = {d: (v, f) for d, v, f in imports}
    out = []
    for date, res_value, res_forecast in reserves:
        if date not in imports_by_date:
            continue
        imp_value, imp_forecast = imports_by_date[date]
        cover = months_of_cover(res_value, imp_value)
        if cover is None:
            continue
        out.append({
            "as_of_date": date,
            "value": cover,
            "is_forecast": int(bool(res_forecast) or bool(imp_forecast)),
            "reserves": res_value,
            "imports": imp_value,
            "basis": basis,
            "derived": True,
        })
    out.sort(key=lambda r: r["as_of_date"])
    return out


def latest_measured(series: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The most recent point that is not a projection.

    The headline figure. The last point of these series is routinely a
    projection - all three FRED series end on one - so taking series[-1]
    would put a forecast on the page as the current reading.
    """
    measured = [r for r in series if not r.get("is_forecast")]
    return measured[-1] if measured else None

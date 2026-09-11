"""
Months of import cover from TradingEconomics figures, calculated at read time.

    months of cover = foreign-currency reserves / monthly imports of goods

The user's formula is reserves / (annual imports / 12); TradingEconomics
publishes imports per month (or per quarter), so dividing by the monthly
figure is the same thing without first building an annual one. Worked
example, Egypt, both in US$ millions: 57,220 / 12,432 = 4.60.

DISPLAY ONLY (decided 2026-09-11). This is a cross-check beside Oxford's
figure, never a scored input and never stored: the result is computed here,
on every render, from values stored exactly as TradingEconomics published
them.

WHY NOT SIMPLY DIVIDE
---------------------
TradingEconomics reports each market in its own terms - NGN, TND, XOF;
"Thousand", "Million", "Billion" (Gambia: "Thousands"); monthly, or
quarterly for Mali and Gambia. So each input is taken through three steps,
all returned for display:

  1. SCALE      the unit's word ("Billion" -> x 1e9)
  2. PERIOD     a quarterly import figure / 3, a yearly one / 12
  3. CURRENCY   local currency -> USD with the market's own exchange rate:
                - reserves, a STOCK at a date, at the rate ON that date;
                - imports, a FLOW over a period, at the AVERAGE rate over
                  that period. Converting a quarter's imports at the rate on
                  its last day would price three months of purchases at one
                  day's rate.

Anything that cannot be converted with confidence returns value None and a
reason - an unknown unit, a currency with no rate held, a period with no
quotes, and NEGATIVE imports. Guinea-Bissau publishes -288: that is a debit
sign convention, and flipping it would be a guess about the source.

Pure: no I/O. Rates arrive as [(date, local-currency-per-USD), ...].
"""
from __future__ import annotations

import calendar
import datetime
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

_SCALES = {"thousand": 1e3, "thousands": 1e3, "million": 1e6, "millions": 1e6,
           "billion": 1e9, "billions": 1e9}

# How many months each published period spans.
_MONTHS_IN = {"monthly": 1, "quarterly": 3, "yearly": 12, "annual": 12}

# A stock is priced at the last quote on or before its date. Seven days
# spans a weekend plus a public holiday; beyond that the "rate on the date"
# is a rate from another week, and the conversion is refused. Operational
# tolerance, like fx_volatility.MAX_GAP_DAYS - not methodology.
MAX_RATE_LOOKBACK_DAYS = 7


def _date(d: Any) -> Optional[datetime.date]:
    try:
        return datetime.date.fromisoformat(str(d)[:10])
    except (TypeError, ValueError):
        return None


def parse_unit(unit: Any) -> Optional[Tuple[str, float]]:
    """'TND Thousand' -> ('TND', 1000.0). Anything else -> None, not a guess.

    Exactly two words, a three-letter currency code and a known scale word.
    "US$ Million" is refused rather than read as USD: a unit string that
    does not match the shape the rest of the site uses is a signal that the
    page changed, and the right response to that is to stop, not to cope.
    """
    if not isinstance(unit, str):
        return None
    parts = unit.split()
    if len(parts) != 2:
        return None
    ccy, scale = parts[0].upper(), parts[1].lower()
    if not re.fullmatch(r"[A-Z]{3}", ccy) or scale not in _SCALES:
        return None
    return ccy, _SCALES[scale]


def monthly_equivalent(value: float, frequency: Any) -> Optional[float]:
    """A period's flow as a per-month figure: quarterly / 3, yearly / 12."""
    months = _MONTHS_IN.get(str(frequency or "").strip().lower())
    return None if months is None or value is None else value / months


def _period_start(period_end: datetime.date, months: int) -> datetime.date:
    """First day of the period of `months` months ending at period_end."""
    y, m = period_end.year, period_end.month - months + 1
    while m <= 0:
        m += 12
        y -= 1
    return datetime.date(y, m, 1)


def period_average_rate(rates: Sequence[Tuple[str, float]], period_end: str,
                        frequency: Any) -> Optional[float]:
    """Mean of the quotes inside the period ending at period_end.

    For a FLOW: a quarter's imports were bought across the quarter, so they
    are priced at the quarter's average rate.
    """
    end = _date(period_end)
    months = _MONTHS_IN.get(str(frequency or "").strip().lower())
    if end is None or months is None:
        return None
    start = _period_start(end, months)
    inside = [float(r) for d, r in rates
              if (dd := _date(d)) is not None and start <= dd <= end and r]
    return sum(inside) / len(inside) if inside else None


def end_of_period_rate(rates: Sequence[Tuple[str, float]], as_of: str,
                       max_lookback_days: int = MAX_RATE_LOOKBACK_DAYS
                       ) -> Optional[float]:
    """The last quote on or before as_of, if it is recent enough.

    For a STOCK: reserves are a balance at a date, so they are priced at the
    rate on that date - or the last trading day before it.
    """
    target = _date(as_of)
    if target is None:
        return None
    best = None
    for d, r in rates:
        dd = _date(d)
        if dd is None or dd > target or not r:
            continue
        if best is None or dd > best[0]:
            best = (dd, float(r))
    if best is None or (target - best[0]).days > max_lookback_days:
        return None
    return best[1]


def to_usd_millions(value: float, unit: Any, rate_per_usd: Optional[float]
                    ) -> Optional[float]:
    """A published amount -> US$ millions. USD needs no rate; else one must be given."""
    parsed = parse_unit(unit)
    if parsed is None or value is None:
        return None
    ccy, scale = parsed
    amount = value * scale
    if ccy == "USD":
        return amount / 1e6
    if not rate_per_usd:
        return None
    return amount / rate_per_usd / 1e6


# The calculation is checked against every PUBLISHED ratio for the market
# (Oxford, FRED / IMF AFRREO, IMF ARA). Audit of 2026-09-11: of the 38
# markets it ran for, 35 sat within 1.7x of at least one published ratio,
# and the other three were 11x, 35x and 160x off - Malawi's imports labelled
# "USD Million" at a level only its kwacha figure could reach. A factor of 5
# separates the two groups with room on both sides. A display guard, not
# methodology: it decides whether a number is SHOWN as a finding, and
# scores nothing.
IMPLAUSIBLE_FACTOR = 5.0


def plausibility(value: Optional[float], references: Sequence[Any],
                 factor: float = IMPLAUSIBLE_FACTOR
                 ) -> Tuple[str, Optional[float]]:
    """('ok' | 'implausible' | 'unchecked', factor to the NEAREST reference).

    Nearest, not average: the published ratios themselves disagree - Oxford
    divides by goods, FRED by goods and services - so agreement with any one
    of them is enough to say the calculation is in the right order of
    magnitude. Being more than `factor` away from ALL of them is what a unit
    or scale mislabel looks like.

    No usable reference means the check could not run: 'unchecked', never
    'ok'.
    """
    refs = [float(r) for r in references
            if isinstance(r, (int, float)) and r > 0]
    if value is None or not refs:
        return "unchecked", None
    if value <= 0:
        return "implausible", None
    nearest = min(max(value / r, r / value) for r in refs)
    return ("implausible" if nearest > factor else "ok"), nearest


def calculate_te_cover(reserves: Optional[Dict[str, Any]],
                       imports: Optional[Dict[str, Any]],
                       currency: Optional[str],
                       rates: Sequence[Tuple[str, float]]) -> Dict[str, Any]:
    """Reserves / monthly imports, with every step returned for display.

    reserves  {value, unit, as_of_date, [frequency], [source]} - from
              TradingEconomics where it publishes the market, else Oxford's
              stock passed in as unit "USD Million".
    imports   {value, unit, frequency, as_of_date} from TradingEconomics.
    currency  the market's own currency code, whose rate series `rates` is.
    """
    out: Dict[str, Any] = {
        "value": None, "reason": None,
        "reserves_usd_mn": None, "imports_monthly_usd_mn": None,
        "reserves_rate": None, "imports_rate": None,
        "reserves_as_of": (reserves or {}).get("as_of_date"),
        "imports_as_of": (imports or {}).get("as_of_date"),
        "reserves_unit": (reserves or {}).get("unit"),
        "imports_unit": (imports or {}).get("unit"),
        "imports_frequency": (imports or {}).get("frequency"),
        "reserves_source": (reserves or {}).get("source", "TRADING_ECONOMICS_MACRO"),
    }

    def refuse(reason):
        out["reason"] = reason
        return out

    if not reserves or reserves.get("value") is None:
        return refuse("No reserves figure for this market.")
    if not imports or imports.get("value") is None:
        return refuse("No imports figure for this market.")

    imp_value = float(imports["value"])
    if imp_value < 0:
        return refuse(f"Imports are published as a negative number "
                      f"({imp_value:,.0f} {imports.get('unit')}) - a debit sign "
                      f"convention. Refused rather than flipped.")
    if imp_value == 0:
        return refuse("Imports are published as zero; months of cover is undefined.")

    # ---- reserves: a stock, priced on its date --------------------------
    r_unit = parse_unit(reserves.get("unit"))
    if r_unit is None:
        return refuse(f"Unrecognised reserves unit {reserves.get('unit')!r}.")
    if r_unit[0] != "USD":
        if r_unit[0] != currency:
            return refuse(f"Reserves are published in {r_unit[0]}, not the market's "
                          f"currency {currency}; no exchange rate is held for it.")
        out["reserves_rate"] = end_of_period_rate(rates, reserves["as_of_date"])
        if out["reserves_rate"] is None:
            return refuse(f"No {currency} exchange rate on or just before "
                          f"{reserves['as_of_date']} to convert the reserves.")
    out["reserves_usd_mn"] = to_usd_millions(float(reserves["value"]),
                                             reserves["unit"], out["reserves_rate"])

    # ---- imports: a flow, per month, priced at the period average --------
    i_unit = parse_unit(imports.get("unit"))
    if i_unit is None:
        return refuse(f"Unrecognised imports unit {imports.get('unit')!r}.")
    monthly = monthly_equivalent(imp_value, imports.get("frequency"))
    if monthly is None:
        return refuse(f"Unrecognised imports frequency {imports.get('frequency')!r}.")
    if i_unit[0] != "USD":
        if i_unit[0] != currency:
            return refuse(f"Imports are published in {i_unit[0]}, not the market's "
                          f"currency {currency}; no exchange rate is held for it.")
        out["imports_rate"] = period_average_rate(
            rates, imports["as_of_date"], imports.get("frequency"))
        if out["imports_rate"] is None:
            return refuse(f"No {currency} exchange rate over the imports period "
                          f"ending {imports['as_of_date']}.")
    out["imports_monthly_usd_mn"] = to_usd_millions(monthly, imports["unit"],
                                                    out["imports_rate"])

    if not out["reserves_usd_mn"] or not out["imports_monthly_usd_mn"]:
        return refuse("A figure could not be converted to US$ millions.")
    out["value"] = out["reserves_usd_mn"] / out["imports_monthly_usd_mn"]
    return out

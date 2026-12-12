"""Every source's own number for every market, side by side.

The register shows ONE figure per indicator - the one that scores, chosen by the
resolver and the source priority. This is the other view: what each source
actually publishes, so a reader can see whether the sources agree, and on what
basis they differ. The reserves section on the register page did this for one
indicator; this does it for all of them.

Nothing here scores anything, and nothing here chooses between sources. It reads
what is held and lays it out. The scored value stays the gatherer's
(backend/operating_reference_inputs.py), so the two can never disagree: where a
column in here is the one that scored, it is the same number.

Groups are returned in the order the register itself is organised - sovereign,
reserves, currency, governance, convertibility, expropriation - each with its
columns and the basis each column measures on.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

from backend.db import use_latest_snapshot

__all__ = ["GROUPS", "columns_for", "by_source_rows"]

# group -> (label, [(column key, heading, what it measures)])
GROUPS: Dict[str, Dict[str, Any]] = {
    "sovereign": {
        "label": "Sovereign rating",
        "columns": [
            ("rating_fitch", "Fitch", "long-term foreign currency, as published"),
            ("rating_sp", "S&P", "long-term foreign currency, as published"),
            ("rating_moodys", "Moody's", "long-term foreign currency, as published"),
            ("credr", "Oxford CREDR", "Oxford's average of the three agencies, as the rating it converts to"),
            ("epre", "Oxford EPRE", "Oxford's own risk score, as its published rating equivalence - never scored"),
            ("lic_dsa", "IMF LIC-DSA", "risk of external debt distress"),
        ],
    },
    "reserves": {
        "label": "Reserve cover (months of imports)",
        "columns": [
            ("res_oxford", "Oxford", "FX reserves over goods imports"),
            ("res_fred", "FRED", "net reserves over goods AND services imports"),
            ("res_wdi", "World Bank WDI", "total reserves incl. gold over goods and services"),
            ("res_imf", "IMF DataMapper", "ARA reserve/(import/12)"),
            ("res_calc", "Calculated", "reported reserves over reported goods imports"),
            ("stock_imf", "Stock, IMF (USD mn)", "foreign exchange reserves, IFS international liquidity"),
            ("stock_oxford", "Stock, Oxford (USD mn)", "foreign exchange reserves"),
            ("stock_fred", "Stock, FRED (USD mn)", "net reserves"),
        ],
    },
    "currency": {
        "label": "Currency",
        "columns": [
            ("vol_frankfurter", "Volatility, Frankfurter", "annualised, three years, daily rates"),
            ("vol_imf", "Volatility, IMF", "annualised, three years, monthly official rate"),
            ("dep3", "Worst 3-month depreciation", "share of value lost, month-end rates"),
            ("dep36", "Cumulative 36-month depreciation", "share of value lost, month-end rates"),
        ],
    },
    "governance": {
        "label": "Governance (World Bank WGI)",
        "columns": [
            ("wgi_ps", "Political stability", "absolute score, 0-100"),
            ("wgi_rq", "Regulatory quality", "absolute score, 0-100"),
            ("wgi_rl", "Rule of law", "absolute score, 0-100"),
            # The other three World Bank dimensions [2026-12-12]: shown, not scored.
            ("wgi_va", "Voice and accountability", "absolute score, 0-100, not scored"),
            ("wgi_ge", "Government effectiveness", "absolute score, 0-100, not scored"),
            ("wgi_cc", "Control of corruption", "absolute score, 0-100, not scored"),
        ],
    },
    "convertibility": {
        "label": "Convertibility & transfer",
        "columns": [
            ("repatriation", "Repatriation assessment", "risk score 1-5 from the assessment"),
            ("repatriation_basis", "Basis", "the assessment's own raw total, or a rubric judgement"),
        ],
    },
    "expropriation": {
        "label": "Expropriation",
        "columns": [
            ("flag", "Flag", "the register's confirmed answer"),
            ("precedents", "Precedents in window", "recorded events inside the seeded window"),
        ],
    },
    "context": {
        "label": "Context (not scored)",
        "columns": [
            ("gdp_growth", "GDP growth %", "World Bank, latest measured year"),
            ("inflation", "Inflation %", "World Bank, latest measured year"),
            ("trade_credit", "Oxford trade credit risk", "Oxford's own score"),
        ],
    },
}


def columns_for(groups: Optional[List[str]] = None) -> List[tuple]:
    """[(key, heading, basis)] for the chosen groups, in register order."""
    chosen = [g for g in GROUPS if groups is None or g in groups]
    return [(key, f"{GROUPS[g]['label']} - {head}", basis)
            for g in chosen for key, head, basis in GROUPS[g]["columns"]]


def _rows(conn, sql, params=()) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def _latest_measured(conn, indicator: str, source: str, day: str) -> Dict[str, Dict]:
    """The newest MEASURED value per market for one indicator and source.

    Measured, not merely newest: Oxford ships projections in the same series, and
    a projection shown beside measured figures reads as fact.
    """
    return {r["country_code"]: r for r in _rows(conn, """
        SELECT country_code, value, as_of_date FROM (
            SELECT qo.country_code, qo.value, qo.as_of_date,
                   ROW_NUMBER() OVER (PARTITION BY qo.country_code
                                      ORDER BY qo.as_of_date DESC) AS rn
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
            WHERE sim.indicator_code = ? AND sim.source_code = ?
              AND qo.is_forecast = 0 AND qo.as_of_date <= ?
        ) WHERE rn = 1;""", (indicator, source, day))}


def by_source_rows(conn, gathered: Dict[str, Dict[str, Any]],
                   calculated: Optional[Dict[str, Dict]] = None,
                   as_of: Optional[datetime.date] = None) -> List[Dict[str, Any]]:
    """One dict per market: iso, name, and every column key in GROUPS.

    `calculated` is the TradingEconomics-based cover if the caller already has
    it; left out, it is worked out here from the same published ratios, so this
    view is complete on its own.
    """
    today = as_of or datetime.date.today()
    day = today.isoformat()
    # Seventeen reads of the latest-observations view follow; one
    # materialisation serves them all (backend/db.py).
    use_latest_snapshot(conn)
    names = {r["iso_code"]: r["name"] for r in _rows(
        conn, "SELECT iso_code, name FROM countries ORDER BY name;")}

    ratings: Dict[str, Dict[str, str]] = {}
    for r in _rows(conn, """
            SELECT country_code, agency, rating, as_of_date
            FROM v_latest_sovereign_ratings;"""):
        ratings.setdefault(r["country_code"], {})[r["agency"]] = r["rating"]

    credr = _latest_measured(conn, "SOVEREIGN_RATING_CREDR", "OXFORD_ECONOMICS", day)
    epre = _latest_measured(conn, "SOVEREIGN_RATING_EPRE", "OXFORD_ECONOMICS", day)

    # A raw 6.75 and a raw 3.8 cannot be compared with "B-" by eye, and they are
    # on two different scales that both look like small numbers [user,
    # 2026-09-27: "put the equivalent, this allows comparison with the ratings"].
    # Each is converted through the scale it belongs to - CREDR's 20-point one,
    # EPRE's published 1-10 equivalence - and EPRE stays a BAND, because Oxford
    # gives two ratings per score and naming one would invent precision.
    from backend.scoring.credr import credr_to_rating_band, round_credr
    from backend.scoring.epre import (
        epre_to_rating_band, load_scale as load_rating_scale, round_epre)

    # EPRE's loader is the one that reads BOTH score columns; CREDR's own reads
    # only its own, and the conversions are pure, so one scale serves both.
    scale = load_rating_scale(conn)

    def credr_rating(value):
        band = credr_to_rating_band(round_credr(value, scale), scale)
        return band["label"] if band else None

    def epre_rating(value):
        band = epre_to_rating_band(round_epre(value, scale), scale)
        return band["label"] if band else None
    res_oxford = _latest_measured(conn, "RESERVES_MONTHS_IMPORT", "OXFORD_ECONOMICS", day)
    res_fred = _latest_measured(conn, "RESERVES_MONTHS_IMPORT_GS", "FRED", day)
    res_wdi = _latest_measured(conn, "RESERVES_MONTHS_IMPORT_WDI", "WORLD_BANK", day)
    res_imf = _latest_measured(conn, "RESERVES_MONTHS_IMPORT_IMF", "IMF_DATAMAPPER", day)
    dsa = {r["country_code"]: r["value"] for r in _rows(conn, """
        SELECT country_code, value FROM v_latest_analyst_assessments
        WHERE indicator_code = 'LIC_DSA_RISK';""")}

    stock_imf = _latest_measured(conn, "RESERVES_FX_USD", "IMF_IL", day)
    stock_oxford = _latest_measured(conn, "RESERVES_FX_USD", "OXFORD_ECONOMICS", day)
    stock_fred = _latest_measured(conn, "RESERVES_FX_USD", "FRED", day)
    gdp = _latest_measured(conn, "GDP_GROWTH", "WORLD_BANK", day)
    cpi = _latest_measured(conn, "INFLATION", "WORLD_BANK", day)
    trade_credit = _latest_measured(conn, "TRADE_CREDIT_RISK", "OXFORD_ECONOMICS", day)
    wgi_va = _latest_measured(conn, "VOICE_ACCOUNTABILITY_WGI", "WORLD_BANK_WGI", day)
    wgi_ge = _latest_measured(conn, "GOVERNMENT_EFFECTIVENESS_WGI", "WORLD_BANK_WGI", day)
    wgi_cc = _latest_measured(conn, "CONTROL_OF_CORRUPTION_WGI", "WORLD_BANK_WGI", day)

    # Volatility is derived, never stored, so it is computed here per SOURCE -
    # each source's own series, never spliced, which is the whole point of the
    # comparison: Frankfurter publishes daily, the IMF monthly, and their
    # figures differ for that reason as much as any other.
    from backend.scoring.fx_volatility import (
        annualised_volatility, infer_frequency, window_for_period)

    window_rows = _rows(conn, """
        SELECT lookback_window_days FROM methodology_indicator_configs
        WHERE indicator_code = 'FX_VOLATILITY' AND lookback_window_days IS NOT NULL
        LIMIT 1;""")
    vol_days = int(window_rows[0]["lookback_window_days"]) if window_rows else 1095

    series: Dict[str, Dict[str, list]] = {}
    for r in _rows(conn, """
            SELECT qo.country_code, sim.source_code, qo.as_of_date, qo.value
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
            WHERE sim.indicator_code = 'FX_RATE_USD' AND qo.as_of_date <= ?
            ORDER BY qo.country_code, qo.as_of_date;""", (day,)):
        series.setdefault(r["country_code"], {}).setdefault(
            r["source_code"], []).append((r["as_of_date"], r["value"]))

    def volatility(iso: str, source: str) -> Optional[float]:
        points = series.get(iso, {}).get(source)
        if not points:
            return None
        frequency = infer_frequency(points)
        if not frequency:
            return None
        return annualised_volatility(points, window=window_for_period(points, vol_days),
                                     frequency=frequency)

    if calculated is None:
        # The plausibility guard compares a calculation against every ratio a
        # source publishes for that market, so those ratios are what it needs.
        from backend.operating_reference_inputs import calculated_covers
        published: Dict[str, List[float]] = {}
        for holder in (res_oxford, res_fred, res_wdi, res_imf):
            for iso_code, row in holder.items():
                if row.get("value") is not None:
                    published.setdefault(iso_code, []).append(float(row["value"]))
        try:
            calculated = calculated_covers(conn, today, published)
        except Exception:
            # A missing input is not a reason to lose the other 21 columns.
            calculated = {}

    out: List[Dict[str, Any]] = []
    for iso, name in names.items():
        record = gathered.get(iso) or {}
        components = record.get("components") or {}
        agency = ratings.get(iso, {})
        calc = (calculated or {}).get(iso) or {}
        row = {
            "iso_code": iso,
            "name": name,
            "rating_fitch": agency.get("Fitch"),
            "rating_sp": agency.get("S&P"),
            "rating_moodys": agency.get("Moody's"),
            "credr": credr_rating((credr.get(iso) or {}).get("value")),
            "epre": epre_rating((epre.get(iso) or {}).get("value")),
            "lic_dsa": dsa.get(iso),
            "res_oxford": (res_oxford.get(iso) or {}).get("value"),
            "res_fred": (res_fred.get(iso) or {}).get("value"),
            "res_wdi": (res_wdi.get(iso) or {}).get("value"),
            "res_imf": (res_imf.get(iso) or {}).get("value"),
            # Shown unless the guard called it implausible: te_cover marks a
            # calculation more than IMPLAUSIBLE_FACTOR from every published ratio,
            # and a unit error at the source must not sit in a comparison as if it
            # were a finding.
            "res_calc": (calc.get("value")
                         if calc.get("plausibility") != "implausible" else None),
            "vol_frankfurter": volatility(iso, "FRANKFURTER"),
            "vol_imf": volatility(iso, "IMF_ER"),
            "dep3": (components.get("depreciation") or {}).get("value"),
            "dep36": (components.get("depreciation_36m") or {}).get("value"),
            "wgi_ps": (components.get("political_stability") or {}).get("value"),
            "wgi_rq": (components.get("regulatory_quality") or {}).get("value"),
            "wgi_rl": (components.get("rule_of_law") or {}).get("value"),
            "wgi_va": (wgi_va.get(iso) or {}).get("value"),
            "wgi_ge": (wgi_ge.get(iso) or {}).get("value"),
            "wgi_cc": (wgi_cc.get(iso) or {}).get("value"),
            "repatriation": record.get("K"),
            "repatriation_basis": components.get("k_source"),
            "flag": ("Y" if components.get("flag") else
                     "N" if components.get("flag") is not None else None),
            "precedents": components.get("precedents"),
            "stock_imf": (stock_imf.get(iso) or {}).get("value"),
            "stock_oxford": (stock_oxford.get(iso) or {}).get("value"),
            "stock_fred": (stock_fred.get(iso) or {}).get("value"),
            "gdp_growth": (gdp.get(iso) or {}).get("value"),
            "inflation": (cpi.get(iso) or {}).get("value"),
            "trade_credit": (trade_credit.get(iso) or {}).get("value"),
        }
        out.append(row)
    return out

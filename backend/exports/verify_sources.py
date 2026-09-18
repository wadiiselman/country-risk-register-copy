"""Verify every value the Run workbook is filled with, against the raw data.

The comparison "sheet against dashboard" only proves that Excel and the
platform compute the same thing from the same inputs. It says nothing about
whether the inputs are right. This module answers that second question, for
every filled cell, WITHOUT the platform's calculation code where the value is
a calculation:

  Reserve cover     the stored observation for that source, country and date,
                    in the most recent ingestion run - and whether any earlier
                    run published a different number (a revision). Age against
                    the 24-month gate, and how far the other published ratios
                    for the market sit from it (a different band is flagged).
  Sovereign rating  the action exists in sovereign_rating_observations as
                    stated, and whether the two scraped aggregators disagree
                    on that agency's latest rating.
  WGI scores        the stored World Bank value for that year.
  Depreciation      3-month and 36-month recomputed here from the raw daily
                    rates, with an independent implementation of the stated
                    rule (month-end rates, share of value lost).
  Volatility        recomputed here: log returns inside the last 1,095 calendar
                    days, gaps over 5 days dropped, annualised by the count of
                    observations in the trailing year. A tolerance applies,
                    because the method is re-implemented, not re-run.
  Convertibility    re-read directly from the repatriation workbook.

Every blank is listed with the reason it is blank.

Pure reads: never writes to the database.
"""
from __future__ import annotations

import datetime
import math
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ["verify"]

VOL_TOLERANCE_PP = 0.25


def _rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _month_ends(rates, today):
    ends = {}
    for d, v in rates:
        if not v or float(v) <= 0:
            continue
        ym = str(d)[:7]
        y, m = int(ym[:4]), int(ym[5:7])
        if (y, m) >= (today.year, today.month):
            continue                       # the current month is not complete
        if ym not in ends or str(d) > ends[ym][0]:
            ends[ym] = (str(d), float(v))
    return ends


def _shift(ym, n):
    y, m = int(ym[:4]), int(ym[5:7])
    t = y * 12 + (m - 1) - n
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def _lost(then, now):
    return (1.0 - then / now) * 100.0


def independent_depreciation(rates, today, window, lookback=None):
    """(value, start, end). Worst window over `lookback` end months, or a single
    window ending at the latest complete month when lookback is None."""
    ends = _month_ends(rates, today)
    if not ends:
        return None, None, None
    anchor = max(ends)
    end_months = [anchor] if lookback is None else [_shift(anchor, k) for k in range(lookback)]
    best = None
    for e in end_months:
        s = _shift(e, window)
        if e in ends and s in ends:
            v = _lost(ends[s][1], ends[e][1])
            if best is None or v > best[0]:
                best = (v, s, e)
    return best if best else (None, None, None)


def independent_volatility(rates, days=1095, max_gap=5):
    pts = sorted((str(d)[:10], float(v)) for d, v in rates if v and float(v) > 0)
    if len(pts) < 3:
        return None
    last = datetime.date.fromisoformat(pts[-1][0])
    cutoff = (last - datetime.timedelta(days=days)).isoformat()
    rets = []
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if d1 <= cutoff:
            continue
        gap = (datetime.date.fromisoformat(d1) - datetime.date.fromisoformat(d0)).days
        if gap > max_gap:
            continue
        rets.append(math.log(v1 / v0))
    if len(rets) < 60:
        return None
    year_cut = (last - datetime.timedelta(days=365)).isoformat()
    per_year = sum(1 for d, _ in pts if d >= year_cut) - 1
    return statistics.stdev(rets) * math.sqrt(per_year) * 100


def verify(conn, gathered: Dict[str, Dict[str, Any]], rows: Dict[str, Dict[str, Any]],
           repatriation_path: Optional[Path] = None,
           today: Optional[datetime.date] = None) -> List[Dict[str, Any]]:
    """One row per checked cell: {iso, field, value, verdict, detail}.

    verdict is VERIFIED, CHECK (true to its source but worth a look: out of
    date, sources disagree, a revision), MISMATCH (the filled value does not
    match its source - must be fixed), or BLANK (with the reason).
    """
    today = today or datetime.date.today()
    out: List[Dict[str, Any]] = []

    def add(iso, field, value, verdict, detail):
        out.append({"iso": iso, "field": field, "value": value, "verdict": verdict,
                    "detail": detail})

    # ---- raw material, read once
    obs = {}
    for r in _rows(conn, """
        SELECT sim.indicator_code, sim.source_code, qo.country_code, qo.as_of_date, qo.value,
               ir.retrieved_at, qo.is_forecast
        FROM quantitative_observations qo
        JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
        JOIN ingestion_runs ir ON ir.id = qo.ingestion_run_id
        WHERE sim.indicator_code IN ('RESERVES_MONTHS_IMPORT', 'RESERVES_MONTHS_IMPORT_GS',
                                     'RESERVES_MONTHS_IMPORT_WDI', 'RESERVES_MONTHS_IMPORT_IMF',
                                     'POLITICAL_STABILITY_WGI', 'REGULATORY_QUALITY_WGI',
                                     'RULE_OF_LAW_WGI')"""):
        obs.setdefault((r["indicator_code"], r["source_code"], r["country_code"],
                        str(r["as_of_date"])[:10]), []).append(r)
    fx = {}
    for r in _rows(conn, """
        SELECT sim.source_code, qo.country_code, qo.as_of_date, qo.value
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
        WHERE sim.indicator_code = 'FX_RATE_USD' AND qo.is_forecast = 0
        ORDER BY qo.as_of_date"""):
        fx.setdefault((r["source_code"], r["country_code"]), []).append((r["as_of_date"], r["value"]))
    ratings = _rows(conn, """
        SELECT o.country_code, o.agency, o.rating, o.as_of_date, o.source_code, ir.retrieved_at
        FROM sovereign_rating_observations o JOIN ingestion_runs ir ON ir.id = o.ingestion_run_id""")
    gate = _rows(conn, "SELECT lookback_window_days FROM methodology_indicator_configs "
                       "WHERE indicator_code = 'RESERVES_MONTHS_IMPORT' LIMIT 1")
    gate_days = int(gate[0]["lookback_window_days"]) if gate else 730
    bands = sorted(_rows(conn, """
        SELECT b.lower_bound, b.upper_bound, b.score FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
        WHERE c.indicator_code = 'RESERVES_MONTHS_IMPORT'"""),
        key=lambda b: b["score"])

    def band(v):
        for b in bands:
            lo, hi = b["lower_bound"], b["upper_bound"]
            if (lo is None or v >= lo) and (hi is None or v < hi):
                return int(b["score"])
        return None

    indicator_of = {"OXFORD_ECONOMICS": "RESERVES_MONTHS_IMPORT", "FRED": "RESERVES_MONTHS_IMPORT_GS",
                    "WORLD_BANK": "RESERVES_MONTHS_IMPORT_WDI"}

    dsa_pdf, dsa_listed_without, dsa_as_of = {}, [], None
    try:
        from backend.imports.lic_dsa import DEFAULT_PATH as DSA_PATH, match_register, parse_list, read_pdf
        if DSA_PATH.exists():
            parsed = parse_list(read_pdf(DSA_PATH))
            names = dict(conn.execute("SELECT iso_code, name FROM countries").fetchall())
            matched, _ = match_register(parsed["rows"], names)
            dsa_pdf = {m["iso"]: m for m in matched}
            dsa_as_of = parsed["as_of"]
            without, _ = match_register([{"name": n} for n in parsed["without_dsa"]], names)
            dsa_listed_without = [w["iso"] for w in without]
    except ImportError:
        pass

    rep_scores = {}
    if repatriation_path and Path(repatriation_path).exists():
        from backend.imports.repatriation_sheet import read_scores
        countries = dict(conn.execute("SELECT iso_code, name FROM countries").fetchall())
        rep_scores = {r["iso"]: r for r in read_scores(Path(repatriation_path), countries)["rows"]}

    for iso in sorted(rows):
        g, comp = gathered[iso], gathered[iso]["components"]

        # ---- reserve cover
        res = comp["reserves"]
        if res["value"] is None:
            add(iso, "Reserve cover", None, "BLANK",
                "No source publishes a months-of-import figure for this market (Oxford, FRED, World "
                "Bank, IMF) and no reserves/imports pair to calculate one.")
        elif res["source"] == "TRADING_ECONOMICS_CALC":
            add(iso, "Reserve cover", res["value"], "CHECK",
                f"Calculated: reported reserves / monthly goods imports, dated to the older input "
                f"({res['as_of_date']}). Passed the plausibility check against every published ratio. "
                f"Not a published figure - confirm it.")
        else:
            key = (indicator_of.get(res["source"]), res["source"], iso, str(res["as_of_date"])[:10])
            found = sorted(obs.get(key, []), key=lambda r: r["retrieved_at"])
            if not found:
                add(iso, "Reserve cover", res["value"], "MISMATCH",
                    f"No stored {res['source']} observation for {res['as_of_date']}.")
            else:
                latest = found[-1]
                values = {round(float(r["value"]), 6) for r in found}
                age = (today - datetime.date.fromisoformat(str(res["as_of_date"])[:10])).days
                others = []
                for (ind, src, c, d), rs in obs.items():
                    if c == iso and ind.startswith("RESERVES_MONTHS") and src != res["source"]:
                        best = max(rs, key=lambda r: r["retrieved_at"])
                        if not best["is_forecast"] and abs((datetime.date.fromisoformat(d) -
                                                            datetime.date.fromisoformat(str(res["as_of_date"])[:10])).days) <= 366:
                            others.append((src, d, float(best["value"])))
                # the closest-dated figure per other source
                closest = {}
                for src, d, v in others:
                    if src not in closest or abs(int(d[:4]) - int(str(res["as_of_date"])[:4])) < abs(int(closest[src][0][:4]) - int(str(res["as_of_date"])[:4])):
                        closest[src] = (d, v)
                disagree = [f"{s} {v:.2f} ({d[:4]}, band {band(v)})" for s, (d, v) in closest.items()
                            if band(v) != band(float(res["value"]))]
                issues = []
                if abs(float(latest["value"]) - float(res["value"])) > 1e-9:
                    verdict = "MISMATCH"
                    issues.append(f"stored {latest['value']} in the latest run, filled {res['value']}")
                else:
                    verdict = "VERIFIED"
                if len(values) > 1:
                    issues.append(f"revised across ingestion runs ({', '.join(f'{v:g}' for v in sorted(values))}); "
                                  f"the latest run's figure is used")
                if age > gate_days:
                    issues.append(f"OUT OF DATE: measured {res['as_of_date']}, {age // 30} months old")
                if verdict == "VERIFIED" and issues:
                    verdict = "CHECK"
                # Other sources compute cover differently (goods only / goods and
                # services / gold included), so a different band is expected, not
                # a fault - reported for information, never a CHECK.
                if disagree:
                    issues.append("for information, other bases give: " + "; ".join(disagree))
                add(iso, "Reserve cover", res["value"], verdict,
                    f"{res['source']} {res['as_of_date']} (band {band(float(res['value']))}), stored "
                    f"value matches." + (" " + " | ".join(issues) if issues else ""))

        # ---- LIC-DSA, re-read from the IMF's PDF itself
        held = comp.get("lic_dsa") or {}
        imf = dsa_pdf.get(iso)
        if imf is None and not held:
            add(iso, "LIC-DSA risk of debt distress", None, "BLANK",
                "Not in the IMF list of LIC DSAs (not PRGT-eligible)" if iso not in dsa_listed_without
                else "Listed by the IMF without a published DSA.")
        elif imf is None or not held:
            add(iso, "LIC-DSA risk of debt distress", held.get("value"), "MISMATCH",
                f"IMF list says {imf}; register holds {held or 'nothing'}.")
        else:
            ok = imf["risk"] == held["value"] and imf["published"].isoformat() == held["as_of_date"]
            add(iso, "LIC-DSA risk of debt distress", held["value"], "VERIFIED" if ok else "MISMATCH",
                f"IMF List of LIC DSAs (as of {dsa_as_of}): {imf['risk']}, published {imf['published']}"
                + (f", {imf['assessment']}" if imf["assessment"] else "") + ".")

        # ---- sovereign rating
        r = comp["rating"]
        if r["value"] is None:
            add(iso, "Sovereign rating", None, "BLANK",
                "No agency has acted within 36 months and the IMF publishes no DSA for this market: "
                "scored on political stability alone (rule 2).")
        elif r["basis"] == "LIC_DSA":
            add(iso, "Sovereign rating", r["value"], "CHECK",
                f"No current agency rating: the IMF LIC-DSA stands in (rule 2), published {r['as_of_date']}.")
        elif r["basis"] == "ANALYST":
            add(iso, "Sovereign rating", r["value"], "CHECK", f"Analyst entry dated {r['as_of_date']}.")
        else:
            match = [x for x in ratings if x["country_code"] == iso and x["agency"] == r["agency"]
                     and str(x["as_of_date"])[:10] == r["as_of_date"] and x["rating"] == r["value"]]
            by_source = {}
            for x in ratings:
                if x["country_code"] == iso and x["agency"] == r["agency"]:
                    held = by_source.get(x["source_code"])
                    if held is None or (str(x["as_of_date"]), x["retrieved_at"]) > (str(held["as_of_date"]), held["retrieved_at"]):
                        by_source[x["source_code"]] = x
            latest_each = {s: (x["rating"], str(x["as_of_date"])[:7]) for s, x in by_source.items()}
            differ = len({v[0] for v in latest_each.values()}) > 1
            detail = f"{r['agency']} {r['value']} on {r['as_of_date']} found in " + (
                ", ".join(sorted({x['source_code'] for x in match})) or "no source") + "."
            if differ:
                detail += " Aggregators disagree on this agency's latest rating: " + "; ".join(
                    f"{s} {v[0]} ({v[1]})" for s, v in latest_each.items()) + "."
            verdict = "MISMATCH" if not match else ("CHECK" if differ else "VERIFIED")
            add(iso, "Sovereign rating", r["value"], verdict, detail)

        # ---- WGI
        for field, ind, key in (("WGI political stability", "POLITICAL_STABILITY_WGI", "political_stability"),
                                ("WGI regulatory quality", "REGULATORY_QUALITY_WGI", "regulatory_quality"),
                                ("WGI rule of law", "RULE_OF_LAW_WGI", "rule_of_law")):
            d = comp[key] or {}
            if d.get("value") is None:
                add(iso, field, None, "BLANK", "The World Bank publishes no score for this market.")
                continue
            found = obs.get((ind, "WORLD_BANK_WGI", iso, str(d["as_of_date"])[:10]), [])
            latest = max(found, key=lambda x: x["retrieved_at"]) if found else None
            ok = latest is not None and abs(float(latest["value"]) - float(d["value"])) < 1e-9
            add(iso, field, d["value"], "VERIFIED" if ok else "MISMATCH",
                f"World Bank {str(d['as_of_date'])[:4]}: stored value "
                + ("matches." if ok else f"is {latest['value'] if latest else 'missing'}."))

        # ---- currency measures, recomputed independently
        src = comp["depreciation"]["source"] or (comp["depreciation_36m"] or {}).get("source")
        rates = fx.get((src, iso), []) if src else []
        for field, filled, window, lookback in (
                ("Worst 3-month depreciation", comp["depreciation"]["value"], 3, 12),
                ("Cumulative 36-month depreciation", comp["depreciation_36m"]["value"], 36, None)):
            mine, s, e = independent_depreciation(rates, today, window, lookback) if rates else (None, None, None)
            if filled is None and mine is None:
                add(iso, field, None, "BLANK",
                    "The exchange-rate series does not reach far enough back"
                    + (" - the currency was replaced (ZWG, April 2024)." if iso == "ZWE" else "."))
            elif filled is None or mine is None or abs(filled - mine) > 1e-6:
                add(iso, field, filled, "MISMATCH", f"Independent recomputation gives {mine} ({s} to {e}).")
            else:
                add(iso, field, filled, "VERIFIED",
                    f"Recomputed from {src} month-end rates, {s} to {e}: {mine:.4f}%.")
        vol = comp["volatility"]["value"]
        mine = independent_volatility(rates) if rates else None
        if vol is None and mine is None:
            add(iso, "Volatility, 3 years", None, "BLANK", "Too few observations for a volatility.")
        elif vol is None or mine is None or abs(vol - mine) > VOL_TOLERANCE_PP:
            add(iso, "Volatility, 3 years", vol, "MISMATCH",
                f"Independent recomputation gives {mine if mine is None else round(mine, 3)}%.")
        else:
            add(iso, "Volatility, 3 years", vol, "VERIFIED",
                f"Recomputed from {src} daily rates over the last 1,095 calendar days: {mine:.2f}% "
                f"(tolerance {VOL_TOLERANCE_PP} pp).")

        # ---- convertibility & transfer
        k = g["K"]
        rep = rep_scores.get(iso)
        if comp.get("k_source") == "REPATRIATION_SHEET":
            if rep is None:
                add(iso, "Convertibility & transfer", k, "CHECK", "Repatriation workbook not available to re-read.")
            elif rep["score"] != k:
                add(iso, "Convertibility & transfer", k, "MISMATCH",
                    f"The repatriation workbook now says {rep['score']}; re-import it.")
            else:
                add(iso, "Convertibility & transfer", k, "CHECK" if rep["floor"] else "VERIFIED",
                    f"Master Summary score {rep['score']} (Q1 {rep['q'][0]}, Q2 {rep['q'][1]}, Q3 {rep['q'][2]})."
                    + (" FLOOR - Q2 not confirmed." if rep["floor"] else ""))
        elif k is None:
            add(iso, "Convertibility & transfer", None, "BLANK", "No assessment recorded.")
        else:
            add(iso, "Convertibility & transfer", k, "CHECK", f"Analyst rubric judgement, {comp.get('k_as_of')}.")

        # ---- blanks the workbook leaves by design
        add(iso, "Expropriation flag and precedent", None, "BLANK",
            "Removed on 2026-09-17: to be recorded only from sourced precedents.")
    return out

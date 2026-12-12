"""The six WGI governance dimensions for one market, with how solid each is.

[user, 2026-12-12: the register scored three of the World Bank's six WGI
dimensions; the other three - Voice and Accountability, Government
Effectiveness, Control of Corruption - are now ingested and SHOWN, not
scored: adding them to the composite would move every market and waits for
the configuration panel.]

Each dimension comes with what the World Bank publishes about its own
uncertainty, because the WGI 2026 methodology paper (section 4) is explicit
that a score is a point inside a 90% confidence interval:

  * the interval itself (GOV_WGI_xx.SC_LB / SC_UB, seeded as <DIM>_WGI_LB/_UB);
  * the number of sources behind the estimate (GOV_WGI_xx.SR, <DIM>_WGI_SOURCES);
  * whether the change since the previous year is SIGNIFICANT by the World
    Bank's own definition - the new interval entirely above the old one
    (improved) or entirely below it (declined). Anything else is "within the
    margin of error", however large the point move looks.

Pure apart from `wgi_rows`, which reads. The page is a thin layer over this.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from backend.changelog import has_value

# The World Bank's own order: how governments are selected (VA, PV), their
# capacity (GE, RQ), respect for institutions (RL, CC). A fact about the
# source, not about the register - read from each mapping's series id.
WGI_ORDER = ("VA", "PV", "GE", "RQ", "RL", "CC")
DETAIL_SUFFIXES = ("_LB", "_UB", "_SOURCES")


def wgi_rows(conn, iso: str) -> List[Dict[str, Any]]:
    """Every WGI value the register holds for one market, every year."""
    cur = conn.execute("""
        SELECT sim.indicator_code AS code, sim.source_indicator_code AS series,
               idef.name, idef.category, qo.value, qo.as_of_date
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim ON sim.id = qo.source_indicator_mapping_id
        JOIN indicator_definitions idef ON idef.code = sim.indicator_code
        WHERE sim.source_code = 'WORLD_BANK_WGI' AND qo.country_code = ?
        ORDER BY qo.as_of_date;""", (iso,))
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def significance(current: Dict[str, Any], previous: Optional[Dict[str, Any]]) -> Optional[str]:
    """'improved' | 'declined' | 'within margin' | None (nothing to compare).

    The WGI paper's test, applied year on year: a change is significant only
    when the two 90% intervals do not overlap.
    """
    if not previous:
        return None
    lb, ub = current.get("lb"), current.get("ub")
    plb, pub = previous.get("lb"), previous.get("ub")
    if None in (lb, ub, plb, pub):
        return None
    if lb > pub:
        return "improved"
    if ub < plb:
        return "declined"
    return "within margin"


def _num(v: Any) -> Optional[float]:
    return float(v) if has_value(v) else None


def dimensions(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One record per dimension the market has a score for, in the World Bank's order.

    {code, name, letter, year, score, lb, ub, sources, previous:{year, score, lb, ub},
     change, significance}
    """
    rows = list(rows)
    dims = {r["code"]: r for r in rows
            if r.get("category") != "WGI detail" and r["code"].endswith("_WGI")}
    by_code_year: Dict[str, Dict[str, float]] = {}
    for r in rows:
        by_code_year.setdefault(r["code"], {})[str(r["as_of_date"])[:4]] = _num(r["value"])

    out: List[Dict[str, Any]] = []
    for code, r in dims.items():
        letter = (r.get("series") or "").replace("GOV_WGI_", "").split(".")[0]
        scores = {y: v for y, v in by_code_year.get(code, {}).items() if v is not None}
        if not scores:
            continue
        years = sorted(scores)

        def at(year: Optional[str]) -> Optional[Dict[str, Any]]:
            if year is None:
                return None
            return {"year": int(year), "score": scores.get(year),
                    "lb": by_code_year.get(code + "_LB", {}).get(year),
                    "ub": by_code_year.get(code + "_UB", {}).get(year)}

        now = at(years[-1])
        before = at(years[-2]) if len(years) > 1 else None
        sources = by_code_year.get(code + "_SOURCES", {}).get(years[-1])
        out.append({
            "code": code,
            "name": r["name"].split(" - WGI")[0],
            "letter": letter,
            "year": now["year"], "score": now["score"],
            "lb": now["lb"], "ub": now["ub"],
            "sources": int(sources) if sources is not None else None,
            "previous": before,
            "change": (now["score"] - before["score"]) if before else None,
            "significance": significance(now, before),
        })
    order = {k: i for i, k in enumerate(WGI_ORDER)}
    out.sort(key=lambda d: (order.get(d["letter"], len(order)), d["name"]))
    return out

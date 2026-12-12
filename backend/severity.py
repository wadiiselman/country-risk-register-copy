"""How serious is a change? Critical, Material or Minor. Pure.

[user, 2026-12-12: "divide them into small changes (not dangerous) and huge
dangerous changes ... a scientific way ... the best practices in risk
management"; decisions: three tiers; a composite move of 0.3 or more is
Critical; "twice the normal move" makes an indicator change Material.]

Two separate questions, as a risk matrix crosses impact with likelihood:

  MATERIALITY - does it matter? Does it change a decision (the composite's
  band, the appetite tier, a dimension score) or cross a threshold the
  literature recognises (a currency crash, reserves under three months of
  imports, a sovereign into distress)?

  SIGNIFICANCE - is it real? Is the move bigger than the indicator's own normal
  variation, or outside the World Bank's margin of error?

CRITICAL  escalate now: the composite's band or the appetite tier changes; the
          composite moves by SEVERITY_COMPOSITE_CRITICAL or more as displayed;
          a currency crash (Frankel & Rose: >= 25% depreciation over twelve
          months AND >= 10 points faster than the twelve months before); a
          measured indicator crosses its critical level (reserve cover, 3
          months - the IMF's rule of thumb) with an unusual move; a rating
          action of two or more notches, or into or out of distress (CCC+ /
          Caa1 and below) or default; a valid expropriation flag set.
MATERIAL  review this cycle: a dimension score moves; an indicator moves more
          than SEVERITY_ROBUST_Z_MATERIAL times its typical move (robust z,
          from the median absolute deviation of its own past moves over the
          same window); a WGI change outside the World Bank's 90% intervals; a
          one-notch rating action; a critical level crossed by a move that is
          itself within normal variation - a breach is never filed as Minor.
MINOR     for information: the indicator passed its alert threshold, but the
          move is within its normal range or margin of error and no score
          changed.

Every threshold is passed in (seed: methodology_parameters, signal_rules).
"""
from __future__ import annotations

import bisect
import datetime
import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.changelog import has_value

CRITICAL, MATERIAL, MINOR = "CRITICAL", "MATERIAL", "MINOR"
ORDER = {CRITICAL: 0, MATERIAL: 1, MINOR: 2}
DETERIORATION, IMPROVEMENT, MIXED = "deterioration", "improvement", "mixed"

# 1 / Phi^-1(0.75): scales a median absolute deviation to a standard deviation
# for normally distributed data, so "2" means what it means for a z-score.
MAD_TO_SD = 1.4826

DIMENSIONS = (("I", "i_score", "Sovereign"), ("J", "j_score", "External & currency"),
              ("K", "k_score", "Convertibility & transfer"), ("L", "l_score", "Regulatory"))

# Snapshot inputs, in reading order: (column, label, direction). UP_GOOD: a
# rise is an improvement. None: no direction (a label or a source name).
INPUTS = (
    ("rating", "Weakest current rating", None),
    ("rating_score", "Rating band score", "UP_GOOD"),
    ("political_stability", "Political stability (WGI)", "UP_GOOD"),
    ("reserves_months", "Reserve cover, months", "UP_GOOD"),
    ("reserves_score", "Reserve cover score", "UP_GOOD"),
    ("reserves_source", "Reserve cover source", None),
    ("depreciation_3m", "Worst 3-month depreciation, %", "UP_BAD"),
    ("depreciation_36m", "36-month depreciation, %", "UP_BAD"),
    ("currency_score", "Currency score", "UP_GOOD"),
    ("regulatory_quality", "Regulatory quality (WGI)", "UP_GOOD"),
    ("rule_of_law", "Rule of law (WGI)", "UP_GOOD"),
    ("expropriation_flag", "Expropriation flag", "UP_BAD"),
)


def _num(v: Any) -> Optional[float]:
    if not has_value(v):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _day(v: Any) -> datetime.date:
    return datetime.date.fromisoformat(str(v)[:10])


# ------------------------------------------------------------ significance
def past_changes(points: Sequence[Tuple[Any, Any]], window_days: int,
                 tolerance_days: int, measure: str) -> List[float]:
    """Every past move over the same window, for the indicator's own history.

    For each observation, the one nearest to `window_days` before it, if
    within the tolerance - the same comparison a signal makes, run across the
    whole series. The last observation is excluded: its move is the one being
    judged.
    """
    pts = [(_day(d), _num(v)) for d, v in points if _num(v) is not None]
    pts.sort()
    if len(pts) < 3:
        return []
    ords = [d.toordinal() for d, _ in pts]
    out: List[float] = []
    for i in range(1, len(pts) - 1):
        target = ords[i] - window_days
        j = bisect.bisect_left(ords, target, 0, i)
        best = None
        for k in (j - 1, j):
            if 0 <= k < i:
                gap = abs(ords[k] - target)
                if best is None or gap < best[0]:
                    best = (gap, k)
        if best is None or best[0] > tolerance_days:
            continue
        prev, now = pts[best[1]][1], pts[i][1]
        if measure == "PCT":
            if prev == 0:
                continue
            out.append((now - prev) / abs(prev) * 100.0)
        else:
            out.append(now - prev)
    return out


def robust_z(change: Optional[float], history: Sequence[float],
             min_history: int) -> Optional[float]:
    """How many typical moves `change` is, or None when that cannot be said.

    Typical = MAD_TO_SD x the median absolute deviation of past moves - a
    standard deviation that a few past crises cannot inflate. None with too
    little history, or where the past moves have no spread at all (a pegged
    rate that never moved: any move is "infinitely" unusual, which is a
    statement about the peg, left to the currency-crash test).
    """
    if change is None or len(history) < min_history:
        return None
    centre = statistics.median(history)
    mad = statistics.median(abs(x - centre) for x in history)
    if mad == 0:
        return None
    return (change - centre) / (MAD_TO_SD * mad)


def crossed(level: Optional[float], before: Optional[float],
            after: Optional[float]) -> Optional[str]:
    """'below' / 'above' when the move crossed `level`, else None.

    At or above the level counts as above - the same lower-inclusive rule
    every band table here uses.
    """
    if level is None or before is None or after is None:
        return None
    if before >= level > after:
        return "below"
    if before < level <= after:
        return "above"
    return None


# ------------------------------------------------------------ indicators
def indicator_tier(signal: Dict[str, Any], rule: Dict[str, Any],
                   history: Sequence[float], params: Dict[str, float],
                   wgi_significance: Optional[str] = None,
                   ) -> Tuple[str, List[str], Optional[float]]:
    """(tier, reasons, z) for one indicator signal from backend/signals.py."""
    reasons: List[str] = []
    z = None
    significant = False
    if rule.get("significance_test") == "WGI_INTERVAL":
        if wgi_significance in ("improved", "declined"):
            significant = True
            reasons.append("outside the World Bank's 90% margin of error")
        else:
            reasons.append("within the World Bank's margin of error")
    else:
        z = robust_z(signal.get("change"), history,
                     int(params.get("SEVERITY_MIN_HISTORY", 8)))
        if z is None:
            reasons.append("not enough history to say whether the move is unusual")
        elif abs(z) >= params.get("SEVERITY_ROBUST_Z_MATERIAL", 2):
            significant = True
            reasons.append(f"{abs(z):.1f} times its typical move over the same window")
        else:
            reasons.append(f"within its normal range ({abs(z):.1f} times its typical move)")

    tier = MATERIAL if significant else MINOR
    level = _num(rule.get("critical_level"))
    way = crossed(level, _num(signal.get("previous")), _num(signal.get("latest")))
    if way and rule.get("role") == "scored":
        reasons.insert(0, f"crossed {level:g} ({way})")
        # A recognised threshold breached is never filed as Minor; it is
        # Critical when the move is also unusual.
        tier = CRITICAL if significant else MATERIAL
    elif way:
        # [2026-12-12, user] A level crossed by a figure the register does not
        # score is noted, not escalated: the scored figure decides.
        reasons.insert(0, f"crossed {level:g} ({way}) on an unscored source - "
                          f"noted, not escalated")
    return tier, reasons, z


def group_by_concept(signals: List[Dict[str, Any]],
                     concept_of: Dict[str, Optional[str]]) -> List[Dict[str, Any]]:
    """One alert per concept per market: the scored figure leads, the others
    ride along as `also` [2026-12-12, user].

    Reserve cover published by Oxford, FRED and the World Bank is one idea;
    three alerts for one move was noise. The lead is the SCORED member if one
    is alerting, else the most serious. The group's tier is the lead's when the
    lead is scored - the scored figure decides - else the most serious member's.
    `concept_of` maps an indicator code to its concept (NULL: its own).
    """
    groups: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    for sig in signals:
        # Without a seeded concept an alert groups with nothing but itself -
        # per SOURCE, so two agencies' rating actions (one code, "SOVEREIGN_
        # RATING_ACTION") stay two events, as they are.
        key = (concept_of.get(sig.get("indicator_code"))
               or f"{sig.get('indicator_code')}|{sig.get('source') or ''}")
        if key not in groups:
            order.append(key)
        groups.setdefault(key, []).append(sig)
    out: List[Dict[str, Any]] = []
    for key in order:
        members = groups[key]
        if len(members) == 1:
            out.append(members[0])
            continue
        rank = lambda s_: (s_.get("role") != "scored", ORDER.get(s_.get("severity"), 9),
                           -abs(s_.get("change") or 0))
        members = sorted(members, key=rank)
        lead = dict(members[0])
        if lead.get("role") != "scored":
            lead["severity"] = min((m.get("severity") for m in members),
                                   key=lambda t: ORDER.get(t, 9))
        lead["also"] = [{"name": m.get("name"), "headline": m.get("headline"),
                         "severity": m.get("severity"), "verdict": m.get("verdict"),
                         "source": m.get("source")} for m in members[1:]]
        out.append(lead)
    return out


def rating_tier(before_notch: Optional[int], after_notch: Optional[int],
                params: Dict[str, float],
                one_action: bool = True) -> Tuple[Optional[str], List[str]]:
    """(tier, reasons) for a rating move, notches on sovereign_rating_scale.

    `one_action=False` where the move is in the WEAKEST CURRENT rating rather
    than one agency's action - the weakest can switch agency when an older
    rating leaves the selection window, and calling that "one action" would
    describe something no agency did.
    """
    if before_notch is None or after_notch is None or before_notch == after_notch:
        return None, []
    jump = abs(after_notch - before_notch)
    distress = int(params.get("RATING_DISTRESS_NOTCH", 6))
    reasons = []
    if jump >= params.get("RATING_CRITICAL_NOTCHES", 2):
        reasons.append(f"{jump} notches in one action" if one_action
                       else f"{jump} notches")
    if (before_notch > distress) != (after_notch > distress):
        reasons.append("into distress (CCC+ / Caa1 or below)" if after_notch <= distress
                       else "out of distress (above CCC+ / Caa1)")
    if after_notch <= 1:
        reasons.append("default")
    if reasons:
        return CRITICAL, reasons
    return MATERIAL, ["one notch"]


def currency_crash(month_ends: Sequence[Tuple[Any, Any]],
                   params: Dict[str, float]) -> Optional[Dict[str, Any]]:
    """Frankel & Rose's currency crash on month-end USD rates (local per USD).

    Depreciation here is the RISE in the rate over twelve months, as in the
    definition: 100 -> 125 is 25%. None when there are not 25 month-ends or
    the test is not met.
    """
    pts = [(_day(d), _num(v)) for d, v in month_ends if _num(v)]
    pts.sort()
    if len(pts) < 25:
        return None
    now, year_ago, two_years_ago = pts[-1], pts[-13], pts[-25]
    this_year = (now[1] / year_ago[1] - 1) * 100
    last_year = (year_ago[1] / two_years_ago[1] - 1) * 100
    if (this_year >= params.get("CURRENCY_CRASH_PCT", 25)
            and this_year - last_year >= params.get("CURRENCY_CRASH_ACCELERATION_PP", 10)):
        return {"depreciation_pct": this_year, "previous_pct": last_year,
                "from": year_ago[0].isoformat(), "to": now[0].isoformat()}
    return None


# ------------------------------------------------------------ scores
def _round1(v: Any) -> Optional[float]:
    n = _num(v)
    return None if n is None else round(n + 1e-9, 1)


def _same(a: Any, b: Any) -> bool:
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-9
    va = a if has_value(a) else None
    vb = b if has_value(b) else None
    return va == vb


def compare_snapshots(before: Dict[str, Dict[str, Any]],
                      after: Dict[str, Dict[str, Any]],
                      params: Dict[str, float],
                      notch_of: Optional[Dict[str, int]] = None,
                      actions: Optional[Dict[str, List[Dict[str, Any]]]] = None,
                      ) -> List[Dict[str, Any]]:
    """Every market whose scores or scored inputs changed, worst first.

    `before` / `after` are {iso: snapshot row}. `notch_of` maps a rating to its
    notch. `actions` ({iso: [{agency, before, after, date}]}, from
    score_snapshots.rating_actions) are the agencies whose OWN rating changed
    between the two calculations - the only thing a rating is graded on.

    [2026-12-12, user: "are these correct"] The WEAKEST CURRENT rating can
    change with no agency acting at all: SPEC section 3 scores only actions
    from the last 90 days when there are any, so ratings age in and out of the
    selection. Graded as a rating move, that read Tunisia "into distress" on a
    Moody's Caa1 unchanged since February 2025, and Cameroon "out of distress"
    on the day Fitch DOWNGRADED it. Such a switch is reported as what it is
    and graded only through the scores it moves. A market whose two rows were produced by
    DIFFERENT configurations is returned with attribution 'configuration' and
    no tier: a reweighting moves scores without anything happening in the
    country, and must never read as a deterioration or an improvement.
    """
    out: List[Dict[str, Any]] = []
    threshold = float(params.get("SEVERITY_COMPOSITE_CRITICAL", 0.3))
    reserves_level = params.get("RESERVES_CRITICAL_MONTHS", 3)
    for iso, a in after.items():
        b = before.get(iso)
        if b is None:
            continue
        cb, ca = _round1(b.get("composite")), _round1(a.get("composite"))
        delta = None if cb is None or ca is None else round(ca - cb, 1)
        dims = []
        for letter, key, name in DIMENSIONS:
            if not _same(b.get(key), a.get(key)):
                dims.append({"letter": letter, "name": name,
                             "before": _num(b.get(key)), "after": _num(a.get(key))})
        inputs = []
        for key, label, direction in INPUTS:
            if not _same(b.get(key), a.get(key)):
                inputs.append({"key": key, "label": label, "direction": direction,
                               "before": b.get(key) if has_value(b.get(key)) else None,
                               "after": a.get(key) if has_value(a.get(key)) else None})
        band_b, band_a = b.get("band"), a.get("band")
        tier_b, tier_a = b.get("appetite_tier"), a.get("appetite_tier")
        band_moved = has_value(band_b) and has_value(band_a) and band_b != band_a
        tier_moved = has_value(tier_b) and has_value(tier_a) and tier_b != tier_a
        if not (dims or inputs or band_moved or tier_moved or not _same(cb, ca)):
            continue

        change = {"iso": iso, "composite_before": cb, "composite_after": ca,
                  "delta": delta, "band_before": band_b, "band_after": band_a,
                  "tier_before": tier_b, "tier_after": tier_a,
                  "dimensions": dims, "inputs": inputs, "reasons": [],
                  "attribution": "data"}
        if (b.get("configuration") or "") != (a.get("configuration") or ""):
            change.update(attribution="configuration", severity=None, direction=None,
                          reasons=["scoring configuration changed between the two "
                                   "calculations - a method effect, not a change in "
                                   "the country"])
            out.append(change)
            continue

        reasons: List[str] = []
        critical = material = False
        if band_moved:
            critical = True
            reasons.append(f"composite band {band_b} → {band_a}")
        if tier_moved:
            critical = True
            reasons.append(f"appetite tier {tier_b} → {tier_a}")
        if delta is not None and abs(delta) >= threshold - 1e-9:
            critical = True
            reasons.append(f"composite {cb:.1f} → {ca:.1f} ({delta:+.1f})")
        elif delta:
            reasons.append(f"composite {cb:.1f} → {ca:.1f} ({delta:+.1f})")
        if (cb is None) != (ca is None):
            material = True
            reasons.append("composite now available" if ca is not None
                           else "composite can no longer be computed")
        way = crossed(reserves_level, _num(b.get("reserves_months")),
                      _num(a.get("reserves_months")))
        if way:
            critical = True
            reasons.append(f"reserve cover crossed {reserves_level:g} months ({way}) "
                           f"- the IMF's rule of thumb")
        if (_num(a.get("expropriation_flag")) == 1 and a.get("flag_validity") == "VALID"
                and not (_num(b.get("expropriation_flag")) == 1
                         and b.get("flag_validity") == "VALID")):
            critical = True
            reasons.append("a valid expropriation flag was set")
        notches = notch_of or {}
        for act in (actions or {}).get(iso, []):
            r_tier, r_reasons = rating_tier(notches.get(act["before"]),
                                            notches.get(act["after"]), params)
            if r_tier == CRITICAL:
                critical = True
            elif r_tier == MATERIAL:
                material = True
            if r_tier:
                up = notches.get(act["after"], 0) > notches.get(act["before"], 0)
                reasons.append(f"{act['agency']} {'upgrade' if up else 'downgrade'} "
                               f"{act['before']} → {act['after']} ({act['date']}): "
                               + ", ".join(r_reasons))
        if not _same(b.get("rating"), a.get("rating")) and not (actions or {}).get(iso):
            reasons.append(f"rating used for scoring {b.get('rating')} → {a.get('rating')} "
                           f"- no agency changed its rating; the selection rule now "
                           f"counts a different agency")
        if dims:
            material = True
            reasons.extend(f"{d['name']} {d['before']:g} → {d['after']:g}"
                           if d["before"] is not None and d["after"] is not None
                           else f"{d['name']} {d['before']} → {d['after']}"
                           for d in dims)

        change["severity"] = CRITICAL if critical else (MATERIAL if material else MINOR)
        change["reasons"] = reasons or ["inputs moved without changing any score"]
        # Net notches the agencies moved, so a row graded on an upgrade is not
        # coloured by a minor input moving the other way.
        net_notches = sum((notches.get(a["after"], 0) - notches.get(a["before"], 0))
                          for a in (actions or {}).get(iso, []))
        change["direction"] = _direction(delta, dims, inputs, net_notches)
        out.append(change)

    out.sort(key=lambda c: (c["attribution"] != "data",
                            ORDER.get(c["severity"], 9),
                            c.get("direction") != DETERIORATION,
                            -(abs(c["delta"]) if c["delta"] is not None else 0),
                            c["iso"]))
    return out


def _direction(delta: Optional[float], dims: List[Dict[str, Any]],
               inputs: List[Dict[str, Any]], net_notches: int = 0) -> str:
    """Composite first, then dimensions, then agency actions, then inputs."""
    if delta:
        return IMPROVEMENT if delta > 0 else DETERIORATION
    net = sum((d["after"] or 0) - (d["before"] or 0) for d in dims
              if d["before"] is not None and d["after"] is not None)
    if net:
        return IMPROVEMENT if net > 0 else DETERIORATION
    if net_notches:
        return IMPROVEMENT if net_notches > 0 else DETERIORATION
    votes = 0
    for i in inputs:
        bn, an = _num(i["before"]), _num(i["after"])
        if i["direction"] and bn is not None and an is not None and an != bn:
            up = an > bn
            votes += 1 if (up == (i["direction"] == "UP_GOOD")) else -1
    if votes:
        return IMPROVEMENT if votes > 0 else DETERIORATION
    return MIXED


def summary(changes: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """{tier: count, ...} over data changes, plus how many were method effects."""
    out = {CRITICAL: 0, MATERIAL: 0, MINOR: 0, "configuration": 0}
    for c in changes:
        if c["attribution"] == "configuration":
            out["configuration"] += 1
        else:
            out[c["severity"]] += 1
    return out


POOLED_CONCEPTS = ("RESERVE_COVER",)


def group_pooled(items: List[Tuple[str, Dict[str, Any]]],
                 pool_of: Dict[str, Optional[str]],
                 concept_of: Dict[str, Optional[str]],
                 ) -> List[Tuple[Any, Dict[str, Any]]]:
    """One alert per currency union for pooled reserves [2026-12-12, user].

    BCEAO and BEAC members hold their reserves in common, so a national
    reserve-cover figure is an estimate of a share of one pool - and when the
    pool moves, every member's figure moves with it. Oxford's 2025 cover
    roughly doubled for every WAEMU member at once: one event, which the page
    showed as five. Where two or more members of a pool raise a reserve-cover
    alert, they become ONE row, keyed by the tuple of members; the most serious
    member's tier stands, and every member's own move is listed.
    """
    pooled: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    rest: List[Tuple[Any, Dict[str, Any]]] = []
    for iso, sig in items:
        pool = pool_of.get(iso)
        concept = concept_of.get(sig.get("indicator_code"))
        if pool and concept in POOLED_CONCEPTS:
            pooled.setdefault(pool, []).append((iso, sig))
        else:
            rest.append((iso, sig))
    for pool, members in pooled.items():
        if len(members) == 1:
            rest.append(members[0])
            continue
        members.sort(key=lambda m: (ORDER.get(m[1].get("severity"), 9), m[0]))
        lead = dict(members[0][1])
        reds = sum(1 for _, s_ in members if s_.get("verdict") == "RED")
        lead.update(
            severity=members[0][1].get("severity"),
            verdict="RED" if reds * 2 > len(members) else "GREEN",
            pool=pool, members=[iso for iso, _ in members],
            member_moves=[(iso, s_.get("headline"), s_.get("severity")) for iso, s_ in members],
            severity_reasons=[f"{len(members)} members of one reserve pool ({pool}) moved "
                              f"together - one union-level change, shown once"]
            + list(members[0][1].get("severity_reasons") or []))
        rest.append((tuple(iso for iso, _ in members), lead))
    return rest

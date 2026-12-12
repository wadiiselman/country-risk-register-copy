"""How each indicator is produced, one indicator at a time.

The register used to explain a method beside the figure it produced, which meant
the explanations were scattered and only the reserves one was ever complete.
This is the single place a reader can ask "how is this number made?" and get the
answer for one indicator without reading the other six.

NO NUMBER IS TYPED HERE. Every band table, window, cap and factor arrives through
`context` and is rendered from seed data or from the constant the code itself
uses, so editing db/seed.sql changes this text at the same moment it changes the
score. Counts of markets are not stated at all - they go stale on the next
ingestion run, and nobody re-reads an explanation to check
(backend/tests/test_ui_text_does_not_go_stale.py).
"""
from __future__ import annotations

from typing import Dict, List

__all__ = ["SECTIONS", "render", "section_names"]

SECTIONS: Dict[str, str] = {
    "Sovereign rating": """
**What it is.** The sovereign's ability and willingness to pay, taken from the agencies
themselves rather than from any model of ours.

**Selection, in order.** A rating counts as *current* when an agency has acted within
{rating_months}.

1. **The weakest current rating** of the three agencies. Weakest, not average: one agency
   saying CCC is the fact that matters, and averaging it away is how a register flatters a
   market.
2. **Otherwise the IMF's LIC-DSA** risk of external debt distress ({dsa_bands}). It is a
   different instrument answering the same question for markets no agency rates.
3. **Otherwise nothing** - the dimension rests on political stability alone, and the register
   records the gap rather than inventing a substitute.

An analyst rating dated on or after what stands replaces it.

**Sources.** S&P, Moody's and Fitch as published, collected through TradingEconomics (S&P) and
Wikipedia's dated, cited list of credit ratings (all three; CC BY-SA 4.0), and until December
2026 TheGlobalEconomy, whose ratings stay on the record with their dates. The agencies' own
portals are not scraped, so a rating is only as current as those sources are. Wikipedia can be
edited by anyone: a rating with no date or off the agency's scale is refused, and one that
would move a market further than a single action usually does is held for an analyst to
confirm rather than scored. Oxford's CREDR and EPRE are **shown and never scored**: CREDR averages
the three agencies where this methodology takes the weakest, and EPRE is Oxford's own risk
product rather than a rating - it reads a sovereign in selective default as comfortably
speculative-grade.

**Bands**

{rating_bands}

**Where it stands on less than usual.** A market scored on the DSA, or on political stability
alone, appears under *Needs attention* on the register - the score stands, but not on an
agency's judgement of that sovereign.
""",

    "Reserve cover": """
**What it is.** How many months of imports the country's foreign-exchange reserves would
cover.

**Resolved, not picked.** The sources publish a cover ratio on different bases - foreign
exchange over goods imports, total reserves including gold over goods and services - and they
disagree, often by a whole band. The register therefore resolves in a fixed order rather than
taking whichever number is newest:

1. **Oxford** (`RES$M`, FX reserves over **goods** imports), if its latest *measured* figure is
   no older than {reserves_gate}. This is the basis the scoring bands were calibrated on.
2. Otherwise the **newest fresh fallback** - FRED (goods *and* services), the calculated figure,
   or the World Bank WDI (total reserves including gold and SDRs over goods and services) -
   marked as a different basis, for review.
3. Otherwise the **newest out-of-date figure**, flagged as a last resort and marked indicative.
4. Otherwise **nothing**, and the market waits for an analyst entry. Missing stays missing: a
   market with no figure shows no score, because "no data" is not "low cover".

An analyst entry competes on its as-of date like any source.

**The calculated figure.** Where reserves and imports are reported but no ratio is published:

> months of cover = reported reserves / (reported monthly goods imports)

Each side is converted to US dollars at read time - the reserves at the rate on their own date,
the imports at the average rate over their period, a quarterly figure divided by three - because
the sources publish in local units. A calculation more than {implausible_factor} times away from
*every* published ratio is shown as implausible rather than as a finding: on audit those were
unit errors at the source, not discoveries.

**A pooled market is shown, with its caveat.** A member of the CFA-franc unions has no national
reserve position; the figure a source publishes for it is an estimate, and it is labelled as one
beside the number rather than withheld.

**Projections are never used.** Oxford ships forecasts in the same series as measurements, and a
projection sitting beside measured figures reads as fact.

**Bands**

{reserves_bands}
""",

    "Currency": """
**What it is.** Two measures of the same risk - how much of its value the currency has lost
against the US dollar, recently and over the longer window - plus volatility as context.

**Worst rolling depreciation.** For every {dep_window}-month window ending within the last
{dep_lookback}, counting complete months only:

> depreciation % = (1 - rate at the start / rate at the end) x 100

That is the share of value **lost**, which is what "depreciated 20%" ordinarily means. The
alternative - the rise in the rate - reads larger for big moves and has no ceiling: a rate going
from 100 to 125 local units per dollar is a 25% rise in the rate but a 20% loss of value, and
that difference alone moves markets across a band.

**Cumulative depreciation.** The same arithmetic once, from the month-end {dep36_months} back to
the latest complete month-end.

**Three rules that keep both honest.** Month-**end** rates, never a monthly average, which would
smooth away the moves this exists to catch. **Complete months only.** And a window whose start or
end month has no rate is **skipped, never bridged** - a gap in a source is not a move in a
currency.

**One source, whole.** Frankfurter's daily series where it has the currency, otherwise the IMF's
monthly official rate - never spliced, because two publishers quote slightly different levels and
a splice manufactures a move at every join.

**A rate that does not move still produces a volatility figure.** Frankfurter serves a USD pair
by dividing two euro legs, and the legs are not quoted at the same moment, so a currency holding a
fixed parity still shows a fraction of a percent of daily noise. Annualised, that arithmetic reads
as risk. Where a series never leaves a narrow band across the whole window, the currency section
says so beside the figure and widens the chart's axis, rather than letting the shape of the line
suggest movement that did not happen.

**A redenomination is not a currency move.** Everything before a month-on-month step of
{unit_break_factor}x or more is dropped as a different unit of account. Zimbabwe's ZiG replaced
the ZWL at roughly one to several thousand: measured straight through, the cumulative figure reads
as an enormous *appreciation* and lands in the best band off a relabelling.

**Volatility** is the annualised standard deviation of log returns over {vol_years}. It is
**shown, not scored**, so the section never displays two competing scores. Annualisation is
*counted from the series*, never assumed: some central banks publish every calendar day and others
only on trading days, and both are called "daily". Using the trading-day constant on a
calendar-day series understates volatility by a plausible-looking margin.

**The limb that scores** is the rounded-down average of the two depreciation scores, or whichever
one can be measured when the other cannot.

**Bands, worst rolling depreciation**

{dep3_bands}

**Bands, cumulative depreciation**

{dep36_bands}
""",

    "Governance": """
**What it is.** Three of the World Bank's Worldwide Governance Indicators: political stability
and absence of violence, which feeds the sovereign dimension, and regulatory quality and rule of
law, which together make the regulatory dimension.

**The absolute score, not the percentile.** The 0-100 score the World Bank has published since
its 2025 revision, ingested exactly as published and never rescaled. The percentile ranks were
retired by the World Bank; a percentile rebuilt from the estimates was compared and removed,
because a percentile answers "how does this market compare with every other?" where these bands
answer "how well governed is it?". On the absolute scale the lowest band is empty by construction
- no economy in the world scores that low - which is the scale's shape, not a coverage problem.

**One band table, used three times**, so there is one set of governance thresholds rather than
three that could drift apart.

**Bands**

{wgi_bands}
""",

    "Convertibility & transfer": """
**What it is.** Whether an investor can convert local currency and move proceeds out - the one
dimension no source publishes as a number.

**Where the score comes from.** The repatriation risk assessment: three questions answered per
market from the evidence, summed, and converted by the assessment's own band table.

- **Q1 Legal and regulatory framework** - current, formally enacted rules only. 0 low concern,
  1 meaningful conditions (approval, registration, documentation, tiering), 2 high (capital
  controls, surrender requirements, sectoral transfer bans).
- **Q2 Practical accessibility** - what actually happens, corroborated by two independent sources
  or one authoritative source describing a systemic pattern. 0 low, 1 medium, 2 high.
- **Q3 Recent direction** - the most recent period only. 0 improving, 1 stable, 2 deteriorating.
  It scores the *direction*, never the existence of a restriction already counted in Q1 or Q2.

The raw total (0 best) converts to the register's 1-5 scale, where 5 is lowest risk.

**Evidence.** IMF Article IV staff reports first - their exchange-arrangements section states
whether a country maintains restrictions under Article VIII - then central-bank and
exchange-authority texts, and corroborating legal and financial press. Each market's own sources,
with their dates, are listed on its profile.

**A floor is not a finding.** Where practice could not be confirmed, the raw total is a **floor**
and the score the best case consistent with the evidence. Those markets are flagged rather than
presented as measured: thin evidence is not the same as low risk.

**A later analyst judgement wins.** A rubric judgement dated on or after the assessment replaces
it, and both stay in Old Edits.
""",

    "Expropriation": """
**What it is.** A flag, not a dimension - and a ceiling on the composite rather than an average
into it.

**When it is Y.** Where, within the last {exprop_years}, the state has nationalised or
confiscated foreign-held assets, imposed forced local ownership, revoked a licence to transfer
value to the state, or unilaterally renegotiated contracts in a way that destroyed the investment
case - or where such a programme is active.

**A flag with no precedent is not valid.** Each precedent records the event, its date, the sector
and the source. A Y standing on nothing stays visible and labelled, and does **not** cap the
composite: the assertion is kept, its consequence withheld until the evidence exists. A voided
event is not a precedent.

**The cap.** A valid flag holds the composite at {cap} however good the four dimensions are.

**Sources.** IMF Article IV staff reports and the ICSID case database. UNCTAD's Investment Dispute
Settlement Navigator, which the framework names, refuses automated readers, so its entries are
looked up by hand. **A claim is not a finding**: an arbitration alleging expropriation is context,
never a precedent, until an award finds one. Where a precedent rests on the firm's own register
rather than a published report, the row says so and reads UNVERIFIED.
""",

    "Composite, trend and appetite tier": """
**The composite.** The four dimensions, equally weighted:

> Sovereign = floor(mean(rating band, political stability))
> External and currency = floor(mean(reserve cover, currency))
> Convertibility and transfer = the repatriation assessment
> Regulatory = floor(mean(regulatory quality, rule of law))
> **Composite = min( round(mean of the four, 1), {cap} where a valid expropriation flag stands )**

Rounding down inside a dimension and half-up at the composite is the framework's own arithmetic.
**Missing stays missing**: a market lacking any dimension has no composite at all, and the
register names which one - averaging what is present would quietly reward an absent input, which
is exactly what a spreadsheet does when it treats a blank as a zero.

**Bands**

{composite_bands}

**Trend.** Three markers, each comparing today with a year earlier: the rating band and outlook,
the resolved reserve cover, and the worst rolling depreciation. Two improving and none
deteriorating reads Improving, two deteriorating and none improving reads Deteriorating, anything
else Stable. A marker that cannot be computed leaves the trend blank rather than guessing, and a
recorded named event - a coup, a new exchange control, sanctions lifted - overrides the computed
answer.

Reserve cover is compared with **the same source's figure one year before its own date**, never by
calendar lookup: Oxford repeats an annual figure across every month, so a calendar comparison
compared each market with itself and reported Stable by construction.

**Appetite tier** - the process consequence, from the composite and the trend:

{tier_table}
""",
}


def render(section: str, context: Dict[str, str]) -> str:
    """The section's markdown with the seeded numbers filled in."""
    text = SECTIONS[section]
    for key, value in context.items():
        text = text.replace("{" + key + "}", str(value))
    return text.strip()


def section_names() -> List[str]:
    return list(SECTIONS)

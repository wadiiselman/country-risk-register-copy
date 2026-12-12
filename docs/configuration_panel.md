# Configuration panel - design

Status: **built 2026-12-12.** Written before implementation at the user's request
("please document before executing"), then updated to what was built. Every decision
below was taken in conversation on 2026-12-12. The rules are also shown on the
Configuration page itself, under **Rules used**, with every number read from the seed.

Code: `backend/scoring/configured.py` (the arithmetic, pure), `backend/configurations.py`
(storage, assignments), `backend/operating_reference_inputs.py::gather_all` (applies a
market's configuration), `backend/score_history.py` (quarterly inputs, restated trend),
`backend/score_snapshots.py::restate` (Signals' data/method split), the Configuration page
in `frontend/app.py`. Tests: `backend/tests/test_configured.py`.

The panel lets an analyst choose which indicators score a market and how much each
weighs, preview the effect, and apply it to one market, a chosen set, or all - every
change recorded in Old Edits and undoable.

---

## 1. The default: the Operating Reference composite, as it stands

The register's default scoring is the supervisor's **Operating Reference v1.0**, agreed
with the risk function. It is implemented in `backend/scoring/operating_reference.py`
(the formula) and `backend/operating_reference_inputs.py` (the inputs). Four dimensions,
eight scored inputs, one cap:

| Dimension | Input | Source | Band table (seed) |
|---|---|---|---|
| **I - Sovereign** | Sovereign rating: the weakest *current* agency rating (S&P, Moody's, Fitch; acted within 36 months). If none: the IMF LIC-DSA risk of debt distress. If neither: dimension I rests on political stability alone (rule 2). | TradingEconomics, Wikipedia, earlier TheGlobalEconomy; IMF LIC-DSA list | `SOVEREIGN_RISK`, `LIC_DSA_RISK` |
| | Political stability | World Bank WGI, 0-100 absolute score | `WGI_GOVERNANCE_SCORE` |
| **J - External & currency** | Reserve cover, months of imports - resolved: Oxford if fresh, else the best fallback | Oxford Economics; FRED; World Bank WDI; IMF; calculated | `RESERVES_MONTHS_IMPORT` |
| | Currency = ROUNDDOWN(AVERAGE(worst 3-month depreciation, 36-month depreciation)) | Frankfurter (primary), IMF monthly rate | `FX_DEPRECIATION_3M`, `FX_DEPRECIATION_36M` |
| **K - Convertibility & transfer** | Repatriation risk assessment score (Q1 + Q2 + Q3 raw total, banded); a later rubric judgement replaces it | The user's repatriation workbook | `REPATRIATION_RAW_TOTAL` |
| **L - Regulatory** | Regulatory quality | World Bank WGI | `WGI_GOVERNANCE_SCORE` |
| | Rule of law | World Bank WGI | `WGI_GOVERNANCE_SCORE` |
| **M - cap** | A VALID expropriation flag caps the composite at 2.5 | Analyst, rule 5 | - |

The formula:

    I = ROUNDDOWN(AVERAGE(rating band, political stability))
    J = ROUNDDOWN(AVERAGE(reserve cover, currency))
    K = repatriation assessment score
    L = ROUNDDOWN(AVERAGE(regulatory quality, rule of law))
    composite = MIN(ROUND(AVERAGE(I, J, K, L), 1), 2.5 if M is a valid Y else 5)

**Equivalent weights.** Ignoring the round-downs, the default weighs each dimension
0.25: **0.125** for each of the two inputs of I, J and L, **0.0625** for each of the two
depreciations (they share the currency half of J), and **0.25** for K. Because of the
nested round-downs the default is NOT exactly a weighted average - which is why the
default stays the formula, not a weight set (section 3).

**Shown, not scored** today: the three other WGI dimensions (voice and accountability,
government effectiveness, control of corruption), FX volatility, Oxford CREDR and EPRE,
GDP growth, inflation, the other reserve-cover sources, TradingEconomics reserves and
imports.

---

## 2. What may be weighted

An indicator is **eligible** only if it is on the 1-5 scale through a seeded band table,
so it can be averaged with the others:

- the eight default inputs above;
- the three other WGI dimensions (same `WGI_GOVERNANCE_SCORE` table);
- **FX volatility over the last year** (`FX_VOLATILITY`, on its DRAFT bands). Decided
  2026-12-12, option C: market-risk practice (Basel) measures current volatility over a
  one-year observation period and treats crises with a separate stress measure; the
  register's stress measures are already the cumulative depreciation and the Signals
  currency-crash test, so a three-year volatility would count the same crisis twice. The
  window is `CONFIG_VOLATILITY_WINDOW_DAYS` (seed, 365); the three-year figure stays on
  screen as context; the bands are labelled draft until the risk function confirms them.

Everything else is listed **greyed out, "no scoring bands yet"**. GDP growth and inflation
have band tables only under the retired v1 methodology; they become eligible when the
risk function confirms bands, not by reviving the old ones.

Two inputs are deliberately offered as **one** indicator each:

- **Sovereign rating (rule 2)** - the rating, its LIC-DSA substitute and the selection
  rules are one input. Splitting them would let a configuration score the substitute and
  the rating at once.
- **Reserve cover (resolved)** - one figure per market. The individual sources (Oxford,
  FRED, WDI, IMF, calculated) measure different things and disagree by a band in most
  markets; weighting two of them would double-count the concept and pick a side in a
  disagreement the register has deliberately not settled.

The expropriation flag is **not** an indicator: it stays a cap (section 3).

---

## 3. Scoring rules (decided 2026-12-12)

1. **Default configuration = the Operating Reference formula, unchanged**, round-downs
   included. A test must show it reproduces every market's current composite to the
   decimal - otherwise turning the panel on would itself move every score.
2. **A custom configuration is a weighted average** of the selected indicators' band
   scores, rounded half-up to one decimal like today's composite. **No per-dimension
   round-down:** that rule resolves the average of two *equal* inputs ("between two
   levels, take the lower") and has no clean meaning with arbitrary weights.
3. **The expropriation cap applies in every configuration, outside the weights.** It is a
   non-compensatory (knock-out) rule: a government that seizes assets is not made safe by
   good reserves, and a weight could average it away.
4. **Missing data: a coverage floor.** A custom score is computed when the indicators
   present carry at least `CONFIG_MIN_COVERAGE` (seed, **80%**) of the weight; the missing
   weight is spread proportionally over those present, and the score is labelled
   **"Partial - N% of weight"** with the missing indicators named. Below the floor there is
   no composite. Rationale: one unpublished input must not blank a market, but silent
   re-spreading assumes the missing indicator scores like the others - and in country
   risk the least transparent markets are often the riskiest. The label keeps the gap in
   view; an analyst override fills it.
5. **Weights are stored in basis points summing to exactly 10000** and entered as
   percentages with two decimals (100.00%). Not whole percentage points, as first
   planned: the default's equivalent weights include 6.25% (each depreciation), which
   whole points cannot hold. Decimal weights such as one third never sum exactly to 1;
   integers do.

---

## 4. Applying, recording, undoing

- A configuration is a named set of (indicator, weight) with a scope - **one market, a
  chosen set, or all** - an as-of date, the analyst, and a **required reason**.
- **No second-person approval** for now [user, 2026-12-12: "I want to have the option and
  I will undo it so it goes back to default"]. Any change takes effect at once; undo, or
  **Reset to default**, returns markets to the Operating Reference formula. Revisit once
  analyst identity is real.
- Stored like every analyst entry: append-only, `voided_at` / `voided_by` for undo, listed
  in **Old Edits**. Undo restores the previous configuration; nothing is deleted.
- **Before applying, a preview**: every affected market's composite and band, before and
  after, how many markets change band, and the total weight per dimension.
- Applying or undoing recalculates the affected composites and records a new snapshot
  (`record_snapshot`), tagged with the configuration.

---

## 5. Comparability and the rest of the register

- Every score names the **configuration** that produced it. All Countries shows the
  **default score beside any custom one**, so markets stay comparable on one basis.
- **Signals**: a comparison across a configuration change is split - the earlier
  snapshot's inputs are re-scored under the new configuration, the **data effect** (what
  happened in the country) is graded as usual, and the **method effect** (what the
  reweighting moved) is listed apart, never as a deterioration or an improvement. The
  first half of this is built: snapshots carry `configuration` and every input as JSON,
  and a cross-configuration pair is already kept out of the alerts.

---

## 6. Anticipated problems, and how each is handled

| # | Problem | Handling |
|---|---|---|
| 1 | **Rule-based inputs are not plain indicators.** Rule 2 makes dimension I rest on political stability *alone* when no rating or DSA exists. Untick political stability and that fallback has nothing to stand on. | In a custom configuration the sovereign rating is one indicator; with no rating and no DSA it is simply *missing*, and the coverage floor decides. The default keeps rule 2 exactly. |
| 2 | **Double counting.** Two sources of the same concept, or several correlated WGI dimensions (the World Bank warns its six share sources), overweight one idea. | One resolved reserve cover only. The preview shows the **total weight per dimension** and warns when governance indicators together exceed the default's share. |
| 3 | **Band cut-offs and appetite tiers were calibrated on the default.** Shifting weight towards governance, for example, lowers most composites, and markets cross into "High risk" through method alone. | The preview counts band and tier migrations before anything is applied; such moves are a method effect in Signals. Recalibrating the bands is a methodology decision, not a panel setting. |
| 4 | **Trend and history.** The quarterly history was computed under the default. A market switched to a custom configuration would compare a custom latest quarter with default past quarters - a fake trend. | Its trend is computed from **restated** quarters: the stored quarterly inputs re-scored under its current configuration. Stored history rows are never rewritten - they record what the register said at the time. |
| 5 | **Comparability across markets.** Two markets under different configurations cannot be ranked on their scores. | Default score always shown beside the custom one; ranking and filters on All Countries use the default unless the analyst chooses otherwise. |
| 6 | **Mixed freshness.** Annual WGI beside daily FX: a configuration heavy on annual indicators reacts slowly. | Shown, not solved: each input's as-of date stays visible, and staleness flags work as today. |
| 7 | **Exports.** The supervisor's run workbook implements the Operating Reference only. A custom-configured market's workbook score would differ from the dashboard. | The workbook stays the default formula and says so; the dashboard's Excel exports name the configuration of every score. |
| 8 | **Who may change the method.** The analyst id is still a placeholder (SPEC.md), so a reweighting is not attributable to a person, and one person can change the methodology unchecked. | A reason is required on every change. Real identity - and, ideally, a second-person approval for "all markets" changes - should come before the panel is used in production. |
| 9 | **Analyst overrides.** An override replaces an indicator's value. | Overrides keep applying to the value under any configuration; the configuration only decides weights. |
| 10 | **Performance.** A preview over 54 markets must not re-read the register. | Re-score from the already-gathered inputs (pure arithmetic, milliseconds); gather only when applying. |
| 11 | **A change near quarter-end** decides the quarter's recorded score. | The quarter-end countdown already warns; the preview names the quarter that will record the result. |
| 12 | **Coverage changes masquerading as risk changes.** A market moving from "Partial" to full coverage moves its score with nothing happening. | Signals tags a coverage change as such, apart from risk moves. |

---

## 7. Decided, and what is still open

- **Second-person approval** - not now (section 4). Open again once identity exists.
- **FX volatility** - option C (section 2). Its bands still need the risk function's
  confirmation; until then every place it appears says "draft bands".
- **Open:** recalibrating the band cut-offs and appetite tiers for a configuration that
  shifts the score distribution (problem 3) is a methodology decision for the risk
  function, not a panel setting.

## 8. Housekeeping found while writing this

The header comment of `backend/operating_reference_inputs.py` described the Oxford CREDR
fallback in dimension I and a 3-month-only currency input; both changed in September
(rule 2 as written; the supervisor's currency formula). **Corrected.**

## 9. Verified when built

- With no configuration assigned, all 54 composites are identical to the last stored
  calculation (the default is reproduced to the decimal).
- On a scratch copy: a configuration applied to Egypt scored 3.0 against 2.8 on the
  default; All Countries showed "Scored by" and "Default composite"; the profile named the
  configuration; Signals listed the change as a method effect with 0 alerts graded; the
  trend compared Egypt's past quarters re-scored under its configuration (3.1, 2.9, 2.9,
  3.0); undo from Old Edits returned all 54 markets to the default.
- Rebuilding the quarterly history to store every indicator's score changed no stored
  score in the real register.

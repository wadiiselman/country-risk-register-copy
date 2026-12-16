# Country Risk Register

An internal country risk register for private-equity investment across Africa. It scores
**54 African markets** on four risk dimensions, combines them into a composite score and a
band, and gathers the supporting market data behind each score from public and licensed
sources — with every value traceable to where it came from.

It replaces a spreadsheet. The one design rule that follows from that: **any value the
methodology says is derived is computed in code and tested, never typed by hand.**

---

## What it does

- **All Countries** — the register: every market with its dimension scores, composite, band,
  trend and appetite tier, reserve cover and its basis, and the currency measures. Filter by
  region, band, tier, trend or expropriation flag, and by a **worklist** control per indicator
  that shows which markets need review (a value standing on a weaker basis) or input (no value
  at all). Underneath: a **column reference**, an **indicators-by-source** table giving each
  publisher's own figure side by side, and a **methodology** panel explaining one indicator at
  a time — every band table in it rendered from the database, so it cannot drift from the score.
- **Country Risk Profile** — one market. The header is two cards, the composite and the trend;
  the four dimension scores sit behind one click. Then a section per indicator — Overview,
  Sovereign risk rating, Reserves, Currency & trade risk, Governance, Expropriation,
  Convertibility & transfer — each opening with its score, then the evidence, with the
  explanations folded away. The convertibility section carries the repatriation assessment in
  full: the three question scores with what each was decided on, every source with its date and
  link, a copyable prompt for re-checking the market against those same sources, and a form that
  opens on the current answers so a revision amends rather than retypes.
- **Signals** — what moved, for the selected market. Each indicator's newest measured value is
  compared with what the register held a window earlier, and the moves that matter are reported:
  red for a deterioration, green for an improvement, with the thresholds held in the database and
  shown on screen beside the band tables they use. A move that crosses a scoring band is reported
  even when it is small, because that is the move that changes the composite.
- **History** — the composite by quarter: every quarter the register has scored, with the inputs
  each score was built from, a market-by-quarter view of the whole register, and an Excel export
  of either. A countdown says how long the current quarter has left, because whatever is
  calculated last inside a quarter is what that quarter keeps.
- **Every table downloads as Excel** — styled, with a frozen header and a filter on
  every column, carrying exactly what is on screen.
- **Analyst input where no source exists** — edit any indicator, revise the convertibility
  assessment, log expropriation events. Every entry records who, when and why.
- **Change Log** — every analyst entry for a market, newest first, with one-click undo.
  Undo never deletes: the record of what was changed stays.
- **Data Ingestion Audit** — every source run with its status and raw response, a refresh
  button per source, and one button at the top that refreshes **every** source in turn,
  recalculates the composites and records them against the current quarter.
- **Background refresh** — opening the dashboard refreshes, in the background, the sources
  that are due. The dashboard stays usable meanwhile; a line at the top says when the update
  is done and offers a button to show the new data.

## Data sources

| Source | What it provides | Coverage | Access |
|---|---|---|---|
| **World Bank** — World Development Indicators | GDP growth, consumer price inflation | All markets | Free API |
| **World Bank** — Worldwide Governance Indicators | All six governance dimensions with their 90% confidence ranges; regulatory quality, rule of law and political stability score | All markets | Free API |
| **Oxford Economics** | Reserves in months of import cover, reserves stock, sovereign rating average (CREDR), sovereign / exchange-rate / trade-credit risk scores | 44 markets | Subscription API key |
| **IMF** — International Liquidity (SDMX 3.0) | Foreign-exchange reserves, monthly | 20 markets | Free API |
| **IMF** — Exchange Rates (SDMX 3.0) | Exchange rates, monthly | All markets | Free API |
| **IMF** — DataMapper (reserve adequacy) | The IMF's own reserves ÷ monthly imports ratio | 9 markets | Free API |
| **Frankfurter** (v2, 86 central banks) | Exchange rates, daily — the basis of the volatility measure | All markets | Free API |
| **FRED** — Federal Reserve Bank of St. Louis | Months of import cover (IMF AFRREO), reserves, imports | 51 markets | Free API key |
| **TradingEconomics** | S&P sovereign ratings and rating history | Rated markets | Public web pages |
| **Wikipedia** — List of countries by credit rating | S&P, Moody's and Fitch ratings, each dated and cited; implausible jumps held for review | Rated markets | MediaWiki API (CC BY-SA 4.0) |
| **TradingEconomics** | Foreign-exchange reserves and imports of goods (display only) | 46 markets | Public web pages |

Where several sources measure the same thing, a priority set in the database decides which
one is used, and the others are shown beside it as a cross-check. Projections are kept
apart from measurements everywhere and drawn dashed.

## Quick start

> **Installing it for someone who does not use a terminal?** Follow
> **[SETUP_GUIDE.md](SETUP_GUIDE.md)** — Python, Git, clone, a desktop icon, done.

Requires **Python 3.11 or newer**. In a terminal (PowerShell on Windows), in this folder:

```bash
python -m pip install -r requirements.txt     # 1. install
python run_setup.py                           # 2. set up: asks for the two API keys, then
                                              #    builds the database and loads all data
python -m streamlit run frontend/app.py       # 3. open http://localhost:8501
```

`run_setup.py` asks once for the Oxford Economics and FRED keys (press Enter to skip
either), builds the database, loads every source — independently, so one failure never
stops the rest — imports the repatriation assessment, calculates the scores, builds the last
four quarters of score history so the trend works from day one, and prints a summary. About
15–20 minutes; safe to run again whenever the data should be refreshed.

Step-by-step installation, running a single source, and troubleshooting are in
**[SPEC.md, Part A](SPEC.md#part-a--technology-stack-and-setup)**.

**API keys.** Only Oxford Economics (subscription) and FRED (free registration) need keys.
Without them the system runs normally and those two sources stay empty. Keys live in `.env`,
which is excluded from version control and must never be shared.

## How scoring works

Four dimensions, each scored **1–5 (5 = lowest risk)**:

1. **Sovereign** — the weakest current agency rating (S&P, Moody's, Fitch), banded, averaged
   with political stability. Where no agency rating is current, the IMF's debt-distress rating
   stands in; where neither exists, political stability alone, and the gap is recorded.
2. **External & currency** — reserve cover in months of imports, averaged with the currency
   score (the worst rolling three-month depreciation and the cumulative 36-month depreciation).
3. **Convertibility & transfer** — the repatriation risk assessment's score: three questions
   answered from IMF Article IV reports, monetary-authority texts and corroborating sources.
   No external source publishes this.
4. **Regulatory** — regulatory quality averaged with rule of law, from the World Bank's
   governance indicators.

The composite is the mean of the four, rounded to one decimal, **capped at 2.5 where a valid
expropriation flag stands** — a flag with no recorded precedent inside the methodology window is
shown but does not cap. A market missing any dimension has no composite, and the register names
which one: averaging what is present would quietly reward an absent input.

The composite maps to a band (Excellent / Good / Moderate / High risk). Beside it, the **trend**
reads the composite's own history by quarter and reports the most recent change, and the
**appetite tier** follows from the two — the process consequence, from ExCo pre-approval to
Standard.

The complete rules, with every band table, are in **[SPEC.md, Part C](SPEC.md#part-c--scoring-rules)**.

## Project structure

```
backend/        ingestion (one module per source), scoring, signals, score history,
                imports, exports, database access, tests
db/             schema.sql, seed.sql, bootstrap.py
frontend/       app.py - the Streamlit dashboard; methodology.py - the per-indicator
                explanations, filled from the database so they cannot go stale
references/     the inputs run_setup.py imports (see below), the finalised workbooks
                (final/) and the IMF Article IV records the source check reads
docs/           configuration_panel.md - the design and rules of the Configuration page
Start Risk Dashboard.bat, Create desktop shortcut.bat - one-click opening (final_setup.md, Step 8)
.streamlit/     dashboard configuration
requirements.txt, .env.example
SPEC.md         stack, setup, engineering rules, scoring rules
```

**`references/` holds two inputs no API provides**, and `run_setup.py` imports both
(the folder also carries the finalised run and expropriation workbooks in `final/`, and the
IMF Article IV records in `imf_article_iv/` that the convertibility source check matches IMF
citations against):

- `IMF_LIC_DSA_list_2026-03-31.pdf` - the IMF's published list of debt sustainability analyses.
  A market with no current agency rating is scored on its risk of debt distress from this list.
- `final/Repatriation_Risk_Africa_All_54_IMF_ArticleIV_final.xlsx` - the risk function's
  repatriation assessment, which supplies the convertibility & transfer score. **Without it no
  market has that score, and the composite needs all four dimensions** - so the dashboard would
  show the dimensions but no composite. To replace it, save a newer revision under the same
  name; the importer refuses a workbook whose scores disagree with its own bands, which catches
  a copy saved without recalculating.

## Tests

```bash
python -m pytest backend/tests -q
```

Runs offline against captured source responses — no keys or network needed. Expect no
failures; the "xfailed" tests specify two functions not yet implemented (see SPEC.md,
Part B "Known issues") and are marked as expected.

## Security and data handling

- The database is a local SQLite file (`data/`), excluded from version control — rebuild it
  at any time with `python run_setup.py`.
- API keys are read from `.env` only, never written into code.
- Scraped content is used internally and not redistributed.
- Analyst identity is not yet implemented: every entry is currently attributed to a single
  placeholder user.

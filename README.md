# Country Risk Register

An internal country risk register for private-equity investment across Africa. It scores
**54 African markets** on four risk dimensions, combines them into a composite score and a
band, and gathers the supporting market data behind each score from public and licensed
sources — with every value traceable to where it came from.

It replaces a spreadsheet. The one design rule that follows from that: **any value the
methodology says is derived is computed in code and tested, never typed by hand.**

---

## What it does

- **All Countries** — the register: every market with its dimension scores, composite,
  reserves cover and its status, FX volatility, ratings and data coverage. Searchable and
  filterable; a worklist banner lists the markets waiting for analyst input.
- **Country Risk Profile** — everything about one market in seven sections: Overview,
  Sovereign risk rating, Reserves, Currency & trade risk, Governance, Expropriation,
  Repatriation. Each section opens with its score, followed by charts and details.
- **Every table downloads as Excel** — styled, with a frozen header and a filter on
  every column, carrying exactly what is on screen.
- **Analyst input where no source exists** — edit any indicator, enter assessments, log
  expropriation events. Every entry records who, when and why.
- **Change Log** — every analyst entry for a market, newest first, with one-click undo.
  Undo never deletes: the record of what was changed stays.
- **Data Ingestion Audit** — every source run with its status and raw response, and a
  refresh button per source.

## Data sources

| Source | What it provides | Coverage | Access |
|---|---|---|---|
| **World Bank** — World Development Indicators | GDP growth, consumer price inflation | All markets | Free API |
| **World Bank** — Worldwide Governance Indicators | Regulatory quality, rule of law, political stability | All markets | Free API |
| **Oxford Economics** | Reserves in months of import cover, reserves stock, sovereign rating average (CREDR), sovereign / exchange-rate / trade-credit risk scores | 44 markets | Subscription API key |
| **IMF** — International Liquidity (SDMX 3.0) | Foreign-exchange reserves, monthly | 20 markets | Free API |
| **IMF** — Exchange Rates (SDMX 3.0) | Exchange rates, monthly | All markets | Free API |
| **IMF** — DataMapper (reserve adequacy) | The IMF's own reserves ÷ monthly imports ratio | 9 markets | Free API |
| **Frankfurter** (v2, 86 central banks) | Exchange rates, daily — the basis of the volatility measure | All markets | Free API |
| **FRED** — Federal Reserve Bank of St. Louis | Months of import cover (IMF AFRREO), reserves, imports | 51 markets | Free API key |
| **TradingEconomics** | S&P and Moody's sovereign ratings and rating history | Rated markets | Public web pages |
| **TradingEconomics** | Foreign-exchange reserves and imports of goods (display only) | 46 markets | Public web pages |

Where several sources measure the same thing, a priority set in the database decides which
one is used, and the others are shown beside it as a cross-check. Projections are kept
apart from measurements everywhere and drawn dashed.

## Quick start

Requires **Python 3.11 or newer**. In a terminal (PowerShell on Windows), in this folder:

```bash
python -m pip install -r requirements.txt     # 1. install
python run_setup.py                           # 2. set up: asks for the two API keys, then
                                              #    builds the database and loads all data
python -m streamlit run frontend/app.py       # 3. open http://localhost:8501
```

`run_setup.py` asks once for the Oxford Economics and FRED keys (press Enter to skip
either), builds the database, loads every source — independently, so one failure never
stops the rest — calculates the scores and prints a summary. About 15–20 minutes; safe to
run again whenever the data should be refreshed.

Step-by-step installation, running a single source, and troubleshooting are in
**[SPEC.md, Part A](SPEC.md#part-a--technology-stack-and-setup)**.

**API keys.** Only Oxford Economics (subscription) and FRED (free registration) need keys.
Without them the system runs normally and those two sources stay empty. Keys live in `.env`,
which is excluded from version control and must never be shared.

## How scoring works

Four dimensions, each scored **1–5 (5 = lowest risk)**:

1. **Sovereign risk** — the weakest current agency rating (S&P, Moody's, Fitch), banded.
2. **FX regime** — reserves adequacy and currency convertibility.
3. **Transfer & repatriation** — analyst judgment; no external source exists.
4. **Regulatory** — regulatory quality.

The composite is their mean, mapped to a band (Excellent / Good / Moderate / High risk). The
expropriation flag is shown beside the composite and never averaged into it. Every stored
composite records, per input, the raw value, the score, the weight, and whether it came from
a source, an assessment or an override — so any score can be explained after the fact.

The complete rules, with every band table, are in **[SPEC.md, Part C](SPEC.md#part-c--scoring-rules)**.

## Project structure

```
backend/        ingestion (one module per source), scoring, database access, tests
db/             schema.sql, seed.sql, bootstrap.py
frontend/       app.py - the Streamlit dashboard
references/     two input files run_setup.py imports (see below)
.streamlit/     dashboard configuration
requirements.txt, .env.example
SPEC.md         stack, setup, engineering rules, scoring rules
```

**`references/` holds two inputs no API provides**, and `run_setup.py` imports both:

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

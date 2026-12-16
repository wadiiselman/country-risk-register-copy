# SPEC.md — Country Risk Register

The technical specification of the Country Risk Register: the technology it is built on,
how to install and run it on a new machine, the engineering rules the code follows, and the
scoring rules it implements.

- **Part A — Technology stack and setup**
- **Part B — Engineering rules**
- **Part C — Scoring rules**

Code comments cite the scoring rules as "SPEC §N" (for example "SPEC §3"). Those numbers
refer to the numbered sections of **Part C**.

---

# Part A — Technology stack and setup

## A.1 Technology stack

| Layer | Technology | Notes |
|---|---|---|
| Language | **Python 3.11+** | Developed and tested on Python 3.12. |
| Database | **SQLite** (Python standard library `sqlite3`) | One file, `data/risk_register.db`. No database server, no credentials. |
| Schema | `db/schema.sql`, `db/seed.sql`, `db/bootstrap.py` | One schema file, one seed file, one script that builds or updates the database. |
| Core logic | `backend/` — pure Python | Scoring functions perform no I/O; database access lives in `backend/db.py`. |
| Ingestion | `backend/ingestion/` | One module per source. `httpx` / `requests` for HTTP; `beautifulsoup4` + `lxml` for the two scraped sources. |
| Dashboard | **Streamlit**, **Plotly**, **pandas** | A single script, `frontend/app.py`. |
| Configuration | `pydantic-settings`, `python-dotenv` | Read from a `.env` file in the project root. |
| API | FastAPI + Uvicorn | Present in the code base, not deployed. |
| Tests | **pytest** | `backend/tests/`, run against captured source responses — no network needed. |

## A.2 What you need

- **Python 3.11 or newer**, with `pip`. On Windows, tick "Add Python to PATH" in the installer.
- **Internet access** for loading data (ingestion). The dashboard itself works offline once
  data is loaded.
- **API keys** — only two sources need one:
  - **Oxford Economics**: a subscription key (`OE_API_KEY`).
  - **FRED** (Federal Reserve Bank of St. Louis): free, from https://fredaccount.stlouisfed.org
    (`FRED_API_KEY`).

  Every other source is free and keyless. Without the two keys the system runs; those two
  sources simply stay empty.
- About **200 MB** of free disk for the database after a full load.

## A.3 Install on a new machine — three commands

With Python installed, open a terminal (PowerShell on Windows) in the project folder and run:

```bash
python -m pip install -r requirements.txt
python run_setup.py
python -m streamlit run frontend/app.py
```

1. **Installs** every package the register needs.
2. **Sets everything up.** It asks once for the Oxford Economics and FRED API keys and saves
   them in `.env` (press Enter to skip either — that source then stays empty and nothing
   else is affected), builds the database, loads every data source — each one independently,
   so a failure on one never stops the others — calculates the composite scores, and prints
   a summary. It takes about 15–20 minutes and is safe to run again at any time.
3. **Starts the dashboard** at http://localhost:8501.

That is the whole setup. Sections A.4–A.7 describe the same steps one by one, for anyone who
needs to run a single step on its own.

**Optional — an isolated environment.** To keep the packages separate from the rest of the
machine, create a virtual environment first and run the three commands inside it:

```bash
python -m venv .venv
# Windows (PowerShell):   .venv\Scripts\Activate.ps1
# macOS / Linux:          source .venv/bin/activate
```

(If PowerShell refuses to run the activation script:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, once.)

### Manual installation, step by step

From a terminal in the folder where the project should live:

```bash
git clone <repository-url> country-risk-register
cd country-risk-register

python -m venv .venv
# Windows (PowerShell):   .venv\Scripts\Activate.ps1
# macOS / Linux:          source .venv/bin/activate

python -m pip install -r requirements.txt
```

Then create the configuration file from the template and add the keys:

```bash
# Windows:        copy .env.example .env
# macOS / Linux:  cp .env.example .env
```

Open `.env` in a text editor and fill in `OE_API_KEY` and `FRED_API_KEY`. **`.env` holds
secrets: it is excluded from git and must never be committed or shared.**

## A.4 Build the database

```bash
python db/bootstrap.py
```

This creates `data/risk_register.db` from `db/schema.sql` and loads `db/seed.sql` — the 54
countries, indicator definitions, band tables, weights, and the starting analyst
assessments. It prints row counts at the end.

It is **safe to re-run at any time**, including against a database holding real work: it
adds whatever the schema has that the database lacks, rebuilds views whose definition
changed, and re-applies reference data without overwriting analyst entries. Run it again
after every code update that changes `db/`.

## A.5 Load market data

`python run_setup.py` runs all of these for you. Each source is also its own module, which
can be run alone — useful to refresh one source or to see its full output:

| Command | Loads | Key | Time |
|---|---|---|---|
| `python -m backend.ingestion.world_bank` | GDP growth, inflation | — | ~1 min |
| `python -m backend.ingestion.wgi` | Governance indicators (WGI) | — | ~1 min |
| `python -m backend.ingestion.imf_il` | FX reserves (IMF) | — | < 1 min |
| `python -m backend.ingestion.imf_er` | Exchange rates, monthly (IMF) | — | < 1 min |
| `python -m backend.ingestion.imf_datamapper` | IMF months-of-imports ratio | — | < 1 min |
| `python -m backend.ingestion.frankfurter` | Exchange rates, daily, 4 years | — | several min |
| `python -m backend.ingestion.trading_economics` | Sovereign ratings (S&P, Moody's) | — | ~2 min |
| `python -m backend.ingestion.theglobaleconomy` | Sovereign ratings, all three agencies including Fitch | — | ~2 min |
| `python -m backend.ingestion.trading_economics_macro` | Reserves & imports (display only) | — | ~2 min |
| `python -m backend.ingestion.oxford_economics` | Reserves, cover, risk ratings | `OE_API_KEY` | ~1 min |
| `python -m backend.ingestion.fred` | Months of cover, reserves, imports | `FRED_API_KEY` | ~2 min |

Every source can also be refreshed from the dashboard: **Data Ingestion Audit** page, one
**Run** button per source, with the result of each run recorded and shown.

## A.6 Calculate the composite scores

```bash
python -m backend.scoring.engine 2026-06-01
```

Scores every country for the given date. Use the register's review date: the starting
assessments are dated **2026-06-01**. A market is scored only when all four scored inputs
have a value for that date; the others are reported and skipped, never guessed.

`run_setup.py` does this for today's date, and then builds the **last four quarters of score
history** — each quarter recomputed from the data as it stood at that quarter's end, which is
possible because every observation carries its own as-of date. That is what makes the trend and
the Signals and History pages work on a fresh install rather than a year later. It takes about ten
seconds a quarter, once: a closed quarter is stored and never recomputed.

## A.7 Run the dashboard

```bash
python -m streamlit run frontend/app.py
```

Opens at http://localhost:8501. To use another port: `--server.port 8502`.

## A.8 Run the tests

```bash
python -m pytest backend/tests -q
```

The suite runs offline against captured source responses — no keys, no network, no
database needed. **Expected result: no failures.** The summary also reports 29 "xfailed":
those tests specify two functions that are not implemented yet (a standalone composite
calculator and the WGI percentile-to-label step, see Part B "Known issues") and are marked
as expected failures. Any test reported as *failed* is a real problem.

## A.9 Everyday operation

- **Refresh data**: the **Refresh all sources and recalculate** button at the top of the
  Data Ingestion Audit page runs every source in turn, recalculates the composites and
  records them against the current quarter. The same thing from a terminal is
  `python -m backend.refresh --all`; a single source is one ingestion command, or its Run
  button.
- **Automatic refresh**: opening the dashboard starts, in the background, a refresh of the
  sources that are due — `refresh_every_days` per source in `db/seed.sql`: ratings and daily
  exchange rates every day, most others weekly, annual sources monthly. Nothing on screen
  waits for it: the page keeps its figures until **Update the page** is pressed. Only one
  refresh runs at a time, and one that is interrupted carries on at the next opening. To
  switch it off, set `AUTO_REFRESH=off` in `.env`.
- **Refresh before a quarter ends.** Whatever was last calculated inside a quarter is what
  the register keeps as that quarter's history — a closed quarter is never recomputed. The
  History page counts down to the quarter end and turns red in the last fortnight.
- **After updating the code**: `python -m pip install -r requirements.txt`,
  `python run_setup.py --db-only` (applies any database changes), then **restart Streamlit**. Streamlit reloads the page script when it changes but keeps the
  `backend/` modules it has already imported, so an `ImportError` right after an update means
  the server needs a restart.
- **Back up** by copying `data/risk_register.db` while the dashboard is stopped.

## A.10 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `'python' is not recognized` | Python is not installed, or was installed without "Add python.exe to PATH". Reinstall and tick that box, or use `py` instead of `python`. |
| `ModuleNotFoundError`, or setup says packages are missing | `python -m pip install -r requirements.txt` was not run — or was run in a different environment than the one now active. |
| A source says "failed" in the setup summary | Usually a network interruption. Run `python run_setup.py` again; every other source is unaffected. |
| `ImportError: cannot import name ...` after an update | Stale modules in a running Streamlit — restart it. |
| Oxford or FRED run fails immediately | Missing or wrong key in `.env`. The ingestor refuses to send a request without one. |
| A scraped source returns nothing | Network, proxy or firewall blocking tradingeconomics.com; the run log on the audit page shows the page fetched. |
| "Port 8501 is already in use" | Another Streamlit is running — stop it or add `--server.port 8502`. |
| No composite scores shown | Run `python run_setup.py` (or section A.6). |

## A.11 Project structure

```
backend/
  config.py            settings (.env)
  db.py                SQLite connection layer (foreign keys ON, date adapters)
  expropriation.py     suggested expropriation flag from logged events
  attention.py         per indicator: does this market need review, or input
  signals.py           what counts as a significant move (pure)
  signal_feed.py       builds one market's signals from the register
  score_history.py     the composite by quarter: compute, store, read back
  source_comparison.py every publisher's own figure, side by side
  repatriation_prompt.py  the re-check prompt built from a market's own sources
  operating_reference_inputs.py  one gatherer: every market's four dimensions
  ingestion/           one module per data source; base.py = shared run logging
  imports/             the two reference files run_setup.py reads (LIC-DSA, repatriation)
  exports/             workbook export and independent source verification
  scoring/             scoring engine and the pure rule functions it uses
  tests/               pytest suite and captured source responses (fixtures/)
db/
  schema.sql           the whole schema: tables, views, constraints
  seed.sql             reference data: countries, indicators, bands, weights, mappings
  bootstrap.py         builds / updates the database from the two files above
frontend/
  app.py               the Streamlit dashboard
  methodology.py       how each indicator is produced, one at a time; every number
                       in it is filled from the database, never typed
.streamlit/config.toml dashboard theme and server settings
requirements.txt       every Python package needed
.env.example           configuration template (copy to .env)
```

---

# Part B — Engineering rules

The rules the code base follows. Code comments cite them as "SPEC.md".

## Principle

The register replaces a spreadsheet whose derived columns were typed by hand and drifted
from their own rules. **Anything the methodology says is derived must be computed in code
and covered by a test. Never hand-enter a value that a rule can produce.**

## Hard constraints

- **No secrets in code.** Keys are read from `os.environ` (loaded from `.env`), never
  written in Python, not even temporarily.
- **No indicator mnemonics, units or band values hardcoded** in Python. They live in
  `db/seed.sql`, where they can change without a code change.
- **No I/O in scoring functions.** `backend/scoring/` is pure: data comes in as arguments.
- **One connection per query in the dashboard.** Streamlit reruns the whole script on every
  interaction; connections are opened and closed per query, never held at module level.
- **`PRAGMA foreign_keys = ON` on every connection.** SQLite ignores foreign keys otherwise.
  `backend/db.py` sets it; anything else opening the file must too.
- **Ingestion writes observations.** An ingestion job never writes to the register itself;
  only an accepted analyst decision changes what the register asserts.
- **Most recent as-of date wins, whoever produced it.** A newer source value supersedes an
  older analyst override, and a newer analyst value supersedes the source. The older value
  is not erased — it still stands for its own date.
- **Undo voids, it never deletes.** `voided_at` / `voided_by` on analyst overrides,
  assessments and expropriation flags and events; the superseded entry becomes effective
  again and the voided row stays on the record.
- **An edit never touches an observation.** Editing writes an override carrying the value it
  replaced; what the source published stays exactly as published.
- **Nothing that has not happened is measured.** A value for a period that ends after the
  day is a projection, whatever the source's own metadata says — enforced at ingestion and
  again when data is read.
- **Scale is 1–5, higher is lower risk** (Part C §1).

## Terminology

- **observation** — a value as fetched from a source, with its as-of date. Never edited.
- **assessment** — an analyst's original input where no source exists (transfer & repatriation).
- **override** — an analyst replacing an otherwise-derived value, with a recorded reason.
- **composite** — the combination of the dimension scores (Part C §6).
- **band** — the descriptive label for a composite range.
- **appetite tier** — the process consequence; a judgment informed by the band (Part C §6).

## Where the schema lives

`db/schema.sql` is the single schema source: the whole schema in one file, with no migration
history to walk. Change it there and run `python db/bootstrap.py`, which applies additions
(new tables, columns, indexes) and rebuilds changed views. `db/seed.sql` is the one place
indicator mnemonics, units and band values may live.

Read `v_latest_quantitative_observations`, never the raw `quantitative_observations` table:
the table is append-only, so it holds one row per key per ingestion run. Observations are
ranked by `retrieved_at` — never by the source's own vintage label, which is free text.

## Source workbook

The register was started from the risk function's own workbook,
`Register30_Country_Risk_v3.xlsx` (not part of this repository). The starting analyst
assessments and expropriation flags in `db/seed.sql` were transcribed from it and are marked
as such; they are to be replaced by live sources or re-derived, never treated as verified.
The workbook is used to check band tables and methodology descriptors, never as a source of
truth for derived values.

## Known issues

- `analyst_id` is a placeholder UUID, held in one constant (`ANALYST_ID` in
  `frontend/app.py`). The audit trail is not tied to real people until identity exists.
- Nothing enforces **who** may write an override or an assessment. It depends on real
  identity, above.
- The qualitative label-to-score mapping is duplicated in the dashboard; it should read the
  band table only.
- Two functions specified by tests are not implemented: a standalone composite calculator
  and the WGI percentile-to-label step (the 29 tests marked as expected failures, Part A §A.8).
- The composite currently weights six inputs (the four dimensions plus GDP growth and
  inflation) where Part C §6 specifies four.

## Do not build yet

- PDF extraction and news sentiment.
- Rating-agency portals (Fitch, Moody's, S&P) — licensing unresolved.

## Data-source rules

**TradingEconomics scraping — permitted exception (2026-09-07).** `robots.txt` declares no
disallow rules, the pages are server-rendered, and use is internal and not redistributed.
The exception covers this one site only. Anything scraped is an observation, never a
register value.

What each source does that is not obvious, and how the code handles it:

- **Oxford Economics** — answers in two different JSON envelopes; coverage depends on the
  frequency requested (monthly returns the most markets); DR Congo is `ZAR`, not `COD`; six-
  digit period keys mean January in a monthly request and Q1 in a quarterly one; monthly
  values are up-sampled from quarterly or annual figures; forecasts are marked only by a
  per-country history boundary. For the sovereign rating use `CREDR`, not `CREDR_EPRE`
  (which is a risk score, not a rating conversion). Oxford averages the agencies; the
  register takes the weakest (Part C §3), so an Oxford rating never substitutes silently.
- **IMF SDMX 3.0** — wildcards are `*`, the version marker is `+`, `UNIT` is a dimension, and
  naming a country in the key returns nothing; all four return HTTP 200 with no rows when
  wrong, so an empty answer is raised as an error.
- **Frankfurter** — use `/v2` (165 currencies, daily); `/v1` is ECB reference rates only.
  Volatility is annualised by the number of observations actually counted per year, and
  computed from one source's series, never spliced between sources.
- **FRED** — a series id encodes country and indicator; annual values are dated to
  1 January, so forecasts are detected against the period END.
- **TradingEconomics reserves & imports** — display only; values are stored as published in
  each market's own currency, scale and frequency, and converted at read time. Negative
  imports are refused, and a result far from every published ratio is shown as implausible.
- **IMF DataMapper** — the indicator id must be bare (`Reserves_M`, not `Reserves_M@ARA`).
- **Reserves cover resolution** — Oxford's measured figure if under 24 months old, else
  FRED's ready-made ratio flagged for review; pooled CFA-franc markets get no national
  figure; markets with nothing usable are flagged for analyst input.
- **Source priority** — where several sources feed one indicator, `source_indicator_mappings
  .priority` decides (lower wins). Changing it is a seed edit.

## Dashboard structure

Six pages: **All Countries** (the register, landing view), **Country Risk Profile** (one
market; all analyst entry happens here), **Signals** (what moved since the last extraction),
**History** (the composite by quarter), **Change Log** (every analyst entry, with undo),
**Data Ingestion Audit** (source runs, raw payloads, a refresh button per source and one for
all of them). Signals and History were one page briefly and were split: alerts are read daily,
the quarterly history when someone asks what a score used to be.

Each profile section opens with its score, then its details, with the explanations folded into
expanders. The profile header is two cards - the composite and the trend - and the four
dimension scores sit behind one click. A missing composite never hides a market's other data.

**No number that the page can read is typed into it.** Counts of markets, coverage claims,
window lengths and band tables in captions go stale the moment the data moves, and nobody
re-reads a caption to check. They are queried, or the sentence is written without them; a test
enforces it across the dashboard and the methodology text.

---

## Signals, and the score's own history

**Signal thresholds live in the database (`signal_rules`), not in code.** One row per
indicator: how far back to compare, how large a move must be to be reported, which direction is
an improvement, and whether a band crossing counts. Changing a threshold is a seed edit.

**Red and green are the indicator's own.** Reserves falling is a deterioration; an exchange rate
rising is a depreciation; an EPRE risk score rising is worse; a governance score rising is
better. The same signed change means opposite things across the register, which is why direction
is data rather than an assumption in the code.

**A band crossing is reported even when the move is small**, because that is the move that
changes the composite. A crossing is judged against the indicator's own band table, except where
a rule names another — the three governance scores share one table, so a crossing means the same
thing whichever of them moved.

**A signal is present tense.** A move is only news while the newest value is itself no older than
its comparison window; a series that stopped publishing years ago has a "last move" forever, and
that is a staleness problem for the worklist, not an alert.

**The comparison follows the indicator's own rhythm.** Ninety days for a daily exchange rate, a
year for anything annual — and if no observation exists near that point, there is no signal
rather than a comparison against whatever happens to be nearest.

**A closed quarter is recomputed when its data improves.** Normally it is left alone: the
observations behind it are append-only and dated, so recomputing gives the same number. That stops
being true when a source starts publishing a finer series and backfills it - Oxford moving from
annual to quarterly changed seven to eight markets per quarter - so every ingestion rebuilds the
window.

**Quarters accumulate; the trend does not.** Every quarter the register scores is kept, and the
History page shows all of them. The trend reads only the last four, and takes the most recent
quarter whose score *differs* — so a market that fell and has since held still reads
Deteriorating until four quarters have passed without a change.

**Two inputs are held constant across the history** — the convertibility assessment and the
expropriation flag. Both are single judgements with no quarterly history of their own, and
rebuilt honestly there would be no composite anywhere before the assessment was imported. A
constant shifts every quarter equally and leaves the comparison between them untouched; each
stored row records that it was done.

## Ingestion shape

**Ask a source for every market in one request where it allows it.** The World Bank, WGI and
Oxford ingestors send one request per indicator with all 54 markets in it. Fetching one country
at a time is what makes a refresh take minutes and start timing out — the same data, 54 times
the requests. FRED and the scraped sources are per-market by the source's own shape: a FRED
series id encodes the country, and a scraped page is one market's page.

**A batched response must be read whole.** Page size is set from the country count times the
year span, and a response claiming more than one page is reported rather than silently
truncated — losing page two would show as "this source does not publish that market".

# Part C — Scoring rules

Rules marked **[CONFIRMED]** are confirmed by the risk function; **[PROVISIONAL]** rules are
applied consistently but await sign-off before being treated as settled.

## 1. Scale [CONFIRMED]

**1–5, where 5 is best (lowest risk) and 1 is worst (highest risk).**

Never a 0–10 scale, never inverted. Where a value sits between two levels, take the **lower**
score — the more conservative reading.

## 2. The four scored dimensions [CONFIRMED]

| # | Dimension | Primary input | Source |
|---|---|---|---|
| 1 | Sovereign risk & political stability | Weakest agency rating | S&P / Fitch / Moody's |
| 2 | FX regime & currency stability | Reserves (months of imports) + FX unavailability | Oxford Economics + IMF AREAER |
| 3 | Transfer & repatriation | Risk function judgment | No external source — analyst assessment |
| 4 | Regulatory change & enforcement | WGI Regulatory Quality | World Bank |

Plus a binary **expropriation flag**, held separately — not one of the four.

**Dimension 3 has no external source and never will.** It is always entered by an analyst.

## 3. Sovereign risk — band table [CONFIRMED]

Rule: only ratings actioned since the eligibility floor count - 1 January of LAST year,
which moves with the calendar [amended 2026-09-14; it was a fixed 2025-01-01, which would
still have admitted a 2025 rating as current in 2030]. Most recent per agency. Take the
**weakest** across S&P, Fitch and Moody's. Moody's is converted to the S&P equivalent
(Aaa=AAA, Ba1=BB+, B1=B+, Caa1=CCC+).

| Score | S&P / Fitch | Moody's |
|---|---|---|
| 5 | BBB−, BBB, BBB+, A−, A, A+, AA−, AA, AA+, AAA | Baa3 … Aaa |
| 4 | BB−, BB, BB+ | Ba3, Ba2, Ba1 |
| 3 | B−, B, B+ | B3, B2, B1 |
| 2 | CCC−, CCC, CCC+ | Caa3, Caa2, Caa1 |
| 1 | SD, D, RD, CC, C | Ca, C |
| 1 | No action since 2025 from any agency ("Old") | — |
| 1 | Never rated ("NA") | — |

**Recency window.** Among the eligible ratings: if any is dated within the last **90 days**,
only those are compared; the weakest band score wins; a tie goes to the more recent action.
The window only reorders eligible ratings — it never revives a rating older than 2025, which
is shown as "old" and not used. Implemented in `backend/scoring/sovereign_selection.py`.

**Notch order.** Ratings also carry a notch (1 = default … 22 = AAA/Aaa) in
`sovereign_rating_scale`, used to plot rating histories and to tell an upgrade from a
downgrade inside one band (B+ to B). Notch order never overrides band score; a test asserts
the two can never contradict. The ordering of the distressed ratings (`CCC− > CC > C >
SD/D/RD`, `Ca` level with `CC`) is interpolated; all of them band to 1.

**When no agency rating is current [added 2026-09-14].** These tiers answer "and when
the agencies say nothing", in order. Each is labelled on screen; none is silent.

| # | Basis | When | Shown as |
|---|---|---|---|
| 1 | agency rating | any rating on or after the floor | the normal score |
| 2 | `OXFORD_FALLBACK` | no current rating, Oxford's CREDR is current | amber: "scored from Oxford, not an agency" |
| 3 | `STALE_AGENCY` | nothing current anywhere; a stale agency rating exists | red: "out of date - indicative only" |
| 4 | `OXFORD_FALLBACK_STALE` | nothing current, no agency rating at all, Oxford's own figure has aged out | red: "out of date - indicative only" |
| 5 | `OLD` / `NA` | nothing scorable at all | score 1 |

Oxford's equivalence comes from **CREDR, never from CREDR_EPRE**. Oxford publishes a 1-10
conversion table for EPRE; checked across this register it puts Ethiopia, in selective
default, at "BB+/BB" and Senegal at CC at "BBB/BBB-", where CREDR reads 1.0 and 2.0. EPRE
is displayed as Oxford's own published equivalence and never scored. The **weakest**
rating of the equivalent band is used, because CREDR averages the three agencies where
this section takes the weakest. The freshness gate for tier 2 is seed data
(`v1.3.0-sovereign-fallback-draft`, 730 days).

Tiers 3 and 4 exist because scoring 1 threw away the only evidence the register had, and
told the reader less than the evidence plus a warning does. A stale agency rating
outranks a stale Oxford figure: it judges the sovereign directly.

**Source completeness.** The rule needs all three agencies. Ratings come from two scraped
sources: one carries all three (with Fitch), the other S&P and Moody's only. A selection
missing an agency is labelled incomplete (`SovereignSelection.is_incomplete`) and never
writes the register without analyst acceptance, because the unobserved agency could be
the weakest.

## 4. Regulatory change — band table [CONFIRMED]

### Governance bands - Operating Reference v1.0 [ADDED 2026-09-17]

The supervisor's Operating Reference (16 September 2026) scores political stability,
regulatory quality and rule of law on ONE table, applied to the World Bank's **absolute
0–100 governance score** [decision 2026-09-17]:

| Absolute WGI score | Score |
|---|---|
| 75 and above | 5 |
| 50 to under 75 | 4 |
| 30 to under 50 | 3 |
| 15 to under 30 | 2 |
| under 15 | 1 |

**The absolute score.** Since its 2025 revision the World Bank no longer publishes percentile
ranks. Each governance estimate is mapped linearly onto a fixed 0–100 scale anchored between two
constructed benchmark countries, the best and worst possible, so a score measures a country's
level of governance and is comparable across countries and years. The register ingests it raw —
`GOV_WGI_PV.SC`, `GOV_WGI_RQ.SC`, `GOV_WGI_RL.SC`, source 3 — and stores it exactly as published
(all 162 values for the 54 markets were checked identical to a fresh API pull).

**Two properties that follow from the scale**, worth knowing when reading scores: no real economy
reaches the worst benchmark, so in the 2024 release nobody in the world scores under 15 and band 1
is empty; and the register's markets sit mostly in bands 3 and 4.

**Considered and not adopted:** a percentile rank computed from the World Bank's estimates across
every economy. It was built, compared (it put 51 of 54 markets in a different political-stability
band) and removed by decision — the absolute score is the scale the World Bank itself publishes.

**Not yet in any composite.** The register's regulatory score still comes from the analyst label
below until the composite formula is rebuilt; both are shown.

### The register's regulatory label (what the composite still scores)

Source: World Bank WGI Regulatory Quality. Higher = better quality = lower risk.

| WGI percentile | Risk label | Score |
|---|---|---|
| ≥ 60 | Low | 5 |
| 45 – 60 | Moderate | 4 |
| 30 – 45 | Elevated | 3 |
| 15 – 30 | High | 2 |
| < 15 | Very High | 1 |

The label-to-score step is **[PROVISIONAL]**. The World Bank now publishes absolute 0–100
scores rather than percentile ranks, so the WGI values are displayed for reference and the
register's regulatory score stays on the analyst label until the bands are re-set for the
new scale.

## 5. FX regime — composite of two inputs [PROVISIONAL]

Two inputs combine: reserves in months of imports, and FX unavailability.

FX unavailability [CONFIRMED]:

- **Low** — hard peg with guaranteed convertibility (CFA / CMA), or open Article VIII with
  no material controls
- **Medium** — managed or floating with surrender or repatriation rules, or occasional
  shortages
- **High** — parallel-market premium, import and FX-transaction restrictions, material
  convertibility constraints

Reserve thresholds [CONFIRMED]: more than 6 months → 5; 4–6 months → 4.

**A reserves score in its own right [added 2026-09-14; thresholds replaced 2026-09-17 with the Operating Reference v1.0 table].** Separate from the grid below,
the Reserves section scores cover alone:

| Score | Months of import cover |
|---|---|
| 5 | 6 or more |
| 4 | 4 to under 6 |
| 3 | 3 to under 4 |
| 2 | 2 to under 3 |
| 1 | under 2 |
| 0 | no figure from any source |

Intervals are lower-inclusive and upper-exclusive, so exactly 6.00 scores 5. The 0 is not
a band row: it says the register holds nothing, which is a different statement from "low
cover". A pooled CFA market scores nothing at all — there is no national figure to score.
This does not yet feed any composite; the composite methodology is being restructured
with the indicators separated out.

Combination grid [PROVISIONAL]:

| Reserves | FX unavailability Low | Medium | High |
|---|---|---|---|
| > 6 months | 5 | 4 | 3 |
| 4 – 6 months | 4 | 3 | 2 |
| < 4 months | 3 | 2 | 1 |

Both sub-inputs are shown in the dashboard: reserve adequacy (capacity) and convertibility
(permission) answer different questions, and a blended score conveys neither.

**Pooled reserves.** WAEMU members (Benin, Burkina Faso, Côte d'Ivoire, Guinea-Bissau, Mali,
Niger, Senegal, Togo) hold their reserves at the BCEAO; CEMAC members (Cameroon, Central
African Republic, Chad, Congo, Equatorial Guinea, Gabon) at the BEAC. A national reserves
figure for these is not a national fact.

**[Amended 2026-09-14.]** The register used to show "pooled" and withhold the number. It now
shows and scores the published figure exactly as for any other market, and carries the caveat
as a note beside it: *"Reserves are pooled at the BCEAO/BEAC. A national months-of-cover figure
for a member is not a national fact, so the figure above is a national estimate."* The
reasoning has not changed, only its placement — withholding the number hid data the source does
publish. An analyst entry of the union-level cover still replaces it.

**Measured volatility** (display, not yet scored): the annualised standard deviation of the
exchange rate's log returns over **3 years**, with the 12-month figure shown beside it. Bands
(seed data): < 5% → 5, 5–10% → 4, 10–15% → 3, 15–25% → 2, > 25% → 1.

### Depreciation - Operating Reference v1.0 [ADDED 2026-09-17]

The currency input the Operating Reference pairs with reserve cover in dimension J: the
**worst rolling three-month depreciation against the US dollar in the last 12 months**.

| Worst 3-month depreciation | Score |
|---|---|
| under 2% | 5 |
| 2% to under 5% | 4 |
| 5% to under 10% | 3 |
| 10% to under 20% | 2 |
| 20% and above | 1 |

**How it is measured** [decisions 2026-09-17], `backend/scoring/depreciation.py`:

- **One source, never spliced.** Frankfurter's daily central-bank series, which covers all 54
  markets; the IMF monthly official rate — the series the Operating Reference names
  (data.imf.org, `IMF.STA/ER`, domestic currency per USD, end of period) — where Frankfurter
  has nothing. The IMF figure is shown beside the scored one wherever both exist.
- **Month-end rates, complete months only.** A monthly average would smooth away the moves this
  measures, and the current month is not a month-end until it ends.
- **Share of value lost:** `1 − rate at the start ÷ rate at the end`. A dollar going from 100 to
  125 local units is a 20% loss (the rate rose 25%). Appreciation reads negative and scores 5.
- **The worst window ending in the last 12 complete months.** A window whose start or end month
  has no rate is skipped, never bridged.

Currency-union members share one rate, so every XOF and XAF member carries the same figure
(both francs are pegged to the euro at the same parity, so the two unions coincide too).
**Volatility is kept on screen as context and is not scored.** Not yet in any composite.

## 6. Composite, band, and appetite tier

### Operating Reference v1.0 - bands, K and M [ADDED 2026-09-17]

**Composite bands.** `O = IFS(N >= 4.5 "Excellent", N >= 3.5 "Good", N >= 2.6 "Moderate",
TRUE "High risk")` — four bands, each with the document's qualitative assessment:

| Composite | Band | Qualitative assessment |
|---|---|---|
| 4.5 and above | Excellent | Low country risk. Standard investment process; no country-driven structuring required. |
| 3.5 to 4.4 | Good | Contained country risk. Standard investment process; monitor at the normal cycle. |
| 2.6 to 3.4 | Moderate | Material country risk. Standard process with a country risk annex; FX and repatriation assessment required. |
| under 2.6 | High risk | Severe country risk. IC notification, enhanced structuring and political risk insurance consideration before commitment. |

The former fifth band, "Severe" (1.0–1.5), is removed: at or below 1.5 is the **ExCo
pre-approval appetite tier** in the Operating Reference, a process consequence rather than a band.
Tenths ranges are exactly "at or above" because the composite is rounded to one decimal.

**Dimension K — convertibility and transfer.** The document's "one judgement score", recorded as
two judgements on its written rubric (seeded in `judgement_rubrics`, verbatim) plus one fact:

| Level | Position |
|---|---|
| 5 | No restriction on dividends, capital, interest or fees. No approval step. Hard currency freely available. |
| 4 | Routine repatriation, registration formalities only. No queue, no backlog, no rationing. |
| 3 | Reliable but documentation-heavy, central bank authorisation required. Delays in weeks. Hard currency generally obtainable. |
| 2 | Delays in months, queuing or quantitative limits, or rationed hard currency. Structuring required to achieve exit. |
| 1 | Effectively blocked or subject to case-by-case political approval, or chronic hard currency scarcity. Proceeds may be trapped. |

K is **derived** (`backend/scoring/convertibility.py`): the weaker of convertibility and transfer,
and — standing rule 4 — no higher than 4 where central bank registration at entry is a
precondition of repatriation. Evidence (IMF Article IV, the Group's remittance record) is required
with every entry. **Every market starts unassessed** [decision 2026-09-17]; the previous register's
transfer score and FX convertibility classes are not carried into K.

**Dimension M — expropriation flag.** Standing rule 5:

- the precedent window is **25 years** (seed data, was 10);
- each precedent records **event, sector, source and date** — sector and source are required;
- **a Y flag with no recorded precedent is not valid** [decision 2026-09-17]: it stays on the
  record and on screen, labelled not valid, and does not cap the composite until a precedent is
  logged. On 2026-09-17 this applied to Burkina Faso, DR Congo, Ghana and Mali;
- a voided (undone) precedent never counts — the suggestion query used to count them.

The UNCTAD Investment Dispute Settlement Navigator the document names **cannot be read
automatically**: its `robots.txt` disallows automated research agents by name and the site answers scripts with
HTTP 403. Precedents are looked up in a browser and entered, as the document's own workbook does.

### Rule 2 as written - current rating, else IMF LIC-DSA, else political stability [ADDED 2026-09-17]

Dimension I's rating input, in order:

1. a **current** agency rating: an agency acted within `RATING_CURRENT_MONTHS` (seed, 36) - the
   weakest, as section 3 selects it;
2. otherwise the **IMF LIC-DSA risk of external debt distress** (Lookups table 9: Low 4, Moderate 3,
   High 2, In debt distress 1), from the IMF's *List of LIC DSAs for PRGT-Eligible Countries*
   (saved in references/, parsed by `backend/imports/lic_dsa.py`, recorded as cited analyst
   entries `LIC_DSA_RISK` dated to each DSA's publication);
3. otherwise nothing: I rests on political stability alone, and the gap is recorded.

An analyst rating dated on or after what stands still replaces it. **Oxford's CREDR equivalence and
out-of-date agency ratings no longer score** (decision 2026-09-17, reversing 2026-09-14); they are
shown as information. On the list of 31 March 2026: 16 markets score on the DSA (Djibouti 3.5 -> 3.0,
São Tomé 3.5 -> 3.0, Malawi -> 2.0, Sudan -> 1.8); Algeria, Libya, Eritrea and Equatorial Guinea have
neither and score on political stability alone - Algeria reads 3.5, for the supervisor to review.

### Currency, reserves fallback, expropriation reset - supervisor's v2 [ADDED 2026-09-17]

**Currency limb (her v2 workbook, Scoring!I):** the worst rolling 3-month depreciation score and
the cumulative 36-month depreciation score (table 3b: below 0 = 5, below 15 = 4, below 30 = 3,
below 60 = 2, 60 and above = 1), averaged and rounded down; where one cannot be measured the other
stands alone (Zimbabwe: no rate 36 months back). J = ROUNDDOWN(AVERAGE(reserve cover score,
currency limb)). The three-year annualised volatility is shown and **not scored**.

**36-month measure:** share of value LOST, 1 - rate 36 months earlier / latest rate, on complete
month-ends, the same convention as the 3-month figure. Her v2 prefilled figures read as the rise
in the dollar rate (Ethiopia 193.2 against 65.7 lost); on table 3b that difference moves Egypt and
Nigeria between the 30-60 and 60+ bands. Chosen as the conventional, bounded measure of the loss a
dollar-based investor bears - flagged for her in the check sheet.

**Volatility window is calendar time [fixed]:** 1,095 days used to become 1,095 observations, so
trading-day currencies (the CFA franc, Morocco) were measured over four years or more. 33 markets'
figures moved; the CFA franc reads 4.6 %, not 5.1 %.

**Reserves fallback:** Oxford stays primary while within the 24-month gate; otherwise the NEWEST
fresh figure among FRED, the calculated cover (reported reserves / monthly goods imports, dated to
its older input, refused if implausible) and the World Bank; otherwise the newest out-of-date
figure, flagged STALE_FALLBACK. Only Somalia has none. Different sources compute cover on different
bases, so band disagreements are information, not errors.

**Expropriation:** every flag and event voided on 2026-09-17 by instruction; the workbook flags are
no longer seeded. To be recorded only from sourced precedents.

**Union reserve cover in her v2 (union-rule copy):** BCEAO 6 months (end-October 2025, Fitch via
Ecofin) and BEAC 4.12 months (2025, BEAC July 2026 programming) - both verified.

### Operating Reference v1.0 - trend, appetite tier, and K from the repatriation assessment [ADDED 2026-09-17]

**Trend (section 6)** - a twelve-month overlay (`TREND_WINDOW_DAYS`, seed) that never moves the
composite. Three markers, each comparing today with the window's start:

| # | Marker | Improving | Deteriorating |
|---|---|---|---|
| 1 | Rating action or outlook | band score up, or same band and outlook ranked higher | band score down, or outlook ranked lower (watch negative lowest) |
| 2 | Reserve cover | up by MORE than `TREND_RESERVE_CHANGE_MONTHS` | down by more than it |
| 3 | Currency | no worst 3-month depreciation above `TREND_DEPRECIATION_BREACH_PCT`, following a prior breach | any above it |

P = Improving with >= 2 improving and none deteriorating; Deteriorating the other way round; Stable
otherwise. Edge cases follow the Run workbook's formulas: a marker with no comparison figure is
blank, and P is blank unless all three markers are computable. A named event recorded as
`TREND_OVERRIDE` (value, event, date within the window) overrides P; the computed value stays
visible. Outlook ranks are the `outlook_ranks` seed table; source spellings ("Negative Watch")
are normalised to it.

**Reserve marker is PERIOD ON PERIOD** [fixed 2026-09-17]: the resolved figure against the SAME
source's figure one year before that figure's own date (2025 against 2024, Q3 2025 against Q3
2024). The first version compared "today" with "the figure held a year ago"; Oxford repeats an
annual or quarterly figure across every month, so for 28 markets that compared a figure with
itself and could only read Stable. Where the latest measured figure predates the window, the
comparison is between two earlier periods and the card says LATEST FIGURE PREDATES THE WINDOW.
Oxford's monthly and quarterly requests now start in 2020 (were 2024), so a 2024 latest figure has
a 2023 figure to compare with.

**Appetite tier (section 7)** - `appetite_tiers` seed table, first match in order: ExCo
pre-approval (<= 1.5), Enhanced monitoring (<= 2.5 and Deteriorating), High risk - IC notification
(<= 2.5), Standard.

**K from the repatriation risk assessment** [decision 2026-09-17] - the "Risk Score (1-5)" of the
Master Summary sheet, imported by `backend/imports/repatriation_sheet.py` as analyst assessments
(`REPATRIATION_RISK_SCORE`) dated to the workbook's "Prepared" date. A rubric judgement dated
later replaces it. The five countries whose Q2 is "n/c" (Guinea-Bissau, Sao Tome and Principe,
Somalia, Comoros, Madagascar) are used and flagged as a FLOOR.

### Expropriation precedents - what the permitted sources establish [ADDED 2026-09-18]

The window stays **25 years**, rule 5 (set to ten years on 2026-09-18 and put back the same day by
instruction). A precedent is a **documented seizure or an award that found expropriation**; a pending
claim is context, not a precedent [decision 2026-09-18]. `references/final/
Expropriation_Review_All_54_final.xlsx` carries the evidence for all 54 for review - nothing has been
written to the register, which still holds no active flag or event.

**What the sources allow.** UNCTAD's Investment Dispute Settlement Navigator, which the Operating
Reference names, remains unreadable: its robots.txt disallows automated research agents by name,
across the whole site, so it is not read - not by fetch and not by a browser with a changed user
agent, which would be circumventing an explicit refusal. The US State Department's Investment Climate
Statements carry exactly the right section ("Expropriation and Compensation"), but state.gov answers
403 even for its robots.txt, so permission cannot be established and the source is unused. What is
permitted: the 48 IMF Article IV reports held locally, and the **ICSID case database** (its robots.txt
has one `User-agent: *` block and does not disallow `/cases/`; the list comes from
`/api/all/cases`, 1,158 cases, and the subject and economic sector from each case-detail page).

**Rule 5 applied in full [decision 2026-09-18].** The first pass counted only seizures and awards,
which found four markets in twenty-five years - implausibly few, and the reason was the bar, not the
region. Rule 5 also counts **forced local ownership** and **unilateral contract renegotiation**, and
the wider reading verified two of the firm's own leads from IMF reports: Burkina Faso's 2024 mining
code raised the state's FREE participation from 10 to 15 percent with an option on a further 30
(CR 26/207 p.70), and Mali's 2023 code took "greater state equity, and priority dividends"
(CR 25/255 p.17).

**Seven markets carry a recorded flag**: Burkina Faso, DR Congo, Mali, Niger, Sao Tome, Chad,
Zimbabwe - nine events in all, six cited to IMF Article IV reports and three to the firm's own
register and marked UNVERIFIED (Burkina Faso's mine nationalisations, DR Congo's Gecamines
renegotiations, Zimbabwe's indigenisation programme). Burkina Faso, Niger, Chad and Sao Tome are
capped at 2.5 by the flag; Mali, DR Congo and Zimbabwe already scored below it.

**Zambia was NOT entered**, though the firm's sheet describes the Konkola episode: the sheet gives
the year the mine was returned and never dates the taking, and a date from memory is what this
register exists to prevent. It stays a candidate.

**Result before the widening: four markets had a documented event, 203 ICSID claims sat in the
window, and nothing else was established.**

| Market | Event | Source |
|---|---|---|
| Niger | SOMAIR, SML (mining) and NIGELEC (electricity) nationalised, H2 2025 | IMF CR 26/74 pp. 9, 22, 85 |
| Mali | Exports halted, the top gold producer's inventory seized | IMF CR 25/255 p. 8 |
| Chad | An oil operator's assets nationalised, 2023 | IMF CR 25/236 p. 13 |
| Sao Tome | A Maltese-flagged vessel seized, 2013; the PCA ruled against the state | IMF CR 25/347 p. 78 |

Sao Tome is flagged for confirmation rather than asserted: a vessel detention ruled against the state
is a documented seizure on its face, but whether it is an expropriation precedent for this register is
a judgement worth making out loud. Four candidates were read and rejected with reasons - Nigeria's
bank licence revocation (prudential resolution), **Lesotho's asset seizures (a creditor seizing STATE
assets, the opposite direction)**, tax and criminal confiscation, and two figures of speech.

**A claim is not a finding, and that is the binding limit.** ICSID publishes what was claimed, not what
was decided, so a market with claims and no documented event is left NOT ESTABLISHED, never Y. The
second limit grows with the window: an Article IV report is a snapshot, not a history, so most of the
period back to 2001 is beyond what any current report describes - which is precisely what the UNCTAD
navigator covers and this register cannot read. Six markets (Burundi, Eritrea, Kenya, Mauritius,
Namibia, Seychelles) have no Article IV retrieved and rest on ICSID alone; the sheet says so per row.

### The cumulative 36-month depreciation, verified [ADDED 2026-09-18]

Checked end to end against a second implementation that reads the raw append-only observations,
de-duplicates them itself and re-derives the figure without importing any scoring module:
**54 of 54 markets agree exactly**. The measure is point-to-point, as the supervisor's table 3b
defines it - the latest complete month-end against the month-end 36 months earlier, on one source
chosen whole, as the share of value LOST - and the bands (`<0 -> 5, 0-15 -> 4, 15-30 -> 3,
30-60 -> 2, 60+ -> 1`) are hers. Every market currently measures 2023-08 -> 2026-08 on Frankfurter,
so the window is uniform, current, and not stale anywhere.

**A redenomination is not a currency move** [found and fixed 2026-09-18]. Zimbabwe replaced the ZWL
with the ZiG in April 2024 at about 1:2,500, and the IMF series carries both under one code. Measured
straight through, the 36-month figure reads **-21,341%** - an "appreciation", which lands in the BEST
band. The register was not showing it, because Frankfurter's Zimbabwe series begins after the change
and the missing start month already produced no figure; the IMF series is the fallback, so the trap
was one source outage away. `current_unit()` now drops everything before the last unit break
(`UNIT_BREAK_FACTOR`, a month-on-month step of 3x or more) and returns that break, so the profile can
say the currency was redenominated instead of showing a blank. A genuine devaluation is not a break:
Ethiopia's July 2024 float roughly halved the birr in a month and is still measured.

No score moved - no market currently measures on a series containing a break.

**Where Frankfurter and the IMF disagree, it is the window, not the measurement.** Seven markets land
in different bands between the two sources (Burundi, Sierra Leone, Liberia, DR Congo, Madagascar,
Mozambique, Djibouti). The cause is staleness: the IMF monthly series ends 2025-04 for Sierra Leone
and 2025-08 for Liberia, so its "36 months" covers a different period. Frankfurter is current for all
54 and is the primary source, so the register is unaffected - but a market that ever falls back to the
IMF would silently measure a window ending in the past.

**One question for the supervisor**: the band table's best band is "below 0", so a currency that has
not moved at all against the dollar over three years scores **4**, while one that appreciated by
0.01% scores 5. Djibouti and Eritrea sit on that edge (both are pegged). If the intent was that
stability scores best, the boundary should be "0 or below".

### K reconciled against the IMF Article IV reports - revision 2 [ADDED 2026-09-17]

The repatriation risk assessment was prepared on a substitute source hierarchy, because the AREAER
country chapters sit behind a subscription: its Read Me says so, and its Coverage Note 14 records
that no Article VIII finding was confirmable and that no override was applied to any of the 54.
The Article IV staff reports themselves have now been read - 48 of the 54 markets (47 national
reports plus the CEMAC regional consultation, which is what covers its six members), extracted
verbatim with page numbers into `references/imf_article_iv/`.

The reconciliation moves **four rows, three of them scores**:

| Market | Change | On what |
|---|---|---|
| Angola | Q1 1 -> 2, score 2 -> 1, composite 2.8 | CR 26/94 p.76: exchange restrictions subject to Article VIII - undue delays from rationing, earmarking and prioritisation; a 10 percent tax on cross-border payments and transfers by legal entities, 2.5 percent on individuals; five MCPs; banks obliged to resell 30 percent of export proceeds at a controlled rate. The Q1 assessment rested on the State Department recording no legislative limitation on transferring or repatriating funds. |
| Zimbabwe | Q2 1 -> 2, score 3 -> 2, composite 2.3 | CR 26/104 p.21: the Article VIII restrictions named include **limits on remittances and dividends**, FX rationing and allocation by the RBZ, a tax clearance certificate and limits on converting ZiG to FX; a rolling FX demand backlog is monitored. Q3 stays 0 - inside the window the parallel premium narrowed from about 30 to below 20 percent. |
| Mozambique | Q2 1 -> 2, score 2 -> 1, composite 2.5 | CR 26/45 p.18: two exchange restrictions and an MCP - undue delays in accessing FX and external payment arrears from the prioritisation of FX, and a tax clearance certificate for current payments and transfers. The surrender requirement rose from 30 to 50 percent in April 2025. The report states foreign investors may delay projects fearing difficulties repatriating income and profits. |
| Malawi | Q1 1 -> 2, score unchanged at 1 | CR 25/226 p.112: three exchange restrictions, the first from unavailability and undue delays due to rationing, four MCPs, and a surrender requirement the IMF classes as an outflow CFM. |

**Override bar (1) is MET on nine markets and still not applied**: Angola, Nigeria, Tanzania,
Ethiopia, Libya, South Sudan, Zimbabwe, Mozambique and Malawi. Zimbabwe matters most here - it is
one of the five markets revision 1 tested against the bars and recorded as not meeting them, and
its restrictions are the only ones on the register that name dividends and remittances directly. It is recorded as a finding of fact against each row; applying it is
a decision for the risk function. Nigeria is why the distinction matters - its five Article VIII
restrictions are on travel allowances, mortgages, under-18 allowances, own-funds use and family
living expenses, none of which bears on transferring investment proceeds, so an override would
contradict the framework's own scope rule. Ethiopia is the opposite case: its remaining restriction
is a tax clearance requirement for **dividend repatriation** (CR 26/174 p.31), which also corrects
that row's claim that the central bank approval layer was removed entirely.

**The rule applied is written into the workbook** and does not change the Q definitions: Q1 moves
to 2 only for a formal in-force rule of the kind Q1=2 names that bears on obtaining FX or
transferring proceeds; an approval, registration, documentation or tax-clearance condition stays
Q1=1 even where the IMF classifies it as an Article VIII restriction; Q2 moves only on the report's
own description of rationing, backlogs or delays, never on a premium or a depreciation; Q3 only on
a change inside the 12-month window; silence changes nothing.

**Four watch items, scored unchanged**, each recorded with its quote: the CEMAC consultation's
private-sector complaints of months-long delays in executing dividend transfers (with BEAC's
contrary explanation in the same passage, which is why Q2 stays 1); Algeria's parallel premium
widened from 50 to 70 percent alongside restrictions on some FX transactions; Ghana's maintained
MCPs and a reference-rate spread frequently above 10 percent; and Egypt, where the IMF records no
FX backlogs and a closed spread - Q2 falls to 0 and the score rises to 4 if the 2024-25 State
Department language is retired.

Six markets were not retrieved (Burundi, Eritrea, Kenya, Mauritius, Namibia, Seychelles); their
rows say so and nothing was inferred for them. Eritrea is one of the five the framework flagged as
override-likely, so that question stays open for it. South Africa is the clearest corroboration on
the register: CR 26/34 p.101 states nonresidents are free to repatriate dividends, interest,
profits and the original investment capital - which also supports the CMA baseline applied to
Lesotho, Namibia and Eswatini. Zambia's Article VIII restriction was eliminated in April 2024 and
only MCPs remain, so its bar (1) is not met. Tunisia (2021), Sudan (2020) and Senegal (2023) are cited as background only - too old
to carry a practice finding.

The register reads the newest revision: `backend/imports/repatriation_sheet.py` lists the
revisions newest-first and takes the first that exists, so which workbook is authoritative is a
written decision rather than a folder sort.

**The Run workbook, filled from the platform** - `python -m backend.exports.run_workbook` writes
`..._FILLED_IN_national.xlsx` (every market on national figures; recalculated by Excel it matched
the dashboard on all 54 markets) and `..._FILLED_IN_union_rule.xlsx` (the sheet's union rule kept).
Expropriation columns are left blank by instruction. **Defect found in the workbook's union
rule:** `=Lookups!$B$42` returns 0, not blank, when no union reserve figure is entered, so every
XOF / XAF row scores reserves 1 (the worst band) instead of leaving the dimension blank.

### Operating Reference v1.0 - the composite formula [ADDED 2026-09-17]

Replaces the six-input weighted average (which still carried GDP growth and inflation). The
composite is now methodology **`v2.0.0-operating-reference`**; `v1.0.0-draft` keeps its configs,
band tables and stored history but no longer has composite bands, so it no longer scores.

    I = ROUNDDOWN(AVERAGE(RatingBand, PoliticalStability), 0)
    J = ROUNDDOWN(AVERAGE(ReserveCover, Depreciation), 0)
    K = rubric, weaker limb governs (capped at 4 where entry registration is required)
    L = ROUNDDOWN(AVERAGE(RegulatoryQuality, RuleOfLaw), 0)
    N = MIN(ROUND(AVERAGE(I:L), 1), 2.5 if the expropriation flag is a VALID Y)

| Input | Where it comes from |
|---|---|
| Rating band | §3 selection: weakest current agency rating, Oxford CREDR fallback, flagged stale tiers. An analyst rating dated on or after the selected one stands. |
| Political stability, regulatory quality, rule of law | World Bank WGI absolute score (API), one band table for all three |
| Reserve cover | the resolved months of import cover (§5), banded |
| Depreciation | worst rolling 3-month depreciation, one source's series (Frankfurter, else IMF), banded |
| K | the analyst's convertibility and transfer judgements |
| Flag | the confirmed flag and its validity under rule 5 |

Decisions [2026-09-17]:

- **No composite until all four dimensions exist.** Excel's AVERAGE skips a blank cell, so a
  market with one input would score on that input alone and look complete. Within a dimension a
  missing input leaves the dimension missing too. **The one exception is the document's own
  rule 2:** where no rating exists from any source, I is scored on political stability alone and
  the gap is recorded on screen.
- **ROUND is half-up**, as in Excel (3.25 -> 3.3), not Python's banker's rounding.
- **Only a VALID flag caps.** A Y with no recorded precedent is shown as not valid and does not cap.
- **The composite on screen is computed live** from the same gatherer the engine stores from
  (`backend/operating_reference_inputs.py`), so a K judgement saved a moment ago moves the
  composite at once. The engine (`python -m backend.scoring.engine`, and `run_setup.py`) stores a
  dated snapshot for the history; a market that is no longer complete on that date has the
  snapshot removed.
- **On 2026-09-17 no market has a composite**: K is unassessed everywhere. Every market shows its
  I, J and L; 48 of the 54 have all three.

Not yet built: monetary unions (rule 1), the 36-month rating currency and LIC-DSA (rule 2), the
political stability cap (rule 3), the trend and appetite tiers.



**Composite [CONFIRMED]**: the arithmetic mean of the four dimension scores, one decimal.

**Band [CONFIRMED]**:

| Composite | Band |
|---|---|
| ≥ 4.5 | Excellent |
| 3.5 – 4.4 | Good |
| 2.6 – 3.4 | Moderate |
| ≤ 2.5 | High risk |

**Appetite tier** — the process consequence. It is the risk function's judgment, informed
by the composite band and the expropriation flag, not a mechanical formula. The system
computes a suggested tier; an officer sets the actual tier, with a recorded reason where it
differs. The computed tier never silently overwrites the officer's.

| Tier | Stated rule | Process consequence |
|---|---|---|
| ExCo pre-approval (Severe) | ≤ 1.5 | Group ExCo written pre-approval before IC submission; expropriation flag mandatory; offshore holding structure; PRI assessment; BIT review |
| Enhanced monitoring | ≤ 2.5 and trend deteriorating | No new commitments without CRO clearance; quarterly incident review; country watch brief to IC |
| High risk — IC notification | ≤ 2.5 | Country risk annex mandatory in IC memo; CRO notified before mandate; enhanced structuring; PRI consideration |
| Moderate — standard + annex | 2.6 – 3.4 | Country risk annex in deal memo; FX and repatriation assessment |
| Good — standard | 3.5 – 4.4 | Standard process |
| Excellent — standard | ≥ 4.5 | Standard process |

## 7. Expropriation

Stored as **dated events** — date, instrument, target, compensation status, arbitration
status and outcome, source citation — with the flag derived from them: the system suggests
a flag from the events of the last 10 years, and an officer confirms it. The flag is shown
beside the composite and is not averaged into it. Whether it should act as a gate on the
appetite tier is a pending methodology decision.

## 8. Review cycle and triggers [CONFIRMED]

Quarterly validation by the risk function; scores are indicative until validated. Off-cycle
review triggers:

- Sovereign rating change
- Material political event
- FX move of more than 15% in a quarter
- New investment in the country

## 9. Supporting indicators — not scored

GDP growth, consumer price inflation and the further indicators added from Oxford
Economics, the IMF, FRED and TradingEconomics are ingested and displayed for context, and
are excluded from the composite. Promoting any of them into scoring is a methodology
decision.

## 10. Country universe

**54 countries — all of Africa.** Adding a market is one row in `db/seed.sql` (and its
currency in the Frankfurter mapping); every ingestor reads the country list from the
database. A market without all four scored inputs has no composite, and its other data is
still shown.

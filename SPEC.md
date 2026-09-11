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

- **Refresh data**: `python run_setup.py` again, or one ingestion command, or the Run
  buttons — monthly is enough for most sources; Frankfurter is daily.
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
  ingestion/           one module per data source; base.py = shared run logging
  scoring/             scoring engine and the pure rule functions it uses
  tests/               pytest suite and captured source responses (fixtures/)
db/
  schema.sql           the whole schema: tables, views, constraints
  seed.sql             reference data: countries, indicators, bands, weights, mappings
  bootstrap.py         builds / updates the database from the two files above
frontend/
  app.py               the Streamlit dashboard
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

Four pages: **All Countries** (the register, landing view), **Country Risk Profile** (one
market; all analyst entry happens here), **Change Log** (every analyst entry, with undo),
**Data Ingestion Audit** (source runs, raw payloads, refresh buttons). Each profile section
opens with its score, then its details. A missing composite never hides a market's other
data.

---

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

Rule: only ratings actioned in 2025 or later count; the most recent per agency. Take the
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

**Source completeness.** The rule needs all three agencies. The ratings source in use
carries S&P and Moody's but no Fitch, so a selection built on it is labelled incomplete
(`SovereignSelection.is_incomplete`) and never writes the register without analyst
acceptance. An average of the agencies (such as Oxford's `CREDR`) is not the weakest and
cannot substitute; it is a cross-check only.

## 4. Regulatory change — band table [CONFIRMED]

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
figure for these is not a national fact: the register shows "pooled" instead.

**Measured volatility** (display, not yet scored): the annualised standard deviation of the
exchange rate's log returns over **3 years**, with the 12-month figure shown beside it. Bands
(seed data): < 5% → 5, 5–10% → 4, 10–15% → 3, 15–25% → 2, > 25% → 1.

## 6. Composite, band, and appetite tier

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

"""
One-command setup for the Country Risk Register.

    python run_setup.py

Run it after `python -m pip install -r requirements.txt`. It:

  1. asks once for the two API keys (Oxford Economics, FRED) and saves them
     in .env - press Enter to skip either; the system runs without them and
     only that source stays empty;
  2. builds the database (data/risk_register.db);
  3. loads every data source, one after another, and keeps going if one
     fails - a network hiccup on one source never stops the others;
  4. calculates the composite scores;
  5. prints a summary and the command that starts the dashboard.

Safe to run again at any time: it refreshes the data and never deletes
analyst entries. Keys already saved in .env are kept (it only asks for the
ones that are missing).

Options:
    python run_setup.py --no-prompt   use .env as it is, ask nothing
    python run_setup.py --db-only     build the database, load nothing
"""
from __future__ import annotations

import contextlib
import datetime
import importlib
import io
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
ENV_TEMPLATE = ROOT / ".env.example"

# The register's review date: the starting analyst assessments are dated to it,
# and the scored inputs must have a value on the date that is scored.
SCORING_DATE = "2026-06-01"

# (label, module, class, source code, env key or None). Order matters only for
# speed of feedback: the quick, keyless sources first.
SOURCES = [
    ("World Bank - GDP, inflation", "backend.ingestion.world_bank", "WorldBankIngestor", "WORLD_BANK", None),
    ("World Bank - governance (WGI)", "backend.ingestion.wgi", "WGIIngestor", "WORLD_BANK_WGI", None),
    ("IMF - reserves", "backend.ingestion.imf_il", "ImfInternationalLiquidityIngestor", "IMF_IL", None),
    ("IMF - exchange rates", "backend.ingestion.imf_er", "ImfExchangeRateIngestor", "IMF_ER", None),
    ("IMF - DataMapper ratio", "backend.ingestion.imf_datamapper", "ImfDataMapperIngestor", "IMF_DATAMAPPER", None),
    ("Frankfurter - daily FX", "backend.ingestion.frankfurter", "FrankfurterIngestor", "FRANKFURTER", None),
    ("TradingEconomics - ratings", "backend.ingestion.trading_economics", "TradingEconomicsRatingsIngestor", "TRADING_ECONOMICS", None),
    ("Wikipedia - ratings (S&P, Moody's, Fitch)", "backend.ingestion.wikipedia_ratings", "WikipediaRatingsIngestor", "WIKIPEDIA", None),
    ("TradingEconomics - reserves & imports", "backend.ingestion.trading_economics_macro", "TradingEconomicsMacroIngestor", "TRADING_ECONOMICS_MACRO", None),
    ("Oxford Economics", "backend.ingestion.oxford_economics", "OxfordEconomicsIngestor", "OXFORD_ECONOMICS", "OE_API_KEY"),
    ("FRED", "backend.ingestion.fred", "FredIngestor", "FRED", "FRED_API_KEY"),
]

KEYS = [
    ("OE_API_KEY", "Oxford Economics API key"),
    ("FRED_API_KEY", "FRED API key (free at fredaccount.stlouisfed.org)"),
]


def say(msg=""):
    print(msg, flush=True)


# ------------------------------------------------------------------ checks
def check_python():
    if sys.version_info < (3, 11):
        sys.exit(f"Python 3.11 or newer is required - this is {sys.version.split()[0]}.\n"
                 "Install it from https://www.python.org/downloads/ and run again.")


def check_packages():
    missing = []
    for pkg in ("streamlit", "pandas", "plotly", "httpx", "requests", "bs4", "lxml",
                "dotenv", "pydantic_settings"):
        try:
            importlib.import_module(pkg)
        except ImportError:
            missing.append(pkg)
    if missing:
        sys.exit("Some packages are not installed: " + ", ".join(missing) + "\n"
                 "Run this first, then run setup again:\n\n"
                 "    python -m pip install -r requirements.txt\n")


# -------------------------------------------------------------------- keys
def read_env():
    values = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def write_key(name, value):
    """Set one KEY=value line in .env, keeping every other line as it is."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == name and not line.lstrip().startswith("#"):
            lines[i] = f"{name}={value}"
            break
    else:
        lines.append(f"{name}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_keys(prompt: bool):
    if not ENV_FILE.exists():
        if ENV_TEMPLATE.exists():
            ENV_FILE.write_text(ENV_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            ENV_FILE.write_text("DATABASE_PATH=data/risk_register.db\n", encoding="utf-8")
    env = read_env()
    for name, label in KEYS:
        if env.get(name):
            say(f"  {label}: already saved")
            continue
        if prompt and sys.stdin.isatty():
            value = input(f"  {label} (press Enter to skip): ").strip()
            if value:
                write_key(name, value)
                say("    saved to .env")
            else:
                say("    skipped - this source will stay empty")
        else:
            say(f"  {label}: not set - this source will be skipped")
    # Make the saved keys visible to the ingestors in THIS run.
    for name, _ in KEYS:
        value = read_env().get(name)
        if value:
            os.environ[name] = value


# ---------------------------------------------------------------- the work
def last_run_status(source_code):
    from backend.db import get_db_connection
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            # rowid: runs are inserted in order, so the highest is the latest.
            cur.execute("SELECT status FROM ingestion_runs WHERE source_code = ? "
                        "ORDER BY rowid DESC LIMIT 1;", (source_code,))
            row = cur.fetchone()
            return row[0] if row else None
    except Exception:
        return None
    finally:
        conn.close()


def run_source(label, module, cls, code, key):
    if key and not os.environ.get(key):
        return "skipped (no key)", 0.0
    t0 = time.time()
    try:
        ingestor = getattr(importlib.import_module(module), cls)()
        # The ingestors print a line per country; keep the setup output
        # readable by capturing it. Their full log is kept in the database
        # and shown on the dashboard's Data Ingestion Audit page.
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            ingestor.run_sync()
    except Exception as exc:          # never let one source stop the rest
        return f"failed ({type(exc).__name__}: {str(exc)[:80]})", time.time() - t0
    status = last_run_status(code)
    return ("ok" if status == "SUCCESS" else f"finished with status {status}"), time.time() - t0


def calculate_scores():
    from backend.db import get_db_connection
    from backend.scoring.engine import ScoringEngine
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""SELECT m.version FROM methodologies m
                           WHERE EXISTS (SELECT 1 FROM tier_thresholds t
                                         WHERE t.methodology_version = m.version)
                           ORDER BY m.created_at DESC LIMIT 1;""")
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return 0
    from backend.scoring.engine import (
        OPERATING_REFERENCE_VERSION, calculate_operating_reference)
    if row[0] == OPERATING_REFERENCE_VERSION:
        # Scored as of TODAY: every input is read live from the sources, and
        # a market missing any dimension is simply not stored.
        return len(calculate_operating_reference(datetime.date.today(), row[0])["stored"])
    # Markets missing a scored input are skipped by the engine, which prints a
    # line for each - expected, and not an error, so it is kept out of view.
    with contextlib.redirect_stdout(io.StringIO()):
        ids = ScoringEngine(row[0]).calculate_all(datetime.date.fromisoformat(SCORING_DATE))
    return len(ids)


def main():
    # A Windows console can default to a code page that cannot print country
    # names such as "Côte d'Ivoire"; never let that stop the setup.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    args = set(sys.argv[1:])

    say("Country Risk Register - setup\n")
    check_python()
    check_packages()

    say("1. API keys")
    ensure_keys(prompt="--no-prompt" not in args)

    say("\n2. Database")
    sys.path.insert(0, str(ROOT / "db"))
    from db.bootstrap import bootstrap
    from backend.config import settings
    with contextlib.redirect_stdout(io.StringIO()):
        bootstrap(settings.database_path, seed=True)
    say(f"  ready: {settings.database_path}")

    if "--db-only" in args:
        say("\nDone (database only).")
        return

    say("\n3. Loading data - about 15 to 20 minutes; each source is independent")
    results = []
    for label, module, cls, code, key in SOURCES:
        say(f"  {label} ...")
        outcome, secs = run_source(label, module, cls, code, key)
        results.append((label, outcome))
        say(f"    {outcome}" + (f"  ({secs:.0f}s)" if secs else ""))

    say("\n4. Repatriation risk assessment (convertibility & transfer)")
    from backend.imports.repatriation_sheet import DEFAULT_PATH, import_scores
    if DEFAULT_PATH.exists():
        from backend.db import get_db_connection
        _c = get_db_connection()
        try:
            _r = import_scores(_c, DEFAULT_PATH)
            say(f"  {len(_r['written'])} written, {len(_r['skipped'])} already held")
            # The reasoning as well as the score: the three question scores,
            # what each was decided on and every source cited, so the profile
            # can show what a market's convertibility score rests on.
            from backend.imports.repatriation_detail import import_detail
            _d = import_detail(_c, DEFAULT_PATH)
            say(f"  assessment detail: {_d['assessments']} markets, "
                f"{_d['questions']} question rows, {_d['sources']} sources")
        finally:
            _c.close()
    else:
        say(f"  skipped - {DEFAULT_PATH.name} not found in references/")

    from backend.imports.lic_dsa import DEFAULT_PATH as DSA_PATH, import_rows, parse_list, read_pdf
    if DSA_PATH.exists():
        from backend.db import get_db_connection
        _c = get_db_connection()
        try:
            _r = import_rows(_c, parse_list(read_pdf(DSA_PATH)), source_name=DSA_PATH.name)
            say(f"  IMF LIC-DSA list: {len(_r['written'])} written, {len(_r['skipped'])} already held")
        finally:
            _c.close()

    say("\n5. Composite scores")
    n = calculate_scores()
    say(f"  {n} markets scored as of {datetime.date.today()} "
        "(a market missing any of the four dimensions - K is entered by an analyst - "
        "is left without a composite, by design)")

    say("\n6. Quarterly score history")
    # Four quarters, each recomputed from the data as it stood at that
    # quarter-end, so a fresh install shows a trend on day one rather than a
    # year later. About ten seconds a quarter, once: the rows are stored and a
    # closed quarter is never recomputed.
    from backend.db import get_db_connection
    from backend.score_history import ensure_history
    from backend.scoring.engine import OPERATING_REFERENCE_VERSION
    _c = get_db_connection()
    try:
        _built = ensure_history(_c, OPERATING_REFERENCE_VERSION)
        say(f"  {len(_built)} quarter(s) built: {', '.join(_built) or 'already held'}")
        # The snapshot Signals compares the next refresh against.
        from backend.operating_reference_inputs import gather_all
        from backend.score_snapshots import record_snapshot
        _stamp = record_snapshot(_c, OPERATING_REFERENCE_VERSION, gather_all(_c))
        say(f"  scores snapshot recorded ({_stamp[:16]})")
    finally:
        _c.close()

    say("\nSummary")
    for label, outcome in results:
        say(f"  {label:<40} {outcome}")
    failed = [label for label, outcome in results if outcome.startswith("failed")]
    if failed:
        say("\n  Some sources failed - usually a network interruption. Run "
            "`python run_setup.py` again,\n  or refresh them from the dashboard's "
            "Data Ingestion Audit page. Everything else works.")
    say("\nStart the dashboard with:\n\n    python -m streamlit run frontend/app.py\n\n"
        "then open http://localhost:8501")


if __name__ == "__main__":
    main()

# Setting up the Country Risk Register on a new Windows PC

Follow this once on the supervisor's machine. Everything is typed into a terminal inside VS Code;
nothing is installed that the dashboard does not need.

**Time:** about 30 minutes of installing, then 15–20 minutes while the market data downloads.
**You will end up with:** the register opening in a browser at `http://localhost:8501`, with its
own database built on that PC from the live sources.

---

## Before you start

| Check | How | If it fails |
|---|---|---|
| Windows 10 or 11, 64-bit | Settings → System → About | Nothing below works on 32-bit Windows |
| You can install software | Try any install; Windows asks for an administrator password | Ask IT to install Python, Git and VS Code, then start at step 4 |
| Internet access to public APIs | Open <https://api.worldbank.org/v2/country/TUN?format=json> in a browser | A corporate proxy or firewall will block the data load. IT must allow `api.worldbank.org`, `api.frankfurter.dev`, `sdmxcentral.imf.org`, `api.stlouisfed.org`, `services.oxfordeconomics.com`, `tradingeconomics.com`, `theglobaleconomy.com` |
| The supervisor can see the repository | Open <https://github.com/wadiiselman/country-risk-register-copy> signed in as her | **The repository is private.** See step 4 — she must be added as a collaborator first, or use the ZIP route |
| The two API keys | Oxford Economics (subscription) and FRED (free) | Not blocking. Without them the register runs and those two sources stay empty — see step 7 |

> **"Visual Studio" and "Visual Studio Code" are different products.** This project needs
> **Visual Studio Code** — the small, free editor. Visual Studio (the large IDE for C# and C++)
> is not needed and will not help.

---

## Step 1 — Install Python

**Version 3.11 or newer** is required; the project is developed on 3.12.

1. Download: <https://www.python.org/downloads/windows/> — the button at the top, or any
   3.11/3.12/3.13 release under **Stable Releases** → *Windows installer (64-bit)*.
2. Run the installer.
3. **On the first screen, tick "Add python.exe to PATH".** It is at the bottom and is *not*
   ticked by default. Without it every command below fails with *"python is not recognised"*.
4. **Install Now**. If the final screen offers **"Disable path length limit"**, click it.

**Check it**, in PowerShell (Start menu → type *PowerShell*):

```powershell
python --version
python -m pip --version
```

Expect `Python 3.12.x` (or 3.11+) and a `pip` line. If the Microsoft Store opens instead, Python
is not on PATH: re-run the installer → **Modify** → tick the PATH box.

---

## Step 2 — Install Git

1. Download: <https://git-scm.com/download/win> ("64-bit Git for Windows Setup").
2. Run it and accept every default — **Next** through all the screens.

```powershell
git --version
```

---

## Step 3 — Install Visual Studio Code

1. Download: <https://code.visualstudio.com/download> → **Windows x64 User Installer**.
2. During install, tick **Add "Open with Code" action to Windows Explorer directory context
   menu** and **Add to PATH**.

### What to check inside VS Code

Command Palette is **Ctrl+Shift+P**.

| Check | Where | What you want |
|---|---|---|
| Terminal works | **Terminal → New Terminal** (``Ctrl+` ``) | A PowerShell prompt at the bottom |
| Python is visible | **Python: Select Interpreter** | A list containing Python 3.11+ |
| Git is visible | **Source Control** icon in the left bar | No "install git" warning |

### Extensions to install

Extensions icon (four squares) → search → **Install**.

| Extension | Publisher | Why |
|---|---|---|
| **Python** | Microsoft | Runs and debugs Python, finds the virtual environment. Brings Pylance with it. |
| **Pylance** | Microsoft | Code intelligence — confirm it is enabled. |
| **GitHub Pull Requests** | GitHub | Signs VS Code into GitHub, which is how a **private** repository is cloned without tokens or SSH keys. |
| **SQLite Viewer** (optional) | alexcvzz / Florian Klampfer | Opens `data/risk_register.db` to look at the tables. Useful, not required. |

Nothing else is needed.

---

## Step 4 — Get the project onto the PC

The repository is **private**, so an anonymous clone fails with `repository not found`.

### Route A — clone from GitHub (recommended; allows updates later)

**First, from your own GitHub account**, add her once:
GitHub → the repository → **Settings** → **Collaborators** → **Add people** → her username →
she accepts the emailed invitation.

Then on her PC, in VS Code:

1. **Ctrl+Shift+P** → **Git: Clone**.
2. Paste `https://github.com/wadiiselman/country-risk-register-copy.git`
3. Choose a folder — for example `C:\Projects`. **Avoid OneDrive-synced folders** (Desktop and
   Documents often are): OneDrive locks the SQLite file while it uploads and the dashboard then
   reports *database is locked*.
4. Sign in to GitHub in the browser window VS Code opens.
5. **Open** the cloned folder when prompted.

### Route B — no GitHub account for her

On **your** PC: repository page → green **Code** button → **Download ZIP**. Copy it across,
right-click → **Extract All**, then **File → Open Folder** in VS Code. She cannot pull updates
this way; you repeat the copy each time.

---

## Step 5 — Create the virtual environment

In VS Code, with the project folder open, **Terminal → New Terminal**:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

The prompt now starts with `(.venv)`. **That prefix must be there whenever you run the project.**

> **If you see "running scripts is disabled on this system"**, run this once and activate again:
>
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```
>
> Answer **Y**. It affects only the current user.

Then **Ctrl+Shift+P** → **Python: Select Interpreter** → choose the one whose path contains
`.venv` (marked *Recommended*). New terminals will activate it by themselves.

---

## Step 6 — Install the packages

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

A few minutes. Yellow warnings are fine; a red `ERROR` is not.

---

## Step 7 — Build the database and load the data

```powershell
python run_setup.py
```

This one command does everything:

1. checks the Python version and the packages;
2. creates `.env` and **asks for two API keys** — press **Enter** to skip either:
   - **Oxford Economics** — a subscription key. Without it the Oxford series (reserve cover,
     the rating average, the risk scores) stay empty.
   - **FRED** — free, from <https://fredaccount.stlouisfed.org/apikeys>. Without it the FRED
     reserve series stays empty.
   Everything else is free and needs no key;
3. builds the database from `db/schema.sql` and `db/seed.sql`;
4. runs every ingestion source in turn — **each one independently, so a failure never stops the
   rest** — and prints a summary line per source;
5. imports the two reference files in `references/` (the IMF debt-sustainability list, and the
   repatriation assessment that supplies the convertibility score);
6. calculates the composite scores;
7. builds the **last four quarters of score history**, so the trend and the Signals page work
   from day one.

**Expect 15–20 minutes**, most of it in step 4. A source reported as failed is usually a network
interruption — run `python run_setup.py` again; it never rebuilds what is already there.

---

## Step 8 — Run the dashboard

```powershell
python -m streamlit run frontend/app.py
```

A browser tab opens at **<http://localhost:8501>**. If it does not, copy that URL from the
terminal into a browser.

- **To stop it:** click into the terminal and press **Ctrl+C**.
- **Another port:** add `--server.port 8502`.

### Or without a terminal: the desktop icon

For someone who does not use a terminal, do this once:

1. In the project folder, double-click **`Create desktop shortcut.bat`**. A **Country Risk
   Dashboard** icon, with the firm's logo, appears on the desktop.
2. From then on, **double-click the icon**. A black window opens and the dashboard opens in the
   browser. The very first time it can take a few minutes while it installs what it needs.

- **Keep the black window open** while using the dashboard; closing it stops the dashboard.
- Double-clicking the icon while the dashboard is already open just brings the browser back to it.
- If something is missing (Python, the database), the black window says what, in plain words.
- The icon runs `Start Risk Dashboard.bat`, which finds Python (the project's `.venv` first,
  then Python 3.12) and runs `start_dashboard.py`. Neither needs editing if the folder moves.

---

## Step 9 — Check it actually works

| # | Do this | Expect |
|---|---|---|
| 1 | The page loads | The AfricInvest logo at the top of the sidebar, then **All Countries** with a table of markets, composite scores and bands |
| 2 | Look at the filters | Search, region, band, appetite tier, trend, expropriation — and a *worklist* row with one control per indicator |
| 3 | Open **Indicators by source** under the table | Each publisher's own figure side by side |
| 4 | Open **Methodology** and pick an indicator | An explanation with the band table underneath |
| 5 | Click a row in the table | That market's **Country Risk Profile** opens |
| 6 | On the profile: composite and trend at the top, **Details** expander | Four dimension scores inside it |
| 7 | Open the **Convertibility & transfer** tab | Three question scores, sources, and a copyable re-check prompt |
| 8 | Go to **Old Edits** | Every analyst entry for the chosen market, newest first, each with **Undo** |
| 9 | Go to **Configuration** | Which configuration scores which market, the indicator table with weights totalling 100.00%, and **Rules used** |
| 10 | Go to **History** | A quarter picker, the register as it stood that quarter, and the quarter-end countdown |
| 11 | Go to **Signals** | Critical / Material / Minor counts, *Since the last refresh*, and indicator alerts for every market |
| 12 | Go to **Data Ingestion Audit** | *Source health* at the top, then one row per source with its last run and the refresh button |
| 13 | Stop (Ctrl+C) and start again | Everything is still there |

If the composite column is empty for every market, step 7's data load did not finish — run
`python run_setup.py` again and read the summary.

---

## Running it on any later day

```powershell
.\.venv\Scripts\Activate.ps1
python -m streamlit run frontend/app.py
```

Or double-click the **Country Risk Dashboard** icon on the desktop (Step 8).

**The market data refreshes by itself**: each time the dashboard opens, the sources that are due are
refreshed in the background. When the line at the top says *The update is done*, click **Update the
page**.

**To refresh every source at once**, either press **Refresh all sources and recalculate** at the top of
the *Data Ingestion Audit* page, or run `python run_setup.py` again in a terminal. Both run every
source, recalculate the scores, and record them against the current quarter.

> **Refresh before a quarter ends.** Whatever was last calculated inside a quarter is what the
> register keeps as that quarter's history. A closed quarter is recomputed only when a source
> later publishes better data for it. The *History* page counts down to the quarter end and
> turns red in the last fortnight.

**To get your latest changes from GitHub** (Route A only):

```powershell
git pull
python -m pip install -r requirements.txt     # if requirements.txt changed
python run_setup.py                           # if the schema changed
```

Restart Streamlit after an update: it reloads the page script but keeps the backend modules it
has already imported, so an `ImportError` straight after a pull means it needs a restart.

---

## What lives where, and what to back up

| Path | What it is | In GitHub? |
|---|---|---|
| `data/risk_register.db` | Every observation, score and analyst entry | **No** — rebuildable, but her entries are not |
| `.env` | The two API keys | **No** — never share it |
| `references/` | The IMF debt-sustainability list and the repatriation assessment | Yes — the code reads both |
| everything else | The application code | Yes |

**Back up `data/risk_register.db` while the dashboard is stopped.** Ingested data can be rebuilt
from the sources; analyst entries — overrides, assessments, expropriation events, undo history —
exist only there.

---

## Troubleshooting

| What you see | What it means | Fix |
|---|---|---|
| `python : The term 'python' is not recognised` | Python is not on PATH | Re-run the installer → **Modify** → tick **Add python.exe to PATH** → restart VS Code |
| The Microsoft Store opens when you type `python` | Windows' placeholder is answering | Settings → Apps → *App execution aliases* → turn **off** both `python.exe` entries |
| `running scripts is disabled on this system` | PowerShell execution policy | `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`, answer **Y** |
| `ModuleNotFoundError` | The virtual environment is not active | Check the prompt shows `(.venv)`, then `python -m pip install -r requirements.txt` |
| `streamlit : The term 'streamlit' is not recognised` | Called directly instead of through Python | Always `python -m streamlit run frontend/app.py` |
| `remote: Repository not found` | Private repository, PC not signed in | Step 4, Route A — collaborator invitation, then sign in inside VS Code |
| A source says "failed" in the setup summary | Usually a network interruption; sometimes a proxy | Run `python run_setup.py` again — other sources are unaffected. If it always fails, check the URL list in *Before you start* with IT |
| Oxford or FRED fails immediately | Missing or wrong key | Edit `.env`, or run `python run_setup.py` again and enter it |
| No composite for any market | The data load did not finish, or the repatriation workbook is missing | `python run_setup.py`; confirm `references/final/` still holds the assessment workbook |
| `Port 8501 is already in use` | Already running elsewhere | Close that terminal, or `--server.port 8502` |
| `database is locked` | OneDrive is syncing the folder, or two copies are running | Move the project to `C:\Projects\`; run only one |
| `ImportError: cannot import name ...` right after a pull | Stale modules in a running Streamlit | Stop it (Ctrl+C) and start it again |
| The register loads slowly the first time | It reads the exchange-rate series for 54 markets | Normal — it is cached for five minutes afterwards |

---

## If you need to hand this to someone else

Everything above repeats on any Windows PC. The only machine-specific parts are the GitHub
sign-in (step 4) and the two API keys (step 7); the keys live in `.env`, which is never committed
and must not be sent by email.

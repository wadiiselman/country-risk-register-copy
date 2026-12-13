# Setting up the Country Risk Dashboard on a new PC

How to install the dashboard on a colleague's Windows PC so that she opens it every day with
**one double-click** — no terminal, no code. In two parts:

- **Part A — Rehearsal on Wadii's PC** (30 minutes): the whole installation run once, start to
  finish, on a PC that already has Python and Git — so any surprise is fixed before the visit.
- **Part B — Installation on Kalthoum's new PC** (30–40 minutes).

**How it works.** The code comes from GitHub. The **register itself** — every score, the
quarterly history, the expropriation flags and events, every analyst entry — lives in one
database file, the **`data`** folder, which is never put on GitHub. It is carried over through
**OneDrive**, so she starts with exactly Wadii's register.

> **One rule throughout:** OneDrive is only the *carrier*. The dashboard itself must live in
> **`C:\Projects`**, never in a OneDrive-synced folder (Desktop and Documents often are): OneDrive
> locks the database while it uploads and the dashboard fails with *"database is locked"*.

---

## Part 0 — Preparation on Wadii's PC (do this first)

### 0.1 Keys

- **FRED (new key, free, 2 minutes):** open **<https://fredaccount.stlouisfed.org/apikeys>** → sign
  in → **Request API Key** → one-line description (*"Country risk register – internal
  dashboard"*) → submit → copy the 32-character key. If the link does not open:
  **<https://fred.stlouisfed.org>** → **My Account** (top right) → **API Keys**.
- **Oxford Economics:** the firm's subscription key. Have it where you can paste it from on her
  PC (e.g. a password manager on your phone). **Never send it by email or chat.**

### 0.2 GitHub access for Kalthoum

1. If she has no GitHub account, she creates one (free) at **<https://github.com/signup>**.
2. Open **<https://github.com/wadiiselman/country-risk-register-copy/settings/access>** →
   **Add people** → her GitHub username or email → **Add to repository**.
3. She **accepts the invitation** from GitHub's email (or <https://github.com/notifications>).
   **Before the visit** — cloning fails until she has.

### 0.3 Put the register's data on OneDrive (10 minutes)

Only **one file** goes on OneDrive: **`risk_register.db`**, which holds the whole register.

1. Open the dashboard (the one you use every day), go to **Data Ingestion Audit** and press
   **Refresh all sources and recalculate**, so the register is current.
2. **Close every dashboard window** (its black window, or Ctrl+C in the terminal running it). The
   database must not be open while it is copied. If in doubt, restart the PC.
3. Open your register's **`data`** folder. Check that the **`risk_register.db-wal`** file is
   gone or shows **0 KB**. If it is bigger, the dashboard is still open: go back to step 2.
4. In File Explorer, open your **OneDrive** folder and create a folder named
   **`Country Risk transfer`**.
5. Copy **only `risk_register.db`** (about 200 MB) into it, giving you
   `OneDrive\Country Risk transfer\risk_register.db`.
   **Do not copy** the `.bak-…` files (old backups), the `-wal` / `-shm` files, or the
   **`.env`** file, which holds your own keys.
6. Wait until OneDrive shows the file as synced (green tick ✓ in File Explorer).
7. Right-click **`risk_register.db`** → **Share** → enter **Kalthoum's work email** → set it to
   **Can view** → **Send**.

### 0.4 Ask IT now, not on the day

- Can Python and Git be installed on her PC? (They need administrator rights.)
- Does her network allow **github.com**, **pypi.org** and **files.pythonhosted.org** (the first
  start downloads the dashboard's packages from there), and the data sources (World Bank, IMF,
  FRED, Oxford Economics, Frankfurter, TradingEconomics, Wikipedia)?

---

## Part A — Rehearsal on Wadii's PC (30 minutes)

The same steps Kalthoum's PC will go through, in a separate test folder. Python and Git are
already installed here, so it starts at the clone.

### A.1 Close your own dashboard first

Close its black window (or Ctrl+C in its terminal). **Important:** if your dashboard is still
running, the test will simply open *it* and prove nothing.

### A.2 Check Python and Git

Press the **Windows key**, type **PowerShell**, press **Enter**, then paste:

```powershell
py -3.12 --version
git --version
```

Both should print a version number.

### A.3 Clone into C:\Projects

```powershell
mkdir C:\Projects -Force
cd C:\Projects
git clone https://github.com/wadiiselman/country-risk-register-copy.git
```

Keep PowerShell open.

### A.4 Bring the data down from OneDrive — exactly as she will

1. In a browser, go to **<https://onedrive.live.com>** (or your company's OneDrive web page),
   open **`Country Risk transfer`** and select **`risk_register.db`** → **Download**. It lands in
   **Downloads**.
2. In `C:\Projects\country-risk-register-copy`, right-click → **New** → **Folder** → name it
   **`data`**.
3. Move **`risk_register.db`** from **Downloads** into that **`data`** folder.
4. **Check the path:** it must be
   `C:\Projects\country-risk-register-copy\data\risk_register.db`, and the file must be about
   200 MB. A few KB means the download did not finish.

### A.5 First start

In File Explorer, open `C:\Projects\country-risk-register-copy` and double-click
**`Start Risk Dashboard.bat`** — *not* "Create desktop shortcut", which would point your own
desktop icon at this test folder.

The black window installs the environment (a few minutes), warns *No .env file* (expected),
shows **Register database: 54 markets**, and opens the dashboard. Then **close the black window**.

### A.6 Keys

In PowerShell:

```powershell
cd C:\Projects\country-risk-register-copy
.\.venv\Scripts\python.exe run_setup.py --db-only
```

Paste the **Oxford** key, Enter; paste the **new FRED** key, Enter (this also tests the new key).
It ends with *Done (database only)*.

### A.7 Check it

Double-click **`Start Risk Dashboard.bat`** again, then:

| Check | Expected |
|---|---|
| **All Countries** | The same scores and bands as your everyday dashboard |
| **History** | The same quarters |
| **Data Ingestion Audit → Refresh all sources and recalculate** | Runs every source — proves the keys and the network |

### A.8 Clean up

1. Close the black window.
2. Delete **`C:\Projects\country-risk-register-copy`** (it holds a copy of the register and a
   `.env` with keys).
3. Delete `risk_register.db` from **Downloads** if it is still there.
4. Start your everyday dashboard again as usual.

If anything in Part A did not go as written, fix it (or send a photo of the black window) before
going to her PC.

---

## Part B — Installation on Kalthoum's new PC (30–40 minutes)

### B.1 Install Python 3.12 (5 minutes)

1. Open **<https://www.python.org/downloads/windows/>** → under the latest **Python 3.12**
   release, click **Windows installer (64-bit)**.
2. Run it. On the **first screen**: ✅ **tick "Add python.exe to PATH"** (the box at the bottom —
   easy to miss), then **Install Now** → **Close**.

### B.2 Install Git (3 minutes)

1. Open **<https://git-scm.com/downloads/win>** → **64-bit Git for Windows Setup**.
2. Run it, click **Next** on every screen (the defaults are right) → **Install** → **Finish**.

### B.3 Clone into C:\Projects (2 minutes)

Press the **Windows key**, type **PowerShell**, press **Enter**, then paste, one line at a time:

```powershell
mkdir C:\Projects -Force
cd C:\Projects
git clone https://github.com/wadiiselman/country-risk-register-copy.git
```

A browser window asks to **sign in to GitHub** — sign in with **her** account → **Authorize**.
When it finishes, **keep PowerShell open**.

> Only if you had to sign in with *your* account instead: afterwards, press the Windows key →
> **Credential Manager** → **Windows Credentials** → **git:https://github.com** → **Remove**.

### B.4 Bring the data down from OneDrive (5 minutes)

1. Open the **share email** from Wadii (*"… shared 'risk_register.db' with you"*) → open the
   link in the browser → **Download**. The file lands in **Downloads**.
2. In `C:\Projects\country-risk-register-copy`, right-click → **New** → **Folder** → name it
   **`data`**.
3. Move **`risk_register.db`** from **Downloads** into that **`data`** folder.
4. **Check the path** is `C:\Projects\country-risk-register-copy\data\risk_register.db` and the
   file is about 200 MB.

> Do **not** open the dashboard from the OneDrive or Downloads copy — only from `C:\Projects`.

### B.5 Desktop icon and first start (5 minutes)

1. In `C:\Projects\country-risk-register-copy`, double-click **`Create desktop shortcut.bat`** →
   press any key. A **Country Risk Dashboard** icon with the AfricInvest logo is on the desktop.
2. Double-click the **icon**. The black window:

| What it shows | What you do |
|---|---|
| *No environment yet – creating one … Installing what the dashboard needs* | Wait (a few minutes, this time only) |
| *No .env file …* (a warning) | Nothing — the keys come next |
| *Register database: 54 markets* | The data from B.4 was found |
| *Starting the dashboard…* | The dashboard opens in the browser |

3. Check it opened, then **close the black window**.

### B.6 Her API keys (2 minutes)

In the PowerShell window from B.3:

```powershell
cd C:\Projects\country-risk-register-copy
.\.venv\Scripts\python.exe run_setup.py --db-only
```

Paste the **Oxford** key → Enter; paste the **FRED** key → Enter. It ends with
*Done (database only)*. The keys are saved in `.env` **on her PC only**; `--db-only` loads no data
and leaves the register exactly as copied.

> To paste into PowerShell or the black window: **right-click** inside it.

### B.7 Check it works (5 minutes)

Double-click the **icon**, then:

| Check | Expected |
|---|---|
| **All Countries** | The same scores and bands as on Wadii's PC |
| Click a country | Its **Country Risk Profile** opens |
| **History** | The same quarters as on Wadii's PC |
| **Data Ingestion Audit → Refresh all sources and recalculate** | Runs every source — proves her keys and her network |

### B.8 Tidy up

- Delete `risk_register.db` from her **Downloads** if it is still there.
- On Wadii's PC: once her dashboard works, **stop sharing** `risk_register.db` (right-click →
  **Manage access**) and delete the `Country Risk transfer` folder. It holds the firm's register.

---

## Part C — What to tell her

- **To open the dashboard:** double-click the **Country Risk Dashboard** icon.
- **Keep the black window open** while using it. Closing it stops the dashboard.
- Double-clicking the icon when it is already open simply brings it back.
- **To refresh the data:** *Data Ingestion Audit* → **Refresh all sources and recalculate**
  (several minutes). At least **once before each quarter ends** — the last calculation inside a
  quarter is the one kept as that quarter's history.
- **Her work is stored in `C:\Projects\country-risk-register-copy\data`.** Ask IT to back that
  folder up (while the dashboard is closed).

---

## Part D — If something goes wrong

| Problem | Fix |
|---|---|
| *"Python is not installed on this computer"* | Python was installed without **Add python.exe to PATH**: run its installer again → **Modify** → tick **Add Python to environment variables** (or reinstall, B.1). |
| `git` is not recognised | Close PowerShell and open a new one after installing Git. |
| GitHub says *Repository not found* | Her account has no access yet — she accepts the invitation (0.2), then run `git clone` again. |
| The black window asks *"Build it now?"* | The `data` folder is not where it should be. Close the window, check the path (B.4 step 5), double-click again. |
| *"database is locked"* | The project is in a OneDrive folder, or the dashboard is open twice. Keep it in `C:\Projects`, open it once. |
| The package installation fails (network or proxy error) | Her network blocks pypi.org — ask IT (0.4). |
| The black window shows **PROBLEM** / **WHAT TO DO** | Follow it; if unclear, photograph the window and send it to Wadii. |
| *Another program is already using port 8501* | Restart the PC, then double-click the icon. |

---

## Part E — Updating her copy later (for Wadii)

When a new version of the code is on GitHub:

1. Close the dashboard's black window on her PC.
2. In **PowerShell**:

   ```powershell
   cd C:\Projects\country-risk-register-copy
   git pull
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe run_setup.py --db-only
   ```

   The last line updates the database's structure **without touching her data or entries**.
3. Double-click the icon.

**Never copy Wadii's `data` folder over hers again** — her own entries since the installation
would be lost.

---

## Alternative — an empty register, without Wadii's data

Only if the data cannot be carried over: skip 0.3 and B.4. At the first double-click the black
window asks *"Build it now?"* → type **`y`** → paste the Oxford and FRED keys when asked (B.6 is
then not needed). It downloads every source and builds the last four quarters, about **15–20
minutes**. It will **not** have anything entered by hand on Wadii's PC — the expropriation flags
and events (which cap some composites), reviews, overrides, configurations — nor quarters older
than the last four.

---

## Useful links

| | |
|---|---|
| The project on GitHub | <https://github.com/wadiiselman/country-risk-register-copy> |
| Give someone access | <https://github.com/wadiiselman/country-risk-register-copy/settings/access> |
| Python for Windows | <https://www.python.org/downloads/windows/> |
| Git for Windows | <https://git-scm.com/downloads/win> |
| FRED API keys | <https://fredaccount.stlouisfed.org/apikeys> |
| OneDrive on the web | <https://onedrive.live.com> |
| The detailed technical setup | [`final_setup.md`](final_setup.md) |

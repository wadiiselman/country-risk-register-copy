"""
Start the Country Risk Register dashboard. One command, no prior steps.

    python start_dashboard.py

or double-click this file in the project folder.

Written for someone who does not use a terminal. It checks what the dashboard
needs, FIXES what it can fix by itself, and where it cannot, says what to do in
one sentence instead of printing a traceback. It never needs the virtual
environment to be activated first and never needs a particular working
directory: every path is derived from this file's own location.

What it does, in order:

  1. finds the project (this file's folder) and the app;
  2. picks the Python to run with - the project's .venv, or the interpreter
     that started this file if it already has Streamlit - and builds a .venv
     with the requirements installed only if neither is there;
  3. checks the interpreter and that Streamlit is actually importable there;
  4. checks .env exists (a warning, not a stop: the dashboard reads the
     database, and only a data refresh needs the API keys);
  5. checks the database exists and carries the register, and offers to build
     it with run_setup.py if it does not;
  6. if the dashboard is ALREADY running on the port, opens the browser at it
     rather than starting a second one;
  7. starts Streamlit and opens exactly one browser tab.

Deliberately not here: any data ingestion. Starting the dashboard must never
wait on the sources or fail because one of them is down. The dashboard itself
starts a refresh of whatever is due, in the background, once a browser tab is
open (backend/refresh.py); run_setup.py does the first load.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
VENV_DIR = PROJECT_DIR / ".venv"
# Scripts on Windows, bin everywhere else - so this file also runs on a Mac.
VENV_PYTHON = (VENV_DIR / "Scripts" / "python.exe" if os.name == "nt"
               else VENV_DIR / "bin" / "python")

# Which interpreter actually runs the dashboard. Decided in choose_interpreter()
# because it depends on what is on the machine: the project's own .venv if there
# is one, otherwise the interpreter running this file if it already has
# Streamlit, and only failing both is one built.
PYTHON = VENV_PYTHON

APP_FILE = PROJECT_DIR / "frontend" / "app.py"
ENV_FILE = PROJECT_DIR / ".env"
REQUIREMENTS_FILE = PROJECT_DIR / "requirements.txt"
SETUP_FILE = PROJECT_DIR / "run_setup.py"
DATABASE_FILE = PROJECT_DIR / "data" / "risk_register.db"

HOST = "localhost"
PORT = 8501
URL = f"http://{HOST}:{PORT}"
HEALTH_URL = f"{URL}/_stcore/health"

STARTUP_TIMEOUT_SECONDS = 180.0   # a cold first load reads 54 markets


# --------------------------------------------------------------- output
# Plain ASCII. A Windows console can be on a code page that cannot print an
# em dash, and a launcher that crashes on its own banner is worse than a
# plain one.

def say(message: str = "") -> None:
    print(message, flush=True)


def header() -> None:
    say("=" * 65)
    say("       COUNTRY RISK REGISTER - DASHBOARD")
    say("=" * 65)
    say()


def ask(question: str) -> bool:
    """Yes/no, defaulting to NO, and to no when there is no keyboard.

    Double-clicked there is a console; run from a script or a scheduler there
    may be no stdin at all, and input() would raise instead of answering.
    """
    try:
        return input(f"{question} [y/N]: ").strip().lower().startswith("y")
    except (EOFError, KeyboardInterrupt, OSError):
        # OSError, not just EOFError: a process started with no console at all
        # - a scheduler, a service, a test harness - raises that instead.
        say()
        return False


def stop(message: str, what_to_do: str = "") -> "NoReturn":  # noqa: F821
    say()
    say("PROBLEM")
    say("  " + message)
    if what_to_do:
        say()
        say("WHAT TO DO")
        for line in what_to_do.splitlines():
            say("  " + line)
    say()
    try:
        input("Press Enter to close...")
    except (EOFError, KeyboardInterrupt, OSError):
        pass                     # no console to hold open; just exit
    sys.exit(1)


# --------------------------------------------------------------- checks

def check_project() -> None:
    if not APP_FILE.exists():
        stop(f"The dashboard application is not where it should be:\n  {APP_FILE}",
             "This file must stay in the project folder, next to the\n"
             "'frontend' and 'backend' folders. If it was copied to the\n"
             "Desktop on its own, move it back.")
    say(f"[ok]      Project folder: {PROJECT_DIR}")


def run(command: list[str], what: str) -> None:
    """A subprocess whose failure is reported in words, not a traceback."""
    result = subprocess.run(command, cwd=PROJECT_DIR)
    if result.returncode != 0:
        stop(f"{what} did not finish successfully.",
             "Scroll up for the reason. If it mentions a network or proxy\n"
             "error, reconnect and run this file again.")


def has_streamlit(interpreter: Path) -> bool:
    """Can this interpreter import Streamlit? The only question that matters."""
    try:
        return subprocess.run([str(interpreter), "-c", "import streamlit"],
                              capture_output=True).returncode == 0
    except OSError:
        return False


def choose_interpreter() -> None:
    """Pick the Python that runs the dashboard, and build one only if needed.

    Three situations, in order:

      1. THE PROJECT HAS A .venv - use it. This is the supervisor's machine
         after a first run, and the developer's normal setup.
      2. NO .venv, but the Python running this file already has Streamlit -
         use that. A developer who installed the requirements globally should
         not have a virtual environment built underneath them, and several
         minutes of installing, just for starting the dashboard.
      3. NEITHER - build the .venv and install into it. This is the fresh
         folder the launcher exists for, and the only case that takes time.
    """
    global PYTHON

    if VENV_PYTHON.exists():
        PYTHON = VENV_PYTHON
        say(f"[ok]      Environment:    {VENV_DIR}")
        return

    if has_streamlit(Path(sys.executable)):
        PYTHON = Path(sys.executable)
        say("[ok]      Using the Python that started this file - it already has")
        say(f"          what the dashboard needs. ({sys.executable})")
        return

    say("[ ]       No environment yet - creating one. This happens once and")
    say("          takes a few minutes.")
    run([sys.executable, "-m", "venv", str(VENV_DIR)], "Creating the environment")
    if not VENV_PYTHON.exists():
        stop("The environment was created but has no Python in it.",
             f"Delete this folder and run this file again:\n  {VENV_DIR}")
    PYTHON = VENV_PYTHON
    install_requirements()
    say(f"[ok]      Environment:    {VENV_DIR}")


def install_requirements() -> None:
    if not REQUIREMENTS_FILE.exists():
        stop(f"requirements.txt is missing:\n  {REQUIREMENTS_FILE}",
             "It lists what the dashboard needs. Restore it from the\n"
             "project repository, then run this file again.")
    say("[ ]       Installing what the dashboard needs. This takes a few minutes")
    say("          the first time, and nothing afterwards.")
    run([str(PYTHON), "-m", "pip", "install", "--upgrade", "pip", "--quiet"],
        "Updating pip")
    run([str(PYTHON), "-m", "pip", "install", "-r", str(REQUIREMENTS_FILE), "--quiet"],
        "Installing the requirements")


def check_python_and_streamlit() -> None:
    """The environment must exist AND have Streamlit in it.

    A .venv that exists but is empty is the likelier failure - an interrupted
    install leaves exactly that - and it would otherwise surface as
    'No module named streamlit' from a subprocess, after the checks had all
    said OK.
    """
    try:
        version = subprocess.run([str(PYTHON), "--version"],
                                 capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        stop("The project's Python could not be started.",
             f"Delete this folder and run this file again:\n  {VENV_DIR}\n\n"
             f"Technical detail: {error}")
    say(f"[ok]      {(version.stdout or version.stderr).strip()}")

    probe = subprocess.run([str(PYTHON), "-c", "import streamlit"],
                           capture_output=True, text=True)
    if probe.returncode != 0:
        say("[ ]       Streamlit is not installed in the environment yet.")
        install_requirements()
        probe = subprocess.run([str(PYTHON), "-c", "import streamlit"],
                               capture_output=True, text=True)
        if probe.returncode != 0:
            stop("Streamlit still cannot be loaded after installing.",
                 f"Delete this folder and run this file again:\n  {VENV_DIR}\n\n"
                 f"Technical detail: {probe.stderr.strip()[:400]}")
    say("[ok]      Streamlit is installed.")


def check_environment_file() -> None:
    """A warning, never a stop - and the contents are never printed."""
    if ENV_FILE.exists():
        say("[ok]      .env found.")
    else:
        say("[warning] No .env file. The dashboard will still open and show")
        say("          everything already in the database; refreshing data from")
        say("          Oxford Economics and FRED needs their keys in .env.")


def check_database() -> None:
    """The register must exist, and hold the countries table.

    An empty or half-built file is the failure that reaches the screen as a
    traceback where the register should be, so it is caught here.
    """
    if not DATABASE_FILE.exists():
        say("[warning] The register database has not been built yet.")
        if not SETUP_FILE.exists():
            stop("The database is missing and run_setup.py is not here either.",
                 "Restore run_setup.py from the project repository and run it.")
        say()
        if not ask("Build it now? It downloads the data and takes several minutes"):
            stop("The dashboard cannot open without the database.",
                 f"When you are ready, run:\n  {PYTHON} run_setup.py")
        run([str(PYTHON), str(SETUP_FILE)], "Building the database")
        if not DATABASE_FILE.exists():
            stop("The setup finished but the database was still not created.",
                 "Scroll up for the reason it gives.")

    import sqlite3
    try:
        with sqlite3.connect(f"file:{DATABASE_FILE}?mode=ro", uri=True) as conn:
            markets = conn.execute("SELECT COUNT(*) FROM countries").fetchone()[0]
    except sqlite3.Error as error:
        stop(f"The register database cannot be read:\n  {DATABASE_FILE}",
             f"It may be incomplete. Rebuild it with:\n"
             f"  {PYTHON} run_setup.py\n\nTechnical detail: {error}")
    if not markets:
        stop("The register database is empty - it holds no markets.",
             f"Rebuild it with:\n  {PYTHON} run_setup.py")
    say(f"[ok]      Register database: {markets} markets.")


# --------------------------------------------------------------- the port

def port_is_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        try:
            return sock.connect_ex((host, port)) == 0
        except OSError:
            return False


def dashboard_already_running() -> bool:
    """Is the thing on the port OUR dashboard, or something else?

    Streamlit answers /_stcore/health with 'ok'. Asking is what lets this
    open the browser at a dashboard that is already up, instead of asking a
    non-technical user to decide about a port.
    """
    if not port_is_open(HOST, PORT):
        return False
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=3) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def check_port() -> None:
    if not port_is_open(HOST, PORT):
        say(f"[ok]      Port {PORT} is free.")
        return
    stop(f"Another program is already using port {PORT}, and it is not the "
         f"dashboard.",
         "Close that program and run this file again. If you do not know\n"
         "what it is, restarting the computer clears it.")


# --------------------------------------------------------------- running

def start() -> subprocess.Popen:
    command = [
        str(PYTHON), "-m", "streamlit", "run", str(APP_FILE),
        "--server.address", HOST,
        "--server.port", str(PORT),
        # Streamlit opens a browser itself; headless stops it, so the tab
        # this file opens is the only one.
        "--server.headless", "true",
        "--browser.gatherUsageStats", "false",
    ]
    say()
    say("-" * 65)
    say("Starting the dashboard...")
    say(f"  Address: {URL}")
    say("  It opens in your browser by itself. The first load takes a few")
    say("  seconds because it reads every market.")
    say()
    say("  Sources that are due are refreshed in the background: you can")
    say("  work meanwhile, and the page says when the update is done.")
    say()
    say("  KEEP THIS WINDOW OPEN while you use the dashboard.")
    say("  To stop it: close this window, or press Ctrl+C here.")
    say("-" * 65)
    say()
    return subprocess.Popen(command, cwd=PROJECT_DIR, env=os.environ.copy())


def wait_for_server(process: subprocess.Popen) -> bool:
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False                     # it exited; the error is above
        if dashboard_already_running():
            return True
        time.sleep(0.5)
    return False


def shut_down(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def main() -> None:
    header()

    if dashboard_already_running():
        say("The dashboard is already running - opening it in your browser.")
        say(f"  {URL}")
        webbrowser.open(URL)
        return

    check_project()
    choose_interpreter()
    check_python_and_streamlit()
    check_environment_file()
    check_database()
    check_port()

    process = start()

    if not wait_for_server(process):
        shut_down(process)
        stop("The dashboard did not finish starting.",
             "The reason is in the messages above this box. If it mentions a\n"
             "missing module, delete the .venv folder and run this file again.")

    webbrowser.open(URL)

    try:
        process.wait()
    except KeyboardInterrupt:
        say()
        say("Stopping the dashboard...")
        shut_down(process)
        say("Stopped.")


if __name__ == "__main__":
    main()

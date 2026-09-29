"""The launcher must not fail in the ways it exists to prevent.

start_dashboard.py is the only file the supervisor runs. It is therefore the
one file whose failure has no fallback: a traceback here is a person who
cannot open the register at all, with no terminal to diagnose it in.

These tests cover the decisions, not the Streamlit process - what it does when
the environment is missing, when the database is not built, when something else
holds the port, and when there is no keyboard to answer a question.
"""
import importlib.util
import os
import socket
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "start_dashboard.py"


@pytest.fixture(scope="module")
def launcher():
    """Import it as a module. Everything is behind __main__, so nothing runs."""
    spec = importlib.util.spec_from_file_location("start_dashboard", LAUNCHER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------- paths

def test_every_path_comes_from_the_file_not_the_working_directory(launcher):
    """The supervisor will not be in the project directory, and may double-click
    it from anywhere. A relative path would look fine here and fail there."""
    for attribute in ("PROJECT_DIR", "VENV_DIR", "VENV_PYTHON", "APP_FILE",
                      "ENV_FILE", "REQUIREMENTS_FILE", "SETUP_FILE", "DATABASE_FILE"):
        path = getattr(launcher, attribute)
        assert path.is_absolute(), f"{attribute} is relative: {path}"
        assert str(path).startswith(str(launcher.PROJECT_DIR)), attribute


def test_it_points_at_the_real_app_and_database(launcher):
    assert launcher.APP_FILE == ROOT / "frontend" / "app.py"
    assert launcher.APP_FILE.exists()
    assert launcher.DATABASE_FILE.name.endswith(".db")


def test_the_interpreter_path_matches_this_platform(launcher):
    """Scripts/python.exe on Windows, bin/python elsewhere. Hardcoding either
    makes the file work on one machine and not the next."""
    expected = "Scripts" if os.name == "nt" else "bin"
    assert expected in launcher.VENV_PYTHON.parts


# ------------------------------------------------------------- no keyboard

def test_a_question_with_no_keyboard_answers_no(launcher, monkeypatch):
    """Double-clicked there is a console; started by a scheduler or a script
    there is no stdin, and input() raises instead of returning."""
    def no_stdin(_prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_stdin)
    assert launcher.ask("build it?") is False


def test_a_question_takes_yes(launcher, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _p: "y")
    assert launcher.ask("build it?") is True
    monkeypatch.setattr("builtins.input", lambda _p: "")
    assert launcher.ask("build it?") is False


# ------------------------------------------------------------- the port

def test_a_closed_port_is_not_a_running_dashboard(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "port_is_open", lambda *a: False)
    assert launcher.dashboard_already_running() is False


def test_a_port_held_by_something_else_is_not_our_dashboard(launcher, monkeypatch):
    """Something answers the socket but not Streamlit's health check. Treating
    that as 'already running' would open a browser at another program."""
    monkeypatch.setattr(launcher, "port_is_open", lambda *a: True)
    def refuse(*a, **k):
        raise OSError("not streamlit")
    monkeypatch.setattr(launcher.urllib.request, "urlopen", refuse)
    assert launcher.dashboard_already_running() is False


def test_port_in_use_reports_a_free_port(launcher):
    """A port nothing listens on must read as free, or the launcher would
    refuse to start on a perfectly good machine."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((launcher.HOST, 0))
        taken = probe.getsockname()[1]
        probe.listen(1)
        assert launcher.port_is_open(launcher.HOST, taken) is True
    assert launcher.port_is_open(launcher.HOST, taken) is False


# ------------------------------------------------------------- the database

def test_a_missing_database_is_offered_not_assumed(launcher, monkeypatch, tmp_path):
    """It must never start the dashboard on a database that is not there - that
    reaches the screen as a traceback where the register should be."""
    monkeypatch.setattr(launcher, "DATABASE_FILE", tmp_path / "absent.db")
    monkeypatch.setattr(launcher, "ask", lambda _q: False)
    with pytest.raises(SystemExit):
        launcher.check_database()


def test_an_empty_database_is_refused(launcher, monkeypatch, tmp_path):
    """A file that exists but holds no markets is a half-built database, and
    is the failure that looks like success."""
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).execute("CREATE TABLE countries (iso_code TEXT)")
    monkeypatch.setattr(launcher, "DATABASE_FILE", empty)
    with pytest.raises(SystemExit):
        launcher.check_database()


def test_a_real_database_passes(launcher, monkeypatch, tmp_path):
    good = tmp_path / "good.db"
    conn = sqlite3.connect(good)
    conn.execute("CREATE TABLE countries (iso_code TEXT)")
    conn.execute("INSERT INTO countries VALUES ('TUN')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(launcher, "DATABASE_FILE", good)
    launcher.check_database()          # must not raise


def test_the_database_is_opened_READ_ONLY(launcher):
    """The check must never be able to change the register it is checking."""
    source = LAUNCHER.read_text(encoding="utf-8")
    assert "mode=ro" in source, "check_database must open the register read-only"


# ------------------------------------------------------------- output

def test_nothing_it_prints_needs_a_unicode_console(launcher):
    """A Windows console can be on a code page that cannot print an em dash,
    and a launcher that crashes on its own banner helps nobody."""
    source = LAUNCHER.read_text(encoding="utf-8")
    printed = []
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("say(", 'say("', "stop(")) or '"' in stripped:
            printed.append(line)
    offenders = [l.strip()[:80] for l in printed
                 if any(ord(ch) > 127 for ch in l)]
    assert not offenders, f"non-ASCII in launcher text: {offenders}"


def test_it_never_prints_the_contents_of_env(launcher):
    """The keys live in .env and must not reach a console or a screenshot."""
    source = LAUNCHER.read_text(encoding="utf-8")
    assert "read_text" not in source.split("ENV_FILE")[1][:400]
    assert "OE_API_KEY" not in source and "FRED_API_KEY" not in source


def test_starting_streamlit_suppresses_its_own_browser(launcher):
    """Streamlit opens a tab itself; without headless the user gets two."""
    source = LAUNCHER.read_text(encoding="utf-8")
    assert '"--server.headless", "true"' in source
    assert "gatherUsageStats" in source


# ------------------------------------------------------- choosing a Python

def test_an_existing_venv_is_used(launcher, monkeypatch, tmp_path):
    fake = tmp_path / ("Scripts" if os.name == "nt" else "bin") / "python"
    fake.parent.mkdir(parents=True)
    fake.write_text("")
    monkeypatch.setattr(launcher, "VENV_PYTHON", fake)
    monkeypatch.setattr(launcher, "VENV_DIR", tmp_path)
    launcher.choose_interpreter()
    assert launcher.PYTHON == fake


def test_a_working_system_python_is_used_rather_than_building_a_venv(
        launcher, monkeypatch, tmp_path):
    """A developer who installed the requirements globally must not have a
    virtual environment built underneath them, and several minutes of
    installing, just to start the dashboard."""
    monkeypatch.setattr(launcher, "VENV_PYTHON", tmp_path / "absent" / "python")
    monkeypatch.setattr(launcher, "has_streamlit", lambda _i: True)
    def refuse(*a, **k):
        raise AssertionError("it tried to create a virtual environment")
    monkeypatch.setattr(launcher, "run", refuse)
    launcher.choose_interpreter()
    assert str(launcher.PYTHON) == sys.executable


def test_with_neither_it_builds_one(launcher, monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, "VENV_PYTHON", tmp_path / "absent" / "python")
    monkeypatch.setattr(launcher, "has_streamlit", lambda _i: False)
    built = []
    monkeypatch.setattr(launcher, "run", lambda cmd, what: built.append(cmd))
    with pytest.raises(SystemExit):        # the fake venv has no python in it
        launcher.choose_interpreter()
    assert any("venv" in " ".join(str(c) for c in cmd) for cmd in built), built


def test_has_streamlit_says_no_for_a_path_that_is_not_a_python(launcher, tmp_path):
    missing = tmp_path / "not-a-python"
    assert launcher.has_streamlit(missing) is False

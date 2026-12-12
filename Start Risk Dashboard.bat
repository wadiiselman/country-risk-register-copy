@echo off
rem ---------------------------------------------------------------------------
rem  Double-click to open the Country Risk Dashboard.
rem
rem  It finds Python, then runs start_dashboard.py, which sets everything up the
rem  first time (a few minutes, once) and opens the dashboard in the browser.
rem  KEEP THIS WINDOW OPEN while the dashboard is in use; closing it stops the
rem  dashboard. Works from wherever the project folder is: %~dp0 is this file's
rem  own folder.
rem ---------------------------------------------------------------------------
title Country Risk Dashboard - keep this window open while you use it
cd /d "%~dp0"

set "PY="
rem 1. The project's own environment, once start_dashboard.py has built it.
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
rem 2. Python 3.12 through the Windows launcher - the version the requirements
rem    were tested on - else any Python 3 it knows.
if not defined PY (py -3.12 -c "pass" >nul 2>nul && set "PY=py -3.12")
if not defined PY (py -3 -c "pass" >nul 2>nul && set "PY=py -3")
rem 3. A plain "python", but never the Microsoft Store placeholder, which opens
rem    the Store instead of running anything.
if not defined PY (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PY echo %%P | findstr /i "WindowsApps" >nul || set "PY=%%P"
    )
)

if not defined PY (
    echo.
    echo  Python is not installed on this computer.
    echo  Please ask IT to install Python 3.12 from https://www.python.org
    echo  ^(tick "Add python.exe to PATH" during the install^), then double-click
    echo  this file again.
    echo.
    pause
    exit /b 1
)

%PY% start_dashboard.py
rem start_dashboard.py explains any problem in plain words; keep it on screen.
if errorlevel 1 pause

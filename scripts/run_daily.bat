@echo off
REM Run daily scrapers (Product Hunt + HackerNews). Project dir is auto-detected.
REM Optional: set VENV_PYTHON to your venv python path (e.g. for Task Scheduler).
set PROJECT_DIR=%~dp0..
set PYTHON=python
if defined VENV_PYTHON set PYTHON=%VENV_PYTHON%

cd /d "%PROJECT_DIR%"
"%PYTHON%" main.py --source daily

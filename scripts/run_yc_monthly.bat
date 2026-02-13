@echo off
REM Run YC scraper (monthly). Project dir is auto-detected.
REM Optional: set VENV_PYTHON for Task Scheduler.
set PROJECT_DIR=%~dp0..
set PYTHON=python
if defined VENV_PYTHON set PYTHON=%VENV_PYTHON%

cd /d "%PROJECT_DIR%"
"%PYTHON%" main.py --source yc

@echo off
REM Sanity check: run daily scrapers without writing to Sheets.
REM Use after config or env changes. Requires PRODUCTHUNT_API_KEY in config/.env.
set PROJECT_DIR=%~dp0..
set PYTHON=python
if defined VENV_PYTHON set PYTHON=%VENV_PYTHON%

cd /d "%PROJECT_DIR%"
"%PYTHON%" main.py --source daily --dry-run

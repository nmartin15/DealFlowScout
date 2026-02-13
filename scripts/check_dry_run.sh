#!/usr/bin/env bash
# Sanity check: run daily scrapers without writing to Sheets.
# Use after config or env changes. Requires PRODUCTHUNT_API_KEY in config/.env.
set -e
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python}"

cd "$PROJECT_DIR"
"$PYTHON" main.py --source daily --dry-run

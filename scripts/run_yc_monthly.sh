#!/usr/bin/env bash
# Run YC scraper (monthly). Project dir is auto-detected.
# Cron example: 0 2 1 * * /path/to/scripts/run_yc_monthly.sh
set -e
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python}"

cd "$PROJECT_DIR"
"$PYTHON" main.py --source yc

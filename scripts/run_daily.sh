#!/usr/bin/env bash
# Run daily scrapers (Product Hunt + HackerNews). Project dir is auto-detected.
# Optional: set PYTHON=/path/to/venv/bin/python for cron.
set -e
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python}"

cd "$PROJECT_DIR"
"$PYTHON" main.py --source daily

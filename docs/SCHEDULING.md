# Scheduling the Scraper

Run the scraper on a schedule so deal flow updates automatically without manual runs.

---

## Before first scheduled run (env checklist)

Confirm these are set so daily/YC runs succeed:

| What | Where | Required for |
|------|--------|--------------|
| **PRODUCTHUNT_API_KEY** | `config/.env` (copy from `.env.example`) | `--source daily` (Product Hunt) |
| **Google Sheets creds** | `config/credentials.json` | Writing rows |
| **SMTP_USER** / **SMTP_PASS** | `config/.env` (Gmail app password) | Email alerts & daily summary |
| **ALERT_EMAIL_TO** | `config/.env` (optional; or set `alerts.email_to` in config.yaml) | Where alert/daily summary emails are sent |
| **config path** | Default `config/config.yaml` | All runs |

Scripts in `scripts/` auto-detect the project directory (no path edits needed). Optionally set **VENV_PYTHON** (Windows) or **PYTHON** (Linux/macOS) to your venv Python path for scheduled runs.

**Quick check:** From project root run:

```bash
python main.py --source daily --dry-run
```

Or use `scripts/check_dry_run.sh` (Linux/macOS) or `scripts\check_dry_run.bat` (Windows) to do the same.

If you see *"Product Hunt API key missing"* or *"rejected the token"*, fix `PRODUCTHUNT_API_KEY` in `config/.env` (see [README – Product Hunt API 401](README.md#common-issues)). If Sheets or SMTP are missing, the run may still scrape; it will fail at write or alert step and log the error.

---

## Quick reference

| Job        | When              | Command                    |
|-----------|-------------------|----------------------------|
| Daily     | e.g. 3:00 AM      | `python main.py --source daily` |
| YC monthly| 1st of month, 2 AM| `python main.py --source yc`    |
| All       | On demand         | `python main.py --source all`   |

Use the **scripts** in `scripts/` so you only set paths once.

---

## Linux / macOS (cron)

1. Open crontab:
   ```bash
   crontab -e
   ```

2. Add lines (replace `PROJECT_DIR` and `VENV_PYTHON` with your paths):
   ```cron
   # Daily: Product Hunt + HackerNews (e.g. 3:00 AM)
   0 3 * * * cd /path/to/MoltBot\ Outreach\ Platform && /path/to/venv/bin/python main.py --source daily >> logs/cron.log 2>&1

   # Monthly: YC (1st of month, 2:00 AM)
   0 2 1 * * cd /path/to/MoltBot\ Outreach\ Platform && /path/to/venv/bin/python main.py --source yc >> logs/cron.log 2>&1
   ```

3. Or use the helper script (set `PROJECT_DIR` and `PYTHON` inside it first):
   ```cron
   0 3 * * * /path/to/MoltBot\ Outreach\ Platform/scripts/run_daily.sh >> /path/to/logs/cron.log 2>&1
   0 2 1 * * /path/to/MoltBot\ Outreach\ Platform/scripts/run_yc_monthly.sh >> /path/to/logs/cron.log 2>&1
   ```

---

## Windows (Task Scheduler)

1. Open **Task Scheduler** (taskschd.msc).

2. Create Basic Task:
   - **Name:** e.g. "Deal Flow Scraper Daily"
   - **Trigger:** Daily at 3:00 AM (or your time).
   - **Action:** Start a program.
   - **Program:** `C:\Python313\python.exe` (or your venv python).
   - **Arguments:** `main.py --source daily`
   - **Start in:** `C:\Users\<You>\Projects\MoltBot Outreach Platform`

3. Repeat for monthly YC:
   - **Trigger:** Monthly, 1st day, 2:00 AM.
   - **Arguments:** `main.py --source yc`

Or use the batch scripts and point Task Scheduler at them:

- **Program:** `scripts\run_daily.bat`
- **Start in:** project root

---

## Scripts

- **scripts/run_daily.sh** / **run_daily.bat** – Daily run (PH + HN). No path edits needed; set `PYTHON` or `VENV_PYTHON` if using a venv.
- **scripts/run_yc_monthly.sh** / **run_yc_monthly.bat** – Monthly YC run.
- **scripts/check_dry_run.sh** / **check_dry_run.bat** – Sanity check: daily pipeline without writing to Sheets (requires PRODUCTHUNT_API_KEY in `config/.env`).

Run once manually from project root to confirm:

```bash
# From project root
./scripts/run_daily.sh
# or
scripts\run_daily.bat
```

---

## Time zones

Cron and Task Scheduler use the **system time zone**. If you want “3:00 AM PST”, set the trigger to 3:00 AM on a machine (or VM) set to Pacific Time, or adjust the hour for your local zone.

---

## Logs and alerts

- Logs go to `logs/scraper.log` (or path in `config.yaml`).
- If **alerts.daily_summary** is true, you get an email after each run with counts and any errors.
- If a run fails, check `logs/` and fix config or credentials, then the next scheduled run will try again.

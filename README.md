# DealFlow Scout

Automated system to scrape early-stage startups from public sources and write to Google Sheets for investor outreach pipeline.

## Purpose

Find seed-stage companies matching investment thesis (Fintech, Healthtech, Web3, Cleantech, Energy, Space, Biotech, Materials, Mining), populate a deal flow Google Sheet, and feed it into GMass for automated outreach emails. Contact enrichment and CRM sync are out of scope — the Sheet is the handoff point between scraping and outreach.

## Architecture

```
┌─────────────┐
│  Scrapers   │  YC, Product Hunt, HackerNews
└──────┬──────┘
       │
       ▼
┌─────────────┐
│  Pipeline   │  Normalize → Validate → Filter → Deduplicate
└──────┬──────┘
       │
       ▼
┌─────────────┐
│   Writers   │  Google Sheets (+ CSV backup on failure)
└─────────────┘
```

## Data Flow

1. **Scraper** returns list of dicts with raw company data
2. **Normalizer** converts all sources to common schema (see SCHEMA.md)
3. **Validator** checks required fields, valid URLs, data types
4. **Filter** applies sector/stage/recency filters from config
5. **Deduplicator** checks against existing Google Sheet data by URL (and optional fuzzy name match); cross-source duplicates are dropped, keeping only the first occurrence
6. **Writer** batch appends new companies to Google Sheets

## Project Structure

```
DealFlow Scout/
├── config/
│   ├── config.yaml           # All settings (sectors, filters, API endpoints, rate limits)
│   ├── credentials.json      # Google service account (gitignored)
│   └── .env                  # API keys & SMTP secrets (gitignored; see .env.example)
│
├── scrapers/
│   ├── __init__.py
│   ├── base_scraper.py       # Base class: retries, rate limiting, HTTP helpers
│   ├── yc_scraper.py         # Y Combinator directory scraper
│   ├── producthunt_scraper.py # Product Hunt GraphQL API scraper
│   └── hackernews_scraper.py  # HackerNews Firebase API scraper
│
├── pipeline/
│   ├── __init__.py
│   ├── constants.py          # Shared constants (allowed sectors, stages, etc.)
│   ├── date_utils.py         # Date parsing and batch helpers
│   ├── normalizer.py         # Convert all sources to common schema
│   ├── validator.py          # Validate data quality
│   ├── filters.py            # Apply sector/stage/recency filters
│   ├── deduplicator.py       # Remove duplicates by URL + fuzzy name match
│   └── sector_mapping.py     # Map keywords/tags to canonical sectors
│
├── writers/
│   ├── __init__.py
│   ├── sheets_writer.py      # Write to Google Sheets via gspread
│   ├── backup_writer.py      # CSV backup if Sheets fails
│   └── serialization.py      # Row serialization helpers
│
├── utils/
│   ├── __init__.py
│   ├── config.py             # Load config.yaml and .env; env validation
│   ├── exceptions.py         # Custom exception hierarchy
│   ├── logger.py             # Logging setup (rotation, retention)
│   ├── monitor.py            # Run monitor (duration, slow-run detection)
│   └── alerts.py             # Email alerts on critical failure and daily summary
│
├── scripts/
│   ├── run_daily.sh / .bat   # Daily cron/task-scheduler wrappers
│   ├── run_yc_monthly.sh / .bat
│   └── check_dry_run.sh / .bat
│
├── tests/
│   ├── conftest.py
│   ├── test_scrapers.py
│   ├── test_pipeline.py
│   ├── test_writers.py
│   ├── test_alerts.py
│   ├── test_monitor.py
│   ├── test_main.py
│   ├── test_new_features.py
│   ├── test_shared_modules.py
│   └── test_integration.py
│
├── docs/
│   └── SCHEDULING.md         # Cron / Task Scheduler setup guide
│
├── main.py                   # Orchestrates entire scraping workflow
├── Dockerfile
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
├── setup.cfg
├── README.md
├── SCHEMA.md
├── API_REFERENCE.md
├── .env.example
└── .gitignore
```

## Quick Start

### 1. Install Dependencies

```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Setup Credentials

**Google Sheets:**

1. Create Google Cloud project
2. Enable Google Sheets API
3. Create service account
4. Download credentials.json → save to `config/credentials.json`
5. Share your Google Sheet with service account email (editor access)

**Product Hunt (optional):**

1. Sign up at producthunt.com
2. Create API token
3. Add to `config/.env`: `PRODUCTHUNT_API_KEY=your_key_here`

**Email Alerts (optional):**

1. Get Gmail app password
2. Add to `config/.env` (see `.env.example`):

```
SMTP_USER=your_email@gmail.com
SMTP_PASS=your_app_password
ALERT_EMAIL_TO=your_email@gmail.com
```

Or set `alerts.email_to` and `alerts.email_from` in `config/config.yaml`.

### 3. Configure Settings

Edit `config/config.yaml`:

- Set target sectors
- Set Google Sheet name
- Adjust filters (batch lookback, min upvotes, etc.)

### 4. Test the Connection (optional)

Verify Google Sheets access before running scrapers:

```bash
python scripts/test_sheets_connection.py
```

Ensure the spreadsheet has a worksheet (tab) named **Outreach Leads** (or match `sheet_name` in `config.yaml`). The script writes the expected column headers if the sheet is empty.

### 5. Run Scrapers

```bash
# One-time YC scrape (gets ~2000 companies)
python main.py --source yc

# Daily scrapers (Product Hunt + HackerNews)
python main.py --source daily

# All sources
python main.py --source all

# Dry run (scrape but don't write to Sheets)
python main.py --source all --dry-run
```

**Rough expectations:** ~2k companies from an initial YC run; ~25–40 new rows per day from Product Hunt + HackerNews when running daily.

### Before your first real run (production)

- **Hacker News:** No API key needed — the scraper uses the public [Firebase API](https://github.com/HackerNews/API) `/showstories.json` endpoint, which returns Show HN posts directly. Self-posts (no external URL) are supported — the scraper extracts the first URL from the post body.
- **Product Hunt:** Use `PRODUCTHUNT_CLIENT_ID` + `PRODUCTHUNT_CLIENT_SECRET` in `config/.env` (recommended; developer token often returns 401).
- **Config:** `validation.check_url_reachable` is `false` by default so companies aren’t dropped when sites block or delay HEAD requests. `sectors.include` includes `Other` so unmapped sectors still pass.
- Do a **dry run** first: `python main.py --source daily --dry-run`, then run without `--dry-run` to write to Sheets.

### Optional: Email enrichment (Hunter)

- Configure `HUNTER_API_KEY` in `config/.env`.
- Enable enrichment in `config/config.yaml`:
  - `enrichment.enabled: true`
  - `enrichment.provider: hunter`
- Recommended defaults are already included (cost cap + quality floor):
  - `per_run_limit: 80`
  - `min_score: 70`
  - `accepted_verification_statuses: [valid, accept_all]`
  - `require_last_name: true`

### Recommended: Hunter Google Sheets add-on workflow

For fastest operations, keep `enrichment.enabled: false` and enrich in-sheet with Hunter:

1. Run scraper: `python main.py --source daily` (new rows come in as `Status=New`)
2. Prepare helper columns once (or after each run): `python scripts/prepare_hunter_columns.py`
   - Adds `HunterCompany` and `HunterDomain` columns for Finder mapping.
   - Note: Product Hunt API website links are tracking redirects, so `HunterDomain` may be blank for many PH rows; use `HunterCompany` in Finder mapping.
3. Prepare domain research links for `NeedsDomain` rows: `python scripts/prepare_domain_research_columns.py`
   - Adds `DomainLookupQuery` and `DomainLookupURL` so a VA can quickly find and fill `HunterDomain`.
4. Auto-triage statuses: `python scripts/update_hunter_triage_status.py`
   - `NeedsDomain` -> missing domain
   - `DomainReady` -> domain present, no email yet
   - `Enriched` / `Verified` -> email pipeline progress
5. In Google Sheets, run Hunter Finder/Verifier on `DomainReady` rows
6. Set `Status=Enriched` for rows with acceptable email confidence
7. Manually review and set `Status=Approved`
8. In GMass, filter on `Status=Approved`

Hunter add-on reference: [Hunter Google Sheets Add-on](https://help.hunter.io/en/articles/1885524-google-sheets-add-on#h_43e75e856d)

## Runbook

**Where things live:**

- **Logs:** `./logs/scraper.log` (path set in `config.yaml` → `logging.log_dir`)
- **Backups:** `./backups/` (CSV written if Google Sheets write fails; path in `config.yaml` → `backup.backup_dir`)
- **Run status file:** project-root `.last_run_status.json` (override with `DEALFLOW_STATUS_PATH`)
- **Config:** `config/config.yaml`; secrets in `config/.env` (see `.env.example`)

**Commands:**

| Goal | Command |
|------|---------|
| Daily (PH + HN) | `python main.py --source daily` |
| YC only (e.g. monthly) | `python main.py --source yc` |
| All sources | `python main.py --source all` |
| Test without writing | `python main.py --source daily --dry-run` (or `scripts/check_dry_run.sh` / `scripts\check_dry_run.bat`) |

**Product Hunt API rejected the token (401 / auth error):**

1. Open [Product Hunt API dashboard](https://api.producthunt.com/v2/oauth/applications) and copy your **developer token** (or create one).
2. Put it in `config/.env`: `PRODUCTHUNT_API_KEY=your_token_here`.
3. Save the file and run again (no restart needed for new runs). If it still fails, the token may be revoked or invalid; create a new one in the dashboard.

For more scheduling (cron, Task Scheduler, scripts), see **docs/SCHEDULING.md**.

## How It Works

### Scrapers

Each scraper (`yc_scraper.py`, `producthunt_scraper.py`, `hackernews_scraper.py`) inherits from `base_scraper.py` and implements:

- `scrape()` - Main scraping logic
- `parse_company(raw_data)` - Convert raw data to common schema
- Returns: `List[Dict]` following SCHEMA.md

### Pipeline

**Normalizer** (`pipeline/normalizer.py`):

- Takes output from any scraper
- Ensures all required fields exist
- Generates `id` and `scraped_date`
- Returns standardized dicts

**Validator** (`pipeline/validator.py`):

- Checks required fields not empty
- Validates URL format and reachability
- Validates dates are ISO 8601
- Returns: `(valid_companies, invalid_companies)`

**Filters** (`pipeline/filters.py`):

- Applies sector filter (must match ALLOWED_SECTORS)
- Applies stage filter (Seed, Pre-seed only)
- Applies recency filter (YC batches, PH/HN launch dates)
- Returns: `List[Dict]` of filtered companies

**Deduplicator** (`pipeline/deduplicator.py`):

- Compares new companies against existing Google Sheet rows by normalized `website_url`
- Optional secondary check: fuzzy company-name matching (configurable threshold, default 90%)
- Cross-source duplicates are dropped (only the first occurrence is kept)
- Returns: `List[Dict]` of unique new companies only

### Writers

**SheetsWriter** (`writers/sheets_writer.py`):

- Connects to Google Sheets via gspread
- Batch appends rows (100 at a time)
- Returns success/failure status

**BackupWriter** (`writers/backup_writer.py`):

- If Sheets write fails, writes to `backups/scraped_YYYYMMDD_HHMMSS.csv`
- A critical alert email is sent; when backup succeeds, the CSV is attached to the email

## Configuration

All settings in `config/config.yaml`. Key sections:

- **Sectors** - What industries to include/exclude
- **Sources** - URLs, API keys, rate limits per source
- **Google Sheets** - Sheet name, tab name, batch size
- **Deduplication** - Method, fuzzy match threshold
- **Logging** - Log level, rotation, retention (path configurable)
- **Alerts** - Email settings, when to alert

See `config/config.yaml` for full options.

## Rate Limiting

External API rate limits are enforced per-run in `base_scraper.py`. Tune in `config.yaml` under each source:

| Source | Limit | Default Budget | Delay |
|--------|-------|----------------|-------|
| Product Hunt | 1,000 req/day (API-imposed) | 450 req/run | 0.2 s |
| HackerNews | No published limit | 200 req/run | 0.1 s |
| YC | HTML scraping (be polite) | Unlimited | 0.5 s (5 parallel workers for website fetches) |

- `max_requests_per_run` — hard cap; scraper stops cleanly when reached.
- `delay_between_requests_seconds` — pause between consecutive HTTP calls.

If you run multiple times per day, the per-run budgets ensure you stay well within Product Hunt's 1,000/day cap.

## Error Handling

- **Startup validation**: required env vars (`PRODUCTHUNT_API_KEY`, `SMTP_USER`/`SMTP_PASS`) are checked before any scraping begins — a clear error message tells you exactly what's missing and how to fix it.
- All scrapers retry 3x with exponential backoff on failure
- If scraper fails, other scrapers continue
- If Google Sheets write fails, falls back to CSV
- Critical errors send email alerts
- All errors logged (path configurable in config.yaml, e.g. `/var/log/scraper/` or `./logs/` locally)

## Scheduling (Production)

See **docs/SCHEDULING.md** for:

- **Env checklist** before first scheduled run (PRODUCTHUNT_API_KEY, Sheets, SMTP)
- **Cron** (Linux/macOS) and **Task Scheduler** (Windows) examples
- **Scripts:** `scripts/run_daily.sh`, `scripts/run_daily.bat`, `scripts/run_yc_monthly.sh`, `scripts/run_yc_monthly.bat`

Quick cron reference:

```bash
# Daily at 3:00 AM - Product Hunt + HackerNews
0 3 * * * /path/to/venv/bin/python /path/to/main.py --source daily

# Monthly on 1st at 2:00 AM - YC
0 2 1 * * /path/to/venv/bin/python /path/to/main.py --source yc
```

## Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific test file
pytest tests/test_scrapers.py
```

## Common Issues

**"Google Sheets API auth error"**

- Check `config/credentials.json` exists.
- Verify the service account email has **editor** access to the target sheet.

**"Product Hunt API rejected the token" / "Product Hunt API 401"**

- Ensure `PRODUCTHUNT_API_KEY` is set in `config/.env` with **no space** after `=`.
- In the [Product Hunt API dashboard](https://api.producthunt.com/v2/oauth/applications): use the **Developer Token** (create one under your app's "Developer Token" section), not the API Key or Secret.
- If the dashboard lets you set scopes, include at least **public** (and **private** if you need private endpoints).
- Run `python scripts/check_ph_token.py` to confirm the token is loaded and see the API response.

**"No companies scraped from YC"**

- The YC companies page loads its list via JavaScript (Algolia). BeautifulSoup-only scraping may return 0 companies until YC adds server-side rendering or embedded JSON.
- If YC changes HTML structure, check logs and update selectors in `scrapers/yc_scraper.py`.
- Batch and sector filters are applied from `config.yaml` (recency.yc_batches_lookback_months, sectors.include).

**"Many duplicates detected"**

- This is normal — the same company often appears on multiple sources
- Deduplicator drops the duplicate, keeping only the first occurrence
- Check logs to verify only unique companies are written

## Data Schema

All companies follow schema defined in `SCHEMA.md`. Key fields:

- `company_name` - Official name
- `website_url` - Company website (used for deduplication)
- `description` - One-line description
- `sector` - Primary industry (must match ALLOWED_SECTORS)
- `source` - Where scraped from (YC, ProductHunt, HackerNews)
- `status` - Pipeline status (default: "New")
- `notes` - Manual notes (empty on scrape)

See `SCHEMA.md` for complete field list and validation rules.

## Contributing

1. Create feature branch
2. Write tests for new functionality
3. Ensure tests pass: `pytest`
4. Format code: `black .`
5. Lint: `flake8`
6. Submit PR

## License

Private project - not open source.

---

## Dashboard (MVP UI)

A lightweight read-only dashboard layered on top of the existing CLI pipeline.
Google Sheets remains the source of truth — the dashboard reads from it.

### What it does

| Feature | Description |
|---------|-------------|
| **Status cards** | Company counts by Status, Source, Sector |
| **Last run info** | Reads `.last_run_status.json` |
| **Run button** | Trigger `daily` / `yc` / `all` scrapes from the UI |
| **Company table** | Browse leads with search, status, source, sector filters |
| **Log viewer** | Live-tail `logs/scraper.log` (auto-refreshes every 5s) |

### Quick start

```bash
# 1. Install dashboard dependencies (one time)
pip install -r requirements-frontend.txt

# 2. Install frontend packages (one time)
cd frontend && npm install && cd ..

# 3. Build the frontend
cd frontend && npm run build && cd ..

# 4. Start the dashboard
python run_dashboard.py
# Open http://localhost:8000
```

### Development mode

```bash
# Terminal 1 — API with auto-reload
python run_dashboard.py --dev

# Terminal 2 — Vite dev server with HMR
cd frontend && npm run dev
# Open http://localhost:5173 (proxies /api to :8000)
```

### API auth (optional, recommended outside localhost)

Set these in your `.env` (or process environment) before starting the dashboard:

```bash
# Protect dashboard API routes (/api/stats, /api/companies, /api/run, etc.)
DEALFLOW_API_KEY=replace_with_a_long_random_secret

# Optional: also require API key on /api/health
DEALFLOW_PROTECT_HEALTH=false
```

When `DEALFLOW_API_KEY` is set, call protected endpoints with:

```bash
X-API-Key: <your key>
```

### Architecture

```
Browser  ──►  Vite (dev) or static files (prod)
                │
                ▼
            FastAPI API  ──►  Google Sheets (read)
               │                  │
               ├─► POST /api/run  │  (triggers main.py in background thread)
               ├─► GET /api/stats │  (counts from Sheet)
               ├─► GET /api/companies  (paginated, filtered)
               ├─► GET /api/logs  │  (tail scraper.log)
               └─► GET /api/status   (reads .last_run_status.json)
```

### API endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/health` | Health check (optionally protected by `DEALFLOW_PROTECT_HEALTH=true`) |
| `GET` | `/api/stats` | Company counts by status/source/sector |
| `GET` | `/api/status` | Last run status |
| `GET` | `/api/companies` | List companies (query: `status`, `source`, `sector`, `search`, `limit`, `offset`) |
| `GET` | `/api/logs?lines=150` | Tail the log file |
| `POST` | `/api/run` | Start a pipeline run (body: `{"source": "daily", "dry_run": false}`) |
| `GET` | `/api/run/status` | Check if a run is in progress |

### Roadmap

- **Phase 2**: Row review UI (edit domain/email inline, trigger Hunter from UI)
- **Phase 3**: Auth, role-based access, analytics, campaign tracking

## Support

Questions? Check:

1. This README
2. SCHEMA.md for data structure questions
3. API_REFERENCE.md for API usage
4. Logs in `./logs/` for debugging

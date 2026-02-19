# Data Schema Reference (GMass-Ready)

This document defines the **canonical data schema** for all scraped companies.

The output Google Sheet is designed to work directly with **GMass** for cold email outreach. Column headers use camelCase (no spaces, no special characters) so every column is a valid GMass merge field.

---

## Google Sheets Column Order

When writing to Google Sheets, columns are in this exact order — **outreach-essential fields first**, internal/debug fields last:

```
EmailAddress | FirstName | LastName | CompanyName | Website | Description | Sector | Stage | Source | Location | FounderNames | TeamSize | Batch | LaunchDate | Upvotes | Comments | Status | Notes | ScrapedDate | ScrapedId
```

**Important:** Leave **4+ empty columns** after `ScrapedId` for GMass tracking data (Opens, Clicks, Replies, Bounces are appended automatically by GMass).

---

## Internal vs Sheet Keys

Internally, company dicts use **snake_case** Python keys. The `COLUMN_MAP` in `pipeline/constants.py` translates them to **camelCase** sheet headers at write time.

| Internal Key (Python) | Sheet Column (GMass) | Type |
|---|---|---|
| `email_address` | `EmailAddress` | `str` |
| `first_name` | `FirstName` | `str` |
| `last_name` | `LastName` | `str` |
| `company_name` | `CompanyName` | `str` |
| `website_url` | `Website` | `str` |
| `description` | `Description` | `str` |
| `sector` | `Sector` | `str` |
| `stage` | `Stage` | `str \| None` |
| `source` | `Source` | `str` |
| `location` | `Location` | `str \| None` |
| `founder_names` | `FounderNames` | `str` |
| `team_size` | `TeamSize` | `str \| None` |
| `batch` | `Batch` | `str \| None` |
| `launch_date` | `LaunchDate` | `str \| None` |
| `upvotes` | `Upvotes` | `int \| str` |
| `comments` | `Comments` | `int \| str` |
| `status` | `Status` | `str` |
| `notes` | `Notes` | `str` |
| `scraped_date` | `ScrapedDate` | `str` |
| `id` | `ScrapedId` | `str` |

---

## Field Specifications

### Outreach Fields

#### `EmailAddress` (empty on scrape)
- **Not populated by scrapers** — user fills this in before sending via GMass
- GMass auto-detects this column as the recipient address
- GMass has built-in email verification (free) that checks before sending

#### `FirstName`
- Extracted from the **first founder** in `founder_names` (split on comma, then space)
- Used for personalized greetings: `Hi {FirstName},`
- HN usernames stay as-is (e.g., `climatehacker`)
- Example: `Alice` (from "Alice Chen, Bob Smith")

#### `LastName`
- Last name of the first founder
- Empty when only a single-token name is available (e.g., HN username)
- Example: `Chen` (from "Alice Chen, Bob Smith")

### Company Fields

#### `CompanyName` (required)
- Official company name, trimmed and title-cased
- Example: `Acme Corp`

#### `Website` (required)
- Normalized URL: lowercase, no `www.`, no trailing slash, `https://` prefix
- Must respond to HTTP HEAD (validated during pipeline)
- Example: `https://acme.com`

#### `Description` (required)
- Short description of what the company does
- Max 500 characters (truncated if longer)
- Example: `AI-powered fintech platform for small businesses`

#### `Sector` (required)
- Primary sector from `ALLOWED_SECTORS`, or `"Other"`
- Used for GMass conditional content: `{{If Sector="Fintech" Then}}...{{End}}`
- Used for GMass row filtering: `Sector=Fintech`

#### `Stage`
- Funding stage: `"Pre-seed"` | `"Seed"` | `"Series A"` | `"Unknown"`
- Inferred from batch age (YC) or launch recency

#### `Source` (required)
- Where the company was found: `"YC"` | `"ProductHunt"` | `"HackerNews"`
- Used for conditional content: `{{If Source="ProductHunt" Then}}Saw your launch{{End}}`

#### `Location`
- Format: "City, Country" (when available)
- Example: `San Francisco, USA`

#### `FounderNames`
- **Full comma-separated list** of all founders (preserved from scraper)
- Example: `Alice Chen, Bob Smith`
- HN posts: the HN username (e.g., `climatehacker`)

#### `TeamSize`
- Range format: `"1-10"` | `"11-50"` | `"51-200"` | `"200+"`

#### `Batch`
- YC batch only. Format: season letter + 2-digit year
- Example: `W24` (Winter 2024)

#### `LaunchDate`
- ISO 8601 date (Product Hunt, HackerNews only)
- Example: `2026-02-08`
- Used for personalization: `Congrats on your {LaunchDate} launch!`

#### `Upvotes`
- Flattened from `social_signals` — Product Hunt upvotes or HackerNews score
- Numeric value, empty string if not available
- Example: `342`
- Used for personalization/filtering: `{{If Upvotes>100 Then}}impressive traction{{End}}`

#### `Comments`
- Flattened from `social_signals` — comment count from PH or HN
- Example: `28`

### Pipeline Fields

#### `Status` (required)
- Default: `"New"` (set by scraper)
- Recommended workflow:
  - `"New"`: freshly scraped, no verified email yet
  - `"NeedsDomain"`: domain missing (common for Product Hunt redirect links)
  - `"DomainReady"`: domain present, ready for Finder
  - `"Enriched"`: email found/verified (e.g. via Hunter Google Sheets add-on)
  - `"Approved"`: manually reviewed and ready for GMass send
- Additional user states are allowed: `"Sent"`, `"Replied"`, `"Passed"`, etc.
- Used for GMass row filtering: `Status=Approved` (only approved leads are emailed)

#### `Notes`
- User-editable notes field, empty on scrape
- Example: `Interesting — similar to what we saw at Demo Day`

#### `ScrapedDate`
- ISO 8601 timestamp when the company was scraped
- Example: `2026-02-09T14:30:22Z`

#### `ScrapedId`
- Unique internal identifier: `{source}_{timestamp}_{company_slug}`
- Example: `yc_20260209143022_acmecorp`
- Used for deduplication

---

## Removed from Sheet (vs. Previous Schema)

| Old Field | What Happened |
|---|---|
| `raw_data` | Removed — debug-only JSON blob. Still available in CSV backup files. |
| `social_signals` | Flattened into `Upvotes` and `Comments` columns for GMass merge fields. |
| `founder_names` (as only name field) | Kept as `FounderNames`, plus new `FirstName`/`LastName` split from first founder. |

---

## Allowed Values

### ALLOWED_SECTORS

```python
ALLOWED_SECTORS = [
    'Fintech', 'Healthtech', 'Health & Wellness',
    'Web3', 'Crypto', 'Blockchain',
    'Cleantech', 'Climate Tech', 'Energy',
    'Space', 'Aerospace',
    'Biotech', 'Pharmaceuticals',
    'Materials', 'Mining',
    'B2B SaaS', 'Developer Tools',
    'Other'
]
```

### ALLOWED_STAGES

```python
ALLOWED_STAGES = ['Pre-seed', 'Seed', 'Series A', 'Unknown']
```

### ALLOWED_SOURCES

```python
ALLOWED_SOURCES = ['YC', 'ProductHunt', 'HackerNews']
```

---

## GMass Usage Guide

### Connecting to the Sheet

1. Open Gmail, click Compose
2. In the GMass settings, connect to your `"Deal Flow Pipeline"` spreadsheet
3. Select the `"Outreach Leads"` worksheet
4. GMass auto-detects the `EmailAddress` column as the recipient

### Row Filtering

Filter which rows to email in GMass's "Filter Rows" box:

```
Status=Approved
```

Combine with AND/OR:
```
Status=Approved
Sector=Fintech
```

### Personalization

Use any column as a merge field in your email template:

```
Hi {FirstName},

I came across {CompanyName} and was impressed by your work in {Sector}.
{Description} sounds like exactly the kind of company we back at [Fund Name].

{{If Source="ProductHunt" Then}}
I noticed your Product Hunt launch got {Upvotes} upvotes — great traction!
{{End}}

Would love to chat. Are you free this week?
```

### Dynamic Lists (Auto-Send New Leads)

Set GMass to check for new rows on a schedule (daily, hourly, etc.). When DealFlow Scout appends new companies after a scrape run, GMass can automatically include them in your next send — provided you've filled in the `EmailAddress` column and set `Status=Approved`.

---

## Example Records

### YC Company

| Column | Value |
|---|---|
| EmailAddress | *(empty — user fills in)* |
| FirstName | `Jane` |
| LastName | `Doe` |
| CompanyName | `Acme Corp` |
| Website | `https://acme.com` |
| Description | `AI-powered fintech platform for small businesses` |
| Sector | `Fintech` |
| Stage | `Seed` |
| Source | `YC` |
| Location | `San Francisco, USA` |
| FounderNames | `Jane Doe, John Smith` |
| TeamSize | `1-10` |
| Batch | `W24` |
| LaunchDate | |
| Upvotes | |
| Comments | |
| Status | `New` |
| Notes | |
| ScrapedDate | `2026-02-09T14:30:22Z` |
| ScrapedId | `yc_20260209143022_acmecorp` |

### Product Hunt Company

| Column | Value |
|---|---|
| EmailAddress | *(empty)* |
| FirstName | `Alice` |
| LastName | `Chen` |
| CompanyName | `Healthai` |
| Website | `https://healthai.io` |
| Description | `AI health assistant for chronic condition management` |
| Sector | `Healthtech` |
| Stage | `Pre-seed` |
| Source | `ProductHunt` |
| Location | |
| FounderNames | `Alice Chen` |
| TeamSize | |
| Batch | |
| LaunchDate | `2026-02-08` |
| Upvotes | `342` |
| Comments | `28` |
| Status | `New` |
| Notes | |
| ScrapedDate | `2026-02-09T15:00:00Z` |
| ScrapedId | `producthunt_20260209150000_healthai` |

---

**This schema is the contract between all system components. Any changes must be reflected here and in `pipeline/constants.py`.**

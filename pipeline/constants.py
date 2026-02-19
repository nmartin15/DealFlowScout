"""
Schema constants shared by normalizer, validator, and filters.
See SCHEMA.md for full reference.

The Google Sheet is designed to be GMass-compatible for outreach:
  - Column headers use camelCase (no spaces, no special chars)
  - Outreach-essential columns (EmailAddress, FirstName, CompanyName) come first
  - Internal/debug columns (ScrapedDate, ScrapedId) come last
  - social_signals is flattened into separate Upvotes/Comments columns
  - raw_data is excluded from the sheet (kept in CSV backups only)

Internally, company dicts use snake_case keys.  The COLUMN_MAP translates
internal keys to GMass-friendly sheet column headers.
"""
from collections import OrderedDict
from typing import Dict, List, Set

# ---------------------------------------------------------------------------
# Internal field names (snake_case, used throughout the pipeline)
# ---------------------------------------------------------------------------

# Required fields (must be present and non-empty)
REQUIRED_FIELDS: List[str] = [
    "id",
    "scraped_date",
    "source",
    "company_name",
    "website_url",
    "description",
    "sector",
    "status",
]

# Optional fields (may be None or empty)
OPTIONAL_FIELDS: List[str] = [
    "email_address",
    "first_name",
    "last_name",
    "stage",
    "location",
    "founder_names",
    "team_size",
    "batch",
    "launch_date",
    "upvotes",
    "comments",
    "notes",
]

# ---------------------------------------------------------------------------
# Sheet column mapping: internal snake_case key -> GMass-friendly camelCase header
# Order here IS the column order in Google Sheets.
# ---------------------------------------------------------------------------

COLUMN_MAP: OrderedDict = OrderedDict([
    ("email_address", "EmailAddress"),
    ("first_name", "FirstName"),
    ("last_name", "LastName"),
    ("company_name", "CompanyName"),
    ("website_url", "Website"),
    ("description", "Description"),
    ("sector", "Sector"),
    ("stage", "Stage"),
    ("source", "Source"),
    ("location", "Location"),
    ("founder_names", "FounderNames"),
    ("team_size", "TeamSize"),
    ("batch", "Batch"),
    ("launch_date", "LaunchDate"),
    ("upvotes", "Upvotes"),
    ("comments", "Comments"),
    ("status", "Status"),
    ("notes", "Notes"),
    ("scraped_date", "ScrapedDate"),
    ("id", "ScrapedId"),
])

# Ordered list of camelCase sheet column headers (derived from COLUMN_MAP)
SHEET_COLUMNS: List[str] = list(COLUMN_MAP.values())

# Ordered list of internal field keys matching SHEET_COLUMNS order
INTERNAL_FIELDS: List[str] = list(COLUMN_MAP.keys())

# Reverse lookup: sheet column header -> internal field name
COLUMN_TO_FIELD: Dict[str, str] = {v: k for k, v in COLUMN_MAP.items()}

# ---------------------------------------------------------------------------
# Allowed values
# ---------------------------------------------------------------------------

ALLOWED_SECTORS: Set[str] = {
    "Fintech",
    "Healthtech",
    "Health & Wellness",
    "Web3",
    "Crypto",
    "Blockchain",
    "Cleantech",
    "Climate Tech",
    "Energy",
    "Space",
    "Aerospace",
    "Biotech",
    "Pharmaceuticals",
    "Materials",
    "Mining",
    "B2B SaaS",
    "Developer Tools",
    "Other",
}

ALLOWED_STAGES: Set[str] = {
    "Pre-seed",
    "Seed",
    "Series A",
    "Unknown",
}

ALLOWED_SOURCES: Set[str] = {
    "YC",
    "ProductHunt",
    "HackerNews",
}

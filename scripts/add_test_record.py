"""
Append one test record to the Deal Flow Pipeline sheet to verify write access.

Run from project root:
  python scripts/add_test_record.py

The record is a clearly fake "DealFlow Scout Test" company so you can spot and delete it.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.config import load_config, get_config
from writers.sheets_writer import SheetsWriter


def make_test_company() -> dict:
    """One valid company dict for the sheet schema."""
    from datetime import datetime, timezone
    return {
        "id": "test-add-record-1",
        "scraped_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source": "Test",
        "company_name": "DealFlow Scout Test Company",
        "website_url": "https://example.com",
        "description": "Test record added by scripts/add_test_record.py - safe to delete.",
        "sector": "Developer Tools",
        "status": "New",
        "email_address": "",
        "first_name": "",
        "last_name": "",
        "stage": "Seed",
        "location": "",
        "founder_names": "",
        "team_size": "",
        "batch": "",
        "launch_date": "",
        "upvotes": "",
        "comments": "",
        "notes": "Delete this row after verifying write works.",
    }


TEST_COMPANY_NAME = "DealFlow Scout Test Company"


def main() -> None:
    print("Loading config...")
    load_config()
    config = get_config()
    sheets_config = config.get("google_sheets") or {}

    writer = SheetsWriter(sheets_config)

    # Show which sheet we're using (must match the one you have open)
    url = writer.get_spreadsheet_url()
    print("Spreadsheet URL (open this and check the 'Outreach Leads' tab):")
    print(url)
    print()

    print("Ensuring headers, then appending one test record...")
    try:
        writer.ensure_headers()
        n = writer.append_companies([make_test_company()])
    except Exception as e:
        print(f"ERROR on write: {e}")
        sys.exit(1)

    print(f"Append call returned: {n} row(s).")
    print("Verifying by reading the sheet back...")

    records = writer.get_existing_records()
    found = any(
        (r.get("company_name") or "").strip() == TEST_COMPANY_NAME
        for r in records
    )
    if not found:
        print()
        print("FAILED: The test row is NOT in the sheet after write.")
        print(f"  Rows in sheet (excluding header): {len(records)}")
        print("  Same URL as the tab you have open? If not, we may be writing to a different copy of 'Deal Flow Pipeline'.")
        print("  Fix: In config.yaml set google_sheets.spreadsheet_id to your sheet ID (from the URL: .../d/SHEET_ID/...) and we can use that instead of the name.")
        sys.exit(1)

    print()
    print("SUCCESS: The row is in the sheet. Open the URL above and check the 'Outreach Leads' tab for 'DealFlow Scout Test Company'.")
    print("If that URL is not YOUR Deal Flow Pipeline, set google_sheets.spreadsheet_id in config/config.yaml to your sheet ID (the long string in your sheet URL after /d/).")


if __name__ == "__main__":
    main()

"""
Test Google Sheets connection and config.

Run from project root:
  pip install gspread google-auth   # if not already installed
  python scripts/test_sheets_connection.py

Verifies:
  - config/credentials.json is found
  - Service account can open the spreadsheet and worksheet
  - Writes test data to cell A2 so you can confirm in the sheet
"""
import sys
from pathlib import Path

# Run from project root so config paths resolve
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.constants import SHEET_COLUMNS
from utils.config import load_config, get_config
from writers.sheets_writer import SheetsWriter

TEST_CELL = "A2"
TEST_MESSAGE = "Connection Test Successful!"


def main() -> None:
    print("Testing Google Sheets connection...")
    load_config()
    config = get_config()
    sheets_config = config.get("google_sheets") or {}
    credentials_path = sheets_config.get("credentials_path", "./config/credentials.json")
    spreadsheet_name = sheets_config.get("spreadsheet_name", "Deal Flow Pipeline")

    path = ROOT / credentials_path.lstrip("./")
    if not path.is_file():
        print(f"ERROR: Credentials not found at {path}")
        sys.exit(1)
    print("Credentials loaded")

    writer = SheetsWriter(sheets_config)
    try:
        writer.ensure_headers()
        sheet = writer._get_worksheet()
        sheet.update_acell(TEST_CELL, TEST_MESSAGE)
        url = writer.get_spreadsheet_url()
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Connection failed: {e}")
        sys.exit(1)

    print("Authorized with Google")
    print(f"Opened '{spreadsheet_name}' sheet")
    print(f"Wrote test data to cell {TEST_CELL}")
    print()
    print("SUCCESS! Check your Google Sheet - cell A2 should say 'Connection Test Successful!'")
    print(f"Sheet URL: {url}")


if __name__ == "__main__":
    main()

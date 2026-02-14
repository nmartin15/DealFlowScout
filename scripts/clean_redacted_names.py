"""
Clean existing rows in Google Sheets where Product Hunt maker names are redacted.

What it does:
  - Removes "[REDACTED]" from FounderNames
  - Replaces redacted/empty FirstName with first token of CompanyName

Run from project root:
  python scripts/clean_redacted_names.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.config import load_config, get_config
from writers.sheets_writer import SheetsWriter

REDACT_RE = re.compile(r"\[?\s*redacted\s*\]?", re.IGNORECASE)


def is_redacted(value: str) -> bool:
    return bool(REDACT_RE.fullmatch((value or "").strip()))


def clean_founders(founders: str) -> str:
    parts = [p.strip() for p in (founders or "").split(",") if p and p.strip()]
    clean = [p for p in parts if not is_redacted(p)]
    return ", ".join(clean)


def company_first_token(company_name: str) -> str:
    token = (company_name or "").strip().split()
    return token[0] if token else ""


def col_to_a1(col_num_1_based: int) -> str:
    """1 -> A, 27 -> AA"""
    n = col_num_1_based
    out = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def main() -> None:
    load_config()
    cfg = get_config()
    writer = SheetsWriter(cfg.get("google_sheets") or {})
    ws = writer._get_worksheet()  # script-level maintenance usage

    rows = ws.get_all_values()
    if not rows:
        print("No rows found.")
        return

    headers = rows[0]
    idx = {name: i for i, name in enumerate(headers)}
    required = ["FirstName", "FounderNames", "CompanyName", "Source"]
    for col in required:
        if col not in idx:
            print(f"Missing expected column: {col}")
            return

    updates = 0
    first_values = []
    founder_values = []
    num_data_rows = len(rows) - 1
    for sheet_row_num, row in enumerate(rows[1:], start=2):
        source = row[idx["Source"]] if idx["Source"] < len(row) else ""
        first = row[idx["FirstName"]] if idx["FirstName"] < len(row) else ""
        founders = row[idx["FounderNames"]] if idx["FounderNames"] < len(row) else ""
        company = row[idx["CompanyName"]] if idx["CompanyName"] < len(row) else ""

        cleaned_founders = founders
        new_first = first

        if source == "ProductHunt":
            cleaned_founders = clean_founders(founders)
            if is_redacted(first) or not (first or "").strip():
                # only fallback if first name is redacted/empty
                new_first = company_first_token(company)

            changed = (cleaned_founders != founders) or (new_first != first)
            if changed:
                updates += 1

        first_values.append([new_first])
        founder_values.append([cleaned_founders])

    if num_data_rows > 0:
        first_col = idx["FirstName"] + 1
        founders_col = idx["FounderNames"] + 1
        first_range = f"{col_to_a1(first_col)}2:{col_to_a1(first_col)}{num_data_rows + 1}"
        founders_range = f"{col_to_a1(founders_col)}2:{col_to_a1(founders_col)}{num_data_rows + 1}"
        ws.update(range_name=first_range, values=first_values, value_input_option="RAW")
        ws.update(range_name=founders_range, values=founder_values, value_input_option="RAW")

    print(f"Updated {updates} rows.")


if __name__ == "__main__":
    main()


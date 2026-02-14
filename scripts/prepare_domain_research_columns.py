"""
Prepare domain-research helper columns for rows that need a domain.

Adds/fills:
  - DomainLookupQuery: "<CompanyName> official website"
  - DomainLookupURL: a Google query URL for quick lookup

Usage:
  python scripts/prepare_domain_research_columns.py
"""
import sys
from pathlib import Path
from urllib.parse import quote_plus

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.config import load_config, get_config
from writers.sheets_writer import SheetsWriter


def col_to_a1(col_num_1_based: int) -> str:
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
    ws = writer._get_worksheet()

    rows = ws.get_all_values()
    if not rows:
        print("No rows found.")
        return

    headers = rows[0]
    idx = {name: i for i, name in enumerate(headers)}
    required = ["CompanyName", "Status", "HunterDomain"]
    for col in required:
        if col not in idx:
            print(f"Missing expected column: {col}")
            return

    # Ensure helper columns exist
    if "DomainLookupQuery" not in idx:
        headers.append("DomainLookupQuery")
        idx["DomainLookupQuery"] = len(headers) - 1
    if "DomainLookupURL" not in idx:
        headers.append("DomainLookupURL")
        idx["DomainLookupURL"] = len(headers) - 1

    ws.update(range_name="A1", values=[headers], value_input_option="RAW")

    q_values = []
    u_values = []
    populated = 0

    for row in rows[1:]:
        company = row[idx["CompanyName"]].strip() if idx["CompanyName"] < len(row) else ""
        status = row[idx["Status"]].strip().lower() if idx["Status"] < len(row) else ""
        hunter_domain = row[idx["HunterDomain"]].strip() if idx["HunterDomain"] < len(row) else ""

        query = ""
        url = ""
        if status == "needsdomain" and company and not hunter_domain:
            query = f"{company} official website"
            url = f"https://www.google.com/search?q={quote_plus(query)}"
            populated += 1

        q_values.append([query])
        u_values.append([url])

    q_col = idx["DomainLookupQuery"] + 1
    u_col = idx["DomainLookupURL"] + 1
    end_row = len(q_values) + 1
    q_rng = f"{col_to_a1(q_col)}2:{col_to_a1(q_col)}{end_row}"
    u_rng = f"{col_to_a1(u_col)}2:{col_to_a1(u_col)}{end_row}"

    ws.update(range_name=q_rng, values=q_values, value_input_option="RAW")
    ws.update(range_name=u_rng, values=u_values, value_input_option="RAW")

    print(f"Prepared domain research helpers for {populated} rows.")


if __name__ == "__main__":
    main()


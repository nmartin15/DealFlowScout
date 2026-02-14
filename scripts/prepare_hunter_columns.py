"""
Prepare clean columns for Hunter Google Sheets Finder:
  - HunterCompany: clean company name
  - HunterDomain: clean root domain (blank when source URL is Product Hunt redirect)

Run:
  python scripts/prepare_hunter_columns.py
"""
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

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


def clean_company(name: str) -> str:
    s = (name or "").strip()
    # Keep letters/numbers/common punctuation used in names
    s = re.sub(r"\s+", " ", s)
    return s


def clean_domain(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    p = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (p.netloc or "").lower().strip()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return ""
    if "producthunt.com" in host:
        return ""
    return host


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
    for col in ("CompanyName", "Website"):
        if col not in idx:
            print(f"Missing required column: {col}")
            return

    # Ensure helper columns exist
    if "HunterCompany" not in idx:
        headers.append("HunterCompany")
        idx["HunterCompany"] = len(headers) - 1
    if "HunterDomain" not in idx:
        headers.append("HunterDomain")
        idx["HunterDomain"] = len(headers) - 1

    # Write updated headers once
    ws.update(range_name="A1", values=[headers], value_input_option="RAW")

    company_vals = []
    domain_vals = []
    for row in rows[1:]:
        company = row[idx["CompanyName"]] if idx["CompanyName"] < len(row) else ""
        website = row[idx["Website"]] if idx["Website"] < len(row) else ""
        company_vals.append([clean_company(company)])
        domain_vals.append([clean_domain(website)])

    if company_vals:
        c_col = idx["HunterCompany"] + 1
        d_col = idx["HunterDomain"] + 1
        c_rng = f"{col_to_a1(c_col)}2:{col_to_a1(c_col)}{len(company_vals)+1}"
        d_rng = f"{col_to_a1(d_col)}2:{col_to_a1(d_col)}{len(domain_vals)+1}"
        ws.update(range_name=c_rng, values=company_vals, value_input_option="RAW")
        ws.update(range_name=d_rng, values=domain_vals, value_input_option="RAW")

    print(f"Prepared Hunter columns for {len(company_vals)} rows.")
    print("Use Hunter Finder mapping: FirstName, LastName, HunterCompany and/or HunterDomain.")


if __name__ == "__main__":
    main()


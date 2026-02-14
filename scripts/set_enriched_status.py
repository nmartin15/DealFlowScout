"""
Set Status=Enriched for rows that have an EmailAddress and are currently Status=New.

This supports the Hunter Google Sheets add-on workflow:
  scrape -> enrich in-sheet -> auto-mark Enriched -> manual approve -> GMass send.

Run:
  python scripts/set_enriched_status.py
"""
import sys
from pathlib import Path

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
    for col in ("EmailAddress", "Status"):
        if col not in idx:
            print(f"Missing expected column: {col}")
            return

    email_i = idx["EmailAddress"]
    status_i = idx["Status"]

    updates = 0
    status_values = []
    for row in rows[1:]:
        email = row[email_i].strip() if email_i < len(row) else ""
        status = row[status_i].strip() if status_i < len(row) else ""
        if email and status.lower() == "new":
            status_values.append(["Enriched"])
            updates += 1
        else:
            status_values.append([status])

    if status_values:
        col = status_i + 1
        rng = f"{col_to_a1(col)}2:{col_to_a1(col)}{len(status_values)+1}"
        ws.update(range_name=rng, values=status_values, value_input_option="RAW")

    print(f"Updated {updates} rows to Status=Enriched.")


if __name__ == "__main__":
    main()


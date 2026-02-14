"""
Backfill Product Hunt Website values from tracking redirect links to clean root domains.

For rows where:
  Source == ProductHunt
  Website like https://producthunt.com/r/...

This script follows the redirect and writes normalized root domain into Website.

Run:
  python scripts/backfill_producthunt_domains.py
"""
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.normalizer import normalize_url
from utils.config import load_config, get_config
from writers.sheets_writer import SheetsWriter


def is_ph_redirect(url: str) -> bool:
    p = urlparse(url or "")
    return "producthunt.com" in (p.netloc or "").lower() and (p.path or "").startswith("/r/")


def resolve(url: str, timeout: int = 6) -> str:
    try:
        r = requests.get(url, timeout=timeout, allow_redirects=True)
        return (r.url or "").strip()
    except Exception:
        return url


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

    header = rows[0]
    idx = {name: i for i, name in enumerate(header)}
    for col in ("Source", "Website"):
        if col not in idx:
            print(f"Missing expected column: {col}")
            return

    s_i = idx["Source"]
    w_i = idx["Website"]

    website_values = []
    scanned = 0
    converted = 0
    resolve_targets = []  # (idx_in_data_rows, url)
    for i, row in enumerate(rows[1:]):
        source = row[s_i].strip() if s_i < len(row) else ""
        website = row[w_i].strip() if w_i < len(row) else ""
        new_website = website
        if source == "ProductHunt":
            scanned += 1
            if is_ph_redirect(website):
                resolve_targets.append((i, website))
        website_values.append([new_website])

    # Resolve redirects concurrently for speed
    if resolve_targets:
        with ThreadPoolExecutor(max_workers=12) as ex:
            fut_map = {ex.submit(resolve, url): (idx, url) for idx, url in resolve_targets}
            for fut in as_completed(fut_map):
                idx, original = fut_map[fut]
                final = fut.result()
                cleaned = normalize_url(final)
                if cleaned and cleaned != original:
                    website_values[idx] = [cleaned]
                    converted += 1

    col = w_i + 1
    rng = f"{col_to_a1(col)}2:{col_to_a1(col)}{len(website_values)+1}"
    ws.update(range_name=rng, values=website_values, value_input_option="RAW")

    print(f"Scanned ProductHunt rows: {scanned}")
    print(f"Converted redirect websites: {converted}")


if __name__ == "__main__":
    main()


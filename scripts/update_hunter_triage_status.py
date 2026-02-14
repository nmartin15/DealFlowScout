"""
Auto-triage outreach rows after Hunter enrichment.

Status mapping (non-destructive for approved/sent/replied):
  - NeedsDomain: ProductHunt row has blank HunterDomain and no EmailAddress
  - DomainReady: HunterDomain present but no email yet (ready for Finder)
  - NoResult: Finder indicates no result (or row still has no email after finder run)
  - Enriched: Finder OK with email present
  - Verified: Verifier status indicates deliverable

Run:
  python scripts/update_hunter_triage_status.py
"""
import sys
from pathlib import Path
from typing import Dict, List, Optional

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


def first_present(idx: Dict[str, int], candidates: List[str]) -> Optional[int]:
    for c in candidates:
        if c in idx:
            return idx[c]
    return None


def norm(v: str) -> str:
    return (v or "").strip().lower()


def is_verified_value(v: str) -> bool:
    x = norm(v)
    return x in {"valid", "accept_all", "deliverable", "safe", "ok"}


def is_no_result_value(v: str) -> bool:
    x = norm(v)
    return x in {"no results", "not found", "unknown", "invalid", "error"}


def is_ok_value(v: str) -> bool:
    return norm(v) in {"ok", "found", "valid"}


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
    for col in ("Status", "EmailAddress", "Source"):
        if col not in idx:
            print(f"Missing required column: {col}")
            return

    status_i = idx["Status"]
    email_i = idx["EmailAddress"]
    source_i = idx["Source"]
    domain_i = first_present(idx, ["HunterDomain", "Domain"])
    finder_i = first_present(
        idx,
        [
            "HunterFinderStatus",
            "FinderStatus",
            "Hunter Status",
            "HunterFinderResult",
        ],
    )
    verifier_i = first_present(
        idx,
        [
            "HunterVerifierStatus",
            "VerifierStatus",
            "VerificationStatus",
            "Deliverability",
        ],
    )

    protected = {"approved", "sent", "replied", "passed"}
    mutable = {"new", "needsdomain", "domainready", "noresult", "enriched", "verified"}

    new_status_values: List[List[str]] = []
    changed = 0
    counts = {"NeedsDomain": 0, "DomainReady": 0, "NoResult": 0, "Enriched": 0, "Verified": 0}

    for row in rows[1:]:
        cur = row[status_i].strip() if status_i < len(row) else ""
        cur_n = norm(cur)
        email = row[email_i].strip() if email_i < len(row) else ""
        source = row[source_i].strip() if source_i < len(row) else ""
        domain = row[domain_i].strip() if domain_i is not None and domain_i < len(row) else ""
        finder = row[finder_i].strip() if finder_i is not None and finder_i < len(row) else ""
        verifier = row[verifier_i].strip() if verifier_i is not None and verifier_i < len(row) else ""

        next_status = cur or "New"

        if cur_n in protected:
            new_status_values.append([next_status])
            continue
        if cur_n and cur_n not in mutable:
            new_status_values.append([next_status])
            continue

        if verifier and is_verified_value(verifier):
            next_status = "Verified"
        elif finder and is_ok_value(finder) and email:
            next_status = "Enriched"
        elif finder and is_no_result_value(finder):
            next_status = "NoResult"
        elif source == "ProductHunt" and not domain and not email:
            next_status = "NeedsDomain"
        elif not email and domain:
            next_status = "DomainReady"
        elif email:
            next_status = "Enriched"

        if next_status != cur:
            changed += 1
        if next_status in counts:
            counts[next_status] += 1
        new_status_values.append([next_status])

    col = status_i + 1
    rng = f"{col_to_a1(col)}2:{col_to_a1(col)}{len(new_status_values)+1}"
    ws.update(range_name=rng, values=new_status_values, value_input_option="RAW")

    print(f"Updated status rows: {changed}")
    print(
        f"Counts => NeedsDomain={counts['NeedsDomain']}, "
        f"DomainReady={counts['DomainReady']}, "
        f"NoResult={counts['NoResult']}, Enriched={counts['Enriched']}, Verified={counts['Verified']}"
    )


if __name__ == "__main__":
    main()


"""
Validate company dicts: required fields, URL format/reachability, sector, dates.
Returns (valid_companies, invalid_companies) with error reasons for invalid.

URL reachability checks are run concurrently (ThreadPoolExecutor) when
check_url_reachable is True so that one slow host cannot stall the entire batch.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

import requests

from pipeline.constants import ALLOWED_SECTORS, REQUIRED_FIELDS
from pipeline.date_utils import parse_iso8601

# Default max concurrent URL checks.  Keeps connection count reasonable while
# still being orders-of-magnitude faster than serial checks.
_DEFAULT_URL_WORKERS = 10


def validate_required_fields(company: Dict[str, Any]) -> bool:
    """Check all required fields are present and non-empty."""
    for field in REQUIRED_FIELDS:
        if field not in company:
            return False
        val = company[field]
        if val is None or (isinstance(val, str) and not val.strip()):
            return False
    return True


def validate_url_format(url: str) -> bool:
    """Return True if *url* looks like a valid http(s) URL (syntax only)."""
    if not url or not isinstance(url, str):
        return False
    u = url.strip()
    return u.startswith(("http://", "https://"))


def _check_url_reachable(url: str, timeout_seconds: int = 5) -> bool:
    """HEAD-request a URL and return True if it responds 200."""
    try:
        response = requests.head(
            url.strip(), timeout=timeout_seconds, allow_redirects=True,
        )
        return response.status_code == 200
    except Exception:
        return False


def validate_url(
    url: str,
    check_reachable: bool = True,
    timeout_seconds: int = 5,
) -> bool:
    """
    Validate URL format (http/https) and optionally that it responds with 200.
    """
    if not validate_url_format(url):
        return False
    if not check_reachable:
        return True
    return _check_url_reachable(url, timeout_seconds)


def validate_sector(sector: str) -> bool:
    return sector in ALLOWED_SECTORS if sector else False


def validate_iso8601(date_str: Optional[str]) -> bool:
    """Accept ISO 8601 date or datetime string (with or without Z)."""
    if not date_str:
        return True  # optional field
    return parse_iso8601(date_str) is not None


def _validation_errors(
    company: Dict[str, Any],
    *,
    check_reachable: bool = True,
    url_timeout_seconds: int = 5,
    strict_required_fields: bool = True,
    max_description_length: int = 500,
    min_company_name_length: int = 2,
) -> List[str]:
    """Return list of error messages for this company. Empty if valid."""
    errors: List[str] = []

    if strict_required_fields and not validate_required_fields(company):
        missing = [f for f in REQUIRED_FIELDS if not (company.get(f) and str(company.get(f)).strip())]
        errors.append(f"missing or empty required fields: {missing}")

    name = (company.get("company_name") or "").strip()
    if name and len(name) < min_company_name_length:
        errors.append(f"company_name too short (min {min_company_name_length})")

    desc = (company.get("description") or "").strip()
    if desc and len(desc) > max_description_length:
        errors.append(f"description exceeds {max_description_length} chars")

    url = (company.get("website_url") or "").strip()
    if url and not validate_url(url, check_reachable=check_reachable, timeout_seconds=url_timeout_seconds):
        errors.append("website_url invalid or unreachable")

    sector = (company.get("sector") or "").strip()
    if sector and not validate_sector(sector):
        errors.append(f"sector '{sector}' not in ALLOWED_SECTORS")

    for date_field in ("scraped_date", "launch_date"):
        if company.get(date_field) and not validate_iso8601(company.get(date_field)):
            errors.append(f"{date_field} not valid ISO 8601")

    return errors


def validate_company(
    company: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, List[str]]:
    """
    Validate a single company. Returns (is_valid, list of error messages).
    config can contain validation.check_url_reachable, validation.url_timeout_seconds, etc.
    """
    v = (config or {}).get("validation") or {}
    errors = _validation_errors(
        company,
        check_reachable=v.get("check_url_reachable", True),
        url_timeout_seconds=int(v.get("url_timeout_seconds", 5)),
        strict_required_fields=v.get("strict_required_fields", True),
        max_description_length=int(v.get("max_description_length", 500)),
        min_company_name_length=int(v.get("min_company_name_length", 2)),
    )
    return (len(errors) == 0, errors)


def validate_batch(
    companies: List[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], List[Tuple[Dict[str, Any], List[str]]]]:
    """
    Validate a list of companies. Returns (valid_companies, invalid_with_errors).
    invalid_with_errors is list of (company, errors) for debugging/logging.

    URL reachability checks are performed concurrently so that slow/unreachable
    hosts don't serialise the entire validation step.
    """
    v = (config or {}).get("validation") or {}
    check_reachable = v.get("check_url_reachable", True)
    url_timeout = int(v.get("url_timeout_seconds", 5))
    url_workers = int(v.get("url_max_workers", _DEFAULT_URL_WORKERS))

    # --- Phase 1: fast, non-network validation (everything except URL reachability) ---
    phase1_results: List[Tuple[Dict[str, Any], List[str]]] = []
    urls_to_check: Dict[int, str] = {}  # index -> url

    for idx, c in enumerate(companies):
        errors = _validation_errors(
            c,
            check_reachable=False,  # defer network checks
            url_timeout_seconds=url_timeout,
            strict_required_fields=v.get("strict_required_fields", True),
            max_description_length=int(v.get("max_description_length", 500)),
            min_company_name_length=int(v.get("min_company_name_length", 2)),
        )
        phase1_results.append((c, errors))

        # Only bother checking reachability for companies that (a) passed so far,
        # (b) have a URL with valid format, and (c) reachability is enabled.
        if check_reachable and not errors:
            url = (c.get("website_url") or "").strip()
            if url and validate_url_format(url):
                urls_to_check[idx] = url

    # --- Phase 2: concurrent URL reachability checks ---
    unreachable: set = set()
    if urls_to_check:
        with ThreadPoolExecutor(max_workers=min(url_workers, len(urls_to_check))) as pool:
            future_to_idx = {
                pool.submit(_check_url_reachable, url, url_timeout): idx
                for idx, url in urls_to_check.items()
            }
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    if not future.result():
                        unreachable.add(idx)
                except Exception:
                    unreachable.add(idx)

    # --- Phase 3: merge results ---
    valid: List[Dict[str, Any]] = []
    invalid: List[Tuple[Dict[str, Any], List[str]]] = []

    for idx, (c, errors) in enumerate(phase1_results):
        if idx in unreachable:
            errors.append("website_url invalid or unreachable")
        if errors:
            invalid.append((c, errors))
        else:
            valid.append(c)

    return valid, invalid

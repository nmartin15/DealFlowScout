"""
Convert raw scraper output to canonical schema. Ensures all required fields exist,
generates id and scraped_date, normalizes URLs and names, truncates description.

GMass-ready: splits founder_names into first_name/last_name, flattens
social_signals into upvotes/comments, and drops raw_data (debug-only field
kept in CSV backups).
"""
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pipeline.constants import (
    ALLOWED_SECTORS,
    INTERNAL_FIELDS,
)


def generate_id(source: str, company_name: str, timestamp: Optional[datetime] = None) -> str:
    """
    Generate unique id: {source}_{timestamp}_{company_slug}.
    Slug is lowercased company name, no spaces/apostrophes, max 20 chars.
    """
    if timestamp is None:
        timestamp = datetime.now(timezone.utc)
    ts = timestamp.strftime("%Y%m%d%H%M%S")
    slug = re.sub(r"[\s']", "", (company_name or "").lower())[:20]
    slug = slug or "unknown"
    # Normalize source for id: YC, ProductHunt, HackerNews -> lowercase no spaces
    source_slug = source.replace(" ", "").lower() if source else "unknown"
    return f"{source_slug}_{ts}_{slug}"


def normalize_url(url: Optional[str]) -> str:
    """
    Normalize URL for consistent deduplication: lowercase **hostname only**,
    remove ``www.``, strip trailing slash.  Path and query string keep their
    original case (important for redirect tokens like ``producthunt.com/r/TOKEN``).
    Ensures http(s) prefix.  Returns "" for empty / whitespace-only input.
    """
    if not url or not isinstance(url, str):
        return ""
    u = url.strip()

    # Strip scheme so we can work with the host/path portion
    scheme = ""
    lower = u.lower()
    if lower.startswith("https://"):
        scheme = "https://"
        u = u[len("https://"):]
    elif lower.startswith("http://"):
        scheme = "http://"
        u = u[len("http://"):]

    # Split into host and path+query — lowercase only the host
    slash_idx = u.find("/")
    if slash_idx >= 0:
        host = u[:slash_idx].lower()
        path = u[slash_idx:]  # preserve original case for path & query
    else:
        host = u.lower()
        path = ""

    host = host.replace("www.", "")

    if not host:
        return ""

    result = (scheme or "https://") + host + path
    return result.rstrip("/")


def normalize_company_name(name: Optional[str]) -> str:
    """Trim and title-case company name."""
    if not name or not isinstance(name, str):
        return ""
    return name.strip().title()


def _ensure_sector_allowed(sector: Optional[str]) -> str:
    """If sector not in ALLOWED_SECTORS, return 'Other'."""
    if not sector or not isinstance(sector, str):
        return "Other"
    s = sector.strip()
    return s if s in ALLOWED_SECTORS else "Other"


def split_founder_name(founder_names: Optional[str]) -> Tuple[str, str]:
    """
    Extract (first_name, last_name) from the first founder in a comma-separated
    list.  HN usernames (single token) go into first_name with empty last_name.

    Examples:
        "Alice Chen, Bob Smith" -> ("Alice", "Chen")
        "jane"                  -> ("jane", "")
        None                    -> ("", "")
    """
    if not founder_names or not isinstance(founder_names, str):
        return ("", "")
    first_person = founder_names.split(",")[0].strip()
    if not first_person:
        return ("", "")
    parts = first_person.split(None, 1)  # split on first whitespace
    first = parts[0].strip()
    last = parts[1].strip() if len(parts) > 1 else ""
    return (first, last)


def _is_redacted_name(value: str) -> bool:
    """True when a name is an API redaction placeholder like [REDACTED]."""
    v = (value or "").strip().lower()
    if not v:
        return False
    return v in {"[redacted]", "redacted"}


def _sanitize_founder_names(founder_names: Any) -> str:
    """
    Remove redacted placeholders from founder_names.
    Example: "[REDACTED], Alice" -> "Alice"
    """
    if not isinstance(founder_names, str):
        return ""
    parts = [p.strip() for p in founder_names.split(",") if p and p.strip()]
    clean = [p for p in parts if not _is_redacted_name(p)]
    return ", ".join(clean)


def flatten_social_signals(signals: Any) -> Tuple[Any, Any]:
    """
    Extract (upvotes, comments) from social_signals dict.

    Product Hunt: {"upvotes": int, "comments": int}
    HackerNews:   {"score": int, "comments": int}

    Returns ("", "") when signals is None or not a dict.
    """
    if not isinstance(signals, dict):
        return ("", "")
    # PH uses "upvotes", HN uses "score" — normalise to a single value.
    # Use explicit None checks so that 0 is preserved as a valid value.
    upvotes = signals.get("upvotes")
    if upvotes is None:
        upvotes = signals.get("score")
    if upvotes is None:
        upvotes = ""
    comments = signals.get("comments")
    if comments is None:
        comments = ""
    return (upvotes, comments)


def normalize(company: Dict[str, Any], max_description_length: int = 500) -> Dict[str, Any]:
    """
    Normalize a single company dict to canonical schema. Fills missing optional
    fields, generates id/scraped_date if missing, truncates description.
    Splits founder_names into first_name/last_name and flattens social_signals.
    """
    source = (company.get("source") or "Unknown").strip()
    company_name = normalize_company_name(company.get("company_name"))
    scraped_date = company.get("scraped_date")
    if not scraped_date:
        scraped_date = datetime.now(timezone.utc).isoformat()

    # Generate id if missing
    raw_id = company.get("id")
    if not raw_id and company_name:
        raw_id = generate_id(source, company_name)

    description = (company.get("description") or "").strip()
    if len(description) > max_description_length:
        description = description[:max_description_length]

    sector = _ensure_sector_allowed(company.get("sector"))
    website_url = normalize_url(company.get("website_url"))

    # Split founder names for GMass personalization
    founder_names_raw = company.get("founder_names")
    founder_names_clean = _sanitize_founder_names(founder_names_raw)
    first_name, last_name = split_founder_name(founder_names_clean)
    # If founders were present but fully redacted, fall back to company token.
    if not first_name and founder_names_raw and company_name:
        first_name = company_name.split()[0]

    # Flatten social signals into separate columns for GMass merge fields
    upvotes, comments = flatten_social_signals(company.get("social_signals"))

    out: Dict[str, Any] = {
        "id": raw_id or "",
        "scraped_date": scraped_date,
        "source": source,
        "company_name": company_name,
        "website_url": website_url,
        "description": description,
        "sector": sector,
        "status": (company.get("status") or "New").strip(),
        "email_address": company.get("email_address") or "",
        "first_name": first_name,
        "last_name": last_name,
        "stage": company.get("stage") or "",
        "location": company.get("location") or "",
        "founder_names": founder_names_clean,
        "team_size": company.get("team_size") or "",
        "batch": company.get("batch") or "",
        "launch_date": company.get("launch_date") or "",
        "upvotes": upvotes,
        "comments": comments,
        "notes": company.get("notes") or "",
    }

    # Ensure order matches INTERNAL_FIELDS for consistency;
    # default to "" so no None values leak to writers.
    return {k: (out[k] if out.get(k) is not None else "") for k in INTERNAL_FIELDS}


def normalize_batch(
    companies: List[Dict[str, Any]],
    max_description_length: int = 500,
) -> List[Dict[str, Any]]:
    """Normalize a list of company dicts. Skips entries that lack company_name or website_url."""
    result = []
    for c in companies:
        name = (c.get("company_name") or "").strip()
        url = (c.get("website_url") or "").strip()
        if not name or not url:
            continue
        result.append(normalize(c, max_description_length=max_description_length))
    return result

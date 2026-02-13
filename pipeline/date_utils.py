"""
Shared date parsing and age-calculation helpers used by validator and filters.
"""
from datetime import datetime, timezone
from typing import Optional


def parse_iso8601(date_str: Optional[str]) -> Optional[datetime]:
    """
    Parse an ISO 8601 date or datetime string to a timezone-aware datetime.

    Handles date-only (``2026-02-08``), datetime with ``Z`` suffix, and
    full ISO offsets.  Returns ``None`` for missing / invalid input.
    """
    if not date_str or not isinstance(date_str, str):
        return None
    s = date_str.strip().replace("Z", "+00:00")
    # Date-only -> midnight UTC
    if len(s) <= 10:
        s = s + "T00:00:00+00:00"
    try:
        dt = datetime.fromisoformat(s)
        # Ensure timezone-aware
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def days_ago(dt: datetime) -> int:
    """Return the number of whole days between *dt* and now (UTC), minimum 0."""
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, (now - dt).days)

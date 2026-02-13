"""
Apply sector, stage, and recency filters from config. Companies must pass all
filters to be included.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from pipeline.date_utils import days_ago, parse_iso8601


def get_batch_age_months(batch: Optional[str]) -> int:
    """
    Calculate how many months ago a YC batch was. W24 = Winter 2024 (Jan),
    S24 = Summer 2024 (June). Returns 999 if batch is invalid/unknown.
    """
    if not batch or not isinstance(batch, str) or len(batch) < 3:
        return 999
    try:
        season = batch[0].upper()
        year = int("20" + batch[1:3])
    except (ValueError, IndexError):
        return 999
    if season not in ("W", "S"):
        return 999
    batch_month = 1 if season == "W" else 6
    try:
        batch_date = datetime(year, batch_month, 1, tzinfo=timezone.utc)
    except ValueError:
        return 999
    now = datetime.now(timezone.utc)
    delta = now - batch_date
    return max(0, int(delta.days / 30))


def _filter_sector(company: Dict[str, Any], include: Set[str], exclude: Set[str]) -> bool:
    """True if company sector is in include and not in exclude."""
    sector = (company.get("sector") or "").strip()
    if not sector:
        return False
    if sector in exclude:
        return False
    return sector in include if include else True


def _filter_stage(company: Dict[str, Any], include: Set[str], exclude: Set[str]) -> bool:
    """True if company stage is in include and not in exclude. Missing stage treated as Unknown."""
    stage = (company.get("stage") or "").strip() or "Unknown"
    if stage in exclude:
        return False
    return (stage in include) if include else True


def _filter_recency(
    company: Dict[str, Any],
    source: str,
    recency_config: Dict[str, Any],
) -> bool:
    """
    True if company is within recency window for its source.
    YC: batch age <= yc_batches_lookback_months
    ProductHunt / HackerNews: launch_date within N days lookback.
    """
    source_key = (company.get("source") or "").strip().lower()
    yc_months = int(recency_config.get("yc_batches_lookback_months", 24))
    ph_days = int(recency_config.get("producthunt_days_lookback", 7))
    hn_days = int(recency_config.get("hackernews_days_lookback", 7))

    if "yc" in source_key:
        batch = company.get("batch")
        age_months = get_batch_age_months(batch)
        return age_months <= yc_months

    if "producthunt" in source_key:
        launch = parse_iso8601(company.get("launch_date"))
        if launch is None:
            return True  # No date = don't filter out
        return days_ago(launch) <= ph_days

    if "hackernews" in source_key:
        launch = parse_iso8601(company.get("launch_date"))
        if launch is None:
            return True
        return days_ago(launch) <= hn_days

    return True  # Unknown source: pass


def apply_filters(
    companies: List[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Apply sector, stage, and recency filters. Only companies passing all
    filters are returned. Config keys: sectors.include/exclude,
    stages.include/exclude, recency.*.
    """
    if not config:
        return companies

    sectors_cfg = config.get("sectors") or {}
    stages_cfg = config.get("stages") or {}
    recency_cfg = config.get("recency") or {}

    include_sectors: Set[str] = set(sectors_cfg.get("include") or [])
    exclude_sectors: Set[str] = set(sectors_cfg.get("exclude") or [])
    include_stages: Set[str] = set(stages_cfg.get("include") or [])
    exclude_stages: Set[str] = set(stages_cfg.get("exclude") or [])

    result = []
    for c in companies:
        if not _filter_sector(c, include_sectors, exclude_sectors):
            continue
        if not _filter_stage(c, include_stages, exclude_stages):
            continue
        if not _filter_recency(c, (c.get("source") or ""), recency_cfg):
            continue
        result.append(c)
    return result

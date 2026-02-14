"""
Dashboard routes: status counts, last-run info, log tail, and pipeline insights.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from api.deps import get_cached_records, get_last_run_status, get_log_tail

router = APIRouter(prefix="/api", tags=["dashboard"])
logger = logging.getLogger(__name__)

# ── Status pipeline ordering (left-to-right) ────────────────────
_FUNNEL_STAGES = ["New", "NeedsDomain", "DomainReady", "Enriched", "Verified", "Approved", "Sent", "Replied"]


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _safe_int(value: Any) -> int:
    if value is None or value == "":
        return 0
    try:
        return int(value)
    except (ValueError, TypeError):
        return 0


def _compute_insights(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Derive actionable insights from the full record set."""
    now = datetime.now(timezone.utc)
    one_day_ago = now - timedelta(days=1)
    seven_days_ago = now - timedelta(days=7)
    thirty_days_ago = now - timedelta(days=30)

    total = len(records)
    status_counts = Counter(r.get("status", "Unknown") for r in records)
    source_counts = Counter(r.get("source", "Unknown") for r in records)
    sector_counts = Counter(r.get("sector", "Unknown") for r in records)

    # ── Funnel with conversion rates ────────────────────────────
    funnel = []
    prev_count = total
    for stage in _FUNNEL_STAGES:
        count = status_counts.get(stage, 0)
        pct_of_total = round(count / total * 100, 1) if total else 0
        pct_of_prev = round(count / prev_count * 100, 1) if prev_count else 0
        funnel.append({
            "stage": stage,
            "count": count,
            "pct_of_total": pct_of_total,
            "pct_of_prev": pct_of_prev,
        })
        if count > 0:
            prev_count = count

    # ── Trend buckets ───────────────────────────────────────────
    added_24h = 0
    added_7d = 0
    added_30d = 0
    for r in records:
        dt = _parse_iso(r.get("scraped_date"))
        if dt is None:
            continue
        if dt >= one_day_ago:
            added_24h += 1
        if dt >= seven_days_ago:
            added_7d += 1
        if dt >= thirty_days_ago:
            added_30d += 1

    # ── Action items: what needs your attention NOW ─────────────
    action_items: List[Dict[str, Any]] = []

    needs_review = status_counts.get("New", 0)
    if needs_review > 0:
        action_items.append({
            "label": f"{needs_review} new lead{'s' if needs_review != 1 else ''} to review",
            "severity": "high" if needs_review >= 10 else "medium",
            "filter": {"status": "New"},
        })

    needs_domain = status_counts.get("NeedsDomain", 0)
    if needs_domain > 0:
        action_items.append({
            "label": f"{needs_domain} lead{'s' if needs_domain != 1 else ''} missing a domain — look up in Sheet",
            "severity": "medium",
            "filter": {"status": "NeedsDomain"},
        })

    domain_ready = status_counts.get("DomainReady", 0)
    if domain_ready > 0:
        action_items.append({
            "label": f"{domain_ready} lead{'s' if domain_ready != 1 else ''} ready for Hunter enrichment",
            "severity": "medium",
            "filter": {"status": "DomainReady"},
        })

    enriched = status_counts.get("Enriched", 0) + status_counts.get("Verified", 0)
    if enriched > 0:
        action_items.append({
            "label": f"{enriched} enriched lead{'s' if enriched != 1 else ''} waiting for your approval",
            "severity": "high" if enriched >= 5 else "medium",
            "filter": {"status": "Enriched"},
        })

    approved = status_counts.get("Approved", 0)
    if approved > 0:
        action_items.append({
            "label": f"{approved} approved lead{'s' if approved != 1 else ''} ready to send in GMass",
            "severity": "low",
            "filter": {"status": "Approved"},
        })

    no_email_count = sum(
        1 for r in records
        if r.get("status") in {"Enriched", "Verified", "Approved"}
        and not (r.get("email_address") or "").strip()
    )
    if no_email_count > 0:
        action_items.append({
            "label": f"{no_email_count} approved/enriched lead{'s' if no_email_count != 1 else ''} still missing an email",
            "severity": "high",
            "filter": {"status": "Enriched", "has_email": "false"},
        })

    # ── Source quality: conversion rates per source ─────────────
    advanced_statuses = {"Enriched", "Verified", "Approved", "Sent", "Replied"}
    source_quality = []
    for source, src_total in source_counts.most_common():
        src_advanced = sum(
            1 for r in records
            if r.get("source") == source and r.get("status") in advanced_statuses
        )
        src_approved = sum(
            1 for r in records
            if r.get("source") == source and r.get("status") in {"Approved", "Sent", "Replied"}
        )
        pct_advanced = round(src_advanced / src_total * 100, 1) if src_total else 0
        pct_approved = round(src_approved / src_total * 100, 1) if src_total else 0
        source_quality.append({
            "source": source,
            "total": src_total,
            "advanced": src_advanced,
            "approved": src_approved,
            "pct_advanced": pct_advanced,
            "pct_approved": pct_approved,
        })

    # ── Top prospects: highest-signal recent leads ──────────────
    scored: List[Dict[str, Any]] = []
    for r in records:
        if r.get("status") in {"Sent", "Replied"}:
            continue  # already actioned
        upvotes = _safe_int(r.get("upvotes"))
        comments = _safe_int(r.get("comments"))
        dt = _parse_iso(r.get("scraped_date"))
        recency_bonus = 0
        if dt and dt >= seven_days_ago:
            recency_bonus = 20
        elif dt and dt >= thirty_days_ago:
            recency_bonus = 10
        score = upvotes + (comments * 2) + recency_bonus
        if score > 0:
            scored.append({**r, "_score": score})
    scored.sort(key=lambda x: x["_score"], reverse=True)
    top_prospects = []
    for item in scored[:8]:
        top_prospects.append({
            "company_name": item.get("company_name", ""),
            "sector": item.get("sector", ""),
            "source": item.get("source", ""),
            "status": item.get("status", ""),
            "upvotes": _safe_int(item.get("upvotes")),
            "comments": _safe_int(item.get("comments")),
            "website_url": item.get("website_url", ""),
            "description": item.get("description", ""),
            "scraped_date": item.get("scraped_date", ""),
        })

    # ── Sector breakdown with progress ──────────────────────────
    sector_insights = []
    for sector, sec_total in sector_counts.most_common(10):
        sec_approved = sum(
            1 for r in records
            if r.get("sector") == sector and r.get("status") in {"Approved", "Sent", "Replied"}
        )
        pct = round(sec_approved / sec_total * 100, 1) if sec_total else 0
        sector_insights.append({
            "sector": sector,
            "total": sec_total,
            "approved": sec_approved,
            "pct_approved": pct,
        })

    return {
        "total": total,
        "by_status": dict(status_counts.most_common()),
        "by_source": dict(source_counts.most_common()),
        "by_sector": dict(sector_counts.most_common()),
        "funnel": funnel,
        "trends": {
            "added_24h": added_24h,
            "added_7d": added_7d,
            "added_30d": added_30d,
        },
        "action_items": action_items,
        "source_quality": source_quality,
        "sector_insights": sector_insights,
        "top_prospects": top_prospects,
    }


@router.get("/status")
def last_run_status() -> Dict[str, Any]:
    """Return the last scraper run status from .last_run_status.json."""
    return get_last_run_status()


@router.get("/stats")
def status_counts() -> Dict[str, Any]:
    """
    Return company counts, pipeline funnel, action items, source quality,
    top prospects, and trend data.  Reads from Google Sheets (source of truth).
    """
    try:
        records = get_cached_records()
    except Exception as e:
        logger.exception("Failed to load dashboard stats from Google Sheets: %s", e)
        raise HTTPException(status_code=503, detail="Could not load dashboard stats")

    return _compute_insights(records)


@router.get("/logs")
def logs(lines: int = Query(default=150, ge=1, le=1000)) -> Dict[str, str]:
    """Return the last N lines of the scraper log."""
    return {"log": get_log_tail(lines)}

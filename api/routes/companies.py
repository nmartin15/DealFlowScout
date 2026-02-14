"""
Company routes for listing and updating Google Sheet rows.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict

from api.deps import get_cached_records, get_sheets_writer, invalidate_records_cache

router = APIRouter(prefix="/api", tags=["companies"])
logger = logging.getLogger(__name__)


class CompanyPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = None
    email_address: Optional[str] = None
    notes: Optional[str] = None


class CompaniesBulkStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scraped_ids: List[str]
    status: Optional[str] = None
    clear_status: bool = False


def _as_bool_filter(value: Optional[bool], text_value: Optional[str]) -> Optional[bool]:
    if value is not None:
        return value
    if text_value is None:
        return None
    normalized = text_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise HTTPException(status_code=422, detail=f"Invalid boolean filter value: {text_value}")


def _parse_date_only(value: Optional[str], field_name: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip()).replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid {field_name} date: {value} (expected YYYY-MM-DD)")


def _parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _sort_key(record: Dict[str, Any], sort_by: str):
    value = record.get(sort_by)
    if sort_by == "scraped_date":
        dt = _parse_iso_datetime(value)
        if dt is None:
            return datetime(1970, 1, 1, tzinfo=timezone.utc)
        return dt
    return (value or "").lower() if isinstance(value, str) else (value if value is not None else "")


@router.get("/companies")
def list_companies(
    status: Optional[str] = Query(default=None, description="Filter by status"),
    source: Optional[str] = Query(default=None, description="Filter by source"),
    sector: Optional[str] = Query(default=None, description="Filter by sector"),
    search: Optional[str] = Query(default=None, description="Search company name"),
    has_email: Optional[str] = Query(default=None, description="Filter by whether email is present (true/false)"),
    has_domain: Optional[str] = Query(default=None, description="Filter by whether website/domain is present (true/false)"),
    date_from: Optional[str] = Query(default=None, description="Filter scraped_date >= YYYY-MM-DD"),
    date_to: Optional[str] = Query(default=None, description="Filter scraped_date <= YYYY-MM-DD"),
    sort_by: str = Query(default="scraped_date", pattern="^(scraped_date|company_name|status|source|sector)$"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    """
    List companies from Google Sheets with optional filters.
    Returns newest first (by scraped_date).
    """
    try:
        records = get_cached_records()
    except Exception as e:
        logger.exception("Failed to load companies from Google Sheets: %s", e)
        raise HTTPException(status_code=503, detail="Could not load companies")

    has_email_flag = _as_bool_filter(None, has_email)
    has_domain_flag = _as_bool_filter(None, has_domain)
    date_from_dt = _parse_date_only(date_from, "date_from")
    date_to_dt = _parse_date_only(date_to, "date_to")

    # Apply filters
    filtered = records
    if status:
        filtered = [r for r in filtered if r.get("status", "").lower() == status.lower()]
    if source:
        filtered = [r for r in filtered if r.get("source", "").lower() == source.lower()]
    if sector:
        filtered = [r for r in filtered if r.get("sector", "").lower() == sector.lower()]
    if search:
        q = search.lower()
        filtered = [
            r for r in filtered
            if q in (r.get("company_name") or "").lower()
            or q in (r.get("description") or "").lower()
        ]
    if has_email_flag is not None:
        if has_email_flag:
            filtered = [r for r in filtered if (r.get("email_address") or "").strip()]
        else:
            filtered = [r for r in filtered if not (r.get("email_address") or "").strip()]
    if has_domain_flag is not None:
        if has_domain_flag:
            filtered = [r for r in filtered if (r.get("website_url") or "").strip()]
        else:
            filtered = [r for r in filtered if not (r.get("website_url") or "").strip()]
    if date_from_dt is not None:
        filtered = [
            r for r in filtered
            if (_parse_iso_datetime(r.get("scraped_date")) or datetime(1970, 1, 1, tzinfo=timezone.utc)) >= date_from_dt
        ]
    if date_to_dt is not None:
        # Inclusive end-of-day behavior for date_to
        date_to_end = date_to_dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        filtered = [
            r for r in filtered
            if (_parse_iso_datetime(r.get("scraped_date")) or datetime(1970, 1, 1, tzinfo=timezone.utc)) <= date_to_end
        ]

    reverse = sort_dir == "desc"
    filtered.sort(key=lambda r: _sort_key(r, sort_by), reverse=reverse)

    total = len(filtered)
    page = filtered[offset : offset + limit]

    return {
        "companies": page,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def _validate_status_transition(current: Optional[str], next_status: str) -> None:
    """
    Keep high-signal guardrails while allowing custom user-defined statuses.
    """
    nxt = (next_status or "").strip()
    if not nxt:
        raise HTTPException(status_code=422, detail="status cannot be empty")
    if len(nxt) > 64:
        raise HTTPException(status_code=422, detail="status must be <= 64 characters")

    cur = (current or "").strip()
    if nxt == "Approved" and cur not in {"Enriched", "Verified", "Approved", "Sent", "Replied"}:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status transition: {cur or '(empty)'} -> Approved",
        )
    if nxt in {"Sent", "Replied"} and cur not in {"Approved", "Sent", "Replied"}:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status transition: {cur or '(empty)'} -> {nxt}",
        )


@router.patch("/companies/{scraped_id}")
def patch_company(
    body: CompanyPatchRequest,
    scraped_id: str = Path(..., min_length=1, description="Internal ScrapedId value"),
) -> Dict[str, Any]:
    """
    Update an existing company row by ScrapedId.
    Only status/email_address/notes are editable in this phase.
    """
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="At least one field must be provided")

    email = updates.get("email_address")
    if email is not None and len(email) > 254:
        raise HTTPException(status_code=422, detail="email_address must be <= 254 characters")

    notes = updates.get("notes")
    if notes is not None and len(notes) > 2000:
        raise HTTPException(status_code=422, detail="notes must be <= 2000 characters")

    try:
        writer = get_sheets_writer()
        current = writer.get_company_by_id(scraped_id)
        if current is None:
            raise HTTPException(status_code=404, detail=f"Company not found: {scraped_id}")

        if "status" in updates:
            _validate_status_transition(current.get("status"), updates["status"])

        updated = writer.update_company_by_id(scraped_id, updates)
        invalidate_records_cache()  # Ensure subsequent reads reflect this update
    except HTTPException:
        raise
    except LookupError:
        raise HTTPException(status_code=404, detail=f"Company not found: {scraped_id}")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("Failed to update company %s: %s", scraped_id, e)
        raise HTTPException(status_code=503, detail="Could not update company")

    return {"company": updated}


@router.post("/companies/bulk-update")
def bulk_update_companies_status(body: CompaniesBulkStatusRequest) -> Dict[str, Any]:
    """
    Bulk update status for multiple rows by ScrapedId.
    """
    ids = [s.strip() for s in body.scraped_ids if (s or "").strip()]
    if not ids:
        raise HTTPException(status_code=422, detail="scraped_ids must contain at least one id")
    if len(ids) > 500:
        raise HTTPException(status_code=422, detail="scraped_ids exceeds max size of 500")
    if body.clear_status and body.status is not None:
        raise HTTPException(status_code=422, detail="Provide either status or clear_status, not both")
    if not body.clear_status and body.status is None:
        raise HTTPException(status_code=422, detail="status is required when clear_status is false")

    next_status = "" if body.clear_status else body.status
    if not body.clear_status:
        _validate_status_transition("Approved", next_status or "")

    writer = get_sheets_writer()
    updated_ids: List[str] = []
    failed: List[Dict[str, str]] = []
    updated_count = 0

    for scraped_id in ids:
        try:
            current = writer.get_company_by_id(scraped_id)
            if current is None:
                failed.append({"id": scraped_id, "reason": "not_found"})
                continue
            if not body.clear_status:
                _validate_status_transition(current.get("status"), next_status or "")
            writer.update_company_by_id(scraped_id, {"status": next_status})
            updated_ids.append(scraped_id)
            updated_count += 1
        except HTTPException as exc:
            failed.append({"id": scraped_id, "reason": str(exc.detail)})
        except Exception as e:
            failed.append({"id": scraped_id, "reason": f"error: {e}"})

    if updated_count > 0:
        invalidate_records_cache()  # Ensure subsequent reads reflect bulk updates

    return {
        "updated_count": updated_count,
        "failed_count": len(failed),
        "updated_ids": updated_ids,
        "failed": failed,
    }

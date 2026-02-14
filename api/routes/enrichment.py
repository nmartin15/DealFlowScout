"""
Hunter email enrichment routes – trigger enrichment from the dashboard UI.

Supports single-row and bulk enrichment.  Uses the existing HunterEnricher
from pipeline/enrichment.py and respects config limits.
"""
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from api.deps import get_cached_config, get_sheets_writer, invalidate_records_cache
from pipeline.enrichment import HunterEnricher, _score_value, _verification_status
from utils.config import get_env_for_key

router = APIRouter(prefix="/api", tags=["enrichment"])
logger = logging.getLogger(__name__)


def _domain_from_url(url: str) -> str:
    if not url:
        return ""
    try:
        host = urlparse(url).netloc or urlparse(f"https://{url}").netloc
    except Exception as e:
        logger.warning("Failed to parse domain from URL %r: %s: %s", url, type(e).__name__, e)
        return ""
    host = host.lower().strip()
    if host.startswith("www."):
        host = host[4:]
    return host


def _get_enrichment_config() -> Dict[str, Any]:
    config = get_cached_config()
    return config.get("enrichment") or {}


def _get_hunter_enricher() -> HunterEnricher:
    e_cfg = _get_enrichment_config()
    api_key_var = e_cfg.get("api_key_env_var") or "HUNTER_API_KEY"
    api_key = (get_env_for_key(api_key_var) or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Hunter API key not configured (set HUNTER_API_KEY in config/.env)",
        )
    timeout = int(e_cfg.get("timeout_seconds", 12))
    return HunterEnricher(api_key=api_key, timeout_seconds=timeout)


def _enrich_single_company(
    company: Dict[str, Any],
    enricher: HunterEnricher,
    min_score: float,
    accepted_statuses: set,
) -> Dict[str, Any]:
    """
    Attempt Hunter email-finder for a single company dict.
    Returns a result dict with outcome details.
    """
    scraped_id = company.get("id", "")
    company_name = (company.get("company_name") or "").strip()
    website = (company.get("website_url") or "").strip()
    first_name = (company.get("first_name") or "").strip()
    last_name = (company.get("last_name") or "").strip()

    domain = _domain_from_url(website)
    if not domain:
        return {"id": scraped_id, "outcome": "skipped", "reason": "no_domain"}
    if not first_name:
        return {"id": scraped_id, "outcome": "skipped", "reason": "no_first_name"}
    if not last_name:
        return {"id": scraped_id, "outcome": "skipped", "reason": "no_last_name"}
    if (company.get("email_address") or "").strip():
        return {"id": scraped_id, "outcome": "skipped", "reason": "already_has_email"}

    try:
        data = enricher.email_finder(domain=domain, first_name=first_name, last_name=last_name)
        payload = data.get("data") if isinstance(data, dict) else {}
        if not isinstance(payload, dict):
            payload = {}

        email = (payload.get("email") or "").strip()
        score = _score_value(payload)
        status = _verification_status(payload)

        if not email:
            return {"id": scraped_id, "outcome": "no_result", "reason": "no_email_returned"}
        if score < min_score:
            return {
                "id": scraped_id,
                "outcome": "no_result",
                "reason": f"score_too_low ({score:.0f} < {min_score:.0f})",
            }
        if accepted_statuses and status and status not in accepted_statuses:
            return {
                "id": scraped_id,
                "outcome": "no_result",
                "reason": f"verification_status_rejected ({status})",
            }

        return {
            "id": scraped_id,
            "outcome": "enriched",
            "email": email,
            "score": score,
            "verification_status": status,
        }
    except Exception as e:
        logger.warning(
            "Hunter enrichment failed for %s (domain=%s): %s: %s",
            company_name, domain, type(e).__name__, e,
        )
        return {"id": scraped_id, "outcome": "error", "reason": str(e)}


class EnrichSingleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scraped_id: str


class EnrichBulkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scraped_ids: List[str]


@router.post("/enrichment/hunter")
def enrich_with_hunter(body: EnrichSingleRequest) -> Dict[str, Any]:
    """
    Trigger Hunter email enrichment for a single company row.
    On success, writes the email back to the Google Sheet row.
    """
    scraped_id = (body.scraped_id or "").strip()
    if not scraped_id:
        raise HTTPException(status_code=422, detail="scraped_id is required")

    e_cfg = _get_enrichment_config()
    min_score = float(e_cfg.get("min_score", 70))
    accepted_statuses = {
        s.strip().lower()
        for s in (e_cfg.get("accepted_verification_statuses") or ["valid", "accept_all"])
        if s
    }

    writer = get_sheets_writer()
    company = writer.get_company_by_id(scraped_id)
    if company is None:
        raise HTTPException(status_code=404, detail=f"Company not found: {scraped_id}")

    enricher = _get_hunter_enricher()
    try:
        result = _enrich_single_company(company, enricher, min_score, accepted_statuses)
    finally:
        enricher.close()

    # Persist email if found
    if result.get("outcome") == "enriched" and result.get("email"):
        try:
            writer.update_company_by_id(scraped_id, {
                "email_address": result["email"],
                "status": "Enriched",
            })
            result["persisted"] = True
            invalidate_records_cache()
        except Exception as e:
            logger.exception("Failed to persist enriched email for %s: %s", scraped_id, e)
            result["persisted"] = False
            result["persist_error"] = str(e)

    return {"result": result}


@router.post("/enrichment/hunter/bulk")
def enrich_bulk_with_hunter(body: EnrichBulkRequest) -> Dict[str, Any]:
    """
    Trigger Hunter email enrichment for multiple company rows.
    Respects per_run_limit from config.
    """
    ids = [s.strip() for s in body.scraped_ids if (s or "").strip()]
    if not ids:
        raise HTTPException(status_code=422, detail="scraped_ids must contain at least one id")

    e_cfg = _get_enrichment_config()
    per_run_limit = int(e_cfg.get("per_run_limit", 80))
    min_score = float(e_cfg.get("min_score", 70))
    accepted_statuses = {
        s.strip().lower()
        for s in (e_cfg.get("accepted_verification_statuses") or ["valid", "accept_all"])
        if s
    }

    if len(ids) > per_run_limit:
        raise HTTPException(
            status_code=422,
            detail=f"Batch size {len(ids)} exceeds per_run_limit ({per_run_limit})",
        )

    writer = get_sheets_writer()
    enricher = _get_hunter_enricher()
    results: List[Dict[str, Any]] = []
    enriched_count = 0
    error_count = 0
    skipped_count = 0

    try:
        for scraped_id in ids:
            company = writer.get_company_by_id(scraped_id)
            if company is None:
                results.append({"id": scraped_id, "outcome": "skipped", "reason": "not_found"})
                skipped_count += 1
                continue

            result = _enrich_single_company(company, enricher, min_score, accepted_statuses)

            if result.get("outcome") == "enriched" and result.get("email"):
                try:
                    writer.update_company_by_id(scraped_id, {
                        "email_address": result["email"],
                        "status": "Enriched",
                    })
                    result["persisted"] = True
                    enriched_count += 1
                except Exception as e:
                    logger.exception("Failed to persist enriched email for %s: %s", scraped_id, e)
                    result["persisted"] = False
                    result["persist_error"] = str(e)
                    error_count += 1
            elif result.get("outcome") == "error":
                error_count += 1
            else:
                skipped_count += 1

            results.append(result)
    finally:
        enricher.close()

    if enriched_count > 0:
        invalidate_records_cache()

    return {
        "total": len(ids),
        "enriched_count": enriched_count,
        "skipped_count": skipped_count,
        "error_count": error_count,
        "results": results,
    }

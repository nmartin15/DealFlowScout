"""
Optional email enrichment stage.

Currently supports Hunter:
  - Email Finder (best quality): domain + first_name + last_name
  - Domain Search fallback (optional)
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import requests

from utils.config import get_env_for_key

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Retry helper for Hunter API calls
# ---------------------------------------------------------------------------

_HUNTER_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _is_retryable_hunter_error(exc: Exception) -> bool:
    """Return True if the error is transient and worth retrying."""
    if isinstance(exc, (ConnectionError, TimeoutError, requests.exceptions.Timeout,
                        requests.exceptions.ConnectionError)):
        return True
    if isinstance(exc, requests.exceptions.HTTPError):
        resp = getattr(exc, "response", None)
        if resp is not None and resp.status_code in _HUNTER_RETRYABLE_STATUS_CODES:
            return True
    return False


def _retry_hunter_call(func, *args, max_retries: int = 3, base_delay: float = 2.0, **kwargs):
    """
    Call *func* with retries and exponential backoff for transient Hunter errors.
    Non-retryable errors (401, 403, 422) are raised immediately.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if not _is_retryable_hunter_error(exc):
                raise
            if attempt >= max_retries:
                raise
            delay = base_delay * (2 ** attempt)
            logger.warning(
                "Hunter API call failed (attempt %d/%d, retrying in %.1fs): %s: %s",
                attempt + 1,
                max_retries + 1,
                delay,
                type(exc).__name__,
                exc,
            )
            time.sleep(delay)
    raise last_exc  # type: ignore[misc]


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


def _verification_status(obj: Dict[str, Any]) -> str:
    verification = obj.get("verification")
    if isinstance(verification, dict):
        status = verification.get("status")
        if isinstance(status, str):
            return status.lower().strip()
    result = obj.get("result")
    if isinstance(result, str):
        return result.lower().strip()
    return ""


def _score_value(obj: Dict[str, Any]) -> float:
    # Hunter may use "score" (finder) or "confidence" (domain search candidates)
    raw = obj.get("score", obj.get("confidence", 0))
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


@dataclass
class EnrichmentStats:
    attempted: int = 0
    enriched: int = 0
    skipped_no_name: int = 0
    skipped_no_domain: int = 0
    skipped_already_has_email: int = 0
    skipped_budget: int = 0
    errors: int = 0
    failed_company_ids: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Persistent daily budget tracker – survives across runs
# ---------------------------------------------------------------------------

class DailyBudgetTracker:
    """
    File-based daily budget tracker for Hunter API calls.
    Stores usage in a JSON file and resets automatically each calendar day.
    """

    def __init__(self, budget_file: str = "./data/hunter_budget.json", daily_limit: int = 0):
        self._path = Path(budget_file)
        self._daily_limit = daily_limit  # 0 = no global daily limit
        self._data: Dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if self._path.is_file():
            try:
                self._data = json.loads(self._path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                logger.warning("Could not read budget file %s – starting fresh", self._path)
                self._data = {}
        # Reset if the date has changed
        today = date.today().isoformat()
        if self._data.get("date") != today:
            self._data = {"date": today, "used": 0, "history": self._data.get("history", [])}
            # Keep last 30 days of history
            if isinstance(self._data.get("history"), list):
                self._data["history"] = self._data["history"][-30:]

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        except OSError as e:
            logger.warning("Could not write budget file %s: %s", self._path, e)

    @property
    def used_today(self) -> int:
        self._load()  # Refresh in case day rolled over
        return int(self._data.get("used", 0))

    @property
    def remaining_today(self) -> int:
        if self._daily_limit <= 0:
            return 999_999  # Effectively unlimited
        return max(0, self._daily_limit - self.used_today)

    def consume(self, count: int = 1) -> None:
        self._load()
        self._data["used"] = self._data.get("used", 0) + count
        self._save()

    def finalize_day_entry(self) -> None:
        """Append today's usage to history (called at end of run for reporting)."""
        self._load()
        today = date.today().isoformat()
        history = self._data.get("history", [])
        # Avoid duplicate entries for the same day
        if not history or history[-1].get("date") != today:
            history.append({"date": today, "used": self._data.get("used", 0)})
        else:
            history[-1]["used"] = self._data.get("used", 0)
        self._data["history"] = history[-30:]
        self._save()


class HunterEnricher:
    def __init__(self, api_key: str, timeout_seconds: int = 12, max_retries: int = 3):
        self.api_key = api_key
        self.timeout = timeout_seconds
        self.max_retries = max_retries
        self.session = requests.Session()

    def close(self) -> None:
        self.session.close()

    def _get(self, url: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Internal GET with raise_for_status."""
        resp = self.session.get(url, params=params, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def email_finder(self, domain: str, first_name: str, last_name: str) -> Dict[str, Any]:
        return _retry_hunter_call(
            self._get,
            "https://api.hunter.io/v2/email-finder",
            {
                "domain": domain,
                "first_name": first_name,
                "last_name": last_name,
                "api_key": self.api_key,
            },
            max_retries=self.max_retries,
        )

    def domain_search(self, domain: str, limit: int = 10) -> Dict[str, Any]:
        return _retry_hunter_call(
            self._get,
            "https://api.hunter.io/v2/domain-search",
            {
                "domain": domain,
                "limit": limit,
                "api_key": self.api_key,
            },
            max_retries=self.max_retries,
        )


def _pick_best_domain_candidate(
    emails: List[Dict[str, Any]],
    first_name: str,
    last_name: str,
    min_score: float,
    accepted_statuses: Set[str],
) -> Optional[str]:
    fn = (first_name or "").strip().lower()
    ln = (last_name or "").strip().lower()
    ranked: List[Tuple[float, str]] = []
    for e in emails:
        value = (e.get("value") or "").strip()
        if not value:
            continue
        status = _verification_status(e)
        if accepted_statuses and status and status not in accepted_statuses:
            continue
        score = _score_value(e)
        if score < min_score:
            continue
        # Prefer exact name match when present
        cfn = (e.get("first_name") or "").strip().lower()
        cln = (e.get("last_name") or "").strip().lower()
        bonus = 0.0
        if fn and cfn == fn:
            bonus += 20.0
        if ln and cln == ln:
            bonus += 20.0
        ranked.append((score + bonus, value))
    if not ranked:
        return None
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked[0][1]


def enrich_emails(companies: List[Dict[str, Any]], config: Dict[str, Any]) -> EnrichmentStats:
    """
    Mutates companies in-place by filling email_address when enrichment succeeds.
    """
    stats = EnrichmentStats()
    e_cfg = config.get("enrichment") or {}
    if not e_cfg.get("enabled", False):
        return stats

    provider = (e_cfg.get("provider") or "hunter").strip().lower()
    if provider != "hunter":
        logger.warning("Unsupported enrichment provider: %r – skipping enrichment", provider)
        return stats

    api_key_var = e_cfg.get("api_key_env_var") or "HUNTER_API_KEY"
    api_key = (get_env_for_key(api_key_var) or "").strip()
    if not api_key:
        logger.error(
            "Enrichment is enabled but %s is not set – skipping enrichment. "
            "Set the API key in config/.env or disable enrichment in config.yaml.",
            api_key_var,
        )
        return stats

    per_run_limit = int(e_cfg.get("per_run_limit", 100))
    min_score = float(e_cfg.get("min_score", 70))
    accepted_statuses = {
        s.strip().lower() for s in (e_cfg.get("accepted_verification_statuses") or ["valid", "accept_all"]) if s
    }
    require_last_name = bool(e_cfg.get("require_last_name", True))
    allow_domain_fallback = bool(e_cfg.get("allow_domain_search_fallback", False))
    timeout_seconds = int(e_cfg.get("timeout_seconds", 12))
    max_retries = int(e_cfg.get("max_retries", 3))

    # Global daily budget tracking (persists across runs)
    daily_limit = int(e_cfg.get("daily_limit", 0))  # 0 = no global daily limit
    budget_file = e_cfg.get("budget_file", "./data/hunter_budget.json")
    budget_tracker = DailyBudgetTracker(budget_file=budget_file, daily_limit=daily_limit)

    if daily_limit > 0:
        remaining = budget_tracker.remaining_today
        logger.info(
            "Hunter daily budget: %d/%d used today, %d remaining",
            budget_tracker.used_today, daily_limit, remaining,
        )
        if remaining <= 0:
            logger.warning("Hunter daily budget exhausted – skipping enrichment for this run")
            stats.skipped_budget = len([
                c for c in companies
                if not (c.get("email_address") or "").strip()
            ])
            return stats

    enricher = HunterEnricher(api_key=api_key, timeout_seconds=timeout_seconds, max_retries=max_retries)
    used_budget = 0
    try:
        for c in companies:
            if used_budget >= per_run_limit:
                stats.skipped_budget += 1
                continue
            if daily_limit > 0 and budget_tracker.remaining_today <= 0:
                logger.warning("Hunter daily budget exhausted mid-run – stopping enrichment")
                stats.skipped_budget += 1
                continue
            if (c.get("email_address") or "").strip():
                stats.skipped_already_has_email += 1
                continue
            domain = _domain_from_url((c.get("website_url") or "").strip())
            if not domain:
                stats.skipped_no_domain += 1
                continue

            first_name = (c.get("first_name") or "").strip()
            last_name = (c.get("last_name") or "").strip()
            if not first_name or (require_last_name and not last_name):
                stats.skipped_no_name += 1
                continue

            stats.attempted += 1
            used_budget += 1
            budget_tracker.consume(1)
            try:
                data = enricher.email_finder(domain=domain, first_name=first_name, last_name=last_name)
                payload = data.get("data") if isinstance(data, dict) else {}
                if isinstance(payload, dict):
                    email = (payload.get("email") or "").strip()
                    status = _verification_status(payload)
                    score = _score_value(payload)
                    if (
                        email
                        and score >= min_score
                        and (not accepted_statuses or not status or status in accepted_statuses)
                    ):
                        c["email_address"] = email
                        stats.enriched += 1
                        continue

                if allow_domain_fallback:
                    budget_tracker.consume(1)
                    used_budget += 1
                    data2 = enricher.domain_search(domain=domain, limit=10)
                    payload2 = data2.get("data") if isinstance(data2, dict) else {}
                    emails = payload2.get("emails") if isinstance(payload2, dict) else []
                    if isinstance(emails, list):
                        candidate = _pick_best_domain_candidate(
                            emails, first_name, last_name, min_score=min_score, accepted_statuses=accepted_statuses
                        )
                        if candidate:
                            c["email_address"] = candidate
                            stats.enriched += 1
            except Exception as e:
                company_id = (c.get("id") or "").strip()
                logger.error(
                    "Email enrichment failed for company=%r id=%r domain=%r source=%r error_type=%s error=%s",
                    (c.get("company_name") or "").strip(),
                    company_id,
                    domain,
                    (c.get("source") or "").strip(),
                    type(e).__name__,
                    str(e),
                )
                stats.errors += 1
                if company_id:
                    stats.failed_company_ids.append(company_id)
    finally:
        enricher.close()
        budget_tracker.finalize_day_entry()
        if daily_limit > 0:
            logger.info(
                "Hunter daily budget after run: %d/%d used today",
                budget_tracker.used_today, daily_limit,
            )
    return stats


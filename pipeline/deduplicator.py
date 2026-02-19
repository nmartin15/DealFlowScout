"""
Deduplicate companies: URL primary, optional fuzzy name match.
Returns only new companies that are not already in existing (by URL or fuzzy name).
"""
from typing import Any, Dict, List, Optional, Set

from pipeline.normalizer import normalize_url

try:
    from thefuzz import fuzz
except ImportError:
    try:
        from fuzzywuzzy import fuzz  # legacy fallback
    except ImportError:
        fuzz = None  # type: ignore


def _normalize_name(name: Optional[str]) -> str:
    """Lowercase, strip for comparison."""
    if not name or not isinstance(name, str):
        return ""
    return name.strip().lower()


def _url_set(existing: List[Dict[str, Any]]) -> Set[str]:
    """Set of normalized website_urls from existing companies."""
    urls: Set[str] = set()
    for c in existing:
        u = normalize_url(c.get("website_url"))
        if u:
            urls.add(u)
    return urls


def _name_matches_fuzzy(
    name: str,
    existing_names: List[str],
    threshold: float,
) -> bool:
    """True if name is >= threshold similar to any existing name. Requires thefuzz (or fuzzywuzzy)."""
    if not name or fuzz is None or threshold <= 0:
        return False
    norm = _normalize_name(name)
    if not norm:
        return False
    for existing in existing_names:
        if not existing:
            continue
        ratio = fuzz.ratio(norm, _normalize_name(existing)) / 100.0
        if ratio >= threshold:
            return True
    return False


def deduplicate(
    new_companies: List[Dict[str, Any]],
    existing_companies: List[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Return only new companies that are not duplicates of existing.
    - Primary: website_url (normalized) must not be in existing.
    - Secondary (if fuzzy_match_enabled): company_name must not be >= threshold similar to any existing.
    """
    config = config or {}
    dedup_cfg = config.get("deduplication") or {}
    fuzzy_enabled = dedup_cfg.get("fuzzy_match_enabled", False)
    fuzzy_threshold = float(dedup_cfg.get("fuzzy_match_threshold", 0.90))

    existing_urls = _url_set(existing_companies)
    existing_names = [c.get("company_name") for c in existing_companies if c.get("company_name")]
    existing_ph_names = {
        _normalize_name(c.get("company_name"))
        for c in existing_companies
        if _normalize_name(c.get("company_name")) and (c.get("source") == "ProductHunt")
    }

    result: List[Dict[str, Any]] = []
    for c in new_companies:
        url = normalize_url(c.get("website_url"))
        if not url:
            continue
        # Product Hunt links are often tracking redirects; prefer exact name dedupe for PH rows.
        if c.get("source") == "ProductHunt":
            n = _normalize_name(c.get("company_name"))
            if n and n in existing_ph_names:
                continue
        if url in existing_urls:
            continue
        if fuzzy_enabled and existing_names and fuzzy_threshold > 0:
            if _name_matches_fuzzy(c.get("company_name") or "", existing_names, fuzzy_threshold):
                continue
        result.append(c)
        existing_urls.add(url)  # within-batch dedupe: skip later rows with same URL
        if c.get("company_name"):
            existing_names.append(c.get("company_name"))
            if c.get("source") == "ProductHunt":
                existing_ph_names.add(_normalize_name(c.get("company_name")))
    return result

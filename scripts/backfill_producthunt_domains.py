"""
Backfill Product Hunt Website values to clean root domains.

Handles two cases:
  1. Website is a PH redirect URL (producthunt.com/r/...) — follow the redirect.
  2. Website is bare producthunt.com (no path) — re-query the PH API by product
     name to recover the redirect URL, then follow it.

After resolving, the Website column is updated with the clean root domain.

Run:
  python scripts/backfill_producthunt_domains.py
"""
import re
import sys
import logging
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import cloudscraper

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.normalizer import normalize_url
from utils.config import load_config, get_config
from writers.sheets_writer import SheetsWriter
from scrapers.producthunt_scraper import ProductHuntScraper

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

# Domains that are not useful for outreach (app stores, social media, etc.)
_SKIP_DOMAINS = {
    "apps.apple.com",
    "play.google.com",
    "chrome.google.com",
    "addons.mozilla.org",
    "github.com",
    "twitter.com",
    "x.com",
    "t.co",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "lu.ma",
    "youtube.com",
}


def is_ph_redirect(url: str) -> bool:
    """URL is a producthunt.com/r/... tracking redirect."""
    p = urlparse(url or "")
    return "producthunt.com" in (p.netloc or "").lower() and (p.path or "").startswith("/r/")


def is_bare_ph(url: str) -> bool:
    """URL is bare producthunt.com with no meaningful path (useless for outreach)."""
    p = urlparse(url or "")
    if "producthunt.com" not in (p.netloc or "").lower():
        return False
    path = (p.path or "").strip("/")
    return not path


def resolve(url: str, timeout: int = 10) -> str:
    """Follow redirects using cloudscraper to bypass Cloudflare and return the final URL."""
    try:
        scraper = cloudscraper.create_scraper()
        r = scraper.get(url, timeout=timeout, allow_redirects=True)
        return (r.url or "").strip()
    except Exception:
        return url


def to_root_domain(url: str) -> str:
    """Extract root domain from a full URL (scheme + host only)."""
    cleaned = normalize_url(url)
    if not cleaned:
        return ""
    p = urlparse(cleaned)
    host = (p.netloc or "").strip()
    if not host:
        return ""
    scheme = p.scheme or "https"
    return f"{scheme}://{host}"


def _slugify(name: str) -> str:
    """Convert company name to PH-style URL slug."""
    slug = name.lower().strip()
    slug = re.sub(r"[^a-z0-9\s-]", "", slug)
    slug = re.sub(r"[\s]+", "-", slug).strip("-")
    return slug


def _is_usable_domain(url: str) -> bool:
    """True if URL is a real company domain (not an app store, social media, etc.)."""
    p = urlparse(url or "")
    host = (p.netloc or "").lower().replace("www.", "")
    if "producthunt.com" in host:
        return False
    if host in _SKIP_DOMAINS:
        return False
    return bool(host)


def scrape_website_from_ph_page(name: str, timeout: int = 10) -> Optional[str]:
    """
    Scrape the PH product page to extract the websiteUrl embedded in the HTML.
    Tries /posts/{slug} first, then /products/{slug} as fallback.
    Returns the clean root domain or None.
    """
    slug = _slugify(name)
    if not slug:
        return None

    scraper = cloudscraper.create_scraper()
    urls_to_try = [
        f"https://www.producthunt.com/posts/{slug}",
        f"https://www.producthunt.com/products/{slug}",
    ]

    for page_url in urls_to_try:
        try:
            r = scraper.get(page_url, timeout=timeout, allow_redirects=True)
            if r.status_code != 200:
                continue
            # Extract websiteUrl from embedded JSON in the HTML
            matches = re.findall(r'"websiteUrl"\s*:\s*"(https?://[^"]+)"', r.text)
            for url in matches:
                if _is_usable_domain(url):
                    return to_root_domain(url)
        except Exception:
            continue
    return None


def col_to_a1(col_num_1_based: int) -> str:
    """Convert 1-based column index to A1-style letters. Delegates to SheetsWriter."""
    return SheetsWriter._col_to_a1(col_num_1_based)


def _fetch_ph_name_to_redirect(
    config: Dict[str, Any],
    days_lookback: int = 14,
) -> Dict[str, str]:
    """
    Query the PH API to build a mapping: lowercased product name → website redirect URL.

    Uses a generous lookback window to cover recently scraped leads.
    Handles rate limiting gracefully — returns whatever was fetched so far on 429.
    """
    import time as _time

    sources_cfg = config.get("sources", {})
    ph_cfg = dict(sources_cfg.get("producthunt") or {})
    ph_cfg["days_lookback"] = days_lookback
    # Be more conservative with rate limiting for backfill
    ph_cfg["delay_between_requests_seconds"] = 1.0

    scraper = ProductHuntScraper(ph_cfg)

    posted_after = (
        datetime.now(timezone.utc) - timedelta(days=days_lookback)
    ).strftime("%Y-%m-%dT00:00:00Z")

    query = """
query Posts($postedAfter: DateTime!, $first: Int!, $after: String) {
  posts(postedAfter: $postedAfter, first: $first, after: $after, order: VOTES) {
    nodes {
      name
      website
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""
    name_to_url: Dict[str, str] = {}
    cursor: Optional[str] = None
    max_pages = int(ph_cfg.get("max_pages", 50))
    page_size = int(ph_cfg.get("page_size", 50))

    logger.info("Fetching PH products from API (last %d days)...", days_lookback)
    for page in range(1, max_pages + 1):
        variables: Dict[str, Any] = {
            "postedAfter": posted_after,
            "first": page_size,
        }
        if cursor:
            variables["after"] = cursor

        try:
            data = scraper._graphql(query, variables)
        except Exception as e:
            err_str = str(e).lower()
            if "429" in err_str or "rate" in err_str or "too many" in err_str:
                logger.warning("Rate limited on page %d — waiting 60s and retrying...", page)
                _time.sleep(60)
                try:
                    data = scraper._graphql(query, variables)
                except Exception:
                    logger.warning("Still rate limited — using %d products fetched so far", len(name_to_url))
                    break
            else:
                logger.error("API error on page %d: %s", page, e)
                logger.info("Using %d products fetched so far", len(name_to_url))
                break

        posts_conn = data.get("posts") or {}
        nodes = posts_conn.get("nodes") or []
        page_info = posts_conn.get("pageInfo") or {}

        for node in nodes:
            name = (node.get("name") or "").strip()
            website = (node.get("website") or "").strip()
            if name and website and website.startswith(("http://", "https://")):
                key = name.lower()
                if key not in name_to_url:
                    name_to_url[key] = website

        logger.info("  Page %d: %d posts (%d total mapped)", page, len(nodes), len(name_to_url))

        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
        if not cursor:
            break

    logger.info("Fetched %d products with website URLs from PH API", len(name_to_url))
    scraper.close()
    return name_to_url


def main(dry_run: bool = False) -> None:
    load_config()
    cfg = get_config()
    writer = SheetsWriter(cfg.get("google_sheets") or {})
    ws = writer._get_worksheet()
    rows = ws.get_all_values()
    if not rows:
        logger.info("No rows found.")
        return

    header = rows[0]
    idx = {name: i for i, name in enumerate(header)}
    for col in ("Source", "Website", "CompanyName"):
        if col not in idx:
            logger.error("Missing expected column: %s", col)
            return

    s_i = idx["Source"]
    w_i = idx["Website"]
    n_i = idx["CompanyName"]

    # ---- Phase 1: Identify PH rows that need fixing ----
    # ALL PH rows with producthunt.com as website need fixing — both /r/ redirects
    # (whose tokens may be lowercased/broken) and bare domains.
    needs_fix: List[Tuple[int, str, str]] = []  # (data_idx, company_name, current_website)

    for i, row in enumerate(rows[1:]):
        source = row[s_i].strip() if s_i < len(row) else ""
        if source != "ProductHunt":
            continue
        website = row[w_i].strip() if w_i < len(row) else ""
        name = row[n_i].strip() if n_i < len(row) else ""
        if not name:
            continue
        # Fix any row where the website is still a producthunt.com URL
        if not website or "producthunt.com" in website.lower():
            needs_fix.append((i, name, website))

    redirect_count = sum(1 for _, _, w in needs_fix if is_ph_redirect(w))
    bare_count = len(needs_fix) - redirect_count
    total_fixable = len(needs_fix)
    logger.info("ProductHunt rows needing fix: %d with /r/ redirect, %d with bare/empty domain",
                redirect_count, bare_count)

    if total_fixable == 0:
        logger.info("Nothing to backfill.")
        return

    # ---- Phase 2: Get original-case redirect URLs from PH API ----
    website_values = []
    for row in rows[1:]:
        website = row[w_i].strip() if w_i < len(row) else ""
        website_values.append([website])

    ph_name_map: Dict[str, str] = {}
    redirect_targets: List[Tuple[int, str]] = []  # (data_idx, original-case redirect URL)
    remaining_for_scrape: List[Tuple[int, str]] = []  # (data_idx, name) — try page scraping

    # Try API for ALL rows that need fixing (including /r/ rows, whose tokens
    # may be lowercased and broken). API returns original-case tokens.
    try:
        ph_name_map = _fetch_ph_name_to_redirect(cfg, days_lookback=14)
    except Exception as e:
        logger.warning("API unavailable (%s), will use product page scraping instead", e)

    matched = 0
    for data_idx, name, _current_website in needs_fix:
        key = name.lower()
        redirect_url = ph_name_map.get(key)
        if redirect_url:
            redirect_targets.append((data_idx, redirect_url))
            matched += 1
        else:
            remaining_for_scrape.append((data_idx, name))

    if ph_name_map:
        logger.info("Matched %d/%d rows to PH API redirect URLs", matched, total_fixable)
    if remaining_for_scrape:
        logger.info("%d rows will be resolved via product page scraping", len(remaining_for_scrape))

    # ---- Phase 3a: Resolve redirect URLs via cloudscraper ----
    converted = 0
    failed_urls: List[Tuple[int, str]] = []

    if redirect_targets:
        logger.info("Resolving %d redirect URLs (cloudscraper)...", len(redirect_targets))
        batch_size = 20
        for batch_start in range(0, len(redirect_targets), batch_size):
            batch = redirect_targets[batch_start:batch_start + batch_size]
            with ThreadPoolExecutor(max_workers=4) as ex:
                fut_map = {
                    ex.submit(resolve, url): (data_idx, url)
                    for data_idx, url in batch
                }
                for fut in as_completed(fut_map):
                    data_idx, original_redirect = fut_map[fut]
                    final_url = fut.result()
                    root = to_root_domain(final_url)
                    if root and _is_usable_domain(root):
                        website_values[data_idx] = [root]
                        converted += 1
                    else:
                        failed_urls.append((data_idx, original_redirect))
            done = min(batch_start + batch_size, len(redirect_targets))
            logger.info("Redirect resolved: %d/%d (%d successful)", done, len(redirect_targets), converted)

    # ---- Phase 3b: For remaining rows, scrape PH product pages ----
    if remaining_for_scrape:
        logger.info("Scraping %d PH product pages for website URLs...", len(remaining_for_scrape))
        batch_size = 10
        page_resolved = 0
        for batch_start in range(0, len(remaining_for_scrape), batch_size):
            batch = remaining_for_scrape[batch_start:batch_start + batch_size]
            with ThreadPoolExecutor(max_workers=3) as ex:
                fut_map = {
                    ex.submit(scrape_website_from_ph_page, name): (data_idx, name)
                    for data_idx, name in batch
                }
                for fut in as_completed(fut_map):
                    data_idx, name = fut_map[fut]
                    try:
                        domain = fut.result()
                    except Exception:
                        domain = None
                    if domain:
                        website_values[data_idx] = [domain]
                        converted += 1
                        page_resolved += 1
            done = min(batch_start + batch_size, len(remaining_for_scrape))
            logger.info("Page scraped: %d/%d (%d successful)", done, len(remaining_for_scrape), page_resolved)

    # ---- Phase 4: Write updated Website column back to sheet ----
    if dry_run:
        logger.info("[DRY RUN] Would update %d Website values. No changes written.", converted)
        changes_preview = [
            (rows[data_idx + 1][n_i].strip() if n_i < len(rows[data_idx + 1]) else "?", website_values[data_idx][0])
            for data_idx, _, _ in needs_fix
            if website_values[data_idx][0] and "producthunt.com" not in website_values[data_idx][0].lower()
        ]
        for name, new_url in changes_preview[:20]:
            logger.info("  %s -> %s", name, new_url)
    else:
        col = w_i + 1
        rng = f"{col_to_a1(col)}2:{col_to_a1(col)}{len(website_values) + 1}"
        ws.update(range_name=rng, values=website_values, value_input_option="RAW")

    logger.info("Done! Resolved to real domains: %d, still unresolved: %d",
                converted, total_fixable - converted)
    if failed_urls:
        logger.warning("Failed redirect URLs (first 10):")
        for data_idx, url in failed_urls[:10]:
            name = rows[data_idx + 1][n_i].strip() if n_i < len(rows[data_idx + 1]) else "?"
            logger.warning("  %s: %s", name, url[:80])


if __name__ == "__main__":
    import argparse as _argparse
    _parser = _argparse.ArgumentParser(description="Backfill Product Hunt Website values to clean root domains.")
    _parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing to Google Sheets")
    _parser.add_argument("--verbose", "-v", action="store_true", help="Enable verbose (INFO-level) logging")
    _args = _parser.parse_args()
    if _args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", force=True)
    main(dry_run=_args.dry_run)


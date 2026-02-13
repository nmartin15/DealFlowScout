"""
YC Combinator companies directory scraper. Fetches ycombinator.com/companies,
parses company cards, optionally fetches each company page for website URL.
Uses BeautifulSoup with html.parser (no lxml). Batch and sector filters applied from config.
When HTML has no companies (client-side list), optionally uses public yc-oss API (no API key).
"""
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from scrapers.base_scraper import BaseScraper
from utils.exceptions import ScraperError, ScraperFatalError
from pipeline.filters import get_batch_age_months
from pipeline.sector_mapping import map_keywords_to_sector

logger = logging.getLogger(__name__)


def map_yc_tags_to_sector(tags: List[str]) -> str:
    """Map YC tag labels to canonical sector using shared rules."""
    if not tags:
        return "Other"
    return map_keywords_to_sector([t.lower() for t in tags])


def infer_stage_from_batch(batch: Optional[str]) -> str:
    months = get_batch_age_months(batch)
    if months <= 12:
        return "Seed"
    if months <= 24:
        return "Seed"
    return "Series A"


# Alias for tests
_infer_stage_from_batch = infer_stage_from_batch


def _batch_label_to_code(label: str) -> Optional[str]:
    """Convert 'Winter 2024' -> 'W24', 'Summer 2023' -> 'S23'. Returns None if invalid."""
    if not label or not isinstance(label, str):
        return None
    label = label.strip()
    m = re.match(r"^([WS])(\d{2})$", label, re.I)
    if m:
        return f"{m.group(1).upper()}{m.group(2)}"
    m = re.search(r"(?:Winter|W)\s*'?(\d{4})$", label, re.I)
    if m:
        return "W" + m.group(1)[2:]
    m = re.search(r"(?:Summer|S)\s*'?(\d{4})$", label, re.I)
    if m:
        return "S" + m.group(1)[2:]
    return None


def _batch_code_to_yc_oss_slug(batch_code: str) -> str:
    """W24 -> winter-2024, S24 -> summer-2024 for yc-oss API URLs."""
    if not batch_code or len(batch_code) < 3:
        return ""
    season, yy = batch_code[0].upper(), batch_code[1:]
    year = "20" + yy if len(yy) == 2 else yy
    names = {"W": "winter", "S": "summer", "F": "fall"}
    return f"{names.get(season, 'winter')}-{year}"


def _find_text_in(el, *selectors: str) -> Optional[str]:
    """Try selectors (CSS class substrings or tag names); return stripped text or None."""
    if not el:
        return None
    for sel in selectors:
        if sel.startswith("."):
            found = el.find(class_=lambda c: c and sel[1:] in str(c))
        else:
            found = el.find(sel)
        if found and found.get_text(strip=True):
            return found.get_text(strip=True)
    return None


class YCScraper(BaseScraper):
    source_name = "YC"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.base_url = (self.config.get("url") or "https://www.ycombinator.com/companies").rstrip("/")
        self.filters_cfg = self.config.get("filters") or {}
        self.fallback_public_api = self.config.get("fallback_public_api", True)
        self.exclude_dead = self.filters_cfg.get("exclude_dead", True)
        self.exclude_acquired = self.filters_cfg.get("exclude_acquired", True)
        # Recency can be passed in from main (full config) as config["recency"]
        recency = self.config.get("recency") or {}
        self.batch_lookback_months = int(recency.get("yc_batches_lookback_months", 24))
        self.fetch_company_websites = self.config.get("fetch_company_websites", True)
        self.delay_between_requests = float(self.config.get("delay_between_requests_seconds", 0.5))
        self.max_company_pages = int(self.config.get("max_company_pages", 0))  # 0 = no limit
        sectors_cfg = self.config.get("sectors") or {}
        self.sectors_include = set(sectors_cfg.get("include") or [])

    def _batches_in_lookback(self) -> List[str]:
        """Batch codes (e.g. W24, S24) within batch_lookback_months."""
        now = datetime.now(timezone.utc)
        batches: List[str] = []
        for year in range(now.year - 2, now.year + 1):
            for season in ("W", "S"):
                code = f"{season}{str(year)[2:]}"
                if get_batch_age_months(code) <= self.batch_lookback_months:
                    batches.append(code)
        return sorted(batches, reverse=True)

    def _fetch_yc_oss_batch(self, batch_code: str) -> List[Dict[str, Any]]:
        """Fetch one batch from public yc-oss API (no API key). Returns list of company dicts."""
        slug = _batch_code_to_yc_oss_slug(batch_code)
        if not slug:
            return []
        url = f"https://yc-oss.github.io/api/batches/{slug}.json"
        try:
            resp = self._fetch(url)
            data = resp.json()
            result = data if isinstance(data, list) else []
            logger.debug("yc-oss batch %s: %d companies", batch_code, len(result))
            return result
        except (ScraperError, ScraperFatalError, ValueError, OSError) as e:
            logger.warning("yc-oss batch %s fetch failed: %s", batch_code, e)
            return []

    def _get_listing_html(self) -> str:
        resp = self._fetch(self.base_url)
        return resp.text

    def _parse_company_cards(self, html: str) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        cards: List[Dict[str, Any]] = []

        # Find all links to /companies/<slug> (not just /companies)
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            m = re.match(r"^/companies/([a-zA-Z0-9_-]+)/?$", href)
            if not m:
                continue
            slug = m.group(1)
            # Avoid duplicates
            if any(c.get("slug") == slug for c in cards):
                continue

            # Find card container: parent that likely has batch/tags
            parent = a.parent
            for _ in range(5):
                if parent is None:
                    break
                # Prefer first div text (company name) over full link text
                first_div = a.find("div")
                if first_div and first_div.get_text(strip=True):
                    name = first_div.get_text(strip=True)[:100]
                elif a.get_text(strip=True):
                    name = a.get_text(strip=True).split("\n")[0].strip()[:100]
                else:
                    name = None
                desc = _find_text_in(parent, "._coDescription_", "._description_", "div") or ""
                batch_el = parent.find(class_=lambda c: c and "_pill_" in str(c)) or parent.find(string=re.compile(r"^[WS]\d{2}$"))
                if batch_el:
                    if hasattr(batch_el, "get_text") and callable(getattr(batch_el, "get_text", None)):
                        batch = batch_el.get_text(strip=True) or None
                    else:
                        batch = str(batch_el).strip() or None
                else:
                    batch = None
                if not batch and parent:
                    for s in parent.find_all(class_=lambda c: c and "pill" in str(c).lower()):
                        t = s.get_text(strip=True)
                        if re.match(r"^[WS]\d{2}$", t):
                            batch = t
                            break
                tags_el = parent.find(class_=lambda c: c and "tag" in str(c).lower())
                tags = []
                if tags_el:
                    tags = [t.get_text(strip=True) for t in tags_el.find_all(["a", "span"]) if t.get_text(strip=True)]
                if not tags and parent:
                    for tag_links in parent.find_all("a", href=re.compile(r"/companies\?batch=")):
                        tags.append(tag_links.get_text(strip=True))
                location = _find_text_in(parent, "._coLocation_", "._location_", "span") or None
                team_el = parent.find(class_=lambda c: c and "team" in str(c).lower())
                team_size = team_el.get_text(strip=True) if team_el else None

                if name:
                    cards.append({
                        "slug": slug,
                        "name": name[:200],
                        "one_liner": (desc or name)[:500],
                        "batch": batch,
                        "tags": tags,
                        "location": location,
                        "team_size": team_size,
                    })
                    break
                parent = getattr(parent, "parent", None)

        return cards

    def _fetch_company_website(self, slug: str) -> Optional[str]:
        """Fetch YC company page and try to extract company website URL."""
        url = f"https://www.ycombinator.com/companies/{slug}"
        try:
            resp = self._fetch(url)
            soup = BeautifulSoup(resp.text, "html.parser")
            # Look for external links (not ycombinator.com)
            for a in soup.find_all("a", href=True):
                href = (a.get("href") or "").strip()
                if not href or href.startswith("#") or "ycombinator.com" in href:
                    continue
                if href.startswith("http://") or href.startswith("https://"):
                    # Skip common non-company links
                    if any(x in href.lower() for x in ["twitter.com", "linkedin.com", "github.com", "facebook.com", "youtube.com"]):
                        continue
                    logger.debug("Found website for %s: %s", slug, href)
                    return href
            logger.debug("No external website found for %s", slug)
            return None
        except (ScraperError, ScraperFatalError, ValueError, OSError) as e:
            logger.warning("Failed to fetch company page for %s: %s", slug, e)
            return None

    def parse_company(self, raw: Dict[str, Any], website_url: Optional[str] = None) -> Dict[str, Any]:
        """Convert raw card + optional website to schema-like dict."""
        sector = map_yc_tags_to_sector(raw.get("tags") or [])
        stage = infer_stage_from_batch(raw.get("batch"))
        url = website_url or ""
        if not url and raw.get("slug"):
            url = f"https://www.ycombinator.com/companies/{raw['slug']}"
        return {
            "source": "YC",
            "company_name": (raw.get("name") or "").strip(),
            "website_url": url,
            "description": (raw.get("one_liner") or raw.get("name") or "")[:500],
            "sector": sector,
            "stage": stage,
            "location": raw.get("location"),
            "founder_names": None,
            "team_size": raw.get("team_size"),
            "batch": raw.get("batch"),
            "launch_date": None,
            "social_signals": None,
            "raw_data": raw,
        }

    def _raw_to_canonical(self, raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Convert raw company dict to schema-like dict. Returns None if outside batch/sector filters (for tests)."""
        name = (raw.get("name") or raw.get("company_name") or "").strip()
        if not name:
            return None
        batch = raw.get("batch")
        if isinstance(batch, str) and len(batch) >= 3:
            batch = _batch_label_to_code(batch) or batch
        if batch and get_batch_age_months(batch) > self.batch_lookback_months:
            return None
        tags = raw.get("tags") or raw.get("industries") or []
        if isinstance(tags, dict):
            tags = list(tags.values()) if tags else []
        sector = map_yc_tags_to_sector(tags if isinstance(tags, list) else [])
        if self.sectors_include and sector not in self.sectors_include:
            return None
        if self.sectors_include and sector == "Other":
            return None
        website_url = (raw.get("website") or raw.get("url") or "").strip()
        if not website_url and raw.get("slug"):
            website_url = f"https://www.ycombinator.com/companies/{raw['slug']}"
        if not website_url or not website_url.startswith(("http://", "https://")):
            return None
        description = (raw.get("one_liner") or raw.get("description") or raw.get("long_description") or "").strip() or "YC company"
        return {
            "source": "YC",
            "company_name": name,
            "website_url": website_url,
            "description": description[:500],
            "sector": sector,
            "stage": infer_stage_from_batch(batch),
            "location": (raw.get("location") or "").strip() or None,
            "founder_names": None,
            "team_size": raw.get("team_size"),
            "batch": batch,
            "launch_date": None,
            "social_signals": None,
            "raw_data": raw,
        }

    def _yc_oss_to_card(self, c: Dict[str, Any], batch_code: str) -> Optional[Dict[str, Any]]:
        """Convert yc-oss API company to our card shape; return None to skip."""
        status = (c.get("status") or "").strip().lower()
        if self.exclude_dead and status == "inactive":
            return None
        if self.exclude_acquired and status == "acquired":
            return None
        tags = list(c.get("tags") or []) + list(c.get("industries") or [])
        sector = map_yc_tags_to_sector(tags)
        if self.sectors_include and sector not in self.sectors_include:
            return None
        return {
            "slug": c.get("slug") or "",
            "name": (c.get("name") or "").strip(),
            "one_liner": (c.get("one_liner") or (c.get("long_description") or "")[:500] or "").strip(),
            "batch": batch_code,
            "tags": tags,
            "location": (c.get("all_locations") or "").strip() or None,
            "team_size": str(c.get("team_size")) if c.get("team_size") is not None else None,
            "_website": (c.get("website") or "").strip(),
        }

    def scrape(self) -> List[Dict[str, Any]]:
        logger.info(
            "YC scrape starting (lookback=%d months, fetch_websites=%s, max_pages=%d)",
            self.batch_lookback_months, self.fetch_company_websites,
            self.max_company_pages or -1,
        )
        html = self._get_listing_html()
        cards = self._parse_company_cards(html)
        logger.info("Parsed %d company cards from HTML", len(cards))

        # Fallback: when HTML has no companies, use public yc-oss API (no API key)
        if not cards and self.fallback_public_api:
            batches = self._batches_in_lookback()[:24]
            logger.info("HTML had no cards – falling back to yc-oss API (%d batches)", len(batches))
            for batch_code in batches:
                batch_list = self._fetch_yc_oss_batch(batch_code)
                for c in batch_list:
                    if not isinstance(c, dict) or not c.get("name"):
                        continue
                    card = self._yc_oss_to_card(c, batch_code)
                    if card:
                        cards.append(card)
            logger.info("yc-oss fallback produced %d cards after filtering", len(cards))

        results: List[Dict[str, Any]] = []
        limit = self.max_company_pages if self.max_company_pages > 0 else len(cards)
        skipped_batch = 0
        skipped_sector = 0
        skipped_name = 0
        websites_fetched = 0
        for i, card in enumerate(cards):
            if i >= limit:
                break
            batch = card.get("batch")
            if get_batch_age_months(batch) > self.batch_lookback_months:
                skipped_batch += 1
                continue
            website_url = card.pop("_website", None)
            if not website_url and self.fetch_company_websites and card.get("slug"):
                website_url = self._fetch_company_website(card["slug"])
                websites_fetched += 1
                time.sleep(self.delay_between_requests)
            if not website_url and card.get("slug"):
                website_url = f"https://www.ycombinator.com/companies/{card['slug']}"
            company = self.parse_company(card, website_url)
            if not company.get("company_name"):
                skipped_name += 1
                continue
            if self.sectors_include and company.get("sector") not in self.sectors_include:
                skipped_sector += 1
                continue
            results.append(company)

        logger.info(
            "YC scrape done: %d cards → %d results "
            "(skipped: %d batch, %d sector, %d no-name; %d website fetches)",
            len(cards), len(results),
            skipped_batch, skipped_sector, skipped_name, websites_fetched,
        )
        return results

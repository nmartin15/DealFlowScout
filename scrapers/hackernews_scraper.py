"""
HackerNews scraper via Firebase API. Fetches new stories, filters by Show HN / Launch HN
and keywords, maps to canonical schema.
"""
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from scrapers.base_scraper import BaseScraper
from utils.exceptions import ScraperError, ScraperFatalError
from pipeline.sector_mapping import map_keywords_to_sector

logger = logging.getLogger(__name__)


def extract_company_from_title(title: str) -> str:
    """
    Try to extract company/product name from "Show HN: X – tagline" or "Launch HN: X (url)".
    Falls back to first 50 chars of title.
    """
    if not title or not isinstance(title, str):
        return "Unknown"
    title = title.strip()
    # "Show HN: Company Name – description" or "Show HN: Company Name - description"
    for prefix in ("Show HN:", "Launch HN:", "Show HN ", "Launch HN "):
        if prefix in title:
            rest = title.split(prefix, 1)[-1].strip()
            # Take up to first em-dash, en-dash, or paren
            match = re.split(r"\s*[–\-—]\s*|\s*\(", rest, maxsplit=1)
            name = (match[0] or rest).strip()
            if name and len(name) <= 80:
                return name
    return title[:50] if title else "Unknown"


def infer_sector_from_title(title: str) -> str:
    """Infer sector from title/description keywords. Returns 'Other' if no match."""
    if not title or not isinstance(title, str):
        return "Other"
    return map_keywords_to_sector([title.lower()])


class HackerNewsScraper(BaseScraper):
    source_name = "HackerNews"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.api_url = (self.config.get("api_url") or "https://hacker-news.firebaseio.com/v0").rstrip("/")
        filters = self.config.get("filters") or {}
        self.keywords = [k.lower() for k in (filters.get("keywords") or ["Show HN", "Launch HN"])]
        self.min_score = int(filters.get("min_score", 0))
        self.max_stories_per_run = int(self.config.get("max_stories_per_run", 150))
        self.default_stage = (self.config.get("default_stage") or "Pre-seed").strip()

    def _title_matches_keywords(self, title: str) -> bool:
        if not title:
            return False
        lower = title.lower()
        return any(kw in lower for kw in self.keywords)

    @staticmethod
    def _extract_url_from_text(text: str) -> Optional[str]:
        """Extract the first http(s) URL from an HN self-post body."""
        if not text:
            return None
        match = re.search(r'https?://[^\s<>"\'`,)}\]]+', text)
        return match.group(0).rstrip(".,;:") if match else None

    def _fetch_item(self, item_id: int) -> Optional[Dict[str, Any]]:
        """Fetch single item. Returns None if missing/deleted/invalid."""
        try:
            data = self._get_json(f"{self.api_url}/item/{item_id}.json")
        except (ScraperError, ScraperFatalError, ValueError, OSError) as e:
            logger.debug("Failed to fetch item %s: %s", item_id, e)
            return None
        if not data or not isinstance(data, dict):
            return None
        if data.get("deleted"):
            return None
        if data.get("type") != "story":
            return None
        if not data.get("url"):
            extracted = self._extract_url_from_text(data.get("text") or "")
            if not extracted:
                return None
            data["url"] = extracted
        return data

    def parse_company(self, raw_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Map HN item to schema-like dict. Normalizer will add id, scraped_date, status, notes."""
        title = (raw_data.get("title") or "").strip()
        if not self._title_matches_keywords(title):
            return None
        score = int(raw_data.get("score", 0))
        if score < self.min_score:
            return None

        url = (raw_data.get("url") or "").strip()
        if not url or not url.startswith(("http://", "https://")):
            return None

        ts = raw_data.get("time")
        if ts is not None:
            try:
                launch_date = datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
            except (TypeError, OSError):
                launch_date = None
        else:
            launch_date = None

        company_name = extract_company_from_title(title)
        sector = infer_sector_from_title(title)

        return {
            "source": "HackerNews",
            "company_name": company_name,
            "website_url": url,
            "description": title[:500] if title else "",
            "sector": sector,
            "stage": self.default_stage,
            "location": None,
            "founder_names": raw_data.get("by") or "",
            "team_size": None,
            "batch": None,
            "launch_date": launch_date,
            "social_signals": {
                "score": score,
                "comments": int(raw_data.get("descendants", 0)),
            },
            "raw_data": raw_data,
        }

    def scrape(self) -> List[Dict[str, Any]]:
        """Fetch new stories, filter, and return list of company dicts."""
        logger.info(
            "HackerNews scrape starting (min_score=%d, keywords=%d, max_stories=%d)",
            self.min_score, len(self.keywords), self.max_stories_per_run,
        )
        try:
            story_ids = self._get_json(f"{self.api_url}/showstories.json")
        except (ScraperError, ScraperFatalError) as e:
            raise  # already a proper ScraperError; let caller handle
        except (ValueError, OSError) as e:
            raise ScraperError(
                f"HackerNews showstories fetch failed: {e}",
                detail=str(e),
            ) from e

        if not story_ids or not isinstance(story_ids, list):
            logger.warning("HackerNews showstories returned no story IDs")
            return []

        # Limit stories to avoid hammering the API (0 = no limit)
        if self.max_stories_per_run > 0:
            to_fetch = story_ids[:self.max_stories_per_run]
        else:
            to_fetch = story_ids
        logger.info("Fetching %d of %d new story IDs", len(to_fetch), len(story_ids))
        results: List[Dict[str, Any]] = []
        fetched = 0
        skipped = 0

        for item_id in to_fetch:
            item = self._fetch_item(item_id)
            if not item:
                skipped += 1
                continue
            fetched += 1
            company = self.parse_company(item)
            if company:
                results.append(company)

        logger.info(
            "HackerNews scrape done: %d fetched, %d skipped, %d matched filters, "
            "%d API requests used",
            fetched, skipped, len(results), self.request_count,
        )
        return results

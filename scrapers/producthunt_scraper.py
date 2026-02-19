"""
Product Hunt scraper via GraphQL API. Fetches recent posts, filters by min upvotes
and optional topics, maps to canonical schema.

Auth (use one in config/.env):
  - PRODUCTHUNT_API_KEY = developer token from dashboard (if it works for you), or
  - PRODUCTHUNT_CLIENT_ID + PRODUCTHUNT_CLIENT_SECRET = API Key + Secret from dashboard;
    we exchange them for an access token via OAuth client_credentials (recommended).
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from scrapers.base_scraper import BaseScraper
from utils.config import get_env_for_key
from pipeline.sector_mapping import map_keywords_to_sector

logger = logging.getLogger(__name__)

PH_TOKEN_URL = "https://api.producthunt.com/v2/oauth/token"
PH_API_KEY_HINT = (
    "In config/.env set either PRODUCTHUNT_API_KEY (developer token) or "
    "PRODUCTHUNT_CLIENT_ID + PRODUCTHUNT_CLIENT_SECRET (API Key + Secret from "
    "https://api.producthunt.com/v2/oauth/applications)."
)


def map_ph_topics_to_sector(topics: List[Dict[str, Any]]) -> str:
    """Map Product Hunt topic names/slugs to canonical sector. Returns 'Other' if no match."""
    if not topics:
        return "Other"
    names_and_slugs: List[str] = []
    for t in topics:
        if isinstance(t, dict):
            if t.get("name"):
                names_and_slugs.append((t.get("name") or "").strip().lower())
            if t.get("slug"):
                names_and_slugs.append((t.get("slug") or "").strip().lower())
        elif isinstance(t, str):
            names_and_slugs.append(t.strip().lower())
    return map_keywords_to_sector(names_and_slugs)


# GraphQL query for posts with fields we need
POSTS_QUERY = """
query Posts($postedAfter: DateTime!, $first: Int!, $after: String) {
  posts(postedAfter: $postedAfter, first: $first, after: $after, order: VOTES) {
    nodes {
      id
      name
      tagline
      website
      votesCount
      commentsCount
      createdAt
      makers {
        name
      }
      topics(first: 10) {
        nodes {
          name
          slug
        }
      }
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""


class ProductHuntScraper(BaseScraper):
    source_name = "ProductHunt"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.config = config or {}
        self.api_url = (self.config.get("api_url") or "https://api.producthunt.com/v2/api/graphql").rstrip("/")
        env_var = self.config.get("api_key_env_var") or "PRODUCTHUNT_API_KEY"
        self._api_key = (get_env_for_key(env_var) or "").strip()
        if not self._api_key:
            self._api_key = self._get_token_via_client_credentials()
        filters = self.config.get("filters") or {}
        self.min_upvotes = int(filters.get("min_upvotes", 50))
        self.days_lookback = int(self.config.get("days_lookback", 7))
        self.max_pages = int(self.config.get("max_pages", 20))
        self.page_size = int(self.config.get("page_size", 50))
        self.default_stage = (self.config.get("default_stage") or "Pre-seed").strip()
        # Optional topics filter: if set, only posts with at least one matching topic are kept.
        raw_topics = filters.get("topics") or []
        self._topic_filter: set = {t.strip().lower() for t in raw_topics if isinstance(t, str) and t.strip()}

    def _get_token_via_client_credentials(self) -> Optional[str]:
        """Exchange client_id + client_secret for an access token (OAuth client_credentials)."""
        client_id = (get_env_for_key("PRODUCTHUNT_CLIENT_ID") or "").strip()
        client_secret = (get_env_for_key("PRODUCTHUNT_CLIENT_SECRET") or "").strip()
        if not client_id or not client_secret:
            return None
        try:
            resp = requests.post(
                PH_TOKEN_URL,
                json={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "grant_type": "client_credentials",
                },
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            token = (data.get("access_token") or "").strip()
            if token:
                logger.debug("Product Hunt: obtained access token via client_credentials")
            return token or None
        except Exception as e:
            logger.warning("Product Hunt client_credentials token exchange failed: %s", e)
            return None

    def _graphql(self, query: str, variables: Optional[Dict[str, Any]] = None) -> Any:
        """Send GraphQL request. Raises on failure or API errors."""
        if not self._api_key:
            raise RuntimeError(
                f"Product Hunt API key missing. {PH_API_KEY_HINT}"
            )
        payload: Dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = variables
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        logger.debug("GraphQL request to %s (variables=%s)", self.api_url, variables)
        try:
            resp = self._fetch(self.api_url, method="POST", json=payload, headers=headers)
        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else "?"
            logger.error("Product Hunt API HTTP error: %s", status)
            if e.response is not None and e.response.status_code in (401, 403):
                raise RuntimeError(
                    f"Product Hunt API rejected the token (HTTP {e.response.status_code}). {PH_API_KEY_HINT}"
                ) from e
            raise
        data = resp.json()
        if "errors" in data and data["errors"]:
            messages = [e.get("message", str(e)) for e in data["errors"]]
            msg = "; ".join(messages)
            logger.error("Product Hunt GraphQL errors: %s", msg)
            lower = msg.lower()
            if "unauthorized" in lower or "invalid" in lower or "token" in lower or "auth" in lower:
                raise RuntimeError(
                    f"Product Hunt API auth error: {msg}. {PH_API_KEY_HINT}"
                ) from None
            raise RuntimeError(f"Product Hunt GraphQL errors: {msg}")
        return data.get("data") or {}

    @staticmethod
    def _is_bare_ph_domain(url: str) -> bool:
        """True if URL is just the PH homepage (no useful path)."""
        p = urlparse(url or "")
        if "producthunt.com" not in (p.netloc or "").lower():
            return False
        path = (p.path or "").strip("/")
        return not path

    def _resolve_redirect(self, url: str, timeout: int = 8) -> Optional[str]:
        """Follow a producthunt.com/r/ redirect to get the real website URL.

        Uses the shared session (with retries/rate-limit counting via _fetch)
        and caps redirects at 5 to mitigate SSRF risk.
        """
        try:
            resp = self._fetch(url, allow_redirects=True, timeout=timeout)
            final = (resp.url or "").strip()
            if final and "producthunt.com" not in urlparse(final).netloc.lower():
                return final
        except Exception:
            pass
        return None

    def _topics_match_filter(self, topic_nodes: List[Dict[str, Any]]) -> bool:
        """Return True if at least one topic matches the configured topics filter.

        When the filter is empty (no topics configured), all posts pass.
        """
        if not self._topic_filter:
            return True
        for t in (topic_nodes or []):
            if isinstance(t, dict):
                name_lower = (t.get("name") or "").strip().lower()
                slug_lower = (t.get("slug") or "").strip().lower()
                if name_lower in self._topic_filter or slug_lower in self._topic_filter:
                    return True
            elif isinstance(t, str) and t.strip().lower() in self._topic_filter:
                return True
        return False

    def parse_company(self, raw_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Map PH post to schema-like dict. Normalizer adds id, scraped_date, status, notes."""
        name = (raw_data.get("name") or "").strip()
        if not name:
            return None
        votes = int(raw_data.get("votesCount", 0))
        if votes < self.min_upvotes:
            return None
        website = (raw_data.get("website") or "").strip()
        if not website or not website.startswith(("http://", "https://")):
            return None

        # PH API may return a tracking redirect (producthunt.com/r/...) or
        # just the bare PH domain.  Try to resolve to the real company website.
        if self._is_bare_ph_domain(website):
            logger.warning("PH API returned bare domain for %s — skipping (no usable website)", name)
            return None
        if "/r/" in website:
            resolved = self._resolve_redirect(website)
            if resolved:
                website = resolved
                logger.debug("Resolved PH redirect for %s → %s", name, website)
            else:
                logger.warning("Could not resolve PH redirect for %s: %s", name, website)

        topics_data = raw_data.get("topics") or {}
        topic_nodes = topics_data.get("nodes") if isinstance(topics_data, dict) else []

        # Apply topics filter (if configured)
        if not self._topics_match_filter(topic_nodes or []):
            logger.debug("Skipping %s — topics don't match filter", name)
            return None

        sector = map_ph_topics_to_sector(topic_nodes or [])

        makers = raw_data.get("makers") or []
        if isinstance(makers, list):
            names: List[str] = []
            for m in makers:
                if not isinstance(m, dict):
                    continue
                raw_name = (m.get("name") or "").strip()
                if not raw_name:
                    continue
                if raw_name.lower() in {"[redacted]", "redacted"}:
                    continue
                names.append(raw_name)
            founder_names = ", ".join(names)
        else:
            founder_names = ""

        created = raw_data.get("createdAt") or ""
        if created:
            try:
                # API returns ISO datetime e.g. 2026-02-08T12:00:00Z
                launch_date = created[:10]
            except (TypeError, IndexError):
                launch_date = None
        else:
            launch_date = None

        tagline = (raw_data.get("tagline") or "").strip() or name
        description = (tagline[:500]) if tagline else ""

        return {
            "source": "ProductHunt",
            "company_name": name,
            "website_url": website,
            "description": description,
            "sector": sector,
            "stage": self.default_stage,
            "location": None,
            "founder_names": founder_names or None,
            "team_size": None,
            "batch": None,
            "launch_date": launch_date,
            "social_signals": {
                "upvotes": votes,
                "comments": int(raw_data.get("commentsCount", 0)),
            },
            "raw_data": raw_data,
        }

    def scrape(self) -> List[Dict[str, Any]]:
        """Fetch recent posts via GraphQL and return list of company dicts."""
        logger.info(
            "ProductHunt scrape starting (days_lookback=%d, min_upvotes=%d, max_pages=%d, page_size=%d)",
            self.days_lookback, self.min_upvotes, self.max_pages, self.page_size,
        )
        posted_after = (datetime.now(timezone.utc) - timedelta(days=self.days_lookback)).strftime(
            "%Y-%m-%dT00:00:00Z"
        )
        results: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        total_nodes = 0
        page = 0

        for page in range(1, self.max_pages + 1):
            variables: Dict[str, Any] = {
                "postedAfter": posted_after,
                "first": self.page_size,
            }
            if cursor:
                variables["after"] = cursor
            data = self._graphql(POSTS_QUERY, variables)
            posts_conn = data.get("posts") or {}
            nodes = posts_conn.get("nodes") or []
            page_info = posts_conn.get("pageInfo") or {}

            page_matched = 0
            page_above_threshold = False
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                total_nodes += 1
                if int(node.get("votesCount", 0)) >= self.min_upvotes:
                    page_above_threshold = True
                company = self.parse_company(node)
                if company:
                    results.append(company)
                    page_matched += 1

            logger.debug("Page %d: %d nodes, %d matched filters", page, len(nodes), page_matched)

            # Early exit: posts are sorted by votes desc, so if no post on
            # this page met the upvote threshold, subsequent pages won't either.
            if nodes and not page_above_threshold:
                logger.info(
                    "ProductHunt stopping early on page %d: no posts with >=%d upvotes "
                    "(results sorted by votes — remaining pages would score lower)",
                    page, self.min_upvotes,
                )
                break

            if not page_info.get("hasNextPage"):
                break
            cursor = page_info.get("endCursor")
            if not cursor:
                break
        else:
            logger.warning("ProductHunt hit max_pages limit (%d) – results may be incomplete", self.max_pages)

        logger.info(
            "ProductHunt scrape done: %d pages, %d total posts, %d matched filters, "
            "%d API requests used",
            page, total_nodes, len(results), self.request_count,
        )
        return results

"""
Base class for all scrapers. Provides retry with exponential backoff, per-run
rate limiting, and common HTTP behavior.
Subclasses implement scrape() and optionally parse_company().
"""
import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

import requests

from utils.exceptions import ScraperError, ScraperFatalError

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class BaseScraper(ABC):
    """
    Base scraper. Subclasses must implement scrape() -> List[Dict].
    Config dict is the source-specific section (e.g. config['sources']['hackernews']).

    Rate-limiting knobs (set per-source in config.yaml):
      ``max_requests_per_run``            – hard cap on HTTP requests this
            instance will make.  0 = unlimited (default).
      ``delay_between_requests_seconds``  – minimum pause between consecutive
            successful HTTP calls.  0 = no delay (default).
    """

    source_name: str = "Base"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.timeout = int(self.config.get("timeout_seconds", 15))
        self.retry_attempts = int(self.config.get("retry_attempts", 3))
        self.retry_backoff_factor = int(self.config.get("retry_backoff_factor", 2))
        self._session = requests.Session()
        self._session.headers.setdefault("User-Agent", DEFAULT_USER_AGENT)
        self._session.max_redirects = 5  # cap redirects to mitigate SSRF risk

        # Per-run rate limiting
        self._request_count: int = 0
        self._failed_request_count: int = 0
        self._max_requests_per_run: int = int(
            self.config.get("max_requests_per_run", 0)
        )
        self._delay_between_requests: float = float(
            self.config.get("delay_between_requests_seconds", 0)
        )

    # -- resource management --------------------------------------------------

    def close(self) -> None:
        """Close the underlying requests session, releasing pooled connections."""
        self._session.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    # -- HTTP helpers --------------------------------------------------------

    @property
    def request_count(self) -> int:
        """Number of successful HTTP requests made so far in this run."""
        return self._request_count

    @property
    def failed_request_count(self) -> int:
        """Number of requests that still failed after retries in this run."""
        return self._failed_request_count

    @property
    def total_request_count(self) -> int:
        """Total completed requests in this run (success + failed)."""
        return self._request_count + self._failed_request_count

    @property
    def request_failure_rate(self) -> float:
        """Failure rate across completed requests (0.0 when no requests yet)."""
        total = self.total_request_count
        if total <= 0:
            return 0.0
        return self._failed_request_count / total

    def _fetch(
        self,
        url: str,
        method: str = "GET",
        **kwargs: Any,
    ) -> requests.Response:
        """
        Perform HTTP request with retries, exponential backoff, and rate
        limiting.  Raises on final failure.  Uses self.timeout, self.retry_*,
        and per-run rate-limit settings.
        """
        # ---- rate-limit guard ------------------------------------------------
        if (
            self._max_requests_per_run > 0
            and self._request_count >= self._max_requests_per_run
        ):
            raise ScraperError(
                f"{self.source_name} reached per-run request limit "
                f"({self._max_requests_per_run}). Stopping to respect API "
                f"rate limits.",
                detail=(
                    f"Increase sources.{self.source_name.lower()}."
                    f"max_requests_per_run in config.yaml if this is too low."
                ),
            )

        # ---- inter-request delay ---------------------------------------------
        if self._request_count > 0 and self._delay_between_requests > 0:
            time.sleep(self._delay_between_requests)

        # ---- request with retries --------------------------------------------
        last_error: Optional[Exception] = None
        for attempt in range(self.retry_attempts):
            try:
                resp = self._session.request(
                    method,
                    url,
                    timeout=self.timeout,
                    **kwargs,
                )
                resp.raise_for_status()
                self._request_count += 1
                return resp
            except requests.HTTPError as e:
                status = e.response.status_code if e.response is not None else 0
                if status in (401, 403):
                    self._failed_request_count += 1
                    raise ScraperFatalError(
                        f"Non-retryable HTTP {status} for {url}",
                        detail=str(e),
                    ) from e
                last_error = e
                if attempt < self.retry_attempts - 1:
                    wait = self.retry_backoff_factor ** attempt
                    time.sleep(wait)
            except (requests.RequestException, OSError) as e:
                last_error = e
                if attempt < self.retry_attempts - 1:
                    wait = self.retry_backoff_factor ** attempt
                    time.sleep(wait)
        self._failed_request_count += 1
        raise ScraperError(
            f"Request to {url} failed after {self.retry_attempts} retries",
            detail=str(last_error),
        ) from last_error

    def _get_json(self, url: str) -> Any:
        """GET URL and return JSON. Raises on failure."""
        resp = self._fetch(url)
        return resp.json()

    @abstractmethod
    def scrape(self) -> List[Dict[str, Any]]:
        """
        Run the scraper and return a list of company dicts in (or close to) canonical schema.
        Each dict should have at least: source, company_name, website_url, description, sector.
        """
        pass

    def parse_company(self, raw_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Convert one raw item to canonical schema. Override in subclass.
        Return None to skip this item.
        """
        return None

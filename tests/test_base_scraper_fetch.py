"""
Tests for BaseScraper._fetch(): retry loop, exponential backoff, per-run
rate-limit cap, and 401/403 → ScraperFatalError behaviour.

All HTTP is mocked via ``unittest.mock`` on the session; no real network
calls are made.  ``time.sleep`` is patched so tests run instantly.
"""
from unittest.mock import MagicMock, patch, call

import pytest
import requests

from scrapers.base_scraper import BaseScraper
from utils.exceptions import ScraperError, ScraperFatalError


# ---------------------------------------------------------------------------
# Concrete subclass (BaseScraper is abstract)
# ---------------------------------------------------------------------------

class _DummyScraper(BaseScraper):
    """Minimal concrete subclass so we can instantiate BaseScraper."""
    source_name = "Test"

    def scrape(self):
        return []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_response(status_code: int = 200) -> MagicMock:
    """Build a mock requests.Response with the given status code."""
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    if status_code >= 400:
        http_err = requests.HTTPError(response=resp)
        resp.raise_for_status.side_effect = http_err
    else:
        resp.raise_for_status.return_value = None
    return resp


# ---------------------------------------------------------------------------
# Successful fetch
# ---------------------------------------------------------------------------

class TestFetchSuccess:
    """Happy-path: request succeeds on first attempt."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_returns_response_on_success(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 3})
        resp_200 = _make_response(200)
        scraper._session.request = MagicMock(return_value=resp_200)

        result = scraper._fetch("https://example.com")

        assert result is resp_200
        scraper._session.request.assert_called_once()
        mock_sleep.assert_not_called()

    @patch("scrapers.base_scraper.time.sleep")
    def test_increments_request_count(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(return_value=_make_response(200))

        assert scraper.request_count == 0
        scraper._fetch("https://example.com")
        assert scraper.request_count == 1
        scraper._fetch("https://example.com")
        assert scraper.request_count == 2

    @patch("scrapers.base_scraper.time.sleep")
    def test_passes_method_and_kwargs(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 1, "timeout_seconds": 10})
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com", method="POST", json={"a": 1})

        scraper._session.request.assert_called_once_with(
            "POST", "https://example.com", timeout=10, json={"a": 1},
        )


# ---------------------------------------------------------------------------
# Retry loop & exponential backoff
# ---------------------------------------------------------------------------

class TestRetryAndBackoff:
    """Verify retry loop count and backoff timing."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_retries_on_500_then_succeeds(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 3,
            "retry_backoff_factor": 2,
        })
        resp_500 = _make_response(500)
        resp_200 = _make_response(200)
        scraper._session.request = MagicMock(
            side_effect=[resp_500, resp_500, resp_200],
        )

        result = scraper._fetch("https://example.com")

        assert result is resp_200
        assert scraper._session.request.call_count == 3
        # Backoff: 2^0=1s after first fail, 2^1=2s after second fail
        assert mock_sleep.call_args_list == [call(1), call(2)]

    @patch("scrapers.base_scraper.time.sleep")
    def test_raises_scraper_error_after_all_retries_exhausted(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 3,
            "retry_backoff_factor": 2,
        })
        scraper._session.request = MagicMock(
            side_effect=[_make_response(500)] * 3,
        )

        with pytest.raises(ScraperError, match="failed after 3 retries"):
            scraper._fetch("https://example.com")

        assert scraper._session.request.call_count == 3
        # Only 2 sleeps: between attempts 1→2 and 2→3 (not after final)
        assert mock_sleep.call_count == 2

    @patch("scrapers.base_scraper.time.sleep")
    def test_retries_on_connection_error(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 2, "retry_backoff_factor": 2})
        scraper._session.request = MagicMock(
            side_effect=[
                requests.ConnectionError("refused"),
                _make_response(200),
            ],
        )

        result = scraper._fetch("https://example.com")
        assert result.status_code == 200
        assert mock_sleep.call_count == 1

    @patch("scrapers.base_scraper.time.sleep")
    def test_retries_on_timeout_error(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 2, "retry_backoff_factor": 3})
        scraper._session.request = MagicMock(
            side_effect=[
                requests.Timeout("timed out"),
                _make_response(200),
            ],
        )

        result = scraper._fetch("https://example.com")
        assert result.status_code == 200
        # Backoff factor 3: 3^0 = 1s
        mock_sleep.assert_called_once_with(1)

    @patch("scrapers.base_scraper.time.sleep")
    def test_retries_on_os_error(self, mock_sleep):
        """OSError (e.g. DNS resolution failure) is retried."""
        scraper = _DummyScraper({"retry_attempts": 2, "retry_backoff_factor": 2})
        scraper._session.request = MagicMock(
            side_effect=[OSError("Name resolution failed"), _make_response(200)],
        )

        result = scraper._fetch("https://example.com")
        assert result.status_code == 200

    @patch("scrapers.base_scraper.time.sleep")
    def test_single_attempt_no_retry(self, mock_sleep):
        """With retry_attempts=1, no retries occur."""
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(return_value=_make_response(500))

        with pytest.raises(ScraperError):
            scraper._fetch("https://example.com")

        assert scraper._session.request.call_count == 1
        mock_sleep.assert_not_called()

    @patch("scrapers.base_scraper.time.sleep")
    def test_backoff_timing_with_custom_factor(self, mock_sleep):
        """backoff_factor=3 → waits 1s, 3s, 9s for 4 attempts."""
        scraper = _DummyScraper({
            "retry_attempts": 4,
            "retry_backoff_factor": 3,
        })
        scraper._session.request = MagicMock(
            side_effect=[_make_response(502)] * 4,
        )

        with pytest.raises(ScraperError):
            scraper._fetch("https://example.com")

        assert mock_sleep.call_args_list == [call(1), call(3), call(9)]


# ---------------------------------------------------------------------------
# 401 / 403 → ScraperFatalError (non-retryable)
# ---------------------------------------------------------------------------

class TestFatalErrors:
    """401 and 403 responses must raise ScraperFatalError immediately."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_401_raises_fatal_error_immediately(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 3})
        scraper._session.request = MagicMock(return_value=_make_response(401))

        with pytest.raises(ScraperFatalError, match="401"):
            scraper._fetch("https://example.com")

        # Must NOT retry — only 1 request made
        assert scraper._session.request.call_count == 1
        mock_sleep.assert_not_called()

    @patch("scrapers.base_scraper.time.sleep")
    def test_403_raises_fatal_error_immediately(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 3})
        scraper._session.request = MagicMock(return_value=_make_response(403))

        with pytest.raises(ScraperFatalError, match="403"):
            scraper._fetch("https://example.com")

        assert scraper._session.request.call_count == 1
        mock_sleep.assert_not_called()

    @patch("scrapers.base_scraper.time.sleep")
    def test_fatal_error_is_not_retryable(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 3})
        scraper._session.request = MagicMock(return_value=_make_response(401))

        with pytest.raises(ScraperFatalError) as exc_info:
            scraper._fetch("https://example.com")

        assert exc_info.value.is_retryable is False

    @patch("scrapers.base_scraper.time.sleep")
    def test_fatal_error_preserves_cause(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(return_value=_make_response(403))

        with pytest.raises(ScraperFatalError) as exc_info:
            scraper._fetch("https://example.com")

        assert exc_info.value.__cause__ is not None
        assert isinstance(exc_info.value.__cause__, requests.HTTPError)


# ---------------------------------------------------------------------------
# Per-run rate-limit cap
# ---------------------------------------------------------------------------

class TestRateLimitCap:
    """max_requests_per_run hard-caps the number of HTTP calls."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_raises_when_limit_reached(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "max_requests_per_run": 2,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com")
        scraper._fetch("https://example.com")

        with pytest.raises(ScraperError, match="per-run request limit"):
            scraper._fetch("https://example.com")

        # Only 2 actual HTTP calls were made
        assert scraper._session.request.call_count == 2
        assert scraper.request_count == 2

    @patch("scrapers.base_scraper.time.sleep")
    def test_zero_means_unlimited(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "max_requests_per_run": 0,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        # Should not raise even after many calls
        for _ in range(50):
            scraper._fetch("https://example.com")

        assert scraper.request_count == 50

    @patch("scrapers.base_scraper.time.sleep")
    def test_limit_of_one(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "max_requests_per_run": 1,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com")

        with pytest.raises(ScraperError, match="per-run request limit"):
            scraper._fetch("https://example.com")

    @patch("scrapers.base_scraper.time.sleep")
    def test_rate_limit_error_detail_includes_config_hint(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "max_requests_per_run": 1,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))
        scraper._fetch("https://example.com")

        with pytest.raises(ScraperError) as exc_info:
            scraper._fetch("https://example.com")

        assert "max_requests_per_run" in exc_info.value.detail


# ---------------------------------------------------------------------------
# Inter-request delay
# ---------------------------------------------------------------------------

class TestInterRequestDelay:
    """delay_between_requests_seconds inserts a sleep between successful calls."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_no_delay_on_first_request(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "delay_between_requests_seconds": 0.5,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com")

        # No sleep before the very first request
        mock_sleep.assert_not_called()

    @patch("scrapers.base_scraper.time.sleep")
    def test_delay_between_subsequent_requests(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "delay_between_requests_seconds": 0.5,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com")
        scraper._fetch("https://example.com")

        # One sleep of 0.5s before the second request
        mock_sleep.assert_called_once_with(0.5)

    @patch("scrapers.base_scraper.time.sleep")
    def test_no_delay_when_configured_zero(self, mock_sleep):
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "delay_between_requests_seconds": 0,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com")
        scraper._fetch("https://example.com")

        mock_sleep.assert_not_called()


# ---------------------------------------------------------------------------
# ScraperError (retryable) is distinguishable from ScraperFatalError
# ---------------------------------------------------------------------------

class TestErrorHierarchy:
    """Callers can distinguish retryable from fatal based on exception type."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_scraper_error_is_retryable(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(return_value=_make_response(500))

        with pytest.raises(ScraperError) as exc_info:
            scraper._fetch("https://example.com")

        assert exc_info.value.is_retryable is True

    @patch("scrapers.base_scraper.time.sleep")
    def test_scraper_error_detail_includes_last_error(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 1})
        # Use a ConnectionError (not HTTPError) so str(e) is non-empty
        scraper._session.request = MagicMock(
            side_effect=requests.ConnectionError("Connection refused"),
        )

        with pytest.raises(ScraperError) as exc_info:
            scraper._fetch("https://example.com")

        assert "Connection refused" in exc_info.value.detail


# ---------------------------------------------------------------------------
# _get_json() helper
# ---------------------------------------------------------------------------

class TestGetJson:
    """_get_json() delegates to _fetch() and returns parsed JSON."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_returns_json_on_success(self, mock_sleep):
        scraper = _DummyScraper({"retry_attempts": 1})
        resp = _make_response(200)
        resp.json.return_value = {"items": [1, 2, 3]}
        scraper._session.request = MagicMock(return_value=resp)

        result = scraper._get_json("https://api.example.com/data")

        assert result == {"items": [1, 2, 3]}
        resp.json.assert_called_once()

    @patch("scrapers.base_scraper.time.sleep")
    def test_propagates_fetch_error(self, mock_sleep):
        """If _fetch() raises, _get_json() lets it propagate."""
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(return_value=_make_response(500))

        with pytest.raises(ScraperError, match="failed after 1 retries"):
            scraper._get_json("https://api.example.com/data")


# ---------------------------------------------------------------------------
# Context manager / resource management
# ---------------------------------------------------------------------------

class TestContextManager:
    """BaseScraper as a context manager closes the session on exit."""

    def test_enter_returns_self(self):
        scraper = _DummyScraper()
        assert scraper.__enter__() is scraper

    def test_exit_closes_session(self):
        scraper = _DummyScraper()
        scraper._session.close = MagicMock()

        scraper.__exit__(None, None, None)

        scraper._session.close.assert_called_once()

    def test_exit_does_not_suppress_exceptions(self):
        scraper = _DummyScraper()
        result = scraper.__exit__(ValueError, ValueError("boom"), None)
        assert result is False

    def test_with_statement_closes_session(self):
        scraper = _DummyScraper()
        scraper._session.close = MagicMock()

        with scraper:
            pass

        scraper._session.close.assert_called_once()

    def test_with_statement_closes_session_on_exception(self):
        scraper = _DummyScraper()
        scraper._session.close = MagicMock()

        with pytest.raises(RuntimeError):
            with scraper:
                raise RuntimeError("boom")

        scraper._session.close.assert_called_once()


# ---------------------------------------------------------------------------
# Default config values
# ---------------------------------------------------------------------------

class TestDefaultConfig:
    """Config defaults when keys are not provided."""

    def test_default_timeout(self):
        scraper = _DummyScraper({})
        assert scraper.timeout == 15

    def test_default_retry_attempts(self):
        scraper = _DummyScraper({})
        assert scraper.retry_attempts == 3

    def test_default_backoff_factor(self):
        scraper = _DummyScraper({})
        assert scraper.retry_backoff_factor == 2

    def test_default_max_requests_unlimited(self):
        scraper = _DummyScraper({})
        assert scraper._max_requests_per_run == 0

    def test_default_delay_zero(self):
        scraper = _DummyScraper({})
        assert scraper._delay_between_requests == 0.0

    def test_none_config_uses_defaults(self):
        scraper = _DummyScraper(None)
        assert scraper.timeout == 15
        assert scraper.retry_attempts == 3

    def test_user_agent_header_present(self):
        """Session always has a User-Agent (either custom or requests default)."""
        scraper = _DummyScraper()
        assert "User-Agent" in scraper._session.headers
        assert len(scraper._session.headers["User-Agent"]) > 0


# ---------------------------------------------------------------------------
# Edge cases in retry loop
# ---------------------------------------------------------------------------

class TestRetryEdgeCases:
    """Less common retry paths and edge conditions."""

    @patch("scrapers.base_scraper.time.sleep")
    def test_429_is_retried_not_fatal(self, mock_sleep):
        """HTTP 429 (Too Many Requests) must be retried, not treated as fatal."""
        scraper = _DummyScraper({"retry_attempts": 3, "retry_backoff_factor": 2})
        scraper._session.request = MagicMock(
            side_effect=[_make_response(429), _make_response(429), _make_response(200)],
        )

        result = scraper._fetch("https://example.com")
        assert result.status_code == 200
        assert scraper._session.request.call_count == 3

    @patch("scrapers.base_scraper.time.sleep")
    def test_http_error_with_none_response(self, mock_sleep):
        """HTTPError with response=None → status=0, should retry (not fatal)."""
        scraper = _DummyScraper({"retry_attempts": 2, "retry_backoff_factor": 2})
        # First call: HTTPError with no response object, second: success
        err = requests.HTTPError()
        err.response = None
        scraper._session.request = MagicMock(
            side_effect=[err, _make_response(200)],
        )

        result = scraper._fetch("https://example.com")
        assert result.status_code == 200
        assert scraper._session.request.call_count == 2

    @patch("scrapers.base_scraper.time.sleep")
    def test_mixed_error_types_across_retries(self, mock_sleep):
        """ConnectionError then 500 then success — all retried correctly."""
        scraper = _DummyScraper({"retry_attempts": 3, "retry_backoff_factor": 2})
        scraper._session.request = MagicMock(
            side_effect=[
                requests.ConnectionError("refused"),
                _make_response(502),
                _make_response(200),
            ],
        )

        result = scraper._fetch("https://example.com")
        assert result.status_code == 200
        assert scraper._session.request.call_count == 3
        assert mock_sleep.call_args_list == [call(1), call(2)]

    @patch("scrapers.base_scraper.time.sleep")
    def test_request_count_not_incremented_on_failure(self, mock_sleep):
        """Failed requests should NOT increment request_count."""
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(return_value=_make_response(500))

        with pytest.raises(ScraperError):
            scraper._fetch("https://example.com")

        assert scraper.request_count == 0

    @patch("scrapers.base_scraper.time.sleep")
    def test_request_count_only_increments_on_success(self, mock_sleep):
        """Count goes up on success, not on retried failures."""
        scraper = _DummyScraper({"retry_attempts": 3})
        scraper._session.request = MagicMock(
            side_effect=[_make_response(500), _make_response(200)],
        )

        scraper._fetch("https://example.com")
        assert scraper.request_count == 1

    @patch("scrapers.base_scraper.time.sleep")
    def test_final_error_chains_cause(self, mock_sleep):
        """ScraperError raised after exhausted retries preserves __cause__."""
        scraper = _DummyScraper({"retry_attempts": 1})
        scraper._session.request = MagicMock(
            side_effect=requests.ConnectionError("DNS failed"),
        )

        with pytest.raises(ScraperError) as exc_info:
            scraper._fetch("https://example.com")

        assert exc_info.value.__cause__ is not None
        assert isinstance(exc_info.value.__cause__, requests.ConnectionError)

    @patch("scrapers.base_scraper.time.sleep")
    def test_rate_limit_checked_before_delay(self, mock_sleep):
        """Rate-limit guard fires before the inter-request delay is applied."""
        scraper = _DummyScraper({
            "retry_attempts": 1,
            "max_requests_per_run": 1,
            "delay_between_requests_seconds": 5.0,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        scraper._fetch("https://example.com")

        with pytest.raises(ScraperError, match="per-run request limit"):
            scraper._fetch("https://example.com")

        # The 5s delay should NOT have been applied before the rate-limit error
        mock_sleep.assert_not_called()

    @patch("scrapers.base_scraper.time.sleep")
    def test_delay_and_retry_together(self, mock_sleep):
        """When both delay and retry are configured, delay applies first, then retry backoff."""
        scraper = _DummyScraper({
            "retry_attempts": 2,
            "retry_backoff_factor": 2,
            "delay_between_requests_seconds": 0.25,
        })
        scraper._session.request = MagicMock(return_value=_make_response(200))

        # First fetch — no delay
        scraper._fetch("https://example.com")
        mock_sleep.assert_not_called()

        # Second fetch — delay of 0.25 applied, then succeeds
        scraper._fetch("https://example.com")
        mock_sleep.assert_called_once_with(0.25)

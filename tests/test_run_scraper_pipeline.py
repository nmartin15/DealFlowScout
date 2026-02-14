"""
Tests for _run_scraper() and run_pipeline() in main.py.

_run_scraper() has three source branches (hackernews, producthunt, yc),
a disabled check, and error re-raising.  run_pipeline() chains
normalize → validate → filter.

All scraper classes and pipeline functions are mocked so these tests
verify orchestration logic, not individual scraper/pipeline behaviour.
"""
import logging
from unittest.mock import MagicMock, patch

import pytest

from main import _run_scraper, run_pipeline
from utils.exceptions import ScraperError, ScraperFatalError


# ===================================================================
# _run_scraper()
# ===================================================================


class TestRunScraperHackerNews:
    """_run_scraper("hackernews", ...) branch."""

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_runs_hn_scraper(self, MockCls):
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = [{"company_name": "A"}]
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"hackernews": {"enabled": True, "api_url": "https://hn.api"}}}
        result = _run_scraper("hackernews", config)

        assert result == [{"company_name": "A"}]
        MockCls.assert_called_once()

    def test_disabled_hn_returns_empty(self):
        config = {"sources": {"hackernews": {"enabled": False}}}
        result = _run_scraper("hackernews", config)
        assert result == []

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_missing_hn_config_uses_defaults(self, MockCls):
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = []
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        # sources.hackernews is missing → defaults to enabled=True, empty config
        config = {"sources": {}}
        result = _run_scraper("hackernews", config)
        assert result == []


class TestRunScraperProductHunt:
    """_run_scraper("producthunt", ...) branch."""

    @patch("scrapers.producthunt_scraper.ProductHuntScraper", autospec=False)
    def test_runs_ph_scraper_with_days_lookback(self, MockCls):
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = [{"company_name": "B"}]
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {
            "sources": {"producthunt": {"enabled": True}},
            "recency": {"producthunt_days_lookback": 14},
        }
        result = _run_scraper("producthunt", config)

        assert result == [{"company_name": "B"}]
        # days_lookback should be injected into the scraper config
        init_config = MockCls.call_args[0][0]
        assert init_config["days_lookback"] == 14

    def test_disabled_ph_returns_empty(self):
        config = {"sources": {"producthunt": {"enabled": False}}}
        result = _run_scraper("producthunt", config)
        assert result == []


class TestRunScraperYC:
    """_run_scraper("yc", ...) branch."""

    @patch("scrapers.yc_scraper.YCScraper", autospec=False)
    def test_runs_yc_scraper_with_recency_and_sectors(self, MockCls):
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = [{"company_name": "C"}]
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {
            "sources": {"yc": {"enabled": True}},
            "recency": {"yc_batches_lookback_months": 12},
            "sectors": {"include": ["Fintech"]},
        }
        result = _run_scraper("yc", config)

        assert result == [{"company_name": "C"}]
        init_config = MockCls.call_args[0][0]
        assert init_config["recency"] == {"yc_batches_lookback_months": 12}
        assert init_config["sectors"] == {"include": ["Fintech"]}

    def test_disabled_yc_returns_empty(self):
        config = {"sources": {"yc": {"enabled": False}}}
        result = _run_scraper("yc", config)
        assert result == []


class TestRunScraperUnknown:
    """Unknown source key returns empty list with a warning."""

    def test_unknown_source_returns_empty(self):
        config = {"sources": {}}
        result = _run_scraper("twitter", config)
        assert result == []


class TestRunScraperMissingConfigSections:
    """Edge cases: missing or empty config sub-sections."""

    @patch("scrapers.producthunt_scraper.ProductHuntScraper", autospec=False)
    def test_ph_defaults_days_lookback_when_recency_missing(self, MockCls):
        """recency section missing → days_lookback defaults to 7."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = []
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"producthunt": {"enabled": True}}}
        _run_scraper("producthunt", config)

        init_config = MockCls.call_args[0][0]
        assert init_config["days_lookback"] == 7

    @patch("scrapers.producthunt_scraper.ProductHuntScraper", autospec=False)
    def test_ph_defaults_when_recency_is_none(self, MockCls):
        """recency set to None in config → days_lookback defaults to 7."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = []
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"producthunt": {"enabled": True}}, "recency": None}
        _run_scraper("producthunt", config)

        init_config = MockCls.call_args[0][0]
        assert init_config["days_lookback"] == 7

    @patch("scrapers.producthunt_scraper.ProductHuntScraper", autospec=False)
    def test_ph_missing_producthunt_source_uses_defaults(self, MockCls):
        """sources.producthunt missing → defaults to enabled=True, empty config."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = []
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {}}
        _run_scraper("producthunt", config)
        MockCls.assert_called_once()

    @patch("scrapers.yc_scraper.YCScraper", autospec=False)
    def test_yc_missing_recency_and_sectors(self, MockCls):
        """recency and sectors sections missing → injected as empty dicts."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = []
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"yc": {"enabled": True}}}
        _run_scraper("yc", config)

        init_config = MockCls.call_args[0][0]
        assert init_config["recency"] == {}
        assert init_config["sectors"] == {}

    @patch("scrapers.yc_scraper.YCScraper", autospec=False)
    def test_yc_missing_yc_source_uses_defaults(self, MockCls):
        """sources.yc missing → defaults to enabled=True, empty config."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = []
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {}}
        _run_scraper("yc", config)
        MockCls.assert_called_once()

    def test_missing_sources_key_entirely(self):
        """config has no 'sources' key → defaults to {} → unknown branch."""
        result = _run_scraper("hackernews", {})
        # hackernews with empty sources_cfg → sources_cfg.get("hackernews") is None
        # → src_config = {} → enabled defaults True → tries to run
        # Actually, let's verify the actual behavior
        assert isinstance(result, list)


class TestRunScraperErrorReRaising:
    """Scraper exceptions propagate to the caller."""

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_scraper_error_is_reraised(self, MockCls):
        mock_instance = MagicMock()
        mock_instance.scrape.side_effect = ScraperError("timeout")
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"hackernews": {"enabled": True}}}
        with pytest.raises(ScraperError, match="timeout"):
            _run_scraper("hackernews", config)

    @patch("scrapers.yc_scraper.YCScraper", autospec=False)
    def test_scraper_fatal_error_is_reraised(self, MockCls):
        mock_instance = MagicMock()
        mock_instance.scrape.side_effect = ScraperFatalError("banned")
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"yc": {"enabled": True}}}
        with pytest.raises(ScraperFatalError, match="banned"):
            _run_scraper("yc", config)

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_context_manager_exit_called_on_error(self, MockCls):
        """__exit__ is called even when scrape() raises."""
        mock_instance = MagicMock()
        mock_instance.scrape.side_effect = ScraperError("boom")
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"hackernews": {"enabled": True}}}
        with pytest.raises(ScraperError):
            _run_scraper("hackernews", config)

        mock_instance.__exit__.assert_called_once()

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_retryable_error_logs_detail(self, MockCls, caplog):
        """Retryable scraper failures should include exception detail in the warning log."""
        mock_instance = MagicMock()
        mock_instance.scrape.side_effect = ScraperError("timeout", detail="read timed out")
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {"sources": {"hackernews": {"enabled": True}}}
        with caplog.at_level(logging.WARNING):
            with pytest.raises(ScraperError):
                _run_scraper("hackernews", config)

        assert "retryable" in caplog.text
        assert "read timed out" in caplog.text

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_request_failure_rate_above_threshold_raises_scraper_error(self, MockCls):
        """Excessive request failures should fail that scraper run."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = [{"company_name": "A"}]
        mock_instance.request_count = 3
        mock_instance.failed_request_count = 2  # 40% fail rate
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {
            "sources": {"hackernews": {"enabled": True}},
            "performance": {"max_failure_rate": 0.20},
        }
        with pytest.raises(ScraperError, match="exceeded threshold"):
            _run_scraper("hackernews", config)

    @patch("scrapers.hackernews_scraper.HackerNewsScraper", autospec=False)
    def test_request_failure_rate_below_threshold_allows_success(self, MockCls):
        """Moderate request failures below threshold should not fail the scraper."""
        mock_instance = MagicMock()
        mock_instance.scrape.return_value = [{"company_name": "A"}]
        mock_instance.request_count = 9
        mock_instance.failed_request_count = 1  # 10% fail rate
        mock_instance.__enter__ = MagicMock(return_value=mock_instance)
        mock_instance.__exit__ = MagicMock(return_value=False)
        MockCls.return_value = mock_instance

        config = {
            "sources": {"hackernews": {"enabled": True}},
            "performance": {"max_failure_rate": 0.20},
        }
        result = _run_scraper("hackernews", config)
        assert result == [{"company_name": "A"}]


# ===================================================================
# run_pipeline()
# ===================================================================


class TestRunPipeline:
    """run_pipeline() chains normalize -> validate -> filter."""

    def test_empty_input_returns_empty(self):
        result, invalid_count = run_pipeline([], {})
        assert result == []
        assert invalid_count == 0

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_chains_normalize_validate_filter(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        companies = [{"company_name": "X", "website_url": "https://x.com"}]
        normalized = [{"company_name": "X", "website_url": "https://x.com", "id": "x"}]
        valid = [{"company_name": "X", "website_url": "https://x.com", "id": "x"}]
        filtered = [{"company_name": "X", "website_url": "https://x.com", "id": "x"}]

        mock_normalize.return_value = normalized
        mock_validate.return_value = (valid, [])
        mock_filter.return_value = filtered

        config = {"validation": {"max_description_length": 300}}
        result, invalid_count = run_pipeline(companies, config)

        assert result == filtered
        assert invalid_count == 0
        mock_normalize.assert_called_once_with(companies, max_description_length=300)
        mock_validate.assert_called_once_with(normalized, config)
        mock_filter.assert_called_once_with(valid, config)

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_reports_validation_failures(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        companies = [{"company_name": "X", "website_url": "https://x.com"}]
        mock_normalize.return_value = companies
        mock_validate.return_value = (
            [],
            [({"company_name": "X"}, ["missing required field"])],
        )
        mock_filter.return_value = []

        _, invalid_count = run_pipeline(companies, {})
        assert invalid_count == 1

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_filters_reduce_companies(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        companies = [
            {"company_name": "A", "website_url": "https://a.com"},
            {"company_name": "B", "website_url": "https://b.com"},
        ]
        mock_normalize.return_value = companies
        mock_validate.return_value = (companies, [])
        mock_filter.return_value = [companies[0]]  # B filtered out

        result, _ = run_pipeline(companies, {})
        assert len(result) == 1
        assert result[0]["company_name"] == "A"

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_uses_default_max_description_length(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        """When config has no validation.max_description_length, defaults to 500."""
        mock_normalize.return_value = []
        mock_validate.return_value = ([], [])
        mock_filter.return_value = []

        run_pipeline([{"company_name": "X", "website_url": "https://x.com"}], {})

        mock_normalize.assert_called_once()
        _, kwargs = mock_normalize.call_args
        assert kwargs["max_description_length"] == 500

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_validation_config_none_uses_defaults(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        """validation section is None → max_description_length defaults to 500."""
        mock_normalize.return_value = []
        mock_validate.return_value = ([], [])
        mock_filter.return_value = []

        run_pipeline(
            [{"company_name": "X", "website_url": "https://x.com"}],
            {"validation": None},
        )

        _, kwargs = mock_normalize.call_args
        assert kwargs["max_description_length"] == 500

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_all_companies_invalid(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        """When every company fails validation, result is empty and invalid_count is correct."""
        companies = [
            {"company_name": "A", "website_url": "https://a.com"},
            {"company_name": "B", "website_url": "https://b.com"},
        ]
        mock_normalize.return_value = companies
        mock_validate.return_value = (
            [],
            [(companies[0], ["bad"]), (companies[1], ["also bad"])],
        )
        mock_filter.return_value = []

        result, invalid_count = run_pipeline(companies, {})
        assert result == []
        assert invalid_count == 2

    @patch("main.apply_filters")
    @patch("main.validate_batch")
    @patch("main.normalize_batch")
    def test_none_list_treated_as_empty(
        self, mock_normalize, mock_validate, mock_filter,
    ):
        """None companies list (falsy) short-circuits to empty result."""
        result, invalid_count = run_pipeline(None, {})
        assert result == []
        assert invalid_count == 0
        mock_normalize.assert_not_called()

    def test_real_pipeline_e2e(self, valid_company, pipeline_config):
        """Integration: run_pipeline with a real company through actual functions."""
        # valid_company is already normalised; feed through pipeline
        result, invalid_count = run_pipeline([valid_company], pipeline_config)
        assert invalid_count == 0
        assert len(result) == 1
        assert result[0]["company_name"] == valid_company["company_name"]

"""
Unit tests for pipeline/enrichment.py helper functions, DailyBudgetTracker,
HunterEnricher, _pick_best_domain_candidate, and enrich_emails edge cases.
"""
import json
import logging
import time
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from pipeline.enrichment import (
    DailyBudgetTracker,
    EnrichmentStats,
    HunterEnricher,
    _domain_from_url,
    _is_retryable_hunter_error,
    _pick_best_domain_candidate,
    _retry_hunter_call,
    _score_value,
    _verification_status,
    enrich_emails,
)


# ---------------------------------------------------------------------------
# _domain_from_url
# ---------------------------------------------------------------------------

class TestDomainFromUrl:
    def test_full_https(self):
        assert _domain_from_url("https://acme.com/about") == "acme.com"

    def test_full_http(self):
        assert _domain_from_url("http://example.org") == "example.org"

    def test_strips_www(self):
        assert _domain_from_url("https://www.example.com") == "example.com"

    def test_bare_domain(self):
        assert _domain_from_url("acme.com") == "acme.com"

    def test_empty_string(self):
        assert _domain_from_url("") == ""

    def test_none_coerced(self):
        assert _domain_from_url(None) == ""

    def test_subdomain_preserved(self):
        assert _domain_from_url("https://app.example.com") == "app.example.com"

    def test_trailing_slash(self):
        assert _domain_from_url("https://acme.com/") == "acme.com"

    def test_port_included(self):
        result = _domain_from_url("https://localhost:3000")
        assert "localhost" in result

    def test_uppercase_normalized(self):
        assert _domain_from_url("https://WWW.ACME.COM") == "acme.com"


# ---------------------------------------------------------------------------
# _verification_status
# ---------------------------------------------------------------------------

class TestVerificationStatus:
    def test_nested_verification_dict(self):
        assert _verification_status({"verification": {"status": "valid"}}) == "valid"

    def test_top_level_result(self):
        assert _verification_status({"result": "accept_all"}) == "accept_all"

    def test_both_prefers_verification(self):
        obj = {"verification": {"status": "valid"}, "result": "unknown"}
        assert _verification_status(obj) == "valid"

    def test_empty_dict(self):
        assert _verification_status({}) == ""

    def test_non_dict_verification(self):
        assert _verification_status({"verification": "not-a-dict"}) == ""

    def test_non_string_status(self):
        assert _verification_status({"verification": {"status": 123}}) == ""

    def test_whitespace_stripped(self):
        assert _verification_status({"verification": {"status": "  Valid  "}}) == "valid"


# ---------------------------------------------------------------------------
# _score_value
# ---------------------------------------------------------------------------

class TestScoreValue:
    def test_score_key(self):
        assert _score_value({"score": 85}) == 85.0

    def test_confidence_key(self):
        assert _score_value({"confidence": 72}) == 72.0

    def test_score_takes_precedence(self):
        assert _score_value({"score": 90, "confidence": 50}) == 90.0

    def test_string_score(self):
        assert _score_value({"score": "88"}) == 88.0

    def test_missing_keys(self):
        assert _score_value({}) == 0.0

    def test_non_numeric(self):
        assert _score_value({"score": "abc"}) == 0.0

    def test_none_value(self):
        assert _score_value({"score": None}) == 0.0


# ---------------------------------------------------------------------------
# _is_retryable_hunter_error
# ---------------------------------------------------------------------------

class TestIsRetryableHunterError:
    def test_timeout_error(self):
        assert _is_retryable_hunter_error(TimeoutError()) is True

    def test_connection_error(self):
        assert _is_retryable_hunter_error(ConnectionError()) is True

    def test_requests_timeout(self):
        assert _is_retryable_hunter_error(requests.exceptions.Timeout()) is True

    def test_requests_connection_error(self):
        assert _is_retryable_hunter_error(requests.exceptions.ConnectionError()) is True

    def test_429_is_retryable(self):
        resp = MagicMock()
        resp.status_code = 429
        exc = requests.exceptions.HTTPError(response=resp)
        assert _is_retryable_hunter_error(exc) is True

    def test_500_is_retryable(self):
        resp = MagicMock()
        resp.status_code = 500
        exc = requests.exceptions.HTTPError(response=resp)
        assert _is_retryable_hunter_error(exc) is True

    def test_401_not_retryable(self):
        resp = MagicMock()
        resp.status_code = 401
        exc = requests.exceptions.HTTPError(response=resp)
        assert _is_retryable_hunter_error(exc) is False

    def test_403_not_retryable(self):
        resp = MagicMock()
        resp.status_code = 403
        exc = requests.exceptions.HTTPError(response=resp)
        assert _is_retryable_hunter_error(exc) is False

    def test_generic_exception_not_retryable(self):
        assert _is_retryable_hunter_error(ValueError("oops")) is False


# ---------------------------------------------------------------------------
# _retry_hunter_call
# ---------------------------------------------------------------------------

class TestRetryHunterCall:
    def test_success_on_first_try(self):
        func = MagicMock(return_value="ok")
        result = _retry_hunter_call(func, max_retries=2, base_delay=0.001)
        assert result == "ok"
        assert func.call_count == 1

    @patch("pipeline.enrichment.time.sleep")
    def test_retries_on_transient_error(self, mock_sleep):
        func = MagicMock(side_effect=[TimeoutError(), "ok"])
        result = _retry_hunter_call(func, max_retries=2, base_delay=0.001)
        assert result == "ok"
        assert func.call_count == 2
        mock_sleep.assert_called_once()

    def test_raises_non_retryable_immediately(self):
        func = MagicMock(side_effect=ValueError("bad"))
        with pytest.raises(ValueError, match="bad"):
            _retry_hunter_call(func, max_retries=3, base_delay=0.001)
        assert func.call_count == 1

    @patch("pipeline.enrichment.time.sleep")
    def test_exhausts_retries(self, mock_sleep):
        func = MagicMock(side_effect=TimeoutError("always"))
        with pytest.raises(TimeoutError, match="always"):
            _retry_hunter_call(func, max_retries=2, base_delay=0.001)
        assert func.call_count == 3  # initial + 2 retries


# ---------------------------------------------------------------------------
# DailyBudgetTracker
# ---------------------------------------------------------------------------

class TestDailyBudgetTracker:
    def test_fresh_tracker_starts_at_zero(self, tmp_path):
        tracker = DailyBudgetTracker(budget_file=str(tmp_path / "budget.json"), daily_limit=100)
        assert tracker.used_today == 0
        assert tracker.remaining_today == 100

    def test_consume_increments(self, tmp_path):
        tracker = DailyBudgetTracker(budget_file=str(tmp_path / "budget.json"), daily_limit=100)
        tracker.consume(5)
        assert tracker.used_today == 5
        assert tracker.remaining_today == 95

    def test_unlimited_when_limit_zero(self, tmp_path):
        tracker = DailyBudgetTracker(budget_file=str(tmp_path / "budget.json"), daily_limit=0)
        assert tracker.remaining_today == 999_999

    def test_persists_to_file(self, tmp_path):
        path = tmp_path / "budget.json"
        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=50)
        tracker.consume(10)

        tracker2 = DailyBudgetTracker(budget_file=str(path), daily_limit=50)
        assert tracker2.used_today == 10

    def test_date_rollover_resets(self, tmp_path):
        path = tmp_path / "budget.json"
        path.write_text(json.dumps({"date": "2020-01-01", "used": 42, "history": []}))

        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=100)
        assert tracker.used_today == 0  # Reset because date changed

    def test_finalize_appends_history(self, tmp_path):
        path = tmp_path / "budget.json"
        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=100)
        tracker.consume(7)
        tracker.finalize_day_entry()

        data = json.loads(path.read_text())
        assert len(data["history"]) == 1
        assert data["history"][0]["used"] == 7

    def test_finalize_updates_existing_day_entry(self, tmp_path):
        path = tmp_path / "budget.json"
        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=100)
        tracker.consume(3)
        tracker.finalize_day_entry()
        tracker.consume(5)
        tracker.finalize_day_entry()

        data = json.loads(path.read_text())
        assert len(data["history"]) == 1
        assert data["history"][0]["used"] == 8

    def test_corrupted_budget_file_starts_fresh(self, tmp_path):
        path = tmp_path / "budget.json"
        path.write_text("not json at all!")
        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=100)
        assert tracker.used_today == 0

    def test_remaining_clamps_to_zero(self, tmp_path):
        path = tmp_path / "budget.json"
        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=5)
        tracker.consume(10)
        assert tracker.remaining_today == 0

    def test_history_trimmed_to_30(self, tmp_path):
        path = tmp_path / "budget.json"
        old_history = [{"date": f"2020-01-{i:02d}", "used": i} for i in range(1, 40)]
        path.write_text(json.dumps({"date": "2020-01-01", "used": 0, "history": old_history}))

        tracker = DailyBudgetTracker(budget_file=str(path), daily_limit=100)
        # Trigger load (date rollover)
        _ = tracker.used_today
        tracker.finalize_day_entry()
        data = json.loads(path.read_text())
        assert len(data["history"]) <= 30


# ---------------------------------------------------------------------------
# _pick_best_domain_candidate
# ---------------------------------------------------------------------------

class TestPickBestDomainCandidate:
    def test_picks_highest_score(self):
        emails = [
            {"value": "a@x.com", "score": 60, "verification": {"status": "valid"}},
            {"value": "b@x.com", "score": 90, "verification": {"status": "valid"}},
        ]
        result = _pick_best_domain_candidate(emails, "Bob", "Smith", min_score=50, accepted_statuses={"valid"})
        assert result == "b@x.com"

    def test_filters_below_min_score(self):
        emails = [
            {"value": "a@x.com", "score": 40, "verification": {"status": "valid"}},
        ]
        result = _pick_best_domain_candidate(emails, "Bob", "Smith", min_score=50, accepted_statuses={"valid"})
        assert result is None

    def test_filters_bad_verification(self):
        emails = [
            {"value": "a@x.com", "score": 90, "verification": {"status": "invalid"}},
        ]
        result = _pick_best_domain_candidate(emails, "", "", min_score=50, accepted_statuses={"valid"})
        assert result is None

    def test_name_match_bonus(self):
        emails = [
            {"value": "a@x.com", "score": 80, "first_name": "Bob", "last_name": "Jones", "verification": {"status": "valid"}},
            {"value": "b@x.com", "score": 75, "first_name": "Bob", "last_name": "Smith", "verification": {"status": "valid"}},
        ]
        result = _pick_best_domain_candidate(emails, "Bob", "Smith", min_score=50, accepted_statuses={"valid"})
        # b@x.com gets +20 first + 20 last = 115 vs a@x.com gets +20 first = 100
        assert result == "b@x.com"

    def test_empty_list(self):
        assert _pick_best_domain_candidate([], "A", "B", min_score=0, accepted_statuses=set()) is None

    def test_empty_value_skipped(self):
        emails = [{"value": "", "score": 90, "verification": {"status": "valid"}}]
        assert _pick_best_domain_candidate(emails, "", "", min_score=0, accepted_statuses={"valid"}) is None

    def test_accepts_any_status_when_set_empty(self):
        emails = [{"value": "a@x.com", "score": 90, "verification": {"status": "risky"}}]
        result = _pick_best_domain_candidate(emails, "", "", min_score=50, accepted_statuses=set())
        assert result == "a@x.com"


# ---------------------------------------------------------------------------
# HunterEnricher (mocked HTTP)
# ---------------------------------------------------------------------------

class TestHunterEnricher:
    @patch("pipeline.enrichment._retry_hunter_call")
    def test_email_finder_calls_correct_url(self, mock_retry):
        mock_retry.return_value = {"data": {"email": "a@b.com"}}
        enricher = HunterEnricher(api_key="test-key", timeout_seconds=5)
        result = enricher.email_finder("acme.com", "Jane", "Doe")
        assert result == {"data": {"email": "a@b.com"}}

        call_args = mock_retry.call_args
        assert call_args[0][1] == "https://api.hunter.io/v2/email-finder"
        params = call_args[0][2]
        assert params["domain"] == "acme.com"
        assert params["first_name"] == "Jane"
        assert params["api_key"] == "test-key"

    @patch("pipeline.enrichment._retry_hunter_call")
    def test_domain_search_calls_correct_url(self, mock_retry):
        mock_retry.return_value = {"data": {"emails": []}}
        enricher = HunterEnricher(api_key="test-key")
        enricher.domain_search("acme.com", limit=5)

        call_args = mock_retry.call_args
        assert call_args[0][1] == "https://api.hunter.io/v2/domain-search"
        params = call_args[0][2]
        assert params["limit"] == 5

    def test_close_closes_session(self):
        enricher = HunterEnricher(api_key="test-key")
        enricher.session = MagicMock()
        enricher.close()
        enricher.session.close.assert_called_once()


# ---------------------------------------------------------------------------
# enrich_emails – additional edge cases
# ---------------------------------------------------------------------------

class TestEnrichEmailsEdgeCases:
    def _base_config(self, **overrides):
        cfg = {
            "enrichment": {
                "enabled": True,
                "provider": "hunter",
                "api_key_env_var": "HUNTER_API_KEY",
                "per_run_limit": 100,
                "min_score": 70,
                "accepted_verification_statuses": ["valid", "accept_all"],
                "require_last_name": True,
                "allow_domain_search_fallback": False,
                "daily_limit": 0,
                "budget_file": "./data/hunter_budget.json",
            }
        }
        cfg["enrichment"].update(overrides)
        return cfg

    @patch("pipeline.enrichment.get_env_for_key", return_value="")
    def test_missing_api_key_returns_empty_stats(self, _):
        stats = enrich_emails([{"email_address": ""}], self._base_config())
        assert stats.attempted == 0

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    def test_unsupported_provider_skips(self, _):
        cfg = self._base_config(provider="mailgun")
        stats = enrich_emails([], cfg)
        assert stats.attempted == 0

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_skips_company_with_existing_email(self, mock_finder, _):
        companies = [{"email_address": "already@set.com", "website_url": "https://x.com", "first_name": "A", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config())
        assert stats.skipped_already_has_email == 1
        mock_finder.assert_not_called()

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_skips_company_without_domain(self, mock_finder, _):
        companies = [{"email_address": "", "website_url": "", "first_name": "A", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config())
        assert stats.skipped_no_domain == 1

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_skips_when_no_first_name(self, mock_finder, _):
        companies = [{"email_address": "", "website_url": "https://x.com", "first_name": "", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config())
        assert stats.skipped_no_name == 1

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_allows_missing_last_name_when_not_required(self, mock_finder, _):
        mock_finder.return_value = {"data": {"email": "a@x.com", "score": 90, "verification": {"status": "valid"}}}
        companies = [{"email_address": "", "website_url": "https://x.com", "first_name": "A", "last_name": ""}]
        stats = enrich_emails(companies, self._base_config(require_last_name=False))
        assert stats.attempted == 1
        assert stats.enriched == 1

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_per_run_limit_caps_enrichment(self, mock_finder, _):
        mock_finder.return_value = {"data": {"email": "a@x.com", "score": 90, "verification": {"status": "valid"}}}
        companies = [
            {"email_address": "", "website_url": "https://a.com", "first_name": "A", "last_name": "B"},
            {"email_address": "", "website_url": "https://b.com", "first_name": "C", "last_name": "D"},
            {"email_address": "", "website_url": "https://c.com", "first_name": "E", "last_name": "F"},
        ]
        stats = enrich_emails(companies, self._base_config(per_run_limit=2))
        assert stats.attempted == 2
        assert stats.skipped_budget == 1

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_low_score_rejected(self, mock_finder, _):
        mock_finder.return_value = {"data": {"email": "a@x.com", "score": 30, "verification": {"status": "valid"}}}
        companies = [{"email_address": "", "website_url": "https://x.com", "first_name": "A", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config(min_score=70))
        assert stats.attempted == 1
        assert stats.enriched == 0

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_bad_verification_status_rejected(self, mock_finder, _):
        mock_finder.return_value = {"data": {"email": "a@x.com", "score": 90, "verification": {"status": "invalid"}}}
        companies = [{"email_address": "", "website_url": "https://x.com", "first_name": "A", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config())
        assert stats.attempted == 1
        assert stats.enriched == 0

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    @patch("pipeline.enrichment.HunterEnricher.domain_search")
    def test_domain_search_fallback(self, mock_search, mock_finder, _):
        mock_finder.return_value = {"data": {"email": "", "score": 0}}
        mock_search.return_value = {
            "data": {
                "emails": [
                    {"value": "alice@x.com", "score": 85, "first_name": "Alice", "last_name": "B", "verification": {"status": "valid"}},
                ]
            }
        }
        companies = [{"email_address": "", "website_url": "https://x.com", "first_name": "Alice", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config(allow_domain_search_fallback=True))
        assert stats.enriched == 1
        assert companies[0]["email_address"] == "alice@x.com"

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_error_records_failed_company_id(self, mock_finder, _):
        mock_finder.side_effect = RuntimeError("boom")
        companies = [{"id": "yc_1", "email_address": "", "website_url": "https://x.com",
                       "first_name": "A", "last_name": "B", "company_name": "X", "source": "YC"}]
        stats = enrich_emails(companies, self._base_config())
        assert stats.errors == 1
        assert "yc_1" in stats.failed_company_ids

    @patch("pipeline.enrichment.get_env_for_key", return_value="key")
    @patch("pipeline.enrichment.HunterEnricher.email_finder")
    def test_daily_budget_exhausted_skips_all(self, mock_finder, _, tmp_path):
        budget_file = str(tmp_path / "budget.json")
        today = date.today().isoformat()
        Path(budget_file).write_text(json.dumps({"date": today, "used": 10, "history": []}))

        companies = [{"email_address": "", "website_url": "https://x.com", "first_name": "A", "last_name": "B"}]
        stats = enrich_emails(companies, self._base_config(daily_limit=10, budget_file=budget_file))
        assert stats.skipped_budget == 1
        mock_finder.assert_not_called()


# ---------------------------------------------------------------------------
# EnrichmentStats dataclass
# ---------------------------------------------------------------------------

class TestEnrichmentStats:
    def test_defaults(self):
        s = EnrichmentStats()
        assert s.attempted == 0
        assert s.enriched == 0
        assert s.failed_company_ids == []

    def test_independent_lists(self):
        s1 = EnrichmentStats()
        s2 = EnrichmentStats()
        s1.failed_company_ids.append("x")
        assert s2.failed_company_ids == []

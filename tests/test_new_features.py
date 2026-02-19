"""
Tests for features added in the production-readiness sprint:
  - Custom exception hierarchy (utils.exceptions)
  - Last-run status file (utils.monitor.write_status_file)
  - normalize_url edge cases (pipeline.normalizer)
"""
import json
import tempfile
from pathlib import Path

import pytest

from utils.exceptions import (
    DealFlowError,
    MoltBotError,
    ConfigError,
    ConfigValidationError,
    ScraperError,
    ScraperFatalError,
    PipelineError,
    WriterError,
    SheetsWriteError,
    BackupWriteError,
    AlertError,
)
from utils.monitor import write_status_file
from pipeline.normalizer import normalize_url


# ---------------------------------------------------------------------------
# Exception hierarchy
# ---------------------------------------------------------------------------


class TestExceptionHierarchy:
    """Verify parent/child relationships and is_retryable semantics."""

    def test_all_exceptions_inherit_from_moltbot_error(self):
        for cls in (
            ConfigError, ConfigValidationError, ScraperError,
            ScraperFatalError, PipelineError, WriterError,
            SheetsWriteError, BackupWriteError, AlertError,
        ):
            assert issubclass(cls, DealFlowError)

    def test_config_validation_error_inherits_config_error(self):
        assert issubclass(ConfigValidationError, ConfigError)

    def test_scraper_fatal_inherits_scraper_error(self):
        assert issubclass(ScraperFatalError, ScraperError)

    def test_sheets_and_backup_inherit_writer_error(self):
        assert issubclass(SheetsWriteError, WriterError)
        assert issubclass(BackupWriteError, WriterError)


class TestIsRetryable:
    """Test the is_retryable property on each exception type."""

    def test_base_not_retryable(self):
        assert DealFlowError("x").is_retryable is False

    def test_config_error_not_retryable(self):
        assert ConfigError("x").is_retryable is False

    def test_scraper_error_retryable(self):
        assert ScraperError("x").is_retryable is True

    def test_scraper_fatal_not_retryable(self):
        assert ScraperFatalError("x").is_retryable is False

    def test_pipeline_error_not_retryable(self):
        assert PipelineError("x").is_retryable is False

    def test_sheets_write_error_retryable_default(self):
        err = SheetsWriteError("x")
        assert err.is_retryable is True

    def test_sheets_write_error_not_retryable_when_specified(self):
        err = SheetsWriteError("auth failed", retryable=False)
        assert err.is_retryable is False

    def test_backup_write_error_not_retryable(self):
        assert BackupWriteError("x").is_retryable is False

    def test_alert_error_not_retryable(self):
        assert AlertError("x").is_retryable is False


class TestExceptionDetail:
    """Test the detail attribute and message formatting."""

    def test_detail_attribute(self):
        err = DealFlowError("msg", detail="extra info")
        assert err.detail == "extra info"
        assert str(err) == "msg"

    def test_config_validation_error_preserves_errors_list(self):
        err = ConfigValidationError(["missing sources", "bad type"], warnings=["typo"])
        assert err.errors == ["missing sources", "bad type"]
        assert err.warnings == ["typo"]
        assert "missing sources" in str(err)

    def test_exception_chaining(self):
        """Exceptions can be chained with __cause__."""
        original = ValueError("original")
        err = ScraperError("wrapped", detail="detail")
        err.__cause__ = original
        assert err.__cause__ is original


# ---------------------------------------------------------------------------
# Status file
# ---------------------------------------------------------------------------


class TestWriteStatusFile:
    """Test write_status_file produces correct JSON and handles edge cases."""

    def test_writes_valid_json(self, tmp_path):
        out = write_status_file(
            status="success",
            source="daily",
            companies_scraped=42,
            companies_written=30,
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["status"] == "success"
        assert data["source"] == "daily"
        assert data["companies_scraped"] == 42
        assert data["companies_written"] == 30
        assert data["exit_code"] == 0
        assert "timestamp_utc" in data

    def test_failure_status(self, tmp_path):
        out = write_status_file(
            status="failure",
            errors=["boom"],
            exit_code=1,
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["status"] == "failure"
        assert data["exit_code"] == 1
        assert data["errors"] == ["boom"]

    def test_errors_capped_at_50(self, tmp_path):
        errors = [f"error_{i}" for i in range(100)]
        out = write_status_file(
            status="failure",
            errors=errors,
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert len(data["errors"]) == 50

    def test_duration_included_when_provided(self, tmp_path):
        out = write_status_file(
            status="success",
            duration_seconds=12.345,
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["duration_seconds"] == 12.35  # rounded to 2 decimals

    def test_duration_absent_when_none(self, tmp_path):
        out = write_status_file(
            status="success",
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert "duration_seconds" not in data

    def test_overwrites_previous_file(self, tmp_path):
        path = str(tmp_path / "status.json")
        write_status_file(status="failure", exit_code=1, path=path)
        write_status_file(status="success", exit_code=0, path=path)
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        assert data["status"] == "success"
        assert data["exit_code"] == 0

    def test_dry_run_and_slow_run_flags(self, tmp_path):
        out = write_status_file(
            status="success",
            dry_run=True,
            slow_run=True,
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["dry_run"] is True
        assert data["slow_run"] is True

    def test_request_health_included(self, tmp_path):
        out = write_status_file(
            status="success",
            request_health={
                "hackernews": {
                    "successful_requests": 95,
                    "failed_requests": 5,
                    "total_requests": 100,
                    "failure_rate": 0.05,
                }
            },
            path=str(tmp_path / "status.json"),
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert "request_health" in data
        assert data["request_health"]["hackernews"]["failed_requests"] == 5


# ---------------------------------------------------------------------------
# normalize_url edge cases
# ---------------------------------------------------------------------------


class TestNormalizeUrlEdgeCases:
    """Regression tests for the normalize_url fix."""

    def test_empty_string(self):
        assert normalize_url("") == ""

    def test_none(self):
        assert normalize_url(None) == ""

    def test_whitespace_only(self):
        assert normalize_url("   ") == ""

    def test_bare_https_scheme(self):
        """Previously produced 'https://' — now returns empty."""
        assert normalize_url("https://") == ""

    def test_bare_http_scheme(self):
        assert normalize_url("http://") == ""

    def test_www_only(self):
        """'www.' stripped to empty → should return empty, not 'https://'."""
        assert normalize_url("www.") == ""

    def test_normal_url_unchanged(self):
        assert normalize_url("https://example.com") == "https://example.com"

    def test_trailing_slash_removed(self):
        assert normalize_url("https://example.com/") == "https://example.com"

    def test_www_removed(self):
        assert normalize_url("https://www.example.com") == "https://example.com"

    def test_uppercased(self):
        assert normalize_url("HTTPS://Example.COM") == "https://example.com"

    def test_no_scheme_added(self):
        assert normalize_url("example.com") == "https://example.com"

    def test_http_preserved(self):
        assert normalize_url("http://example.com") == "http://example.com"

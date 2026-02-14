"""
Tests for main.py: RunStats dataclass, _finish_run helper, and signal handling.
"""
import signal
from unittest.mock import MagicMock, patch

import pytest

from main import RunStats, _finish_run, shutdown_requested, _shutdown_requested


class TestRunStats:
    """Tests for the RunStats dataclass."""

    def test_defaults(self):
        stats = RunStats()
        assert stats.source == "daily"
        assert stats.dry_run is False
        assert stats.companies_scraped == 0
        assert stats.companies_written == 0
        assert stats.warnings_count == 0
        assert stats.errors == []

    def test_to_summary_dict(self):
        stats = RunStats(source="yc", dry_run=True, companies_scraped=10, companies_written=5)
        metrics = {"duration_seconds": 42.0, "slow_run": False}
        summary = stats.to_summary_dict(metrics)
        assert summary["source"] == "yc"
        assert summary["dry_run"] is True
        assert summary["companies_scraped"] == 10
        assert summary["companies_written"] == 5
        assert summary["duration_seconds"] == 42.0
        assert summary["slow_run"] is False

    def test_errors_list_is_independent(self):
        """Each RunStats gets its own errors list (not shared default)."""
        s1 = RunStats()
        s2 = RunStats()
        s1.errors.append("oops")
        assert s2.errors == []


class TestFinishRun:
    """Tests for _finish_run helper."""

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_sends_daily_summary_when_enabled(self, mock_summary, mock_alert, mock_status):
        monitor = MagicMock()
        monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False, "max_duration_minutes": 15}
        monitor.log_finish.return_value = monitor.finish.return_value
        config = {"alerts": {"daily_summary": True}}
        stats = RunStats(source="daily", companies_scraped=5)

        _finish_run(monitor, config, stats)

        mock_summary.assert_called_once()
        summary_arg = mock_summary.call_args[0][0]
        assert summary_arg["companies_scraped"] == 5

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_no_summary_when_disabled(self, mock_summary, mock_alert, mock_status):
        monitor = MagicMock()
        monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
        config = {"alerts": {"daily_summary": False}}

        _finish_run(monitor, config, RunStats())

        mock_summary.assert_not_called()

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_slow_run_triggers_alert(self, mock_summary, mock_alert, mock_status):
        monitor = MagicMock()
        monitor.finish.return_value = {
            "duration_seconds": 1200.0,
            "duration_minutes": 20.0,
            "slow_run": True,
            "max_duration_minutes": 15,
        }
        config = {"alerts": {}}

        _finish_run(monitor, config, RunStats())

        mock_alert.assert_called_once()
        assert "exceeded" in mock_alert.call_args[0][0].lower()

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_warning_threshold_triggers_alert(self, mock_summary, mock_alert, mock_status):
        monitor = MagicMock()
        monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
        config = {"alerts": {"alert_on_warnings_threshold": 3}}
        stats = RunStats(warnings_count=5)

        _finish_run(monitor, config, stats)

        mock_alert.assert_called_once()
        assert "warning" in mock_alert.call_args[0][0].lower()

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_no_alert_when_below_threshold(self, mock_summary, mock_alert, mock_status):
        monitor = MagicMock()
        monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
        config = {"alerts": {"alert_on_warnings_threshold": 3}}
        stats = RunStats(warnings_count=1)

        _finish_run(monitor, config, stats)

        mock_alert.assert_not_called()

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_finish_run_writes_status_file(self, mock_summary, mock_alert, mock_status):
        """_finish_run always writes a status file."""
        monitor = MagicMock()
        monitor.finish.return_value = {"duration_seconds": 2.5, "slow_run": False}
        config = {"alerts": {}}
        stats = RunStats(
            source="yc",
            companies_scraped=10,
            companies_written=8,
            request_health={"yc": {"failed_requests": 1, "total_requests": 20}},
        )

        _finish_run(monitor, config, stats)

        mock_status.assert_called_once()
        call_kwargs = mock_status.call_args[1]
        assert call_kwargs["status"] == "success"
        assert call_kwargs["source"] == "yc"
        assert call_kwargs["companies_scraped"] == 10
        assert call_kwargs["companies_written"] == 8
        assert call_kwargs["request_health"]["yc"]["failed_requests"] == 1

    @patch("main.write_status_file")
    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    def test_finish_run_status_failure_when_errors(self, mock_summary, mock_alert, mock_status):
        """Status is 'failure' when stats has errors even if exit_code=0."""
        monitor = MagicMock()
        monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
        config = {"alerts": {}}
        stats = RunStats(errors=["something went wrong"])

        _finish_run(monitor, config, stats, exit_code=0)

        call_kwargs = mock_status.call_args[1]
        assert call_kwargs["status"] == "failure"


class TestSignalHandling:
    """Tests for the graceful shutdown flag."""

    def setup_method(self):
        """Clear the shutdown flag before each test."""
        _shutdown_requested.clear()

    def test_shutdown_not_requested_by_default(self):
        assert shutdown_requested() is False

    def test_shutdown_flag_can_be_set(self):
        _shutdown_requested.set()
        assert shutdown_requested() is True

    def test_shutdown_flag_can_be_cleared(self):
        _shutdown_requested.set()
        _shutdown_requested.clear()
        assert shutdown_requested() is False

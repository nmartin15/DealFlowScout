"""
Integration tests for the critical error-recovery path in main.py:
  Sheets write fails → backup CSV is written → alert is sent.

All external I/O (Sheets, alerts, status file, Sentry) is mocked.
BackupWriter writes to a real temp directory to verify the CSV is correct.
"""
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from main import main, RunStats, _finish_run, _shutdown_requested
from utils.exceptions import SheetsWriteError, BackupWriteError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _base_config(tmp_backup_dir: str) -> dict:
    """Minimal config that reaches the Sheets write path."""
    return {
        "sources": {
            "hackernews": {"enabled": True},
            "producthunt": {"enabled": False},
        },
        "validation": {"check_url_reachable": False},
        "recency": {"hackernews_days_lookback": 7},
        "deduplication": {"fuzzy_match_enabled": False},
        "google_sheets": {"credentials_path": "/fake/creds.json"},
        "backup": {"enabled": True, "backup_dir": tmp_backup_dir, "retention_days": 90},
        "alerts": {},
        "logging": {"log_dir": tmp_backup_dir, "log_level": "WARNING"},
        "performance": {},
    }


def _fake_companies(n: int = 2):
    """Return a list of normalised company dicts that pass validation."""
    return [
        {
            "id": f"hn_{i}",
            "scraped_date": "2026-02-11T00:00:00Z",
            "source": "HackerNews",
            "company_name": f"Co{i}",
            "website_url": f"https://co{i}.com",
            "description": f"Description {i}",
            "sector": "Fintech",
            "stage": "Seed",
            "status": "New",
            "email_address": "",
            "first_name": "",
            "last_name": "",
            "founder_names": "",
            "team_size": "",
            "batch": "",
            "launch_date": "",
            "upvotes": "",
            "comments": "",
            "notes": "",
        }
        for i in range(n)
    ]


# ---------------------------------------------------------------------------
# Test: Sheets write fails → backup CSV written → alert sent
# ---------------------------------------------------------------------------


class TestSheetsFailureBackupRecovery:
    """The most critical safety net: when Sheets write fails, data is backed up."""

    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    @patch("main.write_status_file")
    @patch("main.SheetsWriter")
    @patch("main.deduplicate")
    @patch("main.run_pipeline")
    @patch("main._run_scraper")
    @patch("main.RunMonitor")
    @patch("main.validate_environment")
    @patch("main.setup_logging")
    @patch("main.load_config")
    @patch("main.init_sentry")
    @patch("main.set_sentry_tag")
    @patch("main.capture_exception")
    def test_sheets_failure_triggers_backup_and_alert(
        self,
        mock_capture,
        mock_tag,
        mock_sentry,
        mock_load_config,
        mock_setup_logging,
        mock_validate_env,
        mock_monitor_cls,
        mock_run_scraper,
        mock_run_pipeline,
        mock_deduplicate,
        mock_sheets_cls,
        mock_status,
        mock_summary,
        mock_alert,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            config = _base_config(tmp)
            mock_load_config.return_value = config

            # Monitor
            mock_monitor = MagicMock()
            mock_monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
            mock_monitor_cls.return_value = mock_monitor

            # Scraper returns companies
            companies = _fake_companies(2)
            mock_run_scraper.return_value = companies

            # Pipeline passes everything through
            mock_run_pipeline.return_value = (companies, 0)

            # Deduplication passes everything through
            mock_deduplicate.return_value = companies

            # SheetsWriter.get_existing_records works, but .write fails
            mock_writer_instance = MagicMock()
            mock_writer_instance.get_existing_records.return_value = []
            mock_writer_instance.write.side_effect = SheetsWriteError(
                "API quota exceeded", retryable=True
            )
            mock_sheets_cls.return_value = mock_writer_instance

            # Clear shutdown flag
            _shutdown_requested.clear()

            # Run main with --source daily (no --dry-run)
            with patch("sys.argv", ["main.py", "--source", "daily"]):
                exit_code = main()

            # Should complete (exit 0 – errors are recorded but run completes)
            assert exit_code == 0

            # Backup CSV should have been created in the temp dir
            backup_files = list(Path(tmp).glob("scraped_*.csv"))
            assert len(backup_files) == 1, f"Expected 1 backup CSV, found {len(backup_files)}"

            content = backup_files[0].read_text(encoding="utf-8")
            assert "Co0" in content
            assert "Co1" in content
            assert "CompanyName" in content  # GMass header

            # Alert should have been sent about the backup
            mock_alert.assert_called()
            alert_calls = [call for call in mock_alert.call_args_list]
            alert_subjects = [call[0][0] for call in alert_calls]
            assert any("backed up" in s.lower() or "failed" in s.lower() for s in alert_subjects)

    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    @patch("main.write_status_file")
    @patch("main.SheetsWriter")
    @patch("main.deduplicate")
    @patch("main.run_pipeline")
    @patch("main._run_scraper")
    @patch("main.RunMonitor")
    @patch("main.validate_environment")
    @patch("main.setup_logging")
    @patch("main.load_config")
    @patch("main.init_sentry")
    @patch("main.set_sentry_tag")
    @patch("main.capture_exception")
    def test_sheets_and_backup_both_fail(
        self,
        mock_capture,
        mock_tag,
        mock_sentry,
        mock_load_config,
        mock_setup_logging,
        mock_validate_env,
        mock_monitor_cls,
        mock_run_scraper,
        mock_run_pipeline,
        mock_deduplicate,
        mock_sheets_cls,
        mock_status,
        mock_summary,
        mock_alert,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            config = _base_config(tmp)
            mock_load_config.return_value = config

            mock_monitor = MagicMock()
            mock_monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
            mock_monitor_cls.return_value = mock_monitor

            companies = _fake_companies(1)
            mock_run_scraper.return_value = companies
            mock_run_pipeline.return_value = (companies, 0)
            mock_deduplicate.return_value = companies

            mock_writer_instance = MagicMock()
            mock_writer_instance.get_existing_records.return_value = []
            mock_writer_instance.write.side_effect = SheetsWriteError("API error")
            mock_sheets_cls.return_value = mock_writer_instance

            _shutdown_requested.clear()

            # Also make BackupWriter fail
            with patch("main.BackupWriter") as mock_backup_cls:
                mock_backup_instance = MagicMock()
                mock_backup_instance.write.side_effect = BackupWriteError("Disk full")
                mock_backup_cls.return_value = mock_backup_instance

                with patch("sys.argv", ["main.py", "--source", "daily"]):
                    exit_code = main()

            assert exit_code == 0

            # Alert about BOTH failures should be sent
            mock_alert.assert_called()
            alert_subjects = [call[0][0] for call in mock_alert.call_args_list]
            assert any("both failed" in s.lower() for s in alert_subjects)


# ---------------------------------------------------------------------------
# Test: Unexpected exception during Sheets write (not SheetsWriteError)
# ---------------------------------------------------------------------------


class TestUnexpectedSheetsError:
    """When SheetsWriter raises something other than SheetsWriteError,
    the data should still be backed up and the error logged at CRITICAL."""

    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    @patch("main.write_status_file")
    @patch("main.SheetsWriter")
    @patch("main.deduplicate")
    @patch("main.run_pipeline")
    @patch("main._run_scraper")
    @patch("main.RunMonitor")
    @patch("main.validate_environment")
    @patch("main.setup_logging")
    @patch("main.load_config")
    @patch("main.init_sentry")
    @patch("main.set_sentry_tag")
    @patch("main.capture_exception")
    def test_unexpected_error_still_backs_up(
        self,
        mock_capture,
        mock_tag,
        mock_sentry,
        mock_load_config,
        mock_setup_logging,
        mock_validate_env,
        mock_monitor_cls,
        mock_run_scraper,
        mock_run_pipeline,
        mock_deduplicate,
        mock_sheets_cls,
        mock_status,
        mock_summary,
        mock_alert,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            config = _base_config(tmp)
            mock_load_config.return_value = config

            mock_monitor = MagicMock()
            mock_monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
            mock_monitor_cls.return_value = mock_monitor

            companies = _fake_companies(1)
            mock_run_scraper.return_value = companies
            mock_run_pipeline.return_value = (companies, 0)
            mock_deduplicate.return_value = companies

            # Simulate a raw gspread error (not wrapped in SheetsWriteError)
            mock_writer_instance = MagicMock()
            mock_writer_instance.get_existing_records.return_value = []
            mock_writer_instance.write.side_effect = ConnectionError("gspread socket error")
            mock_sheets_cls.return_value = mock_writer_instance

            _shutdown_requested.clear()

            with patch("sys.argv", ["main.py", "--source", "daily"]):
                exit_code = main()

            assert exit_code == 0

            # Backup CSV should exist
            backup_files = list(Path(tmp).glob("scraped_*.csv"))
            assert len(backup_files) == 1

            # Alert sent
            mock_alert.assert_called()


# ---------------------------------------------------------------------------
# Test: Dry run skips Sheets write entirely
# ---------------------------------------------------------------------------


class TestDryRunSkipsWrite:
    """--dry-run should not attempt Sheets write at all."""

    @patch("main.send_critical_alert")
    @patch("main.send_daily_summary")
    @patch("main.write_status_file")
    @patch("main.SheetsWriter")
    @patch("main.run_pipeline")
    @patch("main._run_scraper")
    @patch("main.RunMonitor")
    @patch("main.validate_environment")
    @patch("main.setup_logging")
    @patch("main.load_config")
    @patch("main.init_sentry")
    @patch("main.set_sentry_tag")
    @patch("main.capture_exception")
    def test_dry_run_no_sheets(
        self,
        mock_capture,
        mock_tag,
        mock_sentry,
        mock_load_config,
        mock_setup_logging,
        mock_validate_env,
        mock_monitor_cls,
        mock_run_scraper,
        mock_run_pipeline,
        mock_sheets_cls,
        mock_status,
        mock_summary,
        mock_alert,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            config = _base_config(tmp)
            mock_load_config.return_value = config

            mock_monitor = MagicMock()
            mock_monitor.finish.return_value = {"duration_seconds": 1.0, "slow_run": False}
            mock_monitor_cls.return_value = mock_monitor

            companies = _fake_companies(2)
            mock_run_scraper.return_value = companies
            mock_run_pipeline.return_value = (companies, 0)

            _shutdown_requested.clear()

            with patch("sys.argv", ["main.py", "--source", "daily", "--dry-run"]):
                exit_code = main()

            assert exit_code == 0
            # SheetsWriter should never be instantiated in dry-run mode
            mock_sheets_cls.assert_not_called()

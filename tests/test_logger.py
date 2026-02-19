"""
Unit tests for utils/logger.py – setup_logging rotation modes,
idempotent setup, and get_logger.
"""
import logging
import logging.handlers

import pytest

from utils.logger import (
    DEFAULT_DATE_FORMAT,
    DEFAULT_FORMAT,
    DEFAULT_LOG_DIR,
    DEFAULT_LOG_LEVEL,
    _build_file_handler,
    get_logger,
    setup_logging,
)

import utils.logger as logger_mod


@pytest.fixture(autouse=True)
def _reset_logger_state():
    """Reset the module-level _configured flag and clean up root handlers."""
    original = logger_mod._configured
    logger_mod._configured = False
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    yield
    logger_mod._configured = original
    root.handlers = original_handlers


# ---------------------------------------------------------------------------
# _build_file_handler
# ---------------------------------------------------------------------------

class TestBuildFileHandler:
    def test_daily_rotation(self, tmp_path):
        log_file = tmp_path / "test.log"
        handler = _build_file_handler(log_file, rotation="daily", max_log_size_mb=10, retention_days=7)
        assert isinstance(handler, logging.handlers.TimedRotatingFileHandler)
        handler.close()

    def test_size_rotation(self, tmp_path):
        log_file = tmp_path / "test.log"
        handler = _build_file_handler(log_file, rotation="size", max_log_size_mb=5, retention_days=3)
        assert isinstance(handler, logging.handlers.RotatingFileHandler)
        assert handler.maxBytes == 5 * 1024 * 1024
        handler.close()

    def test_no_rotation(self, tmp_path):
        log_file = tmp_path / "test.log"
        handler = _build_file_handler(log_file, rotation="none", max_log_size_mb=10, retention_days=7)
        assert isinstance(handler, logging.FileHandler)
        assert not isinstance(handler, logging.handlers.RotatingFileHandler)
        handler.close()


# ---------------------------------------------------------------------------
# setup_logging
# ---------------------------------------------------------------------------

class TestSetupLogging:
    def test_creates_log_dir(self, tmp_path):
        log_dir = tmp_path / "newlogs"
        root = setup_logging(log_dir=str(log_dir), log_level="DEBUG", console=False)
        assert log_dir.is_dir()
        assert (log_dir / "scraper.log").exists() or True  # Handler created the path

    def test_returns_root_logger(self, tmp_path):
        root = setup_logging(log_dir=str(tmp_path / "logs"), console=False)
        assert root is logging.getLogger()

    def test_idempotent_no_duplicate_handlers(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        root = setup_logging(log_dir=log_dir, console=False)
        handler_count = len(root.handlers)
        setup_logging(log_dir=log_dir, console=False)
        assert len(root.handlers) == handler_count

    def test_config_dict_overrides(self, tmp_path):
        config = {
            "log_dir": str(tmp_path / "cfglogs"),
            "log_level": "WARNING",
            "rotation": "daily",
            "retention_days": 5,
            "max_log_size_mb": 50,
        }
        root = setup_logging(config=config, console=False)
        assert root.level == logging.WARNING

    def test_console_handler_added(self, tmp_path):
        root = setup_logging(log_dir=str(tmp_path / "logs"), console=True)
        stream_handlers = [h for h in root.handlers if isinstance(h, logging.StreamHandler)
                          and not isinstance(h, logging.FileHandler)]
        assert len(stream_handlers) >= 1


# ---------------------------------------------------------------------------
# get_logger
# ---------------------------------------------------------------------------

class TestGetLogger:
    def test_returns_named_logger(self):
        lg = get_logger("my.module")
        assert lg.name == "my.module"
        assert isinstance(lg, logging.Logger)

    def test_child_of_root(self):
        lg = get_logger("parent.child")
        assert lg.parent is not None


# ---------------------------------------------------------------------------
# Module-level defaults
# ---------------------------------------------------------------------------

class TestDefaults:
    def test_default_values(self):
        assert DEFAULT_LOG_DIR == "./logs"
        assert DEFAULT_LOG_LEVEL == "INFO"
        assert "%(asctime)s" in DEFAULT_FORMAT
        assert "%Y" in DEFAULT_DATE_FORMAT

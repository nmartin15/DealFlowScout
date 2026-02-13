"""
Tests for utils/sentry.py – Sentry integration module.

sentry_sdk may not be installed in the test environment, so we inject
a mock module into sys.modules rather than using @patch("sentry_sdk.X").
"""
import sys
from unittest.mock import MagicMock

import pytest

import utils.sentry as sentry_module


@pytest.fixture(autouse=True)
def _reset_sentry_state():
    """Reset the module-level _sentry_initialised flag before each test."""
    sentry_module._sentry_initialised = False
    yield
    sentry_module._sentry_initialised = False


@pytest.fixture()
def mock_sentry_sdk(monkeypatch):
    """
    Inject a fake sentry_sdk module into sys.modules so that
    ``import sentry_sdk`` inside utils/sentry.py picks it up.
    """
    mock_sdk = MagicMock()
    # Ensure sub-module attribute chain exists
    mock_sdk.integrations.logging.LoggingIntegration = MagicMock(return_value="logging_integration")
    monkeypatch.setitem(sys.modules, "sentry_sdk", mock_sdk)
    monkeypatch.setitem(sys.modules, "sentry_sdk.integrations", mock_sdk.integrations)
    monkeypatch.setitem(sys.modules, "sentry_sdk.integrations.logging", mock_sdk.integrations.logging)
    return mock_sdk


# ---------------------------------------------------------------------------
# init_sentry
# ---------------------------------------------------------------------------


class TestInitSentry:
    """Tests for init_sentry()."""

    def test_returns_false_when_dsn_not_set(self, monkeypatch):
        monkeypatch.delenv("SENTRY_DSN", raising=False)
        assert sentry_module.init_sentry() is False
        assert sentry_module._sentry_initialised is False

    def test_returns_false_when_dsn_empty(self, monkeypatch):
        monkeypatch.setenv("SENTRY_DSN", "  ")
        assert sentry_module.init_sentry() is False

    def test_returns_true_and_calls_sdk_init(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        monkeypatch.delenv("SENTRY_ENVIRONMENT", raising=False)
        monkeypatch.delenv("SENTRY_TRACES_SAMPLE_RATE", raising=False)

        result = sentry_module.init_sentry()

        assert result is True
        assert sentry_module._sentry_initialised is True
        mock_sentry_sdk.init.assert_called_once()
        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["dsn"] == "https://fake@sentry.io/123"
        assert call_kwargs["send_default_pii"] is False
        assert call_kwargs["environment"] == "production"

    def test_uses_environment_arg(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry(environment="staging")

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["environment"] == "staging"

    def test_uses_environment_env_var(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        monkeypatch.setenv("SENTRY_ENVIRONMENT", "test-env")
        sentry_module.init_sentry()

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["environment"] == "test-env"

    def test_sets_release_when_provided(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry(release="1.2.3")

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["release"] == "1.2.3"

    def test_release_absent_when_not_provided(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry()

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert "release" not in call_kwargs

    def test_extra_kwargs_forwarded(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry(extra_kwargs={"max_breadcrumbs": 50})

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["max_breadcrumbs"] == 50

    def test_idempotent_second_call(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        assert sentry_module.init_sentry() is True
        assert sentry_module.init_sentry() is True
        # SDK init only called once
        mock_sentry_sdk.init.assert_called_once()

    def test_returns_false_on_import_error(self, monkeypatch):
        """When sentry_sdk is not installed at all, returns False."""
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        # Remove sentry_sdk from sys.modules so the import fails
        monkeypatch.delitem(sys.modules, "sentry_sdk", raising=False)
        monkeypatch.delitem(sys.modules, "sentry_sdk.integrations", raising=False)
        monkeypatch.delitem(sys.modules, "sentry_sdk.integrations.logging", raising=False)

        # Patch builtins import to raise ImportError for sentry_sdk
        original_import = __builtins__.__import__ if hasattr(__builtins__, '__import__') else __import__

        def _fake_import(name, *args, **kwargs):
            if name == "sentry_sdk":
                raise ImportError("No module named 'sentry_sdk'")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr("builtins.__import__", _fake_import)
        result = sentry_module.init_sentry()
        assert result is False
        assert sentry_module._sentry_initialised is False

    def test_returns_false_on_init_exception(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        mock_sentry_sdk.init.side_effect = RuntimeError("network error")

        result = sentry_module.init_sentry()

        assert result is False
        assert sentry_module._sentry_initialised is False

    def test_traces_sample_rate_from_env(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.5")
        sentry_module.init_sentry()

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["traces_sample_rate"] == 0.5

    def test_default_traces_sample_rate(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        monkeypatch.delenv("SENTRY_TRACES_SAMPLE_RATE", raising=False)
        sentry_module.init_sentry()

        call_kwargs = mock_sentry_sdk.init.call_args[1]
        assert call_kwargs["traces_sample_rate"] == 0.1


# ---------------------------------------------------------------------------
# set_sentry_context
# ---------------------------------------------------------------------------


class TestSetSentryContext:
    """Tests for set_sentry_context()."""

    def test_noop_when_not_initialised(self):
        # Should not raise
        sentry_module.set_sentry_context("run", {"source": "daily"})

    def test_calls_sdk_with_dict_value(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry()

        sentry_module.set_sentry_context("run", {"source": "daily"})

        mock_sentry_sdk.set_context.assert_called_once_with("run", {"source": "daily"})

    def test_wraps_non_dict_value(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry()

        sentry_module.set_sentry_context("count", 42)

        mock_sentry_sdk.set_context.assert_called_once_with("count", {"value": 42})


# ---------------------------------------------------------------------------
# set_sentry_tag
# ---------------------------------------------------------------------------


class TestSetSentryTag:
    """Tests for set_sentry_tag()."""

    def test_noop_when_not_initialised(self):
        sentry_module.set_sentry_tag("source", "daily")

    def test_calls_sdk_set_tag(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry()

        sentry_module.set_sentry_tag("source", "yc")

        mock_sentry_sdk.set_tag.assert_called_once_with("source", "yc")


# ---------------------------------------------------------------------------
# capture_exception
# ---------------------------------------------------------------------------


class TestCaptureException:
    """Tests for capture_exception()."""

    def test_noop_when_not_initialised(self):
        sentry_module.capture_exception(RuntimeError("oops"))

    def test_calls_sdk_capture(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry()

        exc = ValueError("test error")
        sentry_module.capture_exception(exc)

        mock_sentry_sdk.capture_exception.assert_called_once_with(exc)

    def test_capture_none_uses_current_exception(self, monkeypatch, mock_sentry_sdk):
        monkeypatch.setenv("SENTRY_DSN", "https://fake@sentry.io/123")
        sentry_module.init_sentry()

        sentry_module.capture_exception(None)

        mock_sentry_sdk.capture_exception.assert_called_once_with(None)

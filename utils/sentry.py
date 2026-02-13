"""
Optional Sentry error-tracking integration.

Call ``init_sentry()`` once at startup (before any work).  When the
``SENTRY_DSN`` environment variable is set, unhandled exceptions and
``logging.error`` / ``logging.critical`` calls are forwarded to Sentry
automatically.  When the variable is absent or empty, this module is a
safe no-op.
"""
import logging
import os
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_sentry_initialised = False


def init_sentry(
    release: Optional[str] = None,
    environment: Optional[str] = None,
    extra_kwargs: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    Initialise the Sentry SDK if ``SENTRY_DSN`` is set.

    Args:
        release: Application version string (e.g. ``"1.2.0"``).  If *None*,
            Sentry falls back to ``SENTRY_RELEASE`` env var or auto-detection.
        environment: Deployment environment (``"production"``, ``"staging"``).
            Defaults to ``SENTRY_ENVIRONMENT`` env var or ``"production"``.
        extra_kwargs: Forwarded verbatim to ``sentry_sdk.init()``.

    Returns:
        ``True`` if Sentry was initialised, ``False`` otherwise.
    """
    global _sentry_initialised
    if _sentry_initialised:
        return True

    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        logger.debug("SENTRY_DSN not set – Sentry integration disabled")
        return False

    try:
        import sentry_sdk

        init_kwargs: Dict[str, Any] = {
            "dsn": dsn,
            "environment": environment or os.getenv("SENTRY_ENVIRONMENT", "production"),
            "traces_sample_rate": float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
            # Capture breadcrumbs from logging at INFO+
            "integrations": [
                sentry_sdk.integrations.logging.LoggingIntegration(
                    level=logging.INFO,           # breadcrumbs
                    event_level=logging.ERROR,    # send events
                ),
            ],
            # Scrub potentially sensitive headers/cookies
            "send_default_pii": False,
        }
        if release:
            init_kwargs["release"] = release
        if extra_kwargs:
            init_kwargs.update(extra_kwargs)

        sentry_sdk.init(**init_kwargs)

        _sentry_initialised = True
        logger.info("Sentry initialised (environment=%s)", init_kwargs["environment"])
        return True

    except ImportError:
        logger.warning("sentry-sdk is not installed – Sentry integration disabled")
        return False
    except Exception as exc:
        # Don't let Sentry initialisation crash the application
        logger.warning("Failed to initialise Sentry: %s", exc)
        return False


def set_sentry_context(key: str, value: Any) -> None:
    """Set extra context that will be attached to future Sentry events."""
    if not _sentry_initialised:
        return
    try:
        import sentry_sdk

        sentry_sdk.set_context(key, value if isinstance(value, dict) else {"value": value})
    except Exception:
        pass


def set_sentry_tag(key: str, value: str) -> None:
    """Set a tag on future Sentry events (e.g. source, dry_run)."""
    if not _sentry_initialised:
        return
    try:
        import sentry_sdk

        sentry_sdk.set_tag(key, value)
    except Exception:
        pass


def capture_exception(exc: Optional[BaseException] = None) -> None:
    """Explicitly capture an exception to Sentry (when you handle it yourself)."""
    if not _sentry_initialised:
        return
    try:
        import sentry_sdk

        sentry_sdk.capture_exception(exc)
    except Exception:
        pass

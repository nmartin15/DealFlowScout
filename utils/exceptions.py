"""
Custom exception hierarchy for MoltBot Outreach Platform.

Design goals:
    - Distinguish retryable (transient) errors from fatal (abort) errors so
      callers can make smarter retry vs. abort decisions.
    - Every exception carries a structured ``detail`` string for logging and
      alerts, plus the original cause via standard ``__cause__`` chaining.

Hierarchy:

    MoltBotError                   (base – catch-all for anything MoltBot-specific)
    ├── ConfigError                (bad YAML, missing sections, validation failure)
    ├── ScraperError               (network/HTTP problems during scraping)
    │   └── ScraperFatalError      (auth failure, banned, non-retryable)
    ├── PipelineError              (normalisation / validation / filter bugs)
    ├── WriterError                (Sheets or backup write failures)
    │   ├── SheetsWriteError       (Google Sheets API specifically)
    │   └── BackupWriteError       (local CSV backup specifically)
    └── AlertError                 (email / notification delivery failures)
"""


class MoltBotError(Exception):
    """Base exception for all MoltBot errors."""

    def __init__(self, message: str, *, detail: str = ""):
        self.detail = detail
        super().__init__(message)

    @property
    def is_retryable(self) -> bool:  # noqa: D401
        """True if the error is transient and the operation could succeed on retry."""
        return False


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


class ConfigError(MoltBotError):
    """Configuration file is invalid, missing, or contains bad values."""


class ConfigValidationError(ConfigError):
    """Schema-level validation failure (preserves the list-of-errors API)."""

    def __init__(self, errors: list[str], warnings: list[str] | None = None):
        self.errors = errors
        self.warnings = warnings or []
        detail = "; ".join(errors)
        super().__init__(f"Config validation failed: {detail}", detail=detail)


# ---------------------------------------------------------------------------
# Scraper
# ---------------------------------------------------------------------------


class ScraperError(MoltBotError):
    """Transient scraper failure (timeout, 5xx, connection reset).  Retryable."""

    @property
    def is_retryable(self) -> bool:
        return True


class ScraperFatalError(ScraperError):
    """Non-retryable scraper failure (401/403, missing API key, banned)."""

    @property
    def is_retryable(self) -> bool:
        return False


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class PipelineError(MoltBotError):
    """Error during normalisation, validation, filtering, or deduplication."""


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


class WriterError(MoltBotError):
    """Base for write-target failures."""


class SheetsWriteError(WriterError):
    """Google Sheets API failure.  May be retryable (rate-limit) or fatal (auth)."""

    def __init__(self, message: str, *, detail: str = "", retryable: bool = True):
        super().__init__(message, detail=detail)
        self._retryable = retryable

    @property
    def is_retryable(self) -> bool:
        return self._retryable


class BackupWriteError(WriterError):
    """Local CSV backup failure (disk full, permission denied)."""


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------


class AlertError(MoltBotError):
    """Alert delivery failure (SMTP, webhook, etc.)."""

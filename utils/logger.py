"""
Logging setup. Call setup_logging() once (e.g. from main.py) with optional config.
Logs go to log_dir/scraper.log and to console.

Supports log rotation when configured:
  - rotation: "daily" -> TimedRotatingFileHandler (midnight rollover)
  - rotation: "size"  -> RotatingFileHandler (max_log_size_mb)
  - max_log_size_mb: max file size before rotation (default 100 MB)
  - retention_days: how many backup log files to keep (default 30)
"""
import logging
import logging.handlers
import sys
from pathlib import Path
from typing import Optional

# Defaults if no config provided
DEFAULT_LOG_DIR = "./logs"
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_FORMAT = "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False


def _build_file_handler(
    log_file: Path,
    rotation: str,
    max_log_size_mb: int,
    retention_days: int,
) -> logging.Handler:
    """Create the appropriate file handler based on rotation config."""
    if rotation == "daily":
        # Rotate at midnight, keep `retention_days` backup files
        handler = logging.handlers.TimedRotatingFileHandler(
            log_file,
            when="midnight",
            backupCount=retention_days,
            encoding="utf-8",
        )
    elif rotation == "size":
        max_bytes = max_log_size_mb * 1024 * 1024
        handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=retention_days,
            encoding="utf-8",
        )
    else:
        # No rotation
        handler = logging.FileHandler(log_file, encoding="utf-8")
    return handler


def setup_logging(
    log_dir: Optional[str] = None,
    log_level: Optional[str] = None,
    format_string: Optional[str] = None,
    date_format: Optional[str] = None,
    console: bool = True,
    config: Optional[dict] = None,
) -> logging.Logger:
    """
    Configure root logger: file in log_dir and optionally console.
    Safe to call once; subsequent calls no-op unless config changes.

    Args:
        log_dir: Directory for log file (created if missing).
        log_level: DEBUG, INFO, WARNING, ERROR, CRITICAL.
        format_string: Log message format.
        date_format: Date format in logs.
        console: If True, also log to stderr.
        config: Optional dict with keys log_dir, log_level, format, date_format,
                rotation, retention_days, max_log_size_mb
                (e.g. from config['logging']). Overrides other args.

    Returns:
        Root logger.
    """
    global _configured
    rotation = "none"
    max_log_size_mb = 100
    retention_days = 30

    if config:
        log_dir = log_dir or config.get("log_dir", DEFAULT_LOG_DIR)
        log_level = log_level or config.get("log_level", DEFAULT_LOG_LEVEL)
        format_string = format_string or config.get("format", DEFAULT_FORMAT)
        date_format = date_format or config.get("date_format", DEFAULT_DATE_FORMAT)
        rotation = config.get("rotation", "none")
        max_log_size_mb = int(config.get("max_log_size_mb", 100))
        retention_days = int(config.get("retention_days", 30))
    else:
        log_dir = log_dir or DEFAULT_LOG_DIR
        log_level = log_level or DEFAULT_LOG_LEVEL
        format_string = format_string or DEFAULT_FORMAT
        date_format = date_format or DEFAULT_DATE_FORMAT

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    log_file = log_path / "scraper.log"

    level = getattr(logging, log_level.upper(), logging.INFO)
    formatter = logging.Formatter(format_string, datefmt=date_format)

    root = logging.getLogger()
    root.setLevel(level)

    # Avoid duplicate handlers if called again
    if _configured:
        return root

    # File handler (with optional rotation)
    fh = _build_file_handler(log_file, rotation, max_log_size_mb, retention_days)
    fh.setLevel(level)
    fh.setFormatter(formatter)
    root.addHandler(fh)

    if console:
        ch = logging.StreamHandler(sys.stderr)
        ch.setLevel(level)
        ch.setFormatter(formatter)
        root.addHandler(ch)

    _configured = True
    return root


def get_logger(name: str) -> logging.Logger:
    """Get a logger for a module (e.g. get_logger('scrapers.yc_scraper'))."""
    return logging.getLogger(name)

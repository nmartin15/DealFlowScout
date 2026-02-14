"""
Shared dependencies for API routes.

Provides a cached SheetsWriter, config loader, and a TTL-based records
cache so every request doesn't re-authenticate or re-read Google Sheets.
"""
import json
import logging
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.config import load_config
from utils.monitor import get_status_file_path
from writers.sheets_writer import SheetsWriter

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# TTL-based records cache – avoids hitting Google Sheets on every API request
# ---------------------------------------------------------------------------

class _RecordsCache:
    """
    Thread-safe in-memory cache for Sheet records with a configurable TTL.

    - ``get()`` returns cached records if still fresh, otherwise None.
    - ``set()`` stores records with a timestamp.
    - ``invalidate()`` forces the next read to go to Sheets.
    """

    def __init__(self, ttl_seconds: float = 60.0):
        self._ttl = ttl_seconds
        self._records: Optional[List[Dict[str, Any]]] = None
        self._fetched_at: float = 0.0
        self._lock = threading.Lock()

    def get(self) -> Optional[List[Dict[str, Any]]]:
        with self._lock:
            if self._records is not None and (time.monotonic() - self._fetched_at) < self._ttl:
                return self._records
            return None

    def set(self, records: List[Dict[str, Any]]) -> None:
        with self._lock:
            self._records = records
            self._fetched_at = time.monotonic()

    def invalidate(self) -> None:
        with self._lock:
            self._records = None
            self._fetched_at = 0.0

    @property
    def age_seconds(self) -> float:
        with self._lock:
            if self._records is None:
                return float("inf")
            return time.monotonic() - self._fetched_at


_records_cache = _RecordsCache(ttl_seconds=60.0)


def get_cached_records(writer: Optional[SheetsWriter] = None) -> List[Dict[str, Any]]:
    """
    Return Sheet records, served from cache if still fresh.

    The first call (or any call after the TTL expires) reads from Google Sheets
    and refreshes the cache.  Subsequent calls within the TTL window return the
    cached copy instantly.
    """
    cached = _records_cache.get()
    if cached is not None:
        return cached

    if writer is None:
        writer = get_sheets_writer()

    records = writer.get_existing_records()
    _records_cache.set(records)
    logger.debug("Records cache refreshed (%d records, TTL=%.0fs)", len(records), _records_cache._ttl)
    return records


def invalidate_records_cache() -> None:
    """Force the next read to go to Google Sheets (call after writes/updates)."""
    _records_cache.invalidate()


# ---------------------------------------------------------------------------
# Config cache
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def get_cached_config() -> dict:
    """Return the application config (loaded once, then cached)."""
    return load_config()


_sheets_writer: Optional[SheetsWriter] = None


def clear_runtime_caches() -> None:
    """Clear API-level cached config/writer so subsequent requests reload fresh state."""
    global _sheets_writer
    _sheets_writer = None
    get_cached_config.cache_clear()
    invalidate_records_cache()


def get_sheets_writer() -> SheetsWriter:
    """Return a singleton SheetsWriter instance."""
    global _sheets_writer
    if _sheets_writer is None:
        config = get_cached_config()
        sheets_config = config.get("google_sheets") or {}
        _sheets_writer = SheetsWriter(sheets_config)
    return _sheets_writer


def get_last_run_status() -> Dict[str, Any]:
    """Read the shared run status JSON file if it exists."""
    path = get_status_file_path()
    if not path.is_file():
        return {"status": "unknown", "message": "No runs recorded yet"}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"status": "unknown", "message": "Could not read status file"}


def get_log_tail(lines: int = 100) -> str:
    """Return the last N lines of the scraper log file."""
    config = get_cached_config()
    log_dir = (config.get("logging") or {}).get("log_dir", "./logs")
    log_file = Path(log_dir) / "scraper.log"
    if not log_file.is_file():
        return "(no log file found)"
    try:
        all_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(all_lines[-lines:])
    except OSError:
        return "(could not read log file)"

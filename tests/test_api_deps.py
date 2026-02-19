"""
Unit tests for api/deps.py – RecordsCache, get_last_run_status, get_log_tail,
and cache lifecycle helpers.
"""
import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import api.deps as deps
from api.deps import (
    _RecordsCache,
    clear_runtime_caches,
    get_cached_records,
    get_last_run_status,
    get_log_tail,
    invalidate_records_cache,
)


# ---------------------------------------------------------------------------
# _RecordsCache
# ---------------------------------------------------------------------------

class TestRecordsCache:
    def test_empty_cache_returns_none(self):
        cache = _RecordsCache(ttl_seconds=60)
        assert cache.get() is None

    def test_set_and_get(self):
        cache = _RecordsCache(ttl_seconds=60)
        records = [{"id": "1"}]
        cache.set(records)
        assert cache.get() == records

    def test_expired_returns_none(self):
        cache = _RecordsCache(ttl_seconds=0.01)
        cache.set([{"id": "1"}])
        time.sleep(0.02)
        assert cache.get() is None

    def test_invalidate_clears(self):
        cache = _RecordsCache(ttl_seconds=60)
        cache.set([{"id": "1"}])
        cache.invalidate()
        assert cache.get() is None

    def test_age_inf_when_empty(self):
        cache = _RecordsCache(ttl_seconds=60)
        assert cache.age_seconds == float("inf")

    def test_age_tracks_time(self):
        cache = _RecordsCache(ttl_seconds=60)
        cache.set([])
        assert cache.age_seconds < 1.0


# ---------------------------------------------------------------------------
# get_cached_records
# ---------------------------------------------------------------------------

class TestGetCachedRecords:
    def test_returns_cached_when_fresh(self, monkeypatch):
        monkeypatch.setattr(deps, "_records_cache", _RecordsCache(ttl_seconds=60))
        deps._records_cache.set([{"id": "cached"}])
        result = get_cached_records()
        assert result == [{"id": "cached"}]

    def test_fetches_from_writer_on_miss(self, monkeypatch):
        monkeypatch.setattr(deps, "_records_cache", _RecordsCache(ttl_seconds=60))
        writer = MagicMock()
        writer.get_existing_records.return_value = [{"id": "fresh"}]
        result = get_cached_records(writer=writer)
        assert result == [{"id": "fresh"}]
        writer.get_existing_records.assert_called_once()


# ---------------------------------------------------------------------------
# get_last_run_status
# ---------------------------------------------------------------------------

class TestGetLastRunStatus:
    def test_missing_file(self, monkeypatch, tmp_path):
        monkeypatch.setattr(deps, "get_status_file_path", lambda: tmp_path / "nope.json")
        result = get_last_run_status()
        assert result["status"] == "unknown"

    def test_valid_file(self, monkeypatch, tmp_path):
        path = tmp_path / "status.json"
        path.write_text(json.dumps({"status": "success", "total": 42}))
        monkeypatch.setattr(deps, "get_status_file_path", lambda: path)
        result = get_last_run_status()
        assert result["status"] == "success"
        assert result["total"] == 42

    def test_corrupt_file(self, monkeypatch, tmp_path):
        path = tmp_path / "status.json"
        path.write_text("{broken json")
        monkeypatch.setattr(deps, "get_status_file_path", lambda: path)
        result = get_last_run_status()
        assert result["status"] == "unknown"


# ---------------------------------------------------------------------------
# get_log_tail
# ---------------------------------------------------------------------------

class TestGetLogTail:
    def test_missing_log_file(self, monkeypatch, tmp_path):
        monkeypatch.setattr(deps, "get_cached_config", lambda: {"logging": {"log_dir": str(tmp_path)}})
        result = get_log_tail()
        assert "no log file" in result

    def test_reads_last_n_lines(self, monkeypatch, tmp_path):
        log_dir = tmp_path / "logs"
        log_dir.mkdir()
        log_file = log_dir / "scraper.log"
        log_file.write_text("\n".join(f"line {i}" for i in range(200)))
        monkeypatch.setattr(deps, "get_cached_config", lambda: {"logging": {"log_dir": str(log_dir)}})
        result = get_log_tail(lines=5)
        lines = result.strip().split("\n")
        assert len(lines) == 5
        assert "line 199" in lines[-1]


# ---------------------------------------------------------------------------
# clear_runtime_caches
# ---------------------------------------------------------------------------

class TestClearRuntimeCaches:
    def test_resets_writer_and_cache(self, monkeypatch):
        monkeypatch.setattr(deps, "_sheets_writer", object())
        deps.get_cached_config.cache_clear()
        monkeypatch.setattr(deps, "load_config", lambda: {"test": True})
        deps.get_cached_config()

        clear_runtime_caches()

        assert deps._sheets_writer is None
        assert deps.get_cached_config.cache_info().currsize == 0

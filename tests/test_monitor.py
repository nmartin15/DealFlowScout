"""Tests for utils.monitor."""
import time

import pytest

from utils.monitor import RunMonitor


def test_run_monitor_finish_returns_duration():
    monitor = RunMonitor()
    monitor.start()
    time.sleep(0.05)
    metrics = monitor.finish()
    assert "duration_seconds" in metrics
    assert metrics["duration_seconds"] >= 0.05
    assert "duration_minutes" in metrics
    assert "slow_run" in metrics
    assert "max_duration_minutes" in metrics


def test_run_monitor_slow_run_flag():
    # Threshold 0.005 min (0.3s); sleep 0.5s -> duration_minutes ~0.01, so 0.01 > 0.005
    config = {"performance": {"max_scrape_duration_minutes": 0.005}}
    monitor = RunMonitor(config)
    monitor.start()
    time.sleep(0.5)
    metrics = monitor.finish()
    assert metrics["duration_seconds"] >= 0.5
    assert metrics["duration_minutes"] > 0.005
    assert metrics["slow_run"] is True


def test_run_monitor_finish_idempotent():
    monitor = RunMonitor()
    monitor.start()
    time.sleep(0.02)
    m1 = monitor.finish()
    m2 = monitor.finish()
    assert m1["duration_seconds"] == m2["duration_seconds"]

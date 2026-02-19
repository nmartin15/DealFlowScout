"""
Lightweight run monitoring: duration, optional slow-run check, and last-run status file.
Used by main.py to log run time and include in daily summary; can alert if run exceeds threshold.
The status file (.last_run_status.json) provides simple operational observability.
"""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class RunMonitor:
    """
    Record run start/end and compute duration. Optionally check against
    performance.max_scrape_duration_minutes and flag slow runs.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self._start: Optional[float] = None
        self._end: Optional[float] = None

    def start(self) -> None:
        """Call at the start of a run."""
        self._start = time.perf_counter()
        self._end = None

    def finish(self) -> Dict[str, Any]:
        """
        Call at the end of a run. Returns metrics dict: duration_seconds, duration_minutes, slow_run.
        """
        self._end = time.perf_counter()
        duration_seconds = (self._end - self._start) if self._start is not None else 0
        duration_minutes = round(duration_seconds / 60, 2)

        perf = self.config.get("performance") or {}
        max_minutes = float(perf.get("max_scrape_duration_minutes", 15))
        slow_run = duration_minutes > max_minutes if max_minutes > 0 else False

        return {
            "duration_seconds": round(duration_seconds, 2),
            "duration_minutes": duration_minutes,
            "slow_run": slow_run,
            "max_duration_minutes": max_minutes,
        }

    def log_finish(self, logger: Any, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Call finish(), log duration (and warning if slow), return metrics.
        extra is merged into the log message context (e.g. companies_scraped).
        """
        metrics = self.finish()
        extra = extra or {}
        msg = "Run finished in %.1f s (%.2f min)" % (
            metrics["duration_seconds"],
            metrics["duration_minutes"],
        )
        if extra:
            msg += " | " + " | ".join("%s=%s" % (k, v) for k, v in sorted(extra.items()))
        logger.info(msg)
        if metrics.get("slow_run"):
            logger.warning(
                "Run exceeded max duration (%.2f > %.0f min)",
                metrics["duration_minutes"],
                metrics["max_duration_minutes"],
            )
        return metrics


# ---------------------------------------------------------------------------
# Last-run status file
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATUS_PATH = str(PROJECT_ROOT / ".last_run_status.json")


def get_status_file_path(path: Optional[str] = None) -> Path:
    """
    Resolve status file path consistently across CLI/API processes.

    Priority:
      1) explicit ``path`` argument
      2) ``DEALFLOW_STATUS_PATH`` environment variable
      3) project-root default ``.last_run_status.json``
    """
    if path:
        return Path(path)
    env_path = (os.getenv("DEALFLOW_STATUS_PATH") or os.getenv("MOLTBOT_STATUS_PATH") or "").strip()
    if env_path:
        return Path(env_path)
    return Path(DEFAULT_STATUS_PATH)


def write_status_file(
    *,
    status: str,
    source: str = "",
    dry_run: bool = False,
    companies_scraped: int = 0,
    companies_after_pipeline: int = 0,
    companies_written: int = 0,
    warnings_count: int = 0,
    errors: Optional[List[str]] = None,
    request_health: Optional[Dict[str, Dict[str, Any]]] = None,
    duration_seconds: Optional[float] = None,
    slow_run: bool = False,
    exit_code: int = 0,
    path: Optional[str] = None,
) -> Path:
    """
    Write a JSON status file after each run for operational observability.

    The file is intentionally small and machine-readable so monitoring scripts,
    cron wrappers, or dashboards can parse it easily.

    Args:
        status: "success", "failure", or "interrupted".
        path: Override file path (default: .last_run_status.json in CWD).

    Returns:
        Path to the written file.
    """
    out_path = get_status_file_path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "exit_code": exit_code,
        "source": source,
        "dry_run": dry_run,
        "companies_scraped": companies_scraped,
        "companies_after_pipeline": companies_after_pipeline,
        "companies_written": companies_written,
        "warnings_count": warnings_count,
        "errors": (errors or [])[:50],  # cap at 50 to keep file small
        "request_health": request_health or {},
    }
    if duration_seconds is not None:
        payload["duration_seconds"] = round(duration_seconds, 2)
    payload["slow_run"] = slow_run

    # Atomic-ish write: write to temp then rename to avoid partial reads
    tmp_path = out_path.with_suffix(".tmp")
    try:
        tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(out_path)
    except OSError:
        # If rename fails (Windows edge case), write directly
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return out_path

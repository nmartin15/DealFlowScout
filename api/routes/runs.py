"""
Run trigger route – kick off a scrape in a background thread.

The actual pipeline is unchanged; we just call main.main() in a thread
so the API stays responsive.  Only one run at a time is allowed.
"""
import logging
import threading
import time
import traceback
from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["runs"])
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Run state (in-process; fine for a single-worker MVP)
# ---------------------------------------------------------------------------

_run_lock = threading.Lock()
_current_run: Dict[str, Any] = {
    "running": False,
    "source": None,
    "started_at": None,
    "finished_at": None,
    "thread": None,
    "error": None,
    "exit_code": None,
}


class RunRequest(BaseModel):
    source: str = Field(default="daily", pattern="^(daily|yc|all)$")
    dry_run: bool = False


def _do_run(source: str, dry_run: bool) -> None:
    """Execute the scraper pipeline in a background thread."""
    try:
        argv = ["--source", source]
        if dry_run:
            argv.append("--dry-run")

        # Reset cached config so load_config() re-reads (it caches after first call)
        import utils.config as _cfg
        import api.deps as _deps
        _cfg._config = None
        _deps.clear_runtime_caches()

        from main import main as run_main
        exit_code = run_main(argv)
        with _run_lock:
            _current_run["exit_code"] = exit_code
            if exit_code != 0:
                _current_run["error"] = f"Run exited with code {exit_code}"
                logger.error("Background scraper run finished with exit code %d", exit_code)
    except Exception as e:
        tb = traceback.format_exc()
        logger.error("Background scraper run failed with exception:\n%s", tb)
        with _run_lock:
            _current_run["error"] = f"{type(e).__name__}: {e}"
            _current_run["exit_code"] = 1
    finally:
        with _run_lock:
            _current_run["running"] = False
            _current_run["finished_at"] = time.time()


def wait_for_active_run(timeout_seconds: float = 10.0) -> bool:
    """
    Wait for an in-flight run thread to finish up to ``timeout_seconds``.

    Returns True if there is no active run (or it completed within timeout),
    otherwise False.
    """
    with _run_lock:
        thread = _current_run.get("thread")
        running = bool(_current_run.get("running"))
    if not running or thread is None:
        return True

    thread.join(timeout=timeout_seconds)
    if thread.is_alive():
        return False

    with _run_lock:
        _current_run["running"] = False
    return True


@router.post("/run")
def trigger_run(body: RunRequest) -> Dict[str, Any]:
    """
    Start a scraper run in the background. Returns immediately.
    Only one run at a time is allowed.
    """
    with _run_lock:
        if _current_run["running"]:
            raise HTTPException(
                status_code=409,
                detail="A run is already in progress. Wait for it to finish.",
            )
        _current_run["running"] = True
        _current_run["source"] = body.source
        _current_run["started_at"] = time.time()
        _current_run["finished_at"] = None
        _current_run["error"] = None
        _current_run["exit_code"] = None

    t = threading.Thread(
        target=_do_run,
        args=(body.source, body.dry_run),
        daemon=False,
        name="dealflow-run",
    )
    t.start()
    with _run_lock:
        _current_run["thread"] = t

    return {
        "message": f"Run started (source={body.source}, dry_run={body.dry_run})",
        "source": body.source,
        "dry_run": body.dry_run,
    }


@router.get("/run/status")
def run_status() -> Dict[str, Any]:
    """Check whether a run is currently in progress."""
    with _run_lock:
        running = _current_run["running"]
        source = _current_run.get("source")
        started_at = _current_run.get("started_at")
        finished_at = _current_run.get("finished_at")
        error = _current_run.get("error")
        exit_code = _current_run.get("exit_code")
    return {
        "running": running,
        "source": source,
        "started_at": started_at,
        "finished_at": finished_at,
        "error": error,
        "exit_code": exit_code,
    }

"""
Orchestrate scraping workflow: load config, run scrapers, pipeline (normalize, validate, filter), then writers.
Usage:
  python main.py --source yc       # YC only (monthly)
  python main.py --source daily    # Product Hunt + HackerNews
  python main.py --source all     # All sources
  python main.py --source daily --dry-run   # Scrape and process but don't write to Sheets
"""
import argparse
import signal
import sys
import threading
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from utils.config import load_config, validate_environment
from utils.logger import setup_logging, get_logger
from utils.alerts import send_critical_alert, send_daily_summary
from utils.monitor import RunMonitor, write_status_file
from utils.exceptions import (
    DealFlowError,
    ScraperError,
    ScraperFatalError,
    SheetsWriteError,
    BackupWriteError,
    WriterError,
)
from utils.sentry import init_sentry, set_sentry_tag, capture_exception
from pipeline.normalizer import normalize_batch
from pipeline.validator import validate_batch
from pipeline.filters import apply_filters
from pipeline.deduplicator import deduplicate
from pipeline.enrichment import enrich_emails
from writers.sheets_writer import SheetsWriter
from writers.backup_writer import BackupWriter


# ---------------------------------------------------------------------------
# Graceful shutdown
# ---------------------------------------------------------------------------

_shutdown_requested = threading.Event()
_last_scraper_request_health: Dict[str, Dict[str, Any]] = {}


def _signal_handler(signum: int, frame: Any) -> None:
    """Handle SIGINT/SIGTERM by setting a flag instead of raising immediately."""
    try:
        sig_name = signal.Signals(signum).name
    except (ValueError, AttributeError):
        sig_name = str(signum)
    # Safe to call from signal handler (thread-safe Event)
    _shutdown_requested.set()
    # Use sys.stderr since logging may not be signal-safe
    sys.stderr.write(f"\n[DealFlow Scout] Received {sig_name} – finishing current step then shutting down…\n")
    sys.stderr.flush()


def shutdown_requested() -> bool:
    """Check whether a graceful shutdown has been requested."""
    return _shutdown_requested.is_set()


def _set_scraper_request_health(
    source_key: str,
    successful_requests: int,
    failed_requests: int,
) -> None:
    """Store latest per-source request health for the current run."""
    total_requests = successful_requests + failed_requests
    failure_rate = (failed_requests / total_requests) if total_requests > 0 else 0.0
    _last_scraper_request_health[source_key] = {
        "successful_requests": successful_requests,
        "failed_requests": failed_requests,
        "total_requests": total_requests,
        "failure_rate": round(failure_rate, 4),
    }


def _get_scraper_request_health(source_key: str) -> Dict[str, Any]:
    """Get latest per-source request health."""
    return dict(_last_scraper_request_health.get(source_key, {}))


def _reset_scraper_request_health() -> None:
    """Reset in-memory request health snapshot for a new run."""
    _last_scraper_request_health.clear()


def _install_signal_handlers() -> None:
    """Register handlers for SIGINT and SIGTERM."""
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)


@dataclass
class RunStats:
    """Tracks metrics for a single scraper run."""
    source: str = "daily"
    dry_run: bool = False
    companies_scraped: int = 0
    companies_after_pipeline: int = 0
    companies_written: int = 0
    warnings_count: int = 0
    errors: List[str] = field(default_factory=list)
    request_health: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def to_summary_dict(self, monitor_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """Build the dict expected by send_daily_summary."""
        return {
            "source": self.source,
            "companies_scraped": self.companies_scraped,
            "companies_after_pipeline": self.companies_after_pipeline,
            "companies_written": self.companies_written,
            "dry_run": self.dry_run,
            "errors": self.errors,
            "request_health": self.request_health,
            "warnings_count": self.warnings_count,
            "duration_seconds": monitor_metrics.get("duration_seconds"),
            "slow_run": monitor_metrics.get("slow_run", False),
        }


def _finish_run(
    monitor: RunMonitor,
    config: Dict[str, Any],
    stats: RunStats,
    logger: Any = None,
    exit_code: int = 0,
) -> None:
    """Centralised end-of-run: stop monitor, write status file, send summary and any alerts."""
    m = monitor.finish()
    if logger:
        monitor.log_finish(logger, {
            "scraped": stats.companies_scraped,
            "written": stats.companies_written,
        })

    # Write machine-readable status file
    status = "success" if exit_code == 0 and not stats.errors else "failure"
    write_status_file(
        status=status,
        source=stats.source,
        dry_run=stats.dry_run,
        companies_scraped=stats.companies_scraped,
        companies_after_pipeline=stats.companies_after_pipeline,
        companies_written=stats.companies_written,
        warnings_count=stats.warnings_count,
        errors=stats.errors,
        request_health=stats.request_health,
        duration_seconds=m.get("duration_seconds"),
        slow_run=m.get("slow_run", False),
        exit_code=exit_code,
    )

    # Daily summary email
    if config.get("alerts", {}).get("daily_summary"):
        send_daily_summary(stats.to_summary_dict(m))

    # Warning threshold alert
    threshold = (config.get("alerts") or {}).get("alert_on_warnings_threshold")
    if threshold is not None and stats.warnings_count >= int(threshold):
        send_critical_alert(
            f"High warning count ({stats.warnings_count} warnings, threshold {threshold})",
            "Check run summary or logs for details.",
        )

    # Slow run alert
    if m.get("slow_run"):
        send_critical_alert(
            f"Scrape exceeded {m.get('max_duration_minutes', 15):.0f} min",
            f"Run took {m.get('duration_minutes', 0):.2f} min.",
        )


def _run_scraper(source_key: str, config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Run a single scraper by source key. Returns raw company list."""
    logger = get_logger("main")
    sources_cfg = config.get("sources", {})

    if source_key == "hackernews":
        from scrapers.hackernews_scraper import HackerNewsScraper
        src_config = sources_cfg.get("hackernews") or {}
        if not src_config.get("enabled", True):
            logger.info("HackerNews scraper disabled in config")
            return []
        scraper_cls = HackerNewsScraper
        scraper_cfg = src_config
    elif source_key == "producthunt":
        from scrapers.producthunt_scraper import ProductHuntScraper
        src_config = dict(sources_cfg.get("producthunt") or {})
        if not src_config.get("enabled", True):
            logger.info("Product Hunt scraper disabled in config")
            return []
        recency = config.get("recency") or {}
        src_config["days_lookback"] = int(recency.get("producthunt_days_lookback", 7))
        scraper_cls = ProductHuntScraper
        scraper_cfg = src_config
    elif source_key == "yc":
        from scrapers.yc_scraper import YCScraper
        src_config = dict(sources_cfg.get("yc") or {})
        if not src_config.get("enabled", True):
            logger.info("YC scraper disabled in config")
            return []
        src_config["recency"] = config.get("recency") or {}
        src_config["sectors"] = config.get("sectors") or {}
        scraper_cls = YCScraper
        scraper_cfg = src_config
    else:
        logger.warning("Unknown source key: %s", source_key)
        return []

    logger.info("Running %s scraper", source_key)
    try:
        with scraper_cls(scraper_cfg) as scraper:
            companies = scraper.scrape()
            success_requests = int(getattr(scraper, "request_count", 0) or 0)
            failed_requests = int(getattr(scraper, "failed_request_count", 0) or 0)
            total_requests = success_requests + failed_requests
            _set_scraper_request_health(source_key, success_requests, failed_requests)
            if total_requests > 0:
                failure_rate = failed_requests / total_requests
                max_failure_rate = (config.get("performance") or {}).get("max_failure_rate")
                if max_failure_rate is not None:
                    threshold = float(max_failure_rate)
                    if failure_rate > threshold:
                        raise ScraperError(
                            (
                                f"{source_key} request failure rate {failure_rate:.1%} "
                                f"exceeded threshold {threshold:.1%}"
                            ),
                            detail=(
                                f"{failed_requests} failed / {total_requests} total requests "
                                f"({success_requests} successful)"
                            ),
                        )
                if failed_requests > 0:
                    logger.warning(
                        "%s request health: %d successful, %d failed (%.1f%% failure rate)",
                        source_key,
                        success_requests,
                        failed_requests,
                        failure_rate * 100,
                    )
    except ScraperFatalError as e:
        logger.error("%s scraper hit a fatal error (will not retry): %s", source_key, e)
        raise
    except ScraperError as e:
        logger.warning(
            "%s scraper failed (retryable): %s%s",
            source_key, e, f" | {e.detail}" if getattr(e, "detail", None) else "",
        )
        raise
    logger.info("%s scraped %d companies", source_key, len(companies))
    return companies


def run_pipeline(companies: List[Dict[str, Any]], config: Dict[str, Any]) -> tuple:
    """Normalize -> validate -> filter. Returns (companies_to_write, num_validation_failures)."""
    logger = get_logger("main")
    if not companies:
        return ([], 0)

    validation_config = config.get("validation") or {}
    max_desc = int(validation_config.get("max_description_length", 500))

    normalized = normalize_batch(companies, max_description_length=max_desc)
    logger.info("Normalized: %d companies", len(normalized))

    valid, invalid = validate_batch(normalized, config)
    if invalid:
        logger.warning("Validation failed for %d companies", len(invalid))
    logger.info("Valid: %d companies", len(valid))

    filtered = apply_filters(valid, config)
    logger.info("After filters: %d companies", len(filtered))

    return (filtered, len(invalid))


# Which scrapers to run for each --source value
_SOURCE_SCRAPERS: Dict[str, List[str]] = {
    "daily": ["producthunt", "hackernews"],
    "yc": ["yc"],
    "all": ["producthunt", "hackernews", "yc"],
}


def main(argv: Optional[List[str]] = None) -> int:
    _install_signal_handlers()

    # Initialise Sentry early (no-op if SENTRY_DSN is not set)
    init_sentry()

    parser = argparse.ArgumentParser(description="Startup Deal Flow Scraper")
    parser.add_argument("--source", choices=["yc", "daily", "all"], default="daily")
    parser.add_argument("--dry-run", action="store_true", help="Scrape and process but don't write to Sheets")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    args = parser.parse_args(argv)

    # Tag Sentry events with run metadata
    set_sentry_tag("source", args.source)
    set_sentry_tag("dry_run", str(args.dry_run))

    stats = RunStats(source=args.source, dry_run=args.dry_run)

    try:
        config = load_config(config_path=args.config)
        validate_environment(config)
        setup_logging(config=config.get("logging"))
        logger = get_logger("main")

        monitor = RunMonitor(config)
        monitor.start()
        logger.info("Starting scraper run (source=%s, dry_run=%s)", args.source, args.dry_run)

        # --- Checkpoint: before scrapers ---
        if shutdown_requested():
            logger.info("Shutdown requested before scraping – exiting cleanly")
            stats.errors.append("Interrupted before scraping")
            _finish_run(monitor, config, stats, logger=logger, exit_code=130)
            return 130

        # Run scrapers (check flag between each source)
        _reset_scraper_request_health()
        companies: List[Dict[str, Any]] = []
        for scraper_key in _SOURCE_SCRAPERS.get(args.source, []):
            if shutdown_requested():
                logger.info("Shutdown requested – skipping remaining scrapers")
                stats.errors.append(f"Interrupted before {scraper_key} scraper")
                break
            try:
                companies.extend(_run_scraper(scraper_key, config))
            except (ScraperFatalError, ScraperError) as e:
                stats.errors.append(f"{scraper_key}: {e}")
                stats.warnings_count += 1
            stats.request_health[scraper_key] = _get_scraper_request_health(scraper_key)
        stats.companies_scraped = len(companies)

        if not companies:
            logger.info("No companies scraped")
            _finish_run(monitor, config, stats, logger=logger)
            return 0

        # --- Checkpoint: before pipeline ---
        if shutdown_requested():
            logger.info("Shutdown requested before pipeline – exiting cleanly")
            stats.errors.append("Interrupted before pipeline")
            _finish_run(monitor, config, stats, logger=logger, exit_code=130)
            return 130

        # Pipeline
        to_write, invalid_count = run_pipeline(companies, config)
        if invalid_count:
            stats.warnings_count += 1
        stats.companies_after_pipeline = len(to_write)
        logger.info("Pipeline complete: %d companies ready to write", len(to_write))

        if args.dry_run:
            logger.info("Dry run: skipping write to Sheets")
            _finish_run(monitor, config, stats, logger=logger)
            return 0

        if not to_write:
            _finish_run(monitor, config, stats, logger=logger)
            return 0

        # --- Checkpoint: before write (most critical – protect against partial writes) ---
        if shutdown_requested():
            logger.info("Shutdown requested before write – saving to backup instead")
            stats.errors.append("Interrupted before Sheets write")
            backup_config = config.get("backup") or {}
            if backup_config.get("enabled", True) and to_write:
                try:
                    backup = BackupWriter(backup_config)
                    backup_path = backup.write(to_write)
                    logger.info("Saved %d companies to backup %s before shutdown", len(to_write), backup_path)
                except (BackupWriteError, OSError) as backup_err:
                    logger.error("Backup on shutdown failed: %s", backup_err)
            _finish_run(monitor, config, stats, logger=logger, exit_code=130)
            return 130

        # Deduplicate against existing sheet rows
        existing: List[Dict[str, Any]] = []
        sheets_config = config.get("google_sheets") or {}
        if sheets_config.get("credentials_path"):
            try:
                writer = SheetsWriter(sheets_config)
                existing = writer.get_existing_records()
                logger.info("Loaded %d existing rows from Sheets for deduplication", len(existing))
            except (WriterError, OSError, ConnectionError) as e:
                stats.warnings_count += 1
                logger.warning("Could not load existing rows (will append without dedupe): %s", e)
            except Exception as e:
                # Unexpected error – log full traceback so bugs aren't hidden,
                # but still continue without deduplication rather than aborting.
                stats.warnings_count += 1
                logger.exception(
                    "Unexpected %s loading existing rows (will append without dedupe): %s",
                    type(e).__name__,
                    e,
                )

        unique_new = deduplicate(to_write, existing, config)
        logger.info("After deduplication: %d new companies to write", len(unique_new))

        if not unique_new:
            stats.warnings_count += 1
            logger.info("Nothing new to write")
            _finish_run(monitor, config, stats, logger=logger)
            return 0

        # Optional enrichment stage (e.g., Hunter) before writing
        enrichment_stats = enrich_emails(unique_new, config)
        if config.get("enrichment", {}).get("enabled", False):
            logger.info(
                "Email enrichment: attempted=%d enriched=%d skipped_no_name=%d "
                "skipped_no_domain=%d skipped_has_email=%d skipped_budget=%d errors=%d",
                enrichment_stats.attempted,
                enrichment_stats.enriched,
                enrichment_stats.skipped_no_name,
                enrichment_stats.skipped_no_domain,
                enrichment_stats.skipped_already_has_email,
                enrichment_stats.skipped_budget,
                enrichment_stats.errors,
            )
            if enrichment_stats.errors:
                stats.warnings_count += 1

        # --- Checkpoint: final guard before Sheets write ---
        if shutdown_requested():
            logger.info("Shutdown requested before Sheets write – saving to backup")
            stats.errors.append("Interrupted before Sheets write (post-dedupe)")
            backup_config = config.get("backup") or {}
            if backup_config.get("enabled", True):
                try:
                    backup = BackupWriter(backup_config)
                    backup_path = backup.write(unique_new)
                    logger.info("Saved %d companies to backup %s before shutdown", len(unique_new), backup_path)
                except (BackupWriteError, OSError) as backup_err:
                    logger.error("Backup on shutdown failed: %s", backup_err)
            _finish_run(monitor, config, stats, logger=logger, exit_code=130)
            return 130

        # Write to Sheets; on failure write to CSV backup
        try:
            sheets_writer = SheetsWriter(sheets_config)
            n = sheets_writer.write(unique_new)
            stats.companies_written = n
            logger.info("Wrote %d companies to Google Sheets", n)
        except Exception as e:
            # Differentiate expected SheetsWriteError from unexpected exceptions
            # (e.g. raw gspread/google-auth errors not wrapped by SheetsWriter).
            # Both paths attempt backup to avoid data loss.
            if isinstance(e, SheetsWriteError):
                logger.exception(
                    "Google Sheets write failed (retryable=%s): %s", e.is_retryable, e
                )
            else:
                logger.critical(
                    "Unexpected %s during Sheets write – this may indicate a bug "
                    "in SheetsWriter error handling: %s",
                    type(e).__name__,
                    e,
                    exc_info=True,
                )
            stats.errors.append(f"Sheets write failed: {e}")
            backup_config = config.get("backup") or {}
            backup_path = None
            if backup_config.get("enabled", True):
                try:
                    backup = BackupWriter(backup_config)
                    backup_path = backup.write(unique_new)
                    logger.info("Backed up %d companies to %s", len(unique_new), backup_path)
                except (BackupWriteError, OSError) as backup_err:
                    logger.exception("Backup write also failed: %s", backup_err)
                    stats.errors.append(f"Backup write failed: {backup_err}")
                    send_critical_alert(
                        "Google Sheets and backup write both failed",
                        f"Sheets: {e}\n\nBackup: {backup_err}",
                    )
                    backup_path = None
            if backup_path is not None:
                send_critical_alert(
                    "Google Sheets write failed; data backed up to CSV",
                    str(e),
                    attachment_path=backup_path,
                )
            elif backup_config.get("enabled", True) is False:
                send_critical_alert("Google Sheets write failed", str(e))

        _finish_run(monitor, config, stats, logger=logger)
        return 0

    except Exception as e:
        log = get_logger("main")
        if isinstance(e, DealFlowError):
            log.exception("Scraper run failed: %s", e)
        else:
            log.critical(
                "Unexpected %s (possible bug) – please report: %s",
                type(e).__name__,
                e,
                exc_info=True,
            )
        capture_exception(e)
        try:
            send_critical_alert("Scraper run failed", str(e))
        except Exception as alert_err:
            log.error(
                "Failed to send critical alert for run failure: %s: %s",
                type(alert_err).__name__,
                alert_err,
            )
        # Write status file even on unhandled failure
        write_status_file(
            status="failure",
            source=stats.source,
            dry_run=stats.dry_run,
            companies_scraped=stats.companies_scraped,
            errors=[str(e)],
            exit_code=1,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())

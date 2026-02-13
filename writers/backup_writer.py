"""
Write companies to local CSV backup when Sheets write fails.
Deletes backups older than retention_days (from config) when writing.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import csv

from pipeline.constants import SHEET_COLUMNS
from utils.exceptions import BackupWriteError
from writers.serialization import company_to_row


class BackupWriter:
    """Write companies to a timestamped CSV file in backup_dir. Prunes files older than retention_days."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.backup_dir = Path(self.config.get("backup_dir", "./backups"))
        self.retention_days = int(self.config.get("retention_days", 90))
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def cleanup_old_backups(self) -> int:
        """
        Delete backup CSVs older than retention_days. Returns number of files removed.
        Only removes files matching scraped_*.csv in backup_dir.
        """
        if self.retention_days <= 0:
            return 0
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
        removed = 0
        for path in self.backup_dir.glob("scraped_*.csv"):
            if not path.is_file():
                continue
            try:
                mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                if mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    def write(self, companies: List[Dict[str, Any]]) -> Path:
        """
        Write companies to backups/scraped_YYYYMMDD_HHMMSS.csv.
        Then remove backups older than retention_days. Returns path to the created file.
        """
        if not companies:
            raise BackupWriteError("No companies to write")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = self.backup_dir / f"scraped_{timestamp}.csv"
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(SHEET_COLUMNS)
                for c in companies:
                    writer.writerow(company_to_row(c))
        except OSError as e:
            raise BackupWriteError(
                f"Failed to write backup CSV: {e}",
                detail=str(e),
            ) from e
        removed = self.cleanup_old_backups()
        if removed:
            import logging
            logging.getLogger(__name__).info("Removed %d old backup(s) (retention_days=%d)", removed, self.retention_days)
        return path

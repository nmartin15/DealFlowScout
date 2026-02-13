"""Tests for writers. Backup writer tested with temp dir; Sheets writer not (needs credentials)."""
import os
import tempfile
import time
from pathlib import Path

from writers.backup_writer import BackupWriter


def test_backup_writer_creates_csv(valid_company):
    with tempfile.TemporaryDirectory() as tmp:
        writer = BackupWriter({"backup_dir": tmp})
        # Override a couple of fields so the CSV content is easy to spot-check
        company = {**valid_company, "source": "HackerNews", "company_name": "TestCo",
                    "website_url": "https://testco.com"}
        path = writer.write([company])
        assert path.exists()
        assert path.suffix == ".csv"
        content = path.read_text(encoding="utf-8")
        # Headers are now camelCase (GMass-friendly)
        assert "CompanyName" in content
        assert "TestCo" in content
        assert "https://testco.com" in content


def test_backup_writer_cleanup_old_backups():
    with tempfile.TemporaryDirectory() as tmp:
        backup_dir = Path(tmp)
        old_file = backup_dir / "scraped_20200101_120000.csv"
        old_file.write_text("a,b\n1,2\n")
        new_file = backup_dir / "scraped_20260101_120000.csv"
        new_file.write_text("a,b\n3,4\n")
        # Set old_file mtime to 100 days ago
        old_mtime = time.time() - (100 * 24 * 3600)
        os.utime(old_file, (old_mtime, old_mtime))

        writer = BackupWriter({"backup_dir": tmp, "retention_days": 90})
        removed = writer.cleanup_old_backups()

        assert removed == 1
        assert not old_file.exists()
        assert new_file.exists()

"""
Write companies to Google Sheets via gspread. Batch append; can fetch existing rows for deduplication.

Sheet headers use GMass-friendly camelCase names defined in SHEET_COLUMNS.
When reading existing rows back (for deduplication), headers are reverse-mapped
to internal snake_case keys so the rest of the pipeline can work transparently.
"""
from pathlib import Path
from typing import Any, Dict, List, Optional

import gspread
from pipeline.constants import COLUMN_TO_FIELD, SHEET_COLUMNS
from utils.exceptions import SheetsWriteError
from writers.serialization import company_to_row


class SheetsWriter:
    """
    Write companies to a Google Sheet. Uses service account credentials.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.credentials_path = self.config.get("credentials_path", "./config/credentials.json")
        self.spreadsheet_name = self.config.get("spreadsheet_name", "Deal Flow Pipeline")
        self.sheet_name = self.config.get("sheet_name", "Outreach Leads")
        self.batch_size = int(self.config.get("batch_write_size", 100))
        self._client: Optional[gspread.Client] = None
        self._sheet = None

    def _get_client(self) -> gspread.Client:
        if self._client is None:
            path = Path(self.credentials_path)
            if not path.is_file():
                raise FileNotFoundError(f"Credentials not found: {self.credentials_path}")
            self._client = gspread.service_account(filename=str(path))
        return self._client

    def _get_worksheet(self):
        if self._sheet is None:
            client = self._get_client()
            spreadsheet = client.open(self.spreadsheet_name)
            self._sheet = spreadsheet.worksheet(self.sheet_name)
        return self._sheet

    @staticmethod
    def _remap_record(record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert a sheet record (camelCase keys from headers) back to internal
        snake_case keys.  Unknown columns are passed through unchanged.
        """
        return {COLUMN_TO_FIELD.get(k, k): v for k, v in record.items()}

    def get_existing_records(self) -> List[Dict[str, Any]]:
        """
        Fetch all existing rows as list of dicts with **internal** snake_case keys.
        Used by deduplicator. Returns [] if sheet is empty or only has headers.
        """
        try:
            sheet = self._get_worksheet()
            records = sheet.get_all_records()
            if not records:
                return []
            return [self._remap_record(r) for r in records]
        except Exception as e:
            raise SheetsWriteError(
                f"Failed to read existing rows: {e}",
                detail=str(e),
                retryable=True,
            ) from e

    def ensure_headers(self) -> None:
        """Ensure first row is SHEET_COLUMNS (camelCase). Idempotent if headers already match."""
        sheet = self._get_worksheet()
        try:
            first_row = sheet.row_values(1)
        except Exception:
            first_row = []
        if first_row != SHEET_COLUMNS:
            sheet.update("A1", [SHEET_COLUMNS], value_input_option="RAW")

    def append_companies(
        self,
        companies: List[Dict[str, Any]],
        value_input_option: str = "RAW",
    ) -> int:
        """
        Append companies as rows in SHEET_COLUMNS order. Writes in batches.
        Returns number of rows appended. Raises on API error.
        """
        if not companies:
            return 0
        sheet = self._get_worksheet()
        rows = [company_to_row(c) for c in companies]
        total = 0
        for i in range(0, len(rows), self.batch_size):
            batch = rows[i : i + self.batch_size]
            sheet.append_rows(batch, value_input_option=value_input_option)
            total += len(batch)
        return total

    def write(
        self,
        companies: List[Dict[str, Any]],
        ensure_headers: bool = True,
    ) -> int:
        """
        Ensure headers exist, then append all companies. Returns rows appended.
        """
        if ensure_headers:
            self.ensure_headers()
        return self.append_companies(companies)

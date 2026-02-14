"""
Write companies to Google Sheets via gspread. Batch append; can fetch existing rows for deduplication.

Sheet headers use GMass-friendly camelCase names defined in SHEET_COLUMNS.
When reading existing rows back (for deduplication), headers are reverse-mapped
to internal snake_case keys so the rest of the pipeline can work transparently.
"""
import logging
import time
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

import gspread
from gspread.exceptions import APIError, WorksheetNotFound

from pipeline.constants import COLUMN_MAP, COLUMN_TO_FIELD, SHEET_COLUMNS
from utils.exceptions import SheetsWriteError
from writers.serialization import company_to_row

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Rate limiter – keeps Sheets API calls under a configurable per-minute cap
# ---------------------------------------------------------------------------

class _RateLimiter:
    """Simple sliding-window rate limiter (thread-safe)."""

    def __init__(self, max_per_minute: int = 50):
        self._max = max(max_per_minute, 1)
        self._timestamps: List[float] = []
        self._lock = threading.Lock()

    def wait_if_needed(self) -> None:
        """Block until a request slot is available within the per-minute window."""
        with self._lock:
            now = time.monotonic()
            # Purge timestamps older than 60 seconds
            cutoff = now - 60.0
            self._timestamps = [t for t in self._timestamps if t > cutoff]

            if len(self._timestamps) >= self._max:
                # Wait until the oldest timestamp falls out of the window
                sleep_for = self._timestamps[0] - cutoff
                if sleep_for > 0:
                    logger.debug("Sheets rate limiter: sleeping %.1fs", sleep_for)
                    time.sleep(sleep_for)
                # Purge again after sleeping
                now = time.monotonic()
                cutoff = now - 60.0
                self._timestamps = [t for t in self._timestamps if t > cutoff]

            self._timestamps.append(time.monotonic())


# ---------------------------------------------------------------------------
# Retry helper – exponential backoff for transient Sheets API errors
# ---------------------------------------------------------------------------

def _retry_sheets_call(
    func: Callable[..., T],
    *args: Any,
    max_retries: int = 3,
    base_delay: float = 2.0,
    rate_limiter: Optional[_RateLimiter] = None,
    **kwargs: Any,
) -> T:
    """
    Call *func* with retries and exponential backoff for transient errors.

    Retryable errors: 429 (rate limit), 5xx (server), ConnectionError,
    TimeoutError.  Non-retryable errors (4xx auth, bad request) are raised
    immediately.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        if rate_limiter is not None:
            rate_limiter.wait_if_needed()
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if not SheetsWriter._is_retryable_write_error(exc):
                raise
            if attempt >= max_retries:
                raise
            delay = base_delay * (2 ** attempt)
            logger.warning(
                "Sheets API call failed (attempt %d/%d, retrying in %.1fs): %s: %s",
                attempt + 1,
                max_retries + 1,
                delay,
                type(exc).__name__,
                exc,
            )
            time.sleep(delay)
    # Should not be reached, but satisfy type checker
    raise last_exc  # type: ignore[misc]


class SheetsWriter:
    _EDITABLE_FIELDS = {"status", "email_address", "notes"}

    @staticmethod
    def _is_retryable_write_error(exc: Exception) -> bool:
        """
        Best-effort retryability check for write failures.
        """
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return True
        if isinstance(exc, APIError):
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 429:
                return True
            if isinstance(status, int) and status >= 500:
                return True
            return False
        return False

    """
    Write companies to a Google Sheet. Uses service account credentials.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.credentials_path = self.config.get("credentials_path", "./config/credentials.json")
        self.spreadsheet_id = self.config.get("spreadsheet_id")  # optional: use to open exact sheet by ID
        self.spreadsheet_name = self.config.get("spreadsheet_name", "Deal Flow Pipeline")
        self.sheet_name = self.config.get("sheet_name", "Outreach Leads")
        self.batch_size = int(self.config.get("batch_write_size", 100))
        self._client: Optional[gspread.Client] = None
        self._sheet = None
        self._spreadsheet = None

        # Rate limiter – enforces max_requests_per_minute from config
        max_rpm = int(self.config.get("max_requests_per_minute", 50))
        self._rate_limiter = _RateLimiter(max_per_minute=max_rpm)
        self._max_retries = 3
        self._retry_base_delay = 2.0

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
            if self.spreadsheet_id:
                self._spreadsheet = client.open_by_key(self.spreadsheet_id)
            else:
                self._spreadsheet = client.open(self.spreadsheet_name)
            try:
                self._sheet = self._spreadsheet.worksheet(self.sheet_name)
            except WorksheetNotFound:
                self._sheet = self._spreadsheet.add_worksheet(
                    title=self.sheet_name,
                    rows=1000,
                    cols=len(SHEET_COLUMNS),
                )
        return self._sheet

    def get_spreadsheet_url(self) -> str:
        """Return the canonical URL of the spreadsheet we write to (for verification)."""
        self._get_worksheet()
        return self._spreadsheet.url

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
            records = _retry_sheets_call(
                sheet.get_all_records,
                max_retries=self._max_retries,
                base_delay=self._retry_base_delay,
                rate_limiter=self._rate_limiter,
            )
            if not records:
                return []
            return [self._remap_record(r) for r in records]
        except Exception as e:
            raise SheetsWriteError(
                f"Failed to read existing rows: {e}",
                detail=str(e),
                retryable=self._is_retryable_write_error(e),
            ) from e

    def get_company_by_id(self, scraped_id: str) -> Optional[Dict[str, Any]]:
        """
        Return a single row by internal ``id`` (ScrapedId in sheet), or None.
        """
        if not scraped_id:
            return None
        for record in self.get_existing_records():
            if (record.get("id") or "").strip() == scraped_id:
                return record
        return None

    @staticmethod
    def _col_to_a1(col_idx_1_based: int) -> str:
        """
        Convert a 1-based column index to Excel-style A1 letters.
        """
        n = col_idx_1_based
        out = ""
        while n > 0:
            n, rem = divmod(n - 1, 26)
            out = chr(65 + rem) + out
        return out

    @staticmethod
    def _to_cell_value(value: Any) -> str:
        if value is None:
            return ""
        return str(value)

    def update_company_by_id(
        self,
        scraped_id: str,
        updates: Dict[str, Any],
        value_input_option: str = "RAW",
    ) -> Dict[str, Any]:
        """
        Update selected editable internal fields for a row matched by ``ScrapedId``.
        Returns the updated row with internal snake_case keys.
        """
        if not scraped_id or not scraped_id.strip():
            raise ValueError("scraped_id is required")
        if not updates:
            raise ValueError("updates cannot be empty")

        unknown_fields = sorted(set(updates.keys()) - self._EDITABLE_FIELDS)
        if unknown_fields:
            raise ValueError(f"Unsupported update fields: {', '.join(unknown_fields)}")

        sheet = self._get_worksheet()
        try:
            headers = _retry_sheets_call(
                sheet.row_values,
                1,
                max_retries=self._max_retries,
                base_delay=self._retry_base_delay,
                rate_limiter=self._rate_limiter,
            )
            if not headers:
                raise ValueError("Sheet header row is empty")
            if "ScrapedId" not in headers:
                raise ValueError("Required ScrapedId column not found")

            all_rows = _retry_sheets_call(
                sheet.get_all_values,
                max_retries=self._max_retries,
                base_delay=self._retry_base_delay,
                rate_limiter=self._rate_limiter,
            )
            id_col = headers.index("ScrapedId")

            target_row_idx = None
            target_row_values: List[str] = []
            for row_idx, row in enumerate(all_rows[1:], start=2):
                row_norm = list(row) + [""] * (len(headers) - len(row))
                if (row_norm[id_col] or "").strip() == scraped_id:
                    target_row_idx = row_idx
                    target_row_values = row_norm[: len(headers)]
                    break

            if target_row_idx is None:
                raise LookupError(f"No row found for ScrapedId={scraped_id}")

            for internal_key, new_value in updates.items():
                header = COLUMN_MAP[internal_key]
                if header not in headers:
                    raise ValueError(f"Required column missing in sheet: {header}")
                col_idx = headers.index(header)
                target_row_values[col_idx] = self._to_cell_value(new_value)

            end_col = self._col_to_a1(len(headers))
            _retry_sheets_call(
                sheet.update,
                f"A{target_row_idx}:{end_col}{target_row_idx}",
                [target_row_values],
                max_retries=self._max_retries,
                base_delay=self._retry_base_delay,
                rate_limiter=self._rate_limiter,
                value_input_option=value_input_option,
            )
            updated_sheet_record = dict(zip(headers, target_row_values))
            return self._remap_record(updated_sheet_record)
        except (ValueError, LookupError):
            raise
        except Exception as e:
            raise SheetsWriteError(
                f"Failed to update row in sheet: {e}",
                detail=str(e),
                retryable=self._is_retryable_write_error(e),
            ) from e

    def ensure_headers(self) -> None:
        """Ensure first row is SHEET_COLUMNS (camelCase). Idempotent if headers already match."""
        sheet = self._get_worksheet()
        try:
            first_row = _retry_sheets_call(
                sheet.row_values,
                1,
                max_retries=self._max_retries,
                base_delay=self._retry_base_delay,
                rate_limiter=self._rate_limiter,
            )
        except Exception as e:
            logger.error(
                "Failed to read header row (will attempt to write fresh headers): %s: %s",
                type(e).__name__, e,
            )
            first_row = []
        if first_row != SHEET_COLUMNS:
            _retry_sheets_call(
                sheet.update,
                "A1",
                [SHEET_COLUMNS],
                max_retries=self._max_retries,
                base_delay=self._retry_base_delay,
                rate_limiter=self._rate_limiter,
                value_input_option="RAW",
            )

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
        try:
            for i in range(0, len(rows), self.batch_size):
                batch = rows[i : i + self.batch_size]
                _retry_sheets_call(
                    sheet.append_rows,
                    batch,
                    max_retries=self._max_retries,
                    base_delay=self._retry_base_delay,
                    rate_limiter=self._rate_limiter,
                    value_input_option=value_input_option,
                )
                total += len(batch)
        except Exception as e:
            raise SheetsWriteError(
                f"Failed to append rows to sheet (wrote {total}/{len(rows)} so far): {e}",
                detail=str(e),
                retryable=self._is_retryable_write_error(e),
            ) from e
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

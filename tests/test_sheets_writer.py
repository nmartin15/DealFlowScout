"""
Tests for writers/sheets_writer.py – SheetsWriter with fully mocked gspread.

No real Google Sheets traffic; all gspread calls are mocked.
"""
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from pipeline.constants import COLUMN_TO_FIELD, SHEET_COLUMNS
from utils.exceptions import SheetsWriteError
from writers.sheets_writer import SheetsWriter


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_config(**overrides):
    """Build a SheetsWriter config dict with sensible defaults."""
    base = {
        "credentials_path": "/fake/creds.json",
        "spreadsheet_name": "Test Sheet",
        "sheet_name": "Leads",
        "batch_write_size": 2,
    }
    base.update(overrides)
    return base


def _mock_worksheet():
    """Create a mock gspread Worksheet with common methods."""
    ws = MagicMock()
    ws.get_all_records.return_value = []
    ws.row_values.return_value = []
    ws.append_rows.return_value = None
    ws.update.return_value = None
    return ws


# ---------------------------------------------------------------------------
# __init__
# ---------------------------------------------------------------------------


class TestSheetsWriterInit:
    def test_defaults(self):
        writer = SheetsWriter()
        assert writer.credentials_path == "./config/credentials.json"
        assert writer.spreadsheet_name == "Deal Flow Pipeline"
        assert writer.sheet_name == "Outreach Leads"
        assert writer.batch_size == 100

    def test_custom_config(self):
        writer = SheetsWriter(_make_config(batch_write_size=50))
        assert writer.credentials_path == "/fake/creds.json"
        assert writer.spreadsheet_name == "Test Sheet"
        assert writer.sheet_name == "Leads"
        assert writer.batch_size == 50


# ---------------------------------------------------------------------------
# _remap_record (static method – no mocking needed)
# ---------------------------------------------------------------------------


class TestRemapRecord:
    def test_remaps_known_columns(self):
        record = {"CompanyName": "Acme", "Website": "https://acme.com", "Sector": "Fintech"}
        result = SheetsWriter._remap_record(record)
        assert result == {"company_name": "Acme", "website_url": "https://acme.com", "sector": "Fintech"}

    def test_passes_through_unknown_columns(self):
        record = {"CompanyName": "Acme", "CustomCol": "val"}
        result = SheetsWriter._remap_record(record)
        assert result["company_name"] == "Acme"
        assert result["CustomCol"] == "val"

    def test_empty_record(self):
        assert SheetsWriter._remap_record({}) == {}


# ---------------------------------------------------------------------------
# _get_client
# ---------------------------------------------------------------------------


class TestGetClient:
    def test_raises_file_not_found_when_no_credentials(self):
        writer = SheetsWriter(_make_config(credentials_path="/nonexistent/path.json"))
        with pytest.raises(FileNotFoundError, match="Credentials not found"):
            writer._get_client()

    @patch("writers.sheets_writer.gspread.service_account")
    def test_calls_service_account_with_path(self, mock_sa, tmp_path):
        creds_file = tmp_path / "creds.json"
        creds_file.write_text("{}")
        writer = SheetsWriter(_make_config(credentials_path=str(creds_file)))

        client = writer._get_client()

        mock_sa.assert_called_once_with(filename=str(creds_file))
        assert client is mock_sa.return_value

    @patch("writers.sheets_writer.gspread.service_account")
    def test_caches_client(self, mock_sa, tmp_path):
        creds_file = tmp_path / "creds.json"
        creds_file.write_text("{}")
        writer = SheetsWriter(_make_config(credentials_path=str(creds_file)))

        client1 = writer._get_client()
        client2 = writer._get_client()

        mock_sa.assert_called_once()
        assert client1 is client2


# ---------------------------------------------------------------------------
# _get_worksheet
# ---------------------------------------------------------------------------


class TestGetWorksheet:
    @patch("writers.sheets_writer.gspread.service_account")
    def test_opens_correct_spreadsheet_and_worksheet(self, mock_sa, tmp_path):
        creds_file = tmp_path / "creds.json"
        creds_file.write_text("{}")
        mock_client = MagicMock()
        mock_spreadsheet = MagicMock()
        mock_sheet = MagicMock()
        mock_sa.return_value = mock_client
        mock_client.open.return_value = mock_spreadsheet
        mock_spreadsheet.worksheet.return_value = mock_sheet

        writer = SheetsWriter(_make_config(credentials_path=str(creds_file)))
        ws = writer._get_worksheet()

        mock_client.open.assert_called_once_with("Test Sheet")
        mock_spreadsheet.worksheet.assert_called_once_with("Leads")
        assert ws is mock_sheet

    @patch("writers.sheets_writer.gspread.service_account")
    def test_caches_worksheet(self, mock_sa, tmp_path):
        creds_file = tmp_path / "creds.json"
        creds_file.write_text("{}")
        mock_client = MagicMock()
        mock_sa.return_value = mock_client

        writer = SheetsWriter(_make_config(credentials_path=str(creds_file)))
        ws1 = writer._get_worksheet()
        ws2 = writer._get_worksheet()

        mock_client.open.assert_called_once()
        assert ws1 is ws2


# ---------------------------------------------------------------------------
# get_existing_records
# ---------------------------------------------------------------------------


class TestGetExistingRecords:
    def _make_writer_with_sheet(self, mock_sheet):
        writer = SheetsWriter(_make_config())
        writer._sheet = mock_sheet
        writer._client = MagicMock()  # skip credential check
        return writer

    def test_returns_empty_list_for_empty_sheet(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.get_all_records.return_value = []
        writer = self._make_writer_with_sheet(mock_sheet)

        result = writer.get_existing_records()

        assert result == []

    def test_remaps_to_snake_case(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.get_all_records.return_value = [
            {"CompanyName": "Acme", "Website": "https://acme.com", "Sector": "Fintech"},
            {"CompanyName": "Beta", "Website": "https://beta.io", "Sector": "Healthtech"},
        ]
        writer = self._make_writer_with_sheet(mock_sheet)

        result = writer.get_existing_records()

        assert len(result) == 2
        assert result[0]["company_name"] == "Acme"
        assert result[0]["website_url"] == "https://acme.com"
        assert result[1]["company_name"] == "Beta"

    def test_wraps_exception_in_sheets_write_error(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.get_all_records.side_effect = RuntimeError("API timeout")
        writer = self._make_writer_with_sheet(mock_sheet)
        writer._max_retries = 0  # Skip retries in tests

        with pytest.raises(SheetsWriteError, match="Failed to read existing rows") as exc_info:
            writer.get_existing_records()

        # RuntimeError is not a retryable error (only ConnectionError,
        # TimeoutError, and specific APIError codes are retryable)
        assert exc_info.value.is_retryable is False
        assert exc_info.value.__cause__ is not None

    def test_wraps_connection_error(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.get_all_records.side_effect = ConnectionError("refused")
        writer = self._make_writer_with_sheet(mock_sheet)
        writer._max_retries = 0  # Skip retries in tests

        with pytest.raises(SheetsWriteError):
            writer.get_existing_records()


# ---------------------------------------------------------------------------
# ensure_headers
# ---------------------------------------------------------------------------


class TestEnsureHeaders:
    def _make_writer_with_sheet(self, mock_sheet):
        writer = SheetsWriter(_make_config())
        writer._sheet = mock_sheet
        writer._client = MagicMock()
        return writer

    def test_writes_headers_when_empty(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = []
        writer = self._make_writer_with_sheet(mock_sheet)

        writer.ensure_headers()

        mock_sheet.update.assert_called_once_with("A1", [SHEET_COLUMNS], value_input_option="RAW")

    def test_writes_headers_when_different(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = ["Wrong", "Headers"]
        writer = self._make_writer_with_sheet(mock_sheet)

        writer.ensure_headers()

        mock_sheet.update.assert_called_once()

    def test_idempotent_when_headers_match(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = SHEET_COLUMNS
        writer = self._make_writer_with_sheet(mock_sheet)

        writer.ensure_headers()

        mock_sheet.update.assert_not_called()

    def test_handles_exception_reading_row_values(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.side_effect = RuntimeError("API error")
        writer = self._make_writer_with_sheet(mock_sheet)
        writer._max_retries = 0  # Skip retries in tests

        # Should recover and write headers
        writer.ensure_headers()

        mock_sheet.update.assert_called_once()


# ---------------------------------------------------------------------------
# append_companies
# ---------------------------------------------------------------------------


class TestAppendCompanies:
    def _make_writer_with_sheet(self, mock_sheet, batch_size=2):
        writer = SheetsWriter(_make_config(batch_write_size=batch_size))
        writer._sheet = mock_sheet
        writer._client = MagicMock()
        return writer

    def test_returns_zero_for_empty_list(self):
        mock_sheet = _mock_worksheet()
        writer = self._make_writer_with_sheet(mock_sheet)

        assert writer.append_companies([]) == 0
        mock_sheet.append_rows.assert_not_called()

    def test_appends_single_company(self, valid_company):
        mock_sheet = _mock_worksheet()
        writer = self._make_writer_with_sheet(mock_sheet)

        count = writer.append_companies([valid_company])

        assert count == 1
        mock_sheet.append_rows.assert_called_once()

    def test_batches_correctly(self, valid_company):
        mock_sheet = _mock_worksheet()
        writer = self._make_writer_with_sheet(mock_sheet, batch_size=2)

        companies = [valid_company, valid_company, valid_company]
        count = writer.append_companies(companies)

        assert count == 3
        # 2 batches: [2, 1]
        assert mock_sheet.append_rows.call_count == 2
        first_batch = mock_sheet.append_rows.call_args_list[0][0][0]
        second_batch = mock_sheet.append_rows.call_args_list[1][0][0]
        assert len(first_batch) == 2
        assert len(second_batch) == 1

    def test_wraps_append_exception_as_sheets_write_error(self, valid_company):
        mock_sheet = _mock_worksheet()
        mock_sheet.append_rows.side_effect = RuntimeError("append failed")
        writer = self._make_writer_with_sheet(mock_sheet, batch_size=2)
        writer._max_retries = 0  # Skip retries in tests

        with pytest.raises(SheetsWriteError, match="Failed to append rows to sheet") as exc_info:
            writer.append_companies([valid_company])
        assert exc_info.value.is_retryable is False

    def test_marks_connection_error_retryable(self, valid_company):
        mock_sheet = _mock_worksheet()
        mock_sheet.append_rows.side_effect = ConnectionError("network down")
        writer = self._make_writer_with_sheet(mock_sheet, batch_size=2)
        writer._max_retries = 0  # Skip retries in tests

        with pytest.raises(SheetsWriteError) as exc_info:
            writer.append_companies([valid_company])
        assert exc_info.value.is_retryable is True


# ---------------------------------------------------------------------------
# write (top-level method)
# ---------------------------------------------------------------------------


class TestWrite:
    def _make_writer_with_sheet(self, mock_sheet):
        writer = SheetsWriter(_make_config())
        writer._sheet = mock_sheet
        writer._client = MagicMock()
        return writer

    def test_calls_ensure_headers_then_append(self, valid_company):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = SHEET_COLUMNS  # headers already match
        writer = self._make_writer_with_sheet(mock_sheet)

        count = writer.write([valid_company])

        assert count == 1
        mock_sheet.append_rows.assert_called_once()

    def test_skips_ensure_headers_when_flag_false(self, valid_company):
        mock_sheet = _mock_worksheet()
        writer = self._make_writer_with_sheet(mock_sheet)

        count = writer.write([valid_company], ensure_headers=False)

        assert count == 1
        mock_sheet.row_values.assert_not_called()
        mock_sheet.update.assert_not_called()

    def test_returns_zero_for_empty_companies(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = SHEET_COLUMNS
        writer = self._make_writer_with_sheet(mock_sheet)

        count = writer.write([])

        assert count == 0


# ---------------------------------------------------------------------------
# update_company_by_id
# ---------------------------------------------------------------------------


class TestUpdateCompanyById:
    def _make_writer_with_sheet(self, mock_sheet):
        writer = SheetsWriter(_make_config())
        writer._sheet = mock_sheet
        writer._client = MagicMock()
        return writer

    def test_updates_status_by_scraped_id(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = SHEET_COLUMNS
        mock_sheet.get_all_values.return_value = [
            SHEET_COLUMNS,
            ["", "", "", "Acme", "https://acme.com", "", "Fintech", "", "YC", "", "", "", "", "", "", "", "New", "", "2026-02-14", "yc_1"],
        ]
        writer = self._make_writer_with_sheet(mock_sheet)

        updated = writer.update_company_by_id("yc_1", {"status": "Approved"})

        assert updated["id"] == "yc_1"
        assert updated["status"] == "Approved"
        mock_sheet.update.assert_called_once()

    def test_raises_lookup_error_when_id_missing(self):
        mock_sheet = _mock_worksheet()
        mock_sheet.row_values.return_value = SHEET_COLUMNS
        mock_sheet.get_all_values.return_value = [SHEET_COLUMNS]
        writer = self._make_writer_with_sheet(mock_sheet)

        with pytest.raises(LookupError, match="No row found"):
            writer.update_company_by_id("missing", {"status": "New"})

    def test_rejects_unsupported_fields(self):
        mock_sheet = _mock_worksheet()
        writer = self._make_writer_with_sheet(mock_sheet)

        with pytest.raises(ValueError, match="Unsupported update fields"):
            writer.update_company_by_id("yc_1", {"company_name": "New Name"})

"""
Tests for shared modules introduced during refactoring:
  - pipeline.sector_mapping
  - pipeline.date_utils
  - writers.serialization
  - utils.config (schema validation)
"""
from datetime import datetime, timezone

import pytest

from pipeline.sector_mapping import map_keywords_to_sector, SECTOR_KEYWORD_RULES
from pipeline.date_utils import parse_iso8601, days_ago
from writers.serialization import cell_value, company_to_row
from pipeline.constants import SHEET_COLUMNS, INTERNAL_FIELDS
from utils.config import validate_config, ConfigValidationError


# ---------------------------------------------------------------------------
# pipeline.sector_mapping
# ---------------------------------------------------------------------------


class TestMapKeywordsToSector:
    """Tests for the unified sector mapping function."""

    def test_fintech_keywords(self):
        assert map_keywords_to_sector(["fintech"]) == "Fintech"
        assert map_keywords_to_sector(["banking"]) == "Fintech"
        assert map_keywords_to_sector(["payments app"]) == "Fintech"

    def test_healthtech_keywords(self):
        assert map_keywords_to_sector(["healthcare platform"]) == "Healthtech"
        assert map_keywords_to_sector(["medical devices"]) == "Healthtech"
        assert map_keywords_to_sector(["biotech"]) == "Healthtech"

    def test_web3_keywords(self):
        assert map_keywords_to_sector(["crypto", "web3"]) == "Web3"
        assert map_keywords_to_sector(["blockchain"]) == "Web3"

    def test_cleantech_keywords(self):
        assert map_keywords_to_sector(["climate tech"]) == "Cleantech"
        assert map_keywords_to_sector(["solar energy"]) == "Cleantech"
        assert map_keywords_to_sector(["cleantech"]) == "Cleantech"

    def test_space_keywords(self):
        assert map_keywords_to_sector(["space", "rockets"]) == "Space"
        assert map_keywords_to_sector(["aerospace"]) == "Space"

    def test_developer_tools_keywords(self):
        assert map_keywords_to_sector(["developer tools"]) == "Developer Tools"
        assert map_keywords_to_sector(["api management"]) == "Developer Tools"

    def test_b2b_saas_keywords(self):
        assert map_keywords_to_sector(["saas"]) == "B2B SaaS"
        assert map_keywords_to_sector(["b2b saas"]) == "B2B SaaS"
        assert map_keywords_to_sector(["productivity"]) == "B2B SaaS"

    def test_materials_keywords(self):
        assert map_keywords_to_sector(["materials"]) == "Materials"
        assert map_keywords_to_sector(["mining"]) == "Materials"

    def test_pharmaceuticals_keywords(self):
        assert map_keywords_to_sector(["pharmaceuticals"]) == "Pharmaceuticals"

    def test_no_match_returns_other(self):
        assert map_keywords_to_sector(["random"]) == "Other"
        assert map_keywords_to_sector(["gaming"]) == "Other"
        assert map_keywords_to_sector(["fashion"]) == "Other"

    def test_empty_input(self):
        assert map_keywords_to_sector([]) == "Other"
        assert map_keywords_to_sector(["", ""]) == "Other"

    def test_first_match_wins(self):
        # "fintech" appears before "saas" in rules
        assert map_keywords_to_sector(["fintech saas"]) == "Fintech"

    def test_case_insensitive_via_lowered_input(self):
        # Function expects pre-lowered input, but verify behaviour
        assert map_keywords_to_sector(["FINTECH".lower()]) == "Fintech"


# ---------------------------------------------------------------------------
# pipeline.date_utils
# ---------------------------------------------------------------------------


class TestParseIso8601:
    """Tests for the shared date parser."""

    def test_full_datetime_with_z(self):
        dt = parse_iso8601("2026-02-09T14:30:22Z")
        assert dt is not None
        assert dt.year == 2026
        assert dt.month == 2
        assert dt.day == 9
        assert dt.tzinfo is not None

    def test_date_only(self):
        dt = parse_iso8601("2026-02-09")
        assert dt is not None
        assert dt.hour == 0
        assert dt.tzinfo is not None

    def test_datetime_with_offset(self):
        dt = parse_iso8601("2026-02-09T14:30:22+05:00")
        assert dt is not None

    def test_none_returns_none(self):
        assert parse_iso8601(None) is None

    def test_empty_string_returns_none(self):
        assert parse_iso8601("") is None

    def test_invalid_string_returns_none(self):
        assert parse_iso8601("not-a-date") is None

    def test_non_string_returns_none(self):
        assert parse_iso8601(12345) is None


class TestDaysAgo:
    """Tests for the days_ago helper."""

    def test_now_is_zero_days_ago(self):
        now = datetime.now(timezone.utc)
        assert days_ago(now) == 0

    def test_past_date(self):
        past = datetime(2020, 1, 1, tzinfo=timezone.utc)
        result = days_ago(past)
        assert result > 365 * 5  # more than 5 years ago

    def test_naive_datetime_treated_as_utc(self):
        # Should not raise even for naive datetimes
        past = datetime(2020, 1, 1)
        result = days_ago(past)
        assert result > 0

    def test_never_negative(self):
        # Future date should still return 0
        future = datetime(2099, 1, 1, tzinfo=timezone.utc)
        assert days_ago(future) == 0


# ---------------------------------------------------------------------------
# writers.serialization
# ---------------------------------------------------------------------------


class TestCellValue:
    """Tests for cell_value serialization."""

    def test_none_becomes_empty(self):
        assert cell_value(None) == ""

    def test_dict_becomes_json(self):
        result = cell_value({"key": "val"})
        assert '"key"' in result and '"val"' in result

    def test_list_becomes_json(self):
        result = cell_value([1, 2, 3])
        assert "[1, 2, 3]" in result

    def test_string_passthrough(self):
        assert cell_value("hello") == "hello"

    def test_int_passthrough(self):
        assert cell_value(42) == 42


# ---------------------------------------------------------------------------
# utils.config – schema validation
# ---------------------------------------------------------------------------


class TestValidateConfig:
    """Tests for config schema validation at startup."""

    def _minimal_valid_config(self) -> dict:
        """Return the smallest config dict that passes validation."""
        return {
            "sources": {
                "yc": {"enabled": True, "url": "https://example.com"},
                "hackernews": {"enabled": True, "api_url": "https://hn.example.com"},
            },
        }

    def test_valid_minimal_config(self):
        validate_config(self._minimal_valid_config())  # should not raise

    def test_missing_required_section_raises(self):
        with pytest.raises(ConfigValidationError, match="sources"):
            validate_config({})

    def test_wrong_type_raises(self):
        with pytest.raises(ConfigValidationError, match="should be dict"):
            validate_config({"sources": "not-a-dict"})

    def test_non_dict_root_raises(self):
        with pytest.raises(ConfigValidationError, match="mapping"):
            validate_config("not a dict")

    def test_unknown_top_level_key_warns(self, caplog):
        cfg = self._minimal_valid_config()
        cfg["typo_section"] = {}
        import logging
        with caplog.at_level(logging.WARNING):
            validate_config(cfg)
        assert "typo_section" in caplog.text

    def test_unknown_sub_key_warns(self, caplog):
        cfg = self._minimal_valid_config()
        cfg["deduplication"] = {"fuzz_match_enabled": True}  # typo
        import logging
        with caplog.at_level(logging.WARNING):
            validate_config(cfg)
        assert "fuzz_match_enabled" in caplog.text

    def test_unknown_source_sub_key_warns(self, caplog):
        cfg = self._minimal_valid_config()
        cfg["sources"]["yc"]["timout_seconds"] = 10  # typo
        import logging
        with caplog.at_level(logging.WARNING):
            validate_config(cfg)
        assert "timout_seconds" in caplog.text

    def test_full_config_passes(self):
        """A config that resembles the real config.yaml should pass."""
        cfg = {
            "sectors": {"include": ["Fintech"], "exclude": []},
            "stages": {"include": ["Seed"], "exclude": []},
            "recency": {"yc_batches_lookback_months": 24},
            "sources": {
                "yc": {"enabled": True, "url": "https://example.com"},
                "producthunt": {"enabled": True, "api_url": "https://ph.example.com"},
                "hackernews": {"enabled": True, "api_url": "https://hn.example.com"},
            },
            "google_sheets": {"spreadsheet_name": "Test"},
            "deduplication": {"fuzzy_match_enabled": True, "fuzzy_match_threshold": 0.9},
            "validation": {"check_url_reachable": False},
            "logging": {"log_level": "INFO"},
            "alerts": {"enabled": False},
            "performance": {"max_scrape_duration_minutes": 15},
            "backup": {"enabled": True},
        }
        validate_config(cfg)  # should not raise


class TestCompanyToRow:
    """Tests for company_to_row conversion (uses INTERNAL_FIELDS order)."""

    def test_row_length_matches_sheet_columns(self, valid_company):
        row = company_to_row(valid_company)
        assert len(row) == len(SHEET_COLUMNS)
        assert len(row) == len(INTERNAL_FIELDS)

    def test_row_order_matches_internal_fields(self, valid_company):
        row = company_to_row(valid_company)
        for i, field in enumerate(INTERNAL_FIELDS):
            assert row[i] == cell_value(valid_company.get(field))

    def test_missing_keys_become_empty(self):
        row = company_to_row({})  # empty dict
        assert all(v == "" for v in row)

    def test_sheet_columns_are_camelcase(self):
        """All sheet column headers should have no spaces or underscores (GMass-friendly)."""
        for col in SHEET_COLUMNS:
            assert " " not in col, f"Sheet column '{col}' contains a space"
            assert "_" not in col, f"Sheet column '{col}' contains an underscore"

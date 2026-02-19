"""
Tests for load_config(), validate_config(), and validate_environment() in
utils/config.py.  These exercise config loading and startup validation
directly (not via mocks), catching misconfigs — the #1 production incident
cause.

Temporary YAML files and env vars are used so tests are isolated and
don't touch real config.
"""
import os
import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

import utils.config as config_mod
from utils.config import (
    load_config,
    validate_config,
    validate_environment,
    validate_url,
)
from utils.exceptions import ConfigError, ConfigValidationError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_config_cache():
    """Clear the module-level config cache before and after each test."""
    config_mod._config = None
    yield
    config_mod._config = None


@pytest.fixture()
def minimal_valid_config() -> dict:
    """Smallest config that passes validate_config."""
    return {
        "sources": {
            "yc": {"enabled": True, "url": "https://www.ycombinator.com/companies"},
            "producthunt": {"enabled": False},
            "hackernews": {"enabled": False},
        }
    }


@pytest.fixture()
def full_valid_config() -> dict:
    """Config with every section populated (mirrors config/config.yaml structure)."""
    return {
        "sources": {
            "yc": {
                "enabled": True,
                "url": "https://www.ycombinator.com/companies",
                "timeout_seconds": 30,
                "retry_attempts": 3,
            },
            "producthunt": {
                "enabled": True,
                "api_url": "https://api.producthunt.com/v2/api/graphql",
                "api_key_env_var": "PRODUCTHUNT_API_KEY",
            },
            "hackernews": {
                "enabled": True,
                "api_url": "https://hacker-news.firebaseio.com/v0",
            },
        },
        "sectors": {"include": ["Fintech"], "exclude": ["Gaming"]},
        "stages": {"include": ["Seed"], "exclude": []},
        "recency": {"yc_batches_lookback_months": 24},
        "validation": {"check_url_reachable": False},
        "logging": {"log_level": "INFO"},
        "alerts": {"enabled": False},
        "performance": {"max_scrape_duration_minutes": 15},
        "backup": {"enabled": True},
        "deduplication": {"method": "url_primary"},
        "google_sheets": {"spreadsheet_name": "Test"},
    }


def _write_yaml(tmp_path: Path, data: dict, filename: str = "config.yaml") -> Path:
    """Write dict as YAML to a temp file and return its path."""
    p = tmp_path / filename
    p.write_text(yaml.dump(data, default_flow_style=False), encoding="utf-8")
    return p


# ===================================================================
# validate_config()
# ===================================================================


class TestValidateConfig:
    """Direct tests for validate_config — no file I/O needed."""

    def test_valid_minimal_config(self, minimal_valid_config):
        # Should not raise
        validate_config(minimal_valid_config)

    def test_valid_full_config(self, full_valid_config):
        validate_config(full_valid_config)

    def test_non_dict_raises(self):
        with pytest.raises(ConfigValidationError, match="mapping"):
            validate_config("not a dict")

    def test_missing_required_sources_section(self):
        with pytest.raises(ConfigValidationError, match="sources"):
            validate_config({})

    def test_wrong_type_for_sources(self):
        with pytest.raises(ConfigValidationError, match="sources.*dict"):
            validate_config({"sources": "oops"})

    def test_wrong_type_for_optional_section(self):
        with pytest.raises(ConfigValidationError, match="validation.*dict"):
            validate_config({
                "sources": {"yc": {"enabled": False}},
                "validation": "bad",
            })

    def test_unknown_top_level_key_warns(self, minimal_valid_config, caplog):
        minimal_valid_config["typo_section"] = {}
        import logging
        with caplog.at_level(logging.WARNING, logger="utils.config"):
            validate_config(minimal_valid_config)
        assert any("typo_section" in m for m in caplog.messages)

    def test_unknown_source_subkey_warns(self, caplog):
        config = {
            "sources": {
                "hackernews": {
                    "enabled": True,
                    "api_url": "https://hn.api",
                    "typo_key": 42,
                },
            },
        }
        import logging
        with caplog.at_level(logging.WARNING, logger="utils.config"):
            validate_config(config)
        assert any("typo_key" in m for m in caplog.messages)

    # --- URL validation (Item #5) ---

    def test_invalid_url_scheme_raises(self):
        config = {
            "sources": {
                "yc": {"enabled": True, "url": "htps://example.com"},
            },
        }
        with pytest.raises(ConfigValidationError, match="http://.*https://"):
            validate_config(config)

    def test_ftp_url_raises(self):
        config = {
            "sources": {
                "hackernews": {
                    "enabled": True,
                    "api_url": "ftp://files.example.com",
                },
            },
        }
        with pytest.raises(ConfigValidationError, match="http://.*https://"):
            validate_config(config)

    def test_empty_url_string_raises(self):
        config = {
            "sources": {
                "producthunt": {"enabled": True, "api_url": ""},
            },
        }
        with pytest.raises(ConfigValidationError, match="non-empty"):
            validate_config(config)

    def test_non_string_url_raises(self):
        config = {
            "sources": {
                "yc": {"enabled": True, "url": 12345},
            },
        }
        with pytest.raises(ConfigValidationError, match="non-empty string"):
            validate_config(config)

    def test_valid_http_url_accepted(self):
        config = {
            "sources": {
                "yc": {"enabled": True, "url": "http://localhost:8080/api"},
            },
        }
        validate_config(config)  # should not raise

    def test_valid_https_url_accepted(self, minimal_valid_config):
        # The minimal config already uses https — just verify no error
        validate_config(minimal_valid_config)

    def test_whitespace_only_url_raises(self):
        config = {
            "sources": {
                "hackernews": {"enabled": True, "api_url": "   "},
            },
        }
        with pytest.raises(ConfigValidationError):
            validate_config(config)

    def test_url_not_present_is_fine(self):
        """If url/api_url key is absent, no validation error (scrapers fall back to defaults)."""
        config = {
            "sources": {
                "hackernews": {"enabled": True},
                "yc": {"enabled": False},
            },
        }
        validate_config(config)  # should not raise

    def test_url_missing_hostname_raises(self):
        """http:// alone (no hostname) should fail."""
        config = {
            "sources": {
                "yc": {"enabled": True, "url": "http://"},
            },
        }
        with pytest.raises(ConfigValidationError, match="hostname"):
            validate_config(config)

    def test_url_with_path_only_raises(self):
        """A path without scheme/hostname must be rejected."""
        config = {
            "sources": {
                "yc": {"enabled": True, "url": "/just/a/path"},
            },
        }
        with pytest.raises(ConfigValidationError, match="http://.*https://"):
            validate_config(config)

    def test_url_with_invalid_hostname_raises(self):
        """A URL with gibberish hostname is caught."""
        config = {
            "sources": {
                "hackernews": {
                    "enabled": True,
                    "api_url": "https://-invalid-.com/v0",
                },
            },
        }
        with pytest.raises(ConfigValidationError, match="invalid hostname"):
            validate_config(config)

    def test_url_with_port_accepted(self):
        config = {
            "sources": {
                "yc": {"enabled": True, "url": "https://example.com:443/companies"},
            },
        }
        validate_config(config)  # should not raise

    def test_url_ip_address_accepted(self):
        config = {
            "sources": {
                "yc": {"enabled": True, "url": "http://192.168.1.1:3000/api"},
            },
        }
        validate_config(config)  # should not raise


# ===================================================================
# validate_url() — unit tests for the URL validator itself
# ===================================================================


class TestValidateUrl:
    """Direct tests for the validate_url helper."""

    @pytest.mark.parametrize("url", [
        "https://www.ycombinator.com/companies",
        "https://api.producthunt.com/v2/api/graphql",
        "https://hacker-news.firebaseio.com/v0",
        "http://localhost:8080",
        "http://localhost",
        "https://example.com",
        "https://example.com:443/path?q=1",
        "http://192.168.1.1:3000/api",
        "http://10.0.0.1",
        "https://sub.domain.example.co.uk/path",
    ])
    def test_valid_urls(self, url):
        ok, reason = validate_url(url)
        assert ok, f"Expected valid but got: {reason}"

    @pytest.mark.parametrize("url,expected_reason_fragment", [
        ("ftp://files.example.com", "http://"),
        ("htps://example.com", "http://"),
        ("file:///etc/passwd", "http://"),
        ("javascript:alert(1)", "http://"),
        ("", "non-empty"),
        ("   ", "non-empty"),
        ("http://", "hostname"),
        ("https://", "hostname"),
        ("not_a_url", "http://"),
        ("://missing-scheme.com", "http://"),
        ("https://-invalid-.com", "invalid hostname"),
    ])
    def test_invalid_urls(self, url, expected_reason_fragment):
        ok, reason = validate_url(url)
        assert not ok, f"Expected invalid for {url!r}"
        assert expected_reason_fragment in reason, (
            f"Expected {expected_reason_fragment!r} in reason {reason!r}"
        )

    def test_non_string_types(self):
        ok, reason = validate_url(12345)
        assert not ok
        assert "non-empty" in reason

        ok, reason = validate_url(None)
        assert not ok
        assert "non-empty" in reason

        ok, reason = validate_url(["https://example.com"])
        assert not ok
        assert "non-empty" in reason

    def test_leading_trailing_whitespace_stripped(self):
        ok, _ = validate_url("  https://example.com  ")
        assert ok


# ===================================================================
# load_config()
# ===================================================================


class TestLoadConfig:
    """Test load_config with real temp YAML files."""

    def test_loads_valid_yaml(self, tmp_path, minimal_valid_config):
        cfg_path = _write_yaml(tmp_path, minimal_valid_config)
        result = load_config(config_path=str(cfg_path), env_path=str(tmp_path / ".env"))

        assert result["sources"]["yc"]["enabled"] is True

    def test_file_not_found_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="Config file not found"):
            load_config(
                config_path=str(tmp_path / "nonexistent.yaml"),
                env_path=str(tmp_path / ".env"),
            )

    def test_invalid_config_raises_validation_error(self, tmp_path):
        bad_config = {"not_sources": True}
        cfg_path = _write_yaml(tmp_path, bad_config)

        with pytest.raises(ConfigValidationError):
            load_config(config_path=str(cfg_path), env_path=str(tmp_path / ".env"))

    def test_empty_yaml_raises_validation_error(self, tmp_path):
        """An empty YAML file results in {} which is missing the required 'sources' section."""
        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("", encoding="utf-8")

        with pytest.raises(ConfigValidationError, match="sources"):
            load_config(config_path=str(cfg_path), env_path=str(tmp_path / ".env"))

    def test_caching_returns_same_object(self, tmp_path, minimal_valid_config):
        cfg_path = _write_yaml(tmp_path, minimal_valid_config)
        env_path = str(tmp_path / ".env")

        first = load_config(config_path=str(cfg_path), env_path=env_path)
        second = load_config()  # cached, ignores args

        assert first is second

    def test_dotenv_file_loads_env_vars(self, tmp_path, minimal_valid_config):
        cfg_path = _write_yaml(tmp_path, minimal_valid_config)
        env_file = tmp_path / ".env"
        env_file.write_text("DEALFLOW_TEST_VAR=hello_from_dotenv\n", encoding="utf-8")

        load_config(config_path=str(cfg_path), env_path=str(env_file))

        assert os.getenv("DEALFLOW_TEST_VAR") == "hello_from_dotenv"

        # Cleanup
        os.environ.pop("DEALFLOW_TEST_VAR", None)

    def test_missing_dotenv_is_fine(self, tmp_path, minimal_valid_config):
        """If .env doesn't exist, load_config still succeeds."""
        cfg_path = _write_yaml(tmp_path, minimal_valid_config)
        result = load_config(
            config_path=str(cfg_path),
            env_path=str(tmp_path / "does_not_exist.env"),
        )
        assert "sources" in result

    def test_bad_url_in_yaml_raises_on_load(self, tmp_path):
        """A typo like htps:// is caught during load_config via validate_config."""
        bad = {
            "sources": {
                "yc": {"enabled": True, "url": "htps://yc.com"},
            },
        }
        cfg_path = _write_yaml(tmp_path, bad)

        with pytest.raises(ConfigValidationError, match="http://.*https://"):
            load_config(config_path=str(cfg_path), env_path=str(tmp_path / ".env"))

    def test_yaml_null_document_raises_validation_error(self, tmp_path):
        """A YAML file containing only 'null' → _config set to {} → missing sources."""
        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("null\n", encoding="utf-8")

        with pytest.raises(ConfigValidationError, match="sources"):
            load_config(config_path=str(cfg_path), env_path=str(tmp_path / ".env"))

    def test_override_env_replaces_existing_var(self, tmp_path, minimal_valid_config):
        """With override_env=True, .env values replace pre-existing env vars."""
        cfg_path = _write_yaml(tmp_path, minimal_valid_config)
        env_file = tmp_path / ".env"
        env_file.write_text(
            "DEALFLOW_OVERRIDE_TEST=from_dotenv\n", encoding="utf-8"
        )

        # Set the var first so we can verify override
        os.environ["DEALFLOW_OVERRIDE_TEST"] = "original"
        try:
            load_config(
                config_path=str(cfg_path),
                env_path=str(env_file),
                override_env=True,
            )
            assert os.getenv("DEALFLOW_OVERRIDE_TEST") == "from_dotenv"
        finally:
            os.environ.pop("DEALFLOW_OVERRIDE_TEST", None)

    def test_yaml_with_only_comments_raises_validation_error(self, tmp_path):
        """A YAML file with only comments → parsed as None → missing sources."""
        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text("# This is just a comment\n# Nothing else\n", encoding="utf-8")

        with pytest.raises(ConfigValidationError, match="sources"):
            load_config(config_path=str(cfg_path), env_path=str(tmp_path / ".env"))


# ===================================================================
# validate_environment()
# ===================================================================


class TestValidateEnvironment:
    """Test validate_environment with controlled env vars."""

    def test_passes_when_all_vars_present(self):
        config = {
            "sources": {
                "producthunt": {"enabled": True, "api_key_env_var": "PH_KEY"},
            },
            "alerts": {
                "enabled": True,
                "smtp_user_env_var": "SMTP_U",
                "smtp_pass_env_var": "SMTP_P",
            },
        }
        env = {"PH_KEY": "token", "SMTP_U": "user", "SMTP_P": "pass"}
        with patch.dict(os.environ, env, clear=False):
            validate_environment(config)  # should not raise

    def test_missing_ph_api_key_raises(self):
        config = {
            "sources": {
                "producthunt": {"enabled": True, "api_key_env_var": "PH_KEY_MISSING"},
            },
        }
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PH_KEY_MISSING", None)
            os.environ.pop("PRODUCTHUNT_CLIENT_ID", None)
            os.environ.pop("PRODUCTHUNT_CLIENT_SECRET", None)
            with pytest.raises(ConfigError, match="Product Hunt"):
                validate_environment(config)

    def test_disabled_ph_skips_api_key_check(self):
        config = {
            "sources": {
                "producthunt": {"enabled": False},
            },
        }
        # Should not raise even without the env var
        validate_environment(config)

    def test_missing_smtp_user_raises(self):
        config = {
            "alerts": {
                "enabled": True,
                "smtp_user_env_var": "SMTP_USER_TEST",
                "smtp_pass_env_var": "SMTP_PASS_TEST",
            },
        }
        with patch.dict(os.environ, {"SMTP_PASS_TEST": "p"}, clear=False):
            os.environ.pop("SMTP_USER_TEST", None)
            with pytest.raises(ConfigError, match="SMTP_USER_TEST"):
                validate_environment(config)

    def test_missing_smtp_pass_raises(self):
        config = {
            "alerts": {
                "enabled": True,
                "smtp_user_env_var": "SMTP_USER_TEST",
                "smtp_pass_env_var": "SMTP_PASS_TEST",
            },
        }
        with patch.dict(os.environ, {"SMTP_USER_TEST": "u"}, clear=False):
            os.environ.pop("SMTP_PASS_TEST", None)
            with pytest.raises(ConfigError, match="SMTP_PASS_TEST"):
                validate_environment(config)

    def test_disabled_alerts_skips_smtp_check(self):
        config = {
            "sources": {"producthunt": {"enabled": False}},
            "alerts": {"enabled": False},
        }
        validate_environment(config)  # should not raise

    def test_multiple_missing_vars_all_listed(self):
        """When both PH key and SMTP creds are missing, error lists all."""
        config = {
            "sources": {
                "producthunt": {"enabled": True, "api_key_env_var": "MISSING_PH"},
            },
            "alerts": {
                "enabled": True,
                "smtp_user_env_var": "MISSING_SMTP_U",
                "smtp_pass_env_var": "MISSING_SMTP_P",
            },
        }
        for v in ("MISSING_PH", "MISSING_SMTP_U", "MISSING_SMTP_P",
                   "PRODUCTHUNT_CLIENT_ID", "PRODUCTHUNT_CLIENT_SECRET"):
            os.environ.pop(v, None)

        with pytest.raises(ConfigError) as exc_info:
            validate_environment(config)

        msg = str(exc_info.value)
        assert "Product Hunt" in msg or "PRODUCTHUNT" in msg
        assert "MISSING_SMTP_U" in msg
        assert "MISSING_SMTP_P" in msg

    def test_default_env_var_names_used_when_not_overridden(self):
        """Without api_key_env_var overrides, defaults to PRODUCTHUNT_API_KEY / SMTP_USER / SMTP_PASS."""
        config = {
            "sources": {"producthunt": {"enabled": True}},
            "alerts": {"enabled": True},
        }
        for v in ("PRODUCTHUNT_API_KEY", "PRODUCTHUNT_CLIENT_ID",
                   "PRODUCTHUNT_CLIENT_SECRET", "SMTP_USER", "SMTP_PASS"):
            os.environ.pop(v, None)

        with pytest.raises(ConfigError) as exc_info:
            validate_environment(config)

        msg = str(exc_info.value)
        assert "PRODUCTHUNT_API_KEY" in msg
        assert "SMTP_USER" in msg
        assert "SMTP_PASS" in msg

    def test_empty_config_still_requires_ph_key(self):
        """Empty config defaults PH to enabled, so PRODUCTHUNT_API_KEY is required."""
        for v in ("PRODUCTHUNT_API_KEY", "PRODUCTHUNT_CLIENT_ID", "PRODUCTHUNT_CLIENT_SECRET"):
            os.environ.pop(v, None)
        with pytest.raises(ConfigError, match="Product Hunt"):
            validate_environment({})

    def test_all_disabled_passes(self):
        """With PH disabled and alerts disabled, no env vars are required."""
        config = {
            "sources": {"producthunt": {"enabled": False}},
            "alerts": {"enabled": False},
        }
        validate_environment(config)

    def test_empty_sources_still_requires_ph_key(self):
        """Sources section present but empty → PH defaults to enabled → key required."""
        for v in ("PRODUCTHUNT_API_KEY", "PRODUCTHUNT_CLIENT_ID", "PRODUCTHUNT_CLIENT_SECRET"):
            os.environ.pop(v, None)
        config = {"sources": {}}
        with pytest.raises(ConfigError, match="Product Hunt"):
            validate_environment(config)

    def test_error_message_includes_env_example_hint(self):
        """Error message should reference config/.env.example for guidance."""
        for v in ("PRODUCTHUNT_API_KEY", "PRODUCTHUNT_CLIENT_ID", "PRODUCTHUNT_CLIENT_SECRET"):
            os.environ.pop(v, None)
        with pytest.raises(ConfigError) as exc_info:
            validate_environment({})

        assert ".env.example" in str(exc_info.value)

    def test_error_detail_contains_all_missing_vars_joined(self):
        """The .detail attribute should contain semicolon-joined list of missing vars."""
        config = {
            "sources": {"producthunt": {"enabled": True, "api_key_env_var": "MISS_A"}},
            "alerts": {
                "enabled": True,
                "smtp_user_env_var": "MISS_B",
                "smtp_pass_env_var": "MISS_C",
            },
        }
        for v in ("MISS_A", "MISS_B", "MISS_C",
                   "PRODUCTHUNT_CLIENT_ID", "PRODUCTHUNT_CLIENT_SECRET"):
            os.environ.pop(v, None)

        with pytest.raises(ConfigError) as exc_info:
            validate_environment(config)

        detail = exc_info.value.detail
        assert "Product Hunt" in detail or "PRODUCTHUNT" in detail
        assert "MISS_B" in detail
        assert "MISS_C" in detail
        assert ";" in detail  # semicolon-joined

    def test_sources_none_still_requires_ph_key(self):
        """sources set to None → defaults to {} → PH defaults enabled."""
        for v in ("PRODUCTHUNT_API_KEY", "PRODUCTHUNT_CLIENT_ID", "PRODUCTHUNT_CLIENT_SECRET"):
            os.environ.pop(v, None)
        config = {"sources": None}
        with pytest.raises(ConfigError, match="Product Hunt"):
            validate_environment(config)

    def test_alerts_none_skips_smtp_check(self):
        """alerts set to None → defaults to {} → enabled defaults False → no check."""
        config = {
            "sources": {"producthunt": {"enabled": False}},
            "alerts": None,
        }
        validate_environment(config)  # should not raise

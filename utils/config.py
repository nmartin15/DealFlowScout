"""
Load config.yaml and .env. All settings come from config.yaml;
secrets are referenced by env var name and resolved from .env.

Config is validated against a lightweight schema on first load so typos
and structural problems are caught immediately at startup.
"""
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import yaml
from dotenv import load_dotenv

# Default paths relative to current working directory (project root)
DEFAULT_CONFIG_PATH = "config/config.yaml"
DEFAULT_ENV_PATH = "config/.env"

_config: Optional[dict] = None

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config schema
# ---------------------------------------------------------------------------
# Each key maps to a dict with:
#   "type"     – expected Python type(s)
#   "required" – whether the section must be present
#   "keys"     – (optional) recognised sub-keys; unknown sub-keys trigger a
#                warning so typos like ``fuzz_match_enabled`` are caught
# ---------------------------------------------------------------------------

_SECTION_SCHEMA: Dict[str, Dict[str, Any]] = {
    "sectors": {
        "type": dict,
        "required": False,
        "keys": {"include", "exclude"},
    },
    "stages": {
        "type": dict,
        "required": False,
        "keys": {"include", "exclude"},
    },
    "recency": {
        "type": dict,
        "required": False,
        "keys": {
            "yc_batches_lookback_months",
            "producthunt_days_lookback",
            "hackernews_days_lookback",
        },
    },
    "sources": {
        "type": dict,
        "required": True,
        "keys": {"yc", "producthunt", "hackernews"},
    },
    "google_sheets": {
        "type": dict,
        "required": False,
        "keys": {
            "credentials_path",
            "spreadsheet_id",
            "spreadsheet_name",
            "sheet_name",
            "batch_write_size",
            "append_only",
            "max_requests_per_minute",
        },
    },
    "deduplication": {
        "type": dict,
        "required": False,
        "keys": {
            "method",
            "fuzzy_match_enabled",
            "fuzzy_match_threshold",
        },
    },
    "validation": {
        "type": dict,
        "required": False,
        "keys": {
            "check_url_reachable",
            "url_timeout_seconds",
            "url_max_workers",
            "strict_required_fields",
            "max_description_length",
            "min_company_name_length",
        },
    },
    "logging": {
        "type": dict,
        "required": False,
        "keys": {
            "log_dir",
            "log_level",
            "rotation",
            "retention_days",
            "max_log_size_mb",
            "format",
            "date_format",
        },
    },
    "alerts": {
        "type": dict,
        "required": False,
        "keys": {
            "enabled",
            "email_to",
            "email_from",
            "email_to_env_var",
            "email_from_env_var",
            "smtp_host",
            "smtp_port",
            "smtp_use_tls",
            "smtp_user_env_var",
            "smtp_pass_env_var",
            "alert_on_critical",
            "alert_on_warnings_threshold",
            "daily_summary",
        },
    },
    "performance": {
        "type": dict,
        "required": False,
        "keys": {
            "max_scrape_duration_minutes",
            "max_failure_rate",
            "failure_rate_window_days",
        },
    },
    "backup": {
        "type": dict,
        "required": False,
        "keys": {
            "enabled",
            "backup_dir",
            "retention_days",
        },
    },
    "enrichment": {
        "type": dict,
        "required": False,
        "keys": {
            "enabled",
            "provider",
            "api_key_env_var",
            "per_run_limit",
            "min_score",
            "accepted_verification_statuses",
            "require_last_name",
            "allow_domain_search_fallback",
            "timeout_seconds",
            "max_retries",
            "daily_limit",
            "budget_file",
        },
    },
}

# Sub-keys recognised inside each source block
_SOURCE_KEYS: Dict[str, Set[str]] = {
    "yc": {
        "enabled", "url", "timeout_seconds", "retry_attempts",
        "retry_backoff_factor", "filters", "fetch_company_websites",
        "delay_between_requests_seconds", "max_company_pages",
        "max_requests_per_run",
    },
    "producthunt": {
        "enabled", "api_url", "api_key_env_var", "timeout_seconds",
        "retry_attempts", "retry_backoff_factor", "filters",
        "max_requests_per_run", "delay_between_requests_seconds",
        "max_pages", "page_size", "default_stage",
    },
    "hackernews": {
        "enabled", "api_url", "timeout_seconds", "retry_attempts",
        "retry_backoff_factor", "filters",
        "max_requests_per_run", "delay_between_requests_seconds",
        "max_stories_per_run", "default_stage",
    },
}


# Re-export from utils.exceptions so existing ``from utils.config import
# ConfigValidationError`` keeps working throughout the codebase.
from utils.exceptions import ConfigValidationError  # noqa: F811,E402


# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------

# Matches a valid-looking hostname: labels separated by dots, optional port.
# Covers FQDNs (api.example.com), localhost, and IP addresses.
_HOSTNAME_RE = re.compile(
    r"^"
    r"(?:"
    r"(?:(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)\.)*"  # sub-labels
    r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)"          # TLD / last label
    r"|"
    r"(?:\d{1,3}\.){3}\d{1,3}"                                      # IPv4
    r")"
    r"(?::\d{1,5})?"                                                 # optional port
    r"$"
)


def validate_url(url: str) -> Tuple[bool, str]:
    """
    Validate that *url* is a well-formed HTTP(S) URL.

    Returns ``(True, "")`` on success, or ``(False, reason)`` describing
    why validation failed.

    Checks performed:

    1. Value is a non-empty string.
    2. Scheme is ``http`` or ``https``.
    3. A hostname (netloc) is present and syntactically valid.
    4. No fragment-only or scheme-only URLs slip through.
    """
    if not isinstance(url, str) or not url.strip():
        return False, "must be a non-empty string"

    url = url.strip()

    parsed = urlparse(url)

    # 1. Scheme check
    if parsed.scheme not in ("http", "https"):
        return False, f"must start with http:// or https:// (got {url!r})"

    # 2. Netloc / hostname check
    netloc = parsed.hostname or ""
    if not netloc:
        return False, f"missing hostname (got {url!r})"

    # 3. Hostname syntax check (catches gibberish like "http://://path")
    # Include port in the check string when present
    netloc_with_port = parsed.netloc or ""
    if not _HOSTNAME_RE.match(netloc_with_port):
        return False, f"invalid hostname in URL (got {url!r})"

    return True, ""


def validate_config(config: dict) -> None:
    """
    Validate *config* against the known schema.

    - **Errors** (raise ``ConfigValidationError``): missing required sections,
      wrong types.
    - **Warnings** (logged): unknown/potentially-misspelled keys.
    """
    if not isinstance(config, dict):
        raise ConfigValidationError(["Config root must be a YAML mapping (dict)"])

    errors: List[str] = []
    warnings: List[str] = []

    known_top_keys = set(_SECTION_SCHEMA.keys())
    unknown_top = set(config.keys()) - known_top_keys
    if unknown_top:
        warnings.append(
            f"Unknown top-level config key(s): {sorted(unknown_top)}. "
            "Possible typo?"
        )

    for section, schema in _SECTION_SCHEMA.items():
        value = config.get(section)
        if value is None:
            if schema["required"]:
                errors.append(f"Required config section '{section}' is missing")
            continue

        expected_type = schema["type"]
        if not isinstance(value, expected_type):
            errors.append(
                f"Config section '{section}' should be {expected_type.__name__}, "
                f"got {type(value).__name__}"
            )
            continue

        # Check for unknown sub-keys
        allowed_keys: Optional[Set[str]] = schema.get("keys")
        if allowed_keys is not None and isinstance(value, dict):
            unknown = set(value.keys()) - allowed_keys
            if unknown:
                warnings.append(
                    f"Unknown key(s) in '{section}': {sorted(unknown)}. "
                    "Possible typo?"
                )

    # Deeper check for individual source blocks
    sources = config.get("sources")
    if isinstance(sources, dict):
        for src_name, allowed in _SOURCE_KEYS.items():
            src_block = sources.get(src_name)
            if isinstance(src_block, dict):
                unknown = set(src_block.keys()) - allowed
                if unknown:
                    warnings.append(
                        f"Unknown key(s) in sources.{src_name}: {sorted(unknown)}. "
                        "Possible typo?"
                    )

                # Validate url / api_url values are well-formed http(s) URLs
                for url_key in ("url", "api_url"):
                    url_val = src_block.get(url_key)
                    if url_val is not None:
                        ok, reason = validate_url(url_val)
                        if not ok:
                            errors.append(
                                f"sources.{src_name}.{url_key}: {reason}"
                            )

    # Emit warnings
    for w in warnings:
        logger.warning("Config warning: %s", w)

    if errors:
        raise ConfigValidationError(errors, warnings)


# ---------------------------------------------------------------------------
# Environment validation
# ---------------------------------------------------------------------------


def validate_environment(config: dict) -> None:
    """
    Fail fast at startup if required environment variables are missing.

    Checks are conditional on which features are enabled in config so the
    error message tells the operator exactly what to fix:

    - Product Hunt enabled  → ``PRODUCTHUNT_API_KEY`` (or whatever
      ``api_key_env_var`` is set to) must be present.
    - Alerts enabled        → ``SMTP_USER`` and ``SMTP_PASS`` (or their
      ``smtp_*_env_var`` overrides) must be present.

    Raises ``ConfigError`` with a human-readable multi-line message listing
    every missing variable and how to fix it.
    """
    missing: List[str] = []

    # -- Product Hunt (required when PH scraper is enabled) ------------------
    # Accept either PRODUCTHUNT_API_KEY (developer token) or PRODUCTHUNT_CLIENT_ID + PRODUCTHUNT_CLIENT_SECRET
    sources = config.get("sources") or {}
    ph = sources.get("producthunt") or {}
    if ph.get("enabled", True):
        has_key = bool((os.getenv(ph.get("api_key_env_var") or "PRODUCTHUNT_API_KEY") or "").strip())
        has_client = bool((os.getenv("PRODUCTHUNT_CLIENT_ID") or "").strip()) and bool(
            (os.getenv("PRODUCTHUNT_CLIENT_SECRET") or "").strip()
        )
        if not has_key and not has_client:
            missing.append(
                "Product Hunt: set PRODUCTHUNT_API_KEY (developer token) OR "
                "PRODUCTHUNT_CLIENT_ID + PRODUCTHUNT_CLIENT_SECRET (API Key + Secret from dashboard) in config/.env"
            )

    # -- SMTP credentials (required when alerts are enabled) -----------------
    alerts = config.get("alerts") or {}
    if alerts.get("enabled", False):
        smtp_user_var = alerts.get("smtp_user_env_var") or "SMTP_USER"
        smtp_pass_var = alerts.get("smtp_pass_env_var") or "SMTP_PASS"
        if not os.getenv(smtp_user_var):
            missing.append(
                f"{smtp_user_var}  (SMTP username — required when alerts are "
                f"enabled; set it in config/.env or disable alerts with "
                f"alerts.enabled: false)"
            )
        if not os.getenv(smtp_pass_var):
            missing.append(
                f"{smtp_pass_var}  (SMTP password — required when alerts are "
                f"enabled; set it in config/.env or disable alerts with "
                f"alerts.enabled: false)"
            )

    # -- Enrichment credentials (required when enrichment is enabled) ---------
    enrichment = config.get("enrichment") or {}
    if enrichment.get("enabled", False):
        provider = (enrichment.get("provider") or "hunter").strip().lower()
        if provider == "hunter":
            env_var = enrichment.get("api_key_env_var") or "HUNTER_API_KEY"
            if not (os.getenv(env_var) or "").strip():
                missing.append(
                    f"{env_var}  (required when enrichment.enabled=true and provider=hunter)"
                )

    if missing:
        from utils.exceptions import ConfigError
        bullet_list = "\n".join(f"  • {m}" for m in missing)
        raise ConfigError(
            f"Missing required environment variables — aborting before run.\n"
            f"{bullet_list}\n\n"
            f"See config/.env.example for reference.",
            detail="; ".join(missing),
        )


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------


def load_config(
    config_path: Optional[str] = None,
    env_path: Optional[str] = None,
    override_env: bool = False,
) -> dict:
    """
    Load configuration from YAML and .env. Cached after first call.

    Args:
        config_path: Path to config.yaml (default: config/config.yaml).
        env_path: Path to .env file (default: config/.env). Optional; missing file is OK.
        override_env: If True, .env values override existing env vars (default False).

    Returns:
        Full config dict (nested). Use config['sources']['yc']['url'] etc.

    Raises:
        FileNotFoundError: Config file does not exist.
        ConfigValidationError: Config fails schema validation.
    """
    global _config
    if _config is not None:
        return _config

    config_path = config_path or DEFAULT_CONFIG_PATH
    env_path = env_path or DEFAULT_ENV_PATH

    config_file = Path(config_path)
    if not config_file.is_file():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    # Load .env from same dir as config (e.g. config/.env) so it's found regardless of cwd
    env_file = config_file.parent / Path(env_path).name
    if not env_file.is_file():
        env_file = Path(env_path)  # fallback: relative to cwd
    if env_file.is_file():
        load_dotenv(env_file, override=override_env)

    with open(config_file, "r", encoding="utf-8") as f:
        _config = yaml.safe_load(f)

    if _config is None:
        _config = {}

    validate_config(_config)

    return _config


def get_config() -> dict:
    """Return cached config. Call load_config() first (e.g. in main.py)."""
    if _config is None:
        return load_config()
    return _config


def get_env_for_key(env_var_name: str) -> Optional[str]:
    """
    Resolve an env var name to its value (e.g. config says api_key_env_var: 'PRODUCTHUNT_API_KEY').
    """
    return os.getenv(env_var_name)


def get_source_config(source_name: str) -> dict:
    """Get config for a data source (yc, producthunt, hackernews)."""
    config = get_config()
    sources = config.get("sources") or {}
    return sources.get(source_name) or {}

"""
Shared pytest fixtures for the DealFlow Scout test suite.

Provides reusable company dicts, config dicts, and scraper configs so tests
don't duplicate the same boilerplate data.
"""
import os
from datetime import datetime, timezone, timedelta

import pytest
from typing import Any, Dict


# ---------------------------------------------------------------------------
# Environment variable isolation
# ---------------------------------------------------------------------------
# load_config() calls load_dotenv() which injects vars from config/.env into
# os.environ permanently.  Without isolation, credentials leak across tests
# and cause spurious failures in TestValidateEnvironment and friends.
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _isolate_env():
    """Snapshot os.environ before each test and restore it afterward.

    This prevents load_dotenv() side-effects (or any direct os.environ
    mutations) from leaking between tests.
    """
    snapshot = os.environ.copy()
    yield
    # Restore: remove any keys that were added, revert any that were changed
    os.environ.clear()
    os.environ.update(snapshot)


@pytest.fixture(autouse=True)
def _reset_config_cache():
    """Reset the cached config singleton between tests so load_config()
    doesn't return stale state from a prior test."""
    import utils.config as config_mod
    original = config_mod._config
    yield
    config_mod._config = original


# ---------------------------------------------------------------------------
# Company fixtures
# ---------------------------------------------------------------------------

def _recent_date(days_back: int = 1) -> str:
    """Return an ISO date string for N days ago (UTC). Keeps test fixtures fresh."""
    return (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%d")


def _recent_datetime(days_back: int = 1) -> str:
    """Return an ISO datetime string for N days ago (UTC)."""
    return (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%dT00:00:00Z")


@pytest.fixture()
def valid_company() -> Dict[str, Any]:
    """A fully populated company dict that passes all validation (GMass-ready schema)."""
    return {
        "id": "yc_20260209_acme",
        "scraped_date": _recent_datetime(1),
        "source": "YC",
        "company_name": "Acme",
        "website_url": "https://acme.com",
        "description": "Fintech for SMBs",
        "sector": "Fintech",
        "stage": "Seed",
        "status": "New",
        "batch": "W24",
        "location": "San Francisco",
        "email_address": "",
        "first_name": "Jane",
        "last_name": "",
        "founder_names": "jane",
        "team_size": "5",
        "launch_date": _recent_date(2),
        "upvotes": "",
        "comments": "",
        "notes": "",
    }


@pytest.fixture()
def raw_hn_company() -> Dict[str, Any]:
    """Raw HackerNews-style company (pre-normalisation). Still uses social_signals dict."""
    return {
        "source": "HackerNews",
        "company_name": "TestCo",
        "website_url": "https://testco.com",
        "description": "Show HN: TestCo - Dev tools",
        "sector": "Developer Tools",
        "stage": "Pre-seed",
        "founder_names": "hnuser",
        "launch_date": _recent_date(2),
        "social_signals": {"score": 50, "comments": 5},
    }


@pytest.fixture()
def raw_ph_company() -> Dict[str, Any]:
    """Raw ProductHunt-style company (pre-normalisation)."""
    return {
        "source": "ProductHunt",
        "company_name": "HealthAI",
        "website_url": "https://healthai.io",
        "description": "AI health assistant",
        "sector": "Healthtech",
        "stage": "Pre-seed",
        "launch_date": _recent_date(1),
        "founder_names": "alice",
    }


@pytest.fixture()
def minimal_company() -> Dict[str, Any]:
    """Minimal raw company that still passes normalisation (has name + URL)."""
    return {
        "source": "YC",
        "company_name": "A",
        "website_url": "https://a.com",
        "description": "d",
        "sector": "Fintech",
    }


# ---------------------------------------------------------------------------
# Config fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def validation_config_no_network() -> Dict[str, Any]:
    """Validation config that disables URL reachability checks."""
    return {"validation": {"check_url_reachable": False}}


@pytest.fixture()
def pipeline_config() -> Dict[str, Any]:
    """Full pipeline config: broad sector/stage include, no URL check, 36-month YC lookback."""
    return {
        "validation": {"check_url_reachable": False, "strict_required_fields": True},
        "sectors": {
            "include": ["Fintech", "Healthtech", "Developer Tools", "B2B SaaS", "Other"],
            "exclude": ["Gaming"],
        },
        "stages": {
            "include": ["Pre-seed", "Seed", "Series A", "Unknown"],
            "exclude": [],
        },
        "recency": {
            "yc_batches_lookback_months": 36,
            "producthunt_days_lookback": 7,
            "hackernews_days_lookback": 7,
        },
        "deduplication": {"fuzzy_match_enabled": False, "merge_sources": True},
    }


# ---------------------------------------------------------------------------
# Scraper config fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def hn_scraper_config() -> Dict[str, Any]:
    """Config for instantiating HackerNewsScraper in tests."""
    return {
        "api_url": "https://hacker-news.firebaseio.com/v0",
        "timeout_seconds": 5,
        "retry_attempts": 1,
        "filters": {"keywords": ["Show HN", "Launch HN"], "min_score": 10},
    }


@pytest.fixture()
def ph_scraper_config() -> Dict[str, Any]:
    """Config for instantiating ProductHuntScraper in tests."""
    return {
        "api_url": "https://api.producthunt.com/v2/api/graphql",
        "api_key_env_var": "PRODUCTHUNT_API_KEY",
        "filters": {"min_upvotes": 50},
        "days_lookback": 7,
    }


@pytest.fixture()
def yc_scraper_config() -> Dict[str, Any]:
    """Config for instantiating YCScraper in tests."""
    return {
        "url": "https://www.ycombinator.com/companies",
        "recency": {"yc_batches_lookback_months": 36},
    }


# ---------------------------------------------------------------------------
# HN raw API item fixture
# ---------------------------------------------------------------------------

@pytest.fixture()
def hn_raw_item() -> Dict[str, Any]:
    """A raw HackerNews API item dict (story)."""
    recent_ts = int((datetime.now(timezone.utc) - timedelta(days=1)).timestamp())
    return {
        "id": 1,
        "type": "story",
        "title": "Show HN: Acme - Fintech for SMBs",
        "url": "https://acme.com",
        "by": "jane",
        "score": 50,
        "descendants": 5,
        "time": recent_ts,
    }


# ---------------------------------------------------------------------------
# PH raw GraphQL node fixture
# ---------------------------------------------------------------------------

@pytest.fixture()
def ph_raw_node() -> Dict[str, Any]:
    """A raw ProductHunt GraphQL post node."""
    return {
        "id": "ph1",
        "name": "HealthAI",
        "tagline": "AI health assistant",
        "website": "https://healthai.io",
        "votesCount": 100,
        "commentsCount": 12,
        "createdAt": _recent_datetime(1),
        "makers": [{"name": "Alice"}],
        "topics": {"nodes": [{"name": "Health & Fitness", "slug": "health-fitness"}]},
    }


# ---------------------------------------------------------------------------
# Alerts config helper (also used directly, not only as fixture)
# ---------------------------------------------------------------------------

def make_alerts_config(enabled: bool = True) -> Dict[str, Any]:
    """Build an alerts config dict. Callable helper and fixture."""
    return {
        "enabled": enabled,
        "email_to": "to@example.com",
        "email_from": "from@example.com",
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "smtp_use_tls": True,
        "smtp_user_env_var": "SMTP_USER",
        "smtp_pass_env_var": "SMTP_PASS",
    }


@pytest.fixture()
def alerts_config() -> Dict[str, Any]:
    return make_alerts_config(enabled=True)

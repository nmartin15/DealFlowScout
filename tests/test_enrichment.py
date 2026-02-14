import logging
from unittest.mock import patch

from pipeline.enrichment import enrich_emails


def test_enrich_disabled_noop():
    companies = [
        {"company_name": "Acme", "website_url": "https://acme.com", "first_name": "Jane", "last_name": "Doe", "email_address": ""}
    ]
    stats = enrich_emails(companies, {"enrichment": {"enabled": False}})
    assert stats.attempted == 0
    assert stats.enriched == 0
    assert companies[0]["email_address"] == ""


@patch("pipeline.enrichment.get_env_for_key", return_value="hunter-key")
@patch("pipeline.enrichment.HunterEnricher.email_finder")
def test_enrich_hunter_finder_success(mock_finder, _mock_env):
    mock_finder.return_value = {
        "data": {
            "email": "jane@acme.com",
            "score": 92,
            "verification": {"status": "valid"},
        }
    }
    companies = [
        {"company_name": "Acme", "website_url": "https://acme.com", "first_name": "Jane", "last_name": "Doe", "email_address": ""}
    ]
    cfg = {
        "enrichment": {
            "enabled": True,
            "provider": "hunter",
            "api_key_env_var": "HUNTER_API_KEY",
            "per_run_limit": 10,
            "min_score": 70,
            "accepted_verification_statuses": ["valid", "accept_all"],
            "require_last_name": True,
        }
    }
    stats = enrich_emails(companies, cfg)
    assert stats.attempted == 1
    assert stats.enriched == 1
    assert companies[0]["email_address"] == "jane@acme.com"


@patch("pipeline.enrichment.get_env_for_key", return_value="hunter-key")
def test_enrich_skips_without_last_name_when_required(_mock_env):
    companies = [
        {"company_name": "Acme", "website_url": "https://acme.com", "first_name": "Jane", "last_name": "", "email_address": ""}
    ]
    cfg = {
        "enrichment": {
            "enabled": True,
            "provider": "hunter",
            "require_last_name": True,
        }
    }
    stats = enrich_emails(companies, cfg)
    assert stats.attempted == 0
    assert stats.skipped_no_name == 1
    assert companies[0]["email_address"] == ""


@patch("pipeline.enrichment.get_env_for_key", return_value="hunter-key")
@patch("pipeline.enrichment.HunterEnricher.email_finder", side_effect=RuntimeError("hunter timeout"))
def test_enrich_logs_company_context_on_error(_mock_finder, _mock_env, caplog):
    companies = [
        {
            "company_name": "Acme",
            "website_url": "https://acme.com",
            "first_name": "Jane",
            "last_name": "Doe",
            "source": "YC",
            "email_address": "",
        }
    ]
    cfg = {
        "enrichment": {
            "enabled": True,
            "provider": "hunter",
            "api_key_env_var": "HUNTER_API_KEY",
            "require_last_name": True,
        }
    }
    with caplog.at_level(logging.WARNING):
        stats = enrich_emails(companies, cfg)
    assert stats.errors == 1
    assert "company='Acme'" in caplog.text
    assert "domain='acme.com'" in caplog.text
    assert "error_type=RuntimeError" in caplog.text


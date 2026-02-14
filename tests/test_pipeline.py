"""
Tests for pipeline: normalizer, validator, filters, deduplicator.
Use mock data; no network.
"""
from unittest.mock import patch

from pipeline.deduplicator import deduplicate
from pipeline.filters import apply_filters, get_batch_age_months
from pipeline.normalizer import (
    generate_id,
    normalize,
    normalize_batch,
    normalize_company_name,
    normalize_url,
    split_founder_name,
    flatten_social_signals,
)
from pipeline.validator import (
    validate_batch,
    validate_company,
    validate_required_fields,
    validate_sector,
    validate_url_format,
    validate_iso8601,
)


# ---- Normalizer ----


def test_generate_id():
    id_ = generate_id("YC", "Acme Corp")
    assert id_.startswith("yc_")
    assert "acmecorp" in id_
    assert len(id_.split("_")) >= 3


def test_normalize_url():
    assert normalize_url("https://Acme.com/") == "https://acme.com"
    assert normalize_url("http://www.foo.com") == "http://foo.com"
    assert normalize_url("foo.com") == "https://foo.com"
    assert normalize_url("https://foo.com/path?q=1") == "https://foo.com/path?q=1"
    assert normalize_url("") == ""
    assert normalize_url(None) == ""


def test_normalize_company_name():
    assert normalize_company_name("  acme corp  ") == "Acme Corp"
    assert normalize_company_name("") == ""
    assert normalize_company_name(None) == ""


def test_normalize_fills_required_and_slug(minimal_company):
    raw = {**minimal_company, "company_name": "Acme Corp", "description": "Fintech for SMBs"}
    out = normalize(raw)
    assert out["id"].startswith("yc_")
    assert out["scraped_date"]
    assert out["company_name"] == "Acme Corp"
    assert out["website_url"] == "https://a.com"
    assert out["description"] == "Fintech for SMBs"
    assert out["sector"] == "Fintech"
    assert out["status"] == "New"
    assert out["notes"] == ""
    assert out["email_address"] == ""
    assert out["first_name"] == ""
    assert out["last_name"] == ""


def test_normalize_truncates_description(minimal_company):
    out = normalize({**minimal_company, "description": "x" * 600})
    assert len(out["description"]) == 500


def test_normalize_sector_other_if_not_allowed(minimal_company):
    out = normalize({**minimal_company, "sector": "Random Sector"})
    assert out["sector"] == "Other"


def test_normalize_splits_founder_names(minimal_company):
    raw = {**minimal_company, "founder_names": "Alice Chen, Bob Smith"}
    out = normalize(raw)
    assert out["first_name"] == "Alice"
    assert out["last_name"] == "Chen"
    assert out["founder_names"] == "Alice Chen, Bob Smith"


def test_normalize_single_name_founder(minimal_company):
    raw = {**minimal_company, "founder_names": "hnuser"}
    out = normalize(raw)
    assert out["first_name"] == "hnuser"
    assert out["last_name"] == ""


def test_normalize_redacted_founders_are_removed_with_company_fallback(minimal_company):
    raw = {**minimal_company, "company_name": "Matchable", "founder_names": "[REDACTED], [REDACTED]"}
    out = normalize(raw)
    assert out["founder_names"] == ""
    assert out["first_name"] == "Matchable"
    assert out["last_name"] == ""


def test_normalize_flattens_social_signals(minimal_company):
    raw = {**minimal_company, "social_signals": {"upvotes": 342, "comments": 28}}
    out = normalize(raw)
    assert out["upvotes"] == 342
    assert out["comments"] == 28


def test_normalize_flattens_hn_social_signals(minimal_company):
    raw = {**minimal_company, "social_signals": {"score": 50, "comments": 5}}
    out = normalize(raw)
    assert out["upvotes"] == 50
    assert out["comments"] == 5


def test_normalize_no_social_signals(minimal_company):
    out = normalize(minimal_company)
    assert out["upvotes"] == ""
    assert out["comments"] == ""


# ---- split_founder_name / flatten_social_signals unit tests ----


def test_split_founder_name():
    assert split_founder_name("Alice Chen, Bob Smith") == ("Alice", "Chen")
    assert split_founder_name("jane") == ("jane", "")
    assert split_founder_name(None) == ("", "")
    assert split_founder_name("") == ("", "")
    assert split_founder_name("  ") == ("", "")
    assert split_founder_name("John Jacob Jingleheimer") == ("John", "Jacob Jingleheimer")


def test_flatten_social_signals():
    assert flatten_social_signals({"upvotes": 100, "comments": 10}) == (100, 10)
    assert flatten_social_signals({"score": 50, "comments": 5}) == (50, 5)
    assert flatten_social_signals(None) == ("", "")
    assert flatten_social_signals("not a dict") == ("", "")


def test_normalize_batch_skips_empty_name_or_url():
    companies = [
        {"company_name": "A", "website_url": "https://a.com", "description": "d", "source": "YC"},
        {"company_name": "", "website_url": "https://b.com", "description": "d", "source": "YC"},
        {"company_name": "C", "website_url": "", "description": "d", "source": "YC"},
    ]
    result = normalize_batch(companies)
    assert len(result) == 1
    assert result[0]["company_name"] == "A"


# ---- Validator ----


def test_validate_required_fields(valid_company):
    assert validate_required_fields(valid_company) is True
    assert validate_required_fields({}) is False
    assert validate_required_fields({**valid_company, "company_name": ""}) is False


def test_validate_sector():
    assert validate_sector("Fintech") is True
    assert validate_sector("Other") is True
    assert validate_sector("Invalid") is False


def test_validate_iso8601():
    assert validate_iso8601("2026-02-09T14:30:22Z") is True
    assert validate_iso8601("2026-02-09") is True
    assert validate_iso8601(None) is True
    assert validate_iso8601("not-a-date") is False


def test_validate_company_no_network(valid_company, validation_config_no_network):
    """Validate without hitting URL (check_url_reachable=False)."""
    valid_company["website_url"] = "https://acme.example.invalid"
    valid, errors = validate_company(valid_company, validation_config_no_network)
    assert valid is True
    assert errors == []


def test_validate_company_missing_required(validation_config_no_network):
    company = {"company_name": "Acme", "website_url": "https://acme.com"}
    valid, errors = validate_company(company, validation_config_no_network)
    assert valid is False
    assert "required" in " ".join(errors).lower()


def test_validate_batch_valid_and_invalid(valid_company, validation_config_no_network):
    invalid_co = {"company_name": "Bad"}
    valid_list, invalid_list = validate_batch([valid_company, invalid_co], validation_config_no_network)
    assert len(valid_list) == 1
    assert len(invalid_list) == 1
    assert invalid_list[0][1]  # has error messages


def test_validate_url_format():
    assert validate_url_format("https://example.com") is True
    assert validate_url_format("http://example.com") is True
    assert validate_url_format("ftp://example.com") is False
    assert validate_url_format("") is False
    assert validate_url_format(None) is False


@patch("pipeline.validator._check_url_reachable")
def test_validate_batch_concurrent_url_checks(mock_reachable, valid_company, validation_config_no_network):
    """When check_url_reachable is True, URL checks run concurrently."""
    mock_reachable.return_value = True
    config = {"validation": {"check_url_reachable": True, "url_max_workers": 4}}
    ok_list, bad_list = validate_batch([valid_company], config)
    assert len(ok_list) == 1
    mock_reachable.assert_called_once()


@patch("pipeline.validator._check_url_reachable")
def test_validate_batch_unreachable_url_flagged(mock_reachable, valid_company):
    """Unreachable URLs are reported even when other validations pass."""
    mock_reachable.return_value = False
    config = {"validation": {"check_url_reachable": True, "url_max_workers": 2}}
    ok_list, bad_list = validate_batch([valid_company], config)
    assert len(ok_list) == 0
    assert len(bad_list) == 1
    assert "unreachable" in bad_list[0][1][0]


@patch("pipeline.validator._check_url_reachable")
def test_validate_batch_skips_url_check_when_disabled(mock_reachable, valid_company):
    """URL reachability is skipped entirely when disabled."""
    config = {"validation": {"check_url_reachable": False}}
    ok_list, bad_list = validate_batch([valid_company], config)
    assert len(ok_list) == 1
    mock_reachable.assert_not_called()


@patch("pipeline.validator._check_url_reachable")
def test_validate_batch_skips_url_check_for_already_invalid(mock_reachable):
    """Companies that fail non-URL validation don't waste a URL check."""
    bad_company = {"company_name": "X"}  # missing required fields
    config = {"validation": {"check_url_reachable": True}}
    ok_list, bad_list = validate_batch([bad_company], config)
    assert len(bad_list) == 1
    mock_reachable.assert_not_called()


# ---- Filters ----


def test_get_batch_age_months():
    # W24 = Jan 2024; as of Feb 2026 that's ~25 months
    assert get_batch_age_months("W24") >= 20
    assert get_batch_age_months("W26") <= 15  # more recent
    assert get_batch_age_months("") == 999
    assert get_batch_age_months("X99") == 999


def test_apply_filters_sector(pipeline_config):
    config = {**pipeline_config, "sectors": {"include": ["Fintech", "Healthtech"], "exclude": ["Gaming"]}}
    companies = [
        {"source": "YC", "sector": "Fintech", "stage": "Seed", "batch": "W24"},
        {"source": "YC", "sector": "Gaming", "stage": "Seed", "batch": "W24"},
        {"source": "YC", "sector": "Healthtech", "stage": "Pre-seed", "batch": "W24"},
    ]
    result = apply_filters(companies, config)
    assert len(result) == 2
    sectors = [c["sector"] for c in result]
    assert "Fintech" in sectors and "Healthtech" in sectors
    assert "Gaming" not in sectors


def test_apply_filters_stage(pipeline_config):
    config = {
        **pipeline_config,
        "sectors": {"include": ["Fintech"], "exclude": []},
        "stages": {"include": ["Seed"], "exclude": ["Series B"]},
    }
    companies = [
        {"source": "YC", "sector": "Fintech", "stage": "Seed", "batch": "W24"},
        {"source": "YC", "sector": "Fintech", "stage": "Series B", "batch": "W24"},
    ]
    result = apply_filters(companies, config)
    assert len(result) == 1
    assert result[0]["stage"] == "Seed"


def test_apply_filters_recency_yc(pipeline_config):
    config = {
        **pipeline_config,
        "sectors": {"include": ["Fintech"], "exclude": []},
        "stages": {"include": ["Seed", "Unknown"], "exclude": []},
        "recency": {**pipeline_config["recency"], "yc_batches_lookback_months": 12},
    }
    # W26 is recent; W20 is old
    companies = [
        {"source": "YC", "sector": "Fintech", "stage": "Seed", "batch": "W26"},
        {"source": "YC", "sector": "Fintech", "stage": "Seed", "batch": "W20"},
    ]
    result = apply_filters(companies, config)
    assert len(result) == 1
    assert result[0]["batch"] == "W26"


def test_apply_filters_empty_config_returns_all():
    companies = [{"source": "YC", "sector": "Fintech", "stage": "Seed", "batch": "W24"}]
    assert len(apply_filters(companies, None)) == 1
    assert len(apply_filters(companies, {})) == 1


# ---- Deduplicator ----


def test_deduplicate_by_url():
    existing = [{"website_url": "https://acme.com", "company_name": "Acme"}]
    new = [
        {"website_url": "https://acme.com", "company_name": "Acme Corp"},
        {"website_url": "https://newco.com", "company_name": "NewCo"},
    ]
    result = deduplicate(new, existing, {})
    assert len(result) == 1
    assert result[0]["website_url"] == "https://newco.com"


def test_deduplicate_empty_existing():
    new = [{"website_url": "https://foo.com", "company_name": "Foo"}]
    result = deduplicate(new, [], {})
    assert len(result) == 1


def test_deduplicate_producthunt_by_name_when_urls_change():
    existing = [{
        "source": "ProductHunt",
        "website_url": "https://producthunt.com",
        "company_name": "Happycapy",
    }]
    new = [{
        "source": "ProductHunt",
        "website_url": "https://producthunt.com/r/xyz123?utm=api",
        "company_name": "Happycapy",
    }]
    result = deduplicate(new, existing, {})
    assert len(result) == 0

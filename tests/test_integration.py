"""
Integration test: full pipeline from raw companies to deduplicated list ready for write.
No real HTTP or Google Sheets; uses mock data and in-memory existing rows.
"""
from pipeline.normalizer import normalize_batch
from pipeline.validator import validate_batch
from pipeline.filters import apply_filters
from pipeline.deduplicator import deduplicate


def test_full_pipeline_normalize_validate_filter_dedupe(
    raw_hn_company, raw_ph_company, pipeline_config,
):
    """Raw companies -> normalize -> validate -> filter -> deduplicate -> list ready to write."""
    # Third entry is a deliberate duplicate of the HN company
    duplicate_hn = {**raw_hn_company, "description": "Duplicate of TestCo", "stage": "Seed"}
    raw = [raw_hn_company, raw_ph_company, duplicate_hn]

    normalized = normalize_batch(raw, max_description_length=500)
    assert len(normalized) == 3
    assert all(n.get("id") and n.get("scraped_date") and n.get("status") == "New" for n in normalized)

    valid, invalid = validate_batch(normalized, pipeline_config)
    assert len(valid) == 3
    assert len(invalid) == 0

    filtered = apply_filters(valid, pipeline_config)
    assert len(filtered) == 3

    existing = [{"website_url": "https://existing.com", "company_name": "ExistingCo"}]
    unique = deduplicate(filtered, existing, pipeline_config)
    # One duplicate (TestCo) removed by URL
    assert len(unique) == 2
    urls = {c["website_url"] for c in unique}
    assert "https://testco.com" in urls
    assert "https://healthai.io" in urls
    assert "https://existing.com" not in urls


def test_full_pipeline_filters_out_sector(pipeline_config):
    """Companies in excluded sector or not in include list are filtered out."""
    raw = [
        {"source": "YC", "company_name": "Fin", "website_url": "https://fin.com", "description": "d", "sector": "Fintech", "stage": "Seed", "batch": "W24"},
        {"source": "YC", "company_name": "Gaming", "website_url": "https://gaming.com", "description": "d", "sector": "Gaming", "stage": "Seed", "batch": "W24"},
    ]
    config = {
        **pipeline_config,
        "sectors": {"include": ["Fintech"], "exclude": ["Gaming"]},
        "stages": {"include": ["Seed", "Unknown"], "exclude": []},
    }
    normalized = normalize_batch(raw)
    valid, _ = validate_batch(normalized, config)
    filtered = apply_filters(valid, config)
    assert len(filtered) == 1
    assert filtered[0]["company_name"] == "Fin"

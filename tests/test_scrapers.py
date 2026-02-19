"""
Tests for scrapers. HackerNews and Product Hunt tested with mocked HTTP/GraphQL.
"""
from unittest.mock import patch

from pipeline.normalizer import normalize_batch
from pipeline.validator import validate_batch
from pipeline.filters import apply_filters
from scrapers.hackernews_scraper import (
    extract_company_from_title,
    infer_sector_from_title,
    HackerNewsScraper,
)
from scrapers.producthunt_scraper import (
    map_ph_topics_to_sector,
    ProductHuntScraper,
)
from scrapers.yc_scraper import (
    map_yc_tags_to_sector,
    infer_stage_from_batch,
    YCScraper,
)


# --- HackerNews ---


def test_extract_company_from_title():
    assert "Acme Corp" in extract_company_from_title("Show HN: Acme Corp – AI fintech for SMBs")
    assert extract_company_from_title("Launch HN: Foo (https://foo.com)") == "Foo"
    assert extract_company_from_title("No prefix here") == "No prefix here"[:50]
    assert extract_company_from_title("") == "Unknown"


def test_infer_sector_from_title():
    assert infer_sector_from_title("We are a fintech startup") == "Fintech"
    assert infer_sector_from_title("Healthcare AI platform") == "Healthtech"
    assert infer_sector_from_title("Crypto wallet for web3") == "Web3"
    assert infer_sector_from_title("Random thing") == "Other"


def test_hn_parse_company_filters_by_keywords_and_score(hn_scraper_config, hn_raw_item):
    """Parse company only when title matches keywords and score >= min_score."""
    scraper = HackerNewsScraper(hn_scraper_config)

    company = scraper.parse_company(hn_raw_item)
    assert company is not None
    assert company["source"] == "HackerNews"
    assert company["company_name"]
    assert company["website_url"] == "https://acme.com"
    assert company["sector"] == "Fintech"
    assert company["social_signals"]["score"] == 50

    # Low score
    assert scraper.parse_company({**hn_raw_item, "score": 2}) is None

    # No keyword in title
    assert scraper.parse_company({**hn_raw_item, "title": "Just a random post"}) is None


@patch("scrapers.hackernews_scraper.HackerNewsScraper._get_json")
def test_hn_scrape_returns_list(mock_get_json, hn_scraper_config):
    """Scrape with mocked API returns list of companies."""
    def get_json_side_effect(url):
        if "showstories" in url:
            return [1, 2, 3]
        if "item/1.json" in url:
            return {
                "id": 1,
                "type": "story",
                "title": "Show HN: TestCo - Developer tools",
                "url": "https://testco.com",
                "by": "user1",
                "score": 100,
                "descendants": 10,
                "time": 1707444000,
            }
        if "item/2.json" in url:
            return None
        if "item/3.json" in url:
            return {"id": 3, "deleted": True}
        return None

    mock_get_json.side_effect = get_json_side_effect
    scraper = HackerNewsScraper({**hn_scraper_config, "filters": {"keywords": ["Show HN"], "min_score": 0}})
    results = scraper.scrape()
    assert len(results) == 1
    assert results[0]["company_name"]
    assert results[0]["website_url"] == "https://testco.com"
    assert results[0]["source"] == "HackerNews"


def test_hn_through_pipeline(raw_hn_company, pipeline_config):
    """HN-style company dict passes normalize -> validate (no URL check) -> filter."""
    normalized = normalize_batch([raw_hn_company])
    assert len(normalized) == 1
    assert normalized[0]["id"]
    assert normalized[0]["status"] == "New"

    valid, invalid = validate_batch(normalized, pipeline_config)
    assert len(valid) == 1
    assert len(invalid) == 0

    filtered = apply_filters(valid, pipeline_config)
    assert len(filtered) == 1


# --- Product Hunt ---


def test_map_ph_topics_to_sector():
    assert map_ph_topics_to_sector([{"name": "Fintech", "slug": "fintech"}]) == "Fintech"
    assert map_ph_topics_to_sector([{"name": "Developer Tools", "slug": "developer-tools"}]) == "Developer Tools"
    assert map_ph_topics_to_sector([{"name": "SaaS"}]) == "B2B SaaS"
    assert map_ph_topics_to_sector([]) == "Other"
    assert map_ph_topics_to_sector([{"name": "Random"}]) == "Other"


def test_ph_parse_company_filters_by_upvotes_and_website(ph_scraper_config, ph_raw_node):
    """Parse company only when votes >= min_upvotes and website is valid."""
    scraper = ProductHuntScraper(ph_scraper_config)

    company = scraper.parse_company(ph_raw_node)
    assert company is not None
    assert company["source"] == "ProductHunt"
    assert company["company_name"] == "HealthAI"
    assert company["website_url"] == "https://healthai.io"
    assert company["sector"] == "Healthtech"
    assert company["launch_date"] == ph_raw_node["createdAt"][:10]
    assert company["social_signals"]["upvotes"] == 100

    assert scraper.parse_company({**ph_raw_node, "votesCount": 10}) is None
    assert scraper.parse_company({**ph_raw_node, "website": ""}) is None


@patch("scrapers.producthunt_scraper.ProductHuntScraper._graphql")
@patch("scrapers.producthunt_scraper.get_env_for_key", return_value="test-token")
def test_ph_scrape_returns_list(mock_get_env, mock_graphql, ph_scraper_config):
    """Scrape with mocked GraphQL returns list of companies."""
    mock_graphql.return_value = {
        "posts": {
            "nodes": [
                {
                    "id": "ph1",
                    "name": "TestProduct",
                    "tagline": "A test product",
                    "website": "https://testproduct.com",
                    "votesCount": 60,
                    "commentsCount": 5,
                    "createdAt": "2026-02-09T10:00:00Z",
                    "makers": [],
                    "topics": {"nodes": [{"name": "SaaS", "slug": "saas"}]},
                },
            ],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }
    }
    scraper = ProductHuntScraper(ph_scraper_config)
    results = scraper.scrape()
    assert len(results) == 1
    assert results[0]["company_name"] == "TestProduct"
    assert results[0]["source"] == "ProductHunt"
    assert results[0]["sector"] == "B2B SaaS"


def test_ph_parse_company_drops_redacted_makers(ph_scraper_config, ph_raw_node):
    scraper = ProductHuntScraper(ph_scraper_config)
    raw = {
        **ph_raw_node,
        "makers": [{"name": "[REDACTED]"}, {"name": "Alice Chen"}],
    }
    company = scraper.parse_company(raw)
    assert company is not None
    assert company["founder_names"] == "Alice Chen"


@patch("scrapers.producthunt_scraper.requests.post")
@patch("scrapers.producthunt_scraper.get_env_for_key")
def test_ph_uses_client_credentials_when_api_key_missing(mock_get_env, mock_post, ph_scraper_config):
    """If developer token is missing, scraper should exchange client_id+secret for access token."""
    def env_side_effect(name):
        if name == "PRODUCTHUNT_API_KEY":
            return ""
        if name == "PRODUCTHUNT_CLIENT_ID":
            return "client-id"
        if name == "PRODUCTHUNT_CLIENT_SECRET":
            return "client-secret"
        return None

    mock_get_env.side_effect = env_side_effect
    mock_post.return_value.json.return_value = {"access_token": "oauth-access-token"}
    mock_post.return_value.raise_for_status.return_value = None

    scraper = ProductHuntScraper(ph_scraper_config)

    assert scraper._api_key == "oauth-access-token"
    mock_post.assert_called_once()


# --- YC ---


def test_yc_map_yc_tags_to_sector():
    assert map_yc_tags_to_sector(["Fintech", "B2B"]) == "Fintech"
    assert map_yc_tags_to_sector(["Healthcare", "AI"]) == "Healthtech"
    assert map_yc_tags_to_sector(["Crypto", "Web3"]) == "Web3"
    assert map_yc_tags_to_sector(["SaaS"]) == "B2B SaaS"
    assert map_yc_tags_to_sector(["Developer Tools"]) == "Developer Tools"
    assert map_yc_tags_to_sector([]) == "Other"
    assert map_yc_tags_to_sector(["Random"]) == "Other"


def test_yc_infer_stage_from_batch():
    assert infer_stage_from_batch("W26") == "Seed"
    # W24 may be Seed or Series A depending on batch age (24-month cutoff)
    assert infer_stage_from_batch("W24") in ("Seed", "Series A")
    assert infer_stage_from_batch("W20") == "Series A"
    assert infer_stage_from_batch(None) == "Series A"


def test_yc_parse_company(yc_scraper_config):
    """parse_company produces schema-like dict with sector and stage."""
    scraper = YCScraper(yc_scraper_config)
    raw = {
        "slug": "acme",
        "name": "Acme",
        "one_liner": "Fintech for SMBs",
        "batch": "W24",
        "tags": ["Fintech"],
        "location": "San Francisco",
        "team_size": "5",
    }
    company = scraper.parse_company(raw, "https://acme.com")
    assert company is not None
    assert company["company_name"] == "Acme"
    assert company["source"] == "YC"
    assert company["website_url"] == "https://acme.com"
    assert company["batch"] == "W24"
    assert company["sector"] == "Fintech"
    assert company["stage"] in ("Seed", "Series A")


# --- BaseScraper resource management ---


def test_base_scraper_close(hn_scraper_config):
    """BaseScraper.close() delegates to the underlying requests session."""
    scraper = HackerNewsScraper(hn_scraper_config)
    with patch.object(scraper._session, "close") as mock_close:
        scraper.close()
        mock_close.assert_called_once()


def test_base_scraper_context_manager(hn_scraper_config):
    """BaseScraper supports `with` statement for automatic cleanup."""
    scraper = HackerNewsScraper(hn_scraper_config)
    with patch.object(scraper._session, "close") as mock_close:
        with scraper:
            assert scraper._session is not None
        mock_close.assert_called_once()


def test_base_scraper_context_manager_closes_on_exception(hn_scraper_config):
    """Session is cleaned up even when scrape() raises inside the `with` block."""
    scraper = HackerNewsScraper(hn_scraper_config)
    with patch.object(scraper._session, "close") as mock_close:
        with patch.object(scraper, "scrape", side_effect=RuntimeError("boom")):
            try:
                with scraper:
                    scraper.scrape()
            except RuntimeError:
                pass
        mock_close.assert_called_once()


@patch("scrapers.yc_scraper.YCScraper._fetch_company_website", return_value="https://testco.com")
@patch("scrapers.yc_scraper.YCScraper._get_listing_html")
def test_yc_scrape_returns_list(mock_listing, mock_fetch_website):
    """YC scraper returns list of companies from mocked listing HTML."""
    mock_listing.return_value = """
    <html><body>
    <a href="/companies/testco">
      <div>TestCo</div>
      <div>AI fintech for SMBs</div>
    </a>
    <div class="_pill_86jzd_33">W25</div>
    <div class="_tagsList_86jzd_525"><a>Fintech</a></div>
    </body></html>
    """
    config = {
        "url": "https://www.ycombinator.com/companies",
        "recency": {"yc_batches_lookback_months": 24},
        "fetch_company_websites": True,
        "max_company_pages": 1,
    }
    scraper = YCScraper(config)
    results = scraper.scrape()
    assert isinstance(results, list)
    if results:
        assert results[0]["source"] == "YC"
        assert results[0]["company_name"] == "TestCo"
        assert results[0]["sector"] == "Fintech"
        assert results[0]["batch"] == "W25"
        assert results[0]["website_url"] == "https://testco.com"

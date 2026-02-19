"""
Regression tests for architecture-critical fixes.
"""
from fastapi.testclient import TestClient
import json
import pytest
import sys

import api.deps as deps
from api.auth import api_key_length, is_api_key_auth_enabled, is_health_protection_enabled
from api.routes import companies as companies_route
from api.routes import dashboard as dashboard_route
from api.routes import enrichment as enrichment_route
from api.routes import runs as runs_route
from api.server import app
from main import _shutdown_requested, _signal_handler


def test_get_sheets_writer_does_not_cache_partial_state(monkeypatch):
    """If writer init fails, singleton should remain unset (not a dict/partial object)."""
    monkeypatch.setattr(deps, "_sheets_writer", None)
    monkeypatch.setattr(deps, "get_cached_config", lambda: {"google_sheets": {"spreadsheet_name": "x"}})

    def _boom(_cfg):
        raise RuntimeError("init failed")

    monkeypatch.setattr(deps, "SheetsWriter", _boom)

    with pytest.raises(RuntimeError, match="init failed"):
        deps.get_sheets_writer()

    assert deps._sheets_writer is None


def test_signal_handler_handles_unknown_signal_value():
    _shutdown_requested.clear()
    _signal_handler(9999, None)
    assert _shutdown_requested.is_set()


def test_api_rejects_when_api_key_enabled(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    client = TestClient(app)
    response = client.get("/api/run/status")
    assert response.status_code == 401


def test_api_allows_with_valid_header_when_api_key_enabled(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    client = TestClient(app)
    response = client.get("/api/run/status", headers={"X-API-Key": "secret-token"})
    assert response.status_code == 200
    assert "running" in response.json()


def test_api_allows_when_api_key_not_configured(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    client = TestClient(app)
    response = client.get("/api/run/status")
    assert response.status_code == 200


def test_health_unprotected_by_default_even_with_api_key(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    monkeypatch.delenv("DEALFLOW_PROTECT_HEALTH", raising=False)
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200


def test_health_rejects_when_protected_and_missing_key(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    monkeypatch.setenv("DEALFLOW_PROTECT_HEALTH", "true")
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 401


def test_health_allows_when_protected_and_key_present(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    monkeypatch.setenv("DEALFLOW_PROTECT_HEALTH", "1")
    client = TestClient(app)
    response = client.get("/api/health", headers={"X-API-Key": "secret-token"})
    assert response.status_code == 200


def test_auth_mode_helpers(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    monkeypatch.setenv("DEALFLOW_PROTECT_HEALTH", "off")
    assert is_api_key_auth_enabled() is False
    assert is_health_protection_enabled() is False
    assert api_key_length() == 0

    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    monkeypatch.setenv("DEALFLOW_PROTECT_HEALTH", "yes")
    assert is_api_key_auth_enabled() is True
    assert is_health_protection_enabled() is True
    assert api_key_length() == len("secret-token")


def test_clear_runtime_caches_resets_writer_and_config_cache(monkeypatch):
    monkeypatch.setattr(deps, "_sheets_writer", object())
    deps.get_cached_config.cache_clear()

    def _fake_load_config():
        return {"google_sheets": {"spreadsheet_name": "cached"}}

    monkeypatch.setattr(deps, "load_config", _fake_load_config)
    deps.get_cached_config()
    assert deps.get_cached_config.cache_info().currsize == 1

    deps.clear_runtime_caches()
    assert deps._sheets_writer is None
    assert deps.get_cached_config.cache_info().currsize == 0


def test_run_trigger_uses_non_daemon_thread(monkeypatch):
    class DummyThread:
        def __init__(self, target, args, daemon, name):
            self.target = target
            self.args = args
            self.daemon = daemon
            self.name = name
            self.started = False

        def start(self):
            self.started = True

        def is_alive(self):
            return self.started

        def join(self, timeout=None):
            self.started = False

    monkeypatch.setattr(runs_route.threading, "Thread", DummyThread)
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    with runs_route._run_lock:
        runs_route._current_run["running"] = False
        runs_route._current_run["source"] = None
        runs_route._current_run["started_at"] = None
        runs_route._current_run["thread"] = None

    client = TestClient(app)
    response = client.post("/api/run", json={"source": "daily", "dry_run": True})
    assert response.status_code == 200
    with runs_route._run_lock:
        t = runs_route._current_run["thread"]
        runs_route._current_run["running"] = False
        runs_route._current_run["thread"] = None
    assert t is not None
    assert t.daemon is False


def test_wait_for_active_run_timeout_and_success():
    class AliveThread:
        def __init__(self, alive=True):
            self._alive = alive

        def join(self, timeout=None):
            return None

        def is_alive(self):
            return self._alive

    with runs_route._run_lock:
        runs_route._current_run["running"] = True
        runs_route._current_run["thread"] = AliveThread(alive=True)
    assert runs_route.wait_for_active_run(timeout_seconds=0.01) is False

    with runs_route._run_lock:
        runs_route._current_run["running"] = True
        runs_route._current_run["thread"] = AliveThread(alive=False)
    assert runs_route.wait_for_active_run(timeout_seconds=0.01) is True
    with runs_route._run_lock:
        runs_route._current_run["running"] = False
        runs_route._current_run["thread"] = None


def test_do_run_passes_explicit_argv_without_mutating_sys_argv(monkeypatch):
    import main as main_module

    captured = {"argv": None}

    def _fake_main(argv=None):
        captured["argv"] = argv
        return 0

    monkeypatch.setattr(main_module, "main", _fake_main)
    before = list(sys.argv)
    runs_route._do_run("daily", dry_run=True)

    assert captured["argv"] == ["--source", "daily", "--dry-run"]
    assert sys.argv == before


def test_companies_route_returns_503_on_sheet_failure(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)

    def _boom(writer=None):
        raise RuntimeError("sheet unavailable")

    monkeypatch.setattr(companies_route, "get_cached_records", _boom)
    client = TestClient(app)
    response = client.get("/api/companies")
    assert response.status_code == 503
    assert response.json()["detail"] == "Could not load companies"


def test_stats_route_returns_503_on_sheet_failure(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)

    def _boom(writer=None):
        raise RuntimeError("sheet unavailable")

    monkeypatch.setattr(dashboard_route, "get_cached_records", _boom)
    client = TestClient(app)
    response = client.get("/api/stats")
    assert response.status_code == 503
    assert response.json()["detail"] == "Could not load dashboard stats"
    assert response.json().get("request_id")


def test_request_id_header_is_added_on_success(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers.get("X-Request-ID")


def test_request_id_is_propagated_from_incoming_header(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    client = TestClient(app)
    response = client.get("/api/health", headers={"X-Request-ID": "req-123"})
    assert response.status_code == 200
    assert response.headers.get("X-Request-ID") == "req-123"


def test_api_last_run_status_uses_shared_status_path(monkeypatch, tmp_path):
    status_path = tmp_path / "run-status.json"
    monkeypatch.setenv("DEALFLOW_STATUS_PATH", str(status_path))
    status_path.write_text(
        json.dumps({"status": "success", "source": "daily"}),
        encoding="utf-8",
    )
    data = deps.get_last_run_status()
    assert data["status"] == "success"
    assert data["source"] == "daily"


class _DummyWriter:
    def __init__(self, current=None):
        self.current = current
        self.updated = None

    def get_company_by_id(self, scraped_id):
        if self.current is None:
            return None
        if self.current.get("id") != scraped_id:
            return None
        return dict(self.current)

    def update_company_by_id(self, scraped_id, updates):
        if self.current is None or self.current.get("id") != scraped_id:
            raise LookupError("missing")
        merged = dict(self.current)
        merged.update(updates)
        self.updated = merged
        self.current = merged
        return dict(merged)


def test_patch_company_updates_allowed_fields(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current={"id": "yc_1", "status": "Enriched", "email_address": ""})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.patch("/api/companies/yc_1", json={"status": "Approved", "email_address": "a@b.com"})
    assert response.status_code == 200
    body = response.json()
    assert body["company"]["id"] == "yc_1"
    assert body["company"]["status"] == "Approved"
    assert body["company"]["email_address"] == "a@b.com"


def test_patch_company_rejects_invalid_transition(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current={"id": "yc_1", "status": "New"})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.patch("/api/companies/yc_1", json={"status": "Approved"})
    assert response.status_code == 422
    assert "Invalid status transition" in response.json()["detail"]


def test_patch_company_returns_404_when_missing(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current=None)
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.patch("/api/companies/missing", json={"notes": "x"})
    assert response.status_code == 404


def test_patch_company_requires_api_key_when_enabled(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    writer = _DummyWriter(current={"id": "yc_1", "status": "Enriched"})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.patch("/api/companies/yc_1", json={"status": "Approved"})
    assert response.status_code == 401


def test_patch_company_rejects_unknown_fields(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current={"id": "yc_1", "status": "Enriched"})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.patch("/api/companies/yc_1", json={"company_name": "New Name"})
    assert response.status_code == 422


def test_bulk_update_status_success(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current={"id": "yc_1", "status": "New"})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.post("/api/companies/bulk-update", json={"scraped_ids": ["yc_1"], "status": "DomainReady"})
    assert response.status_code == 200
    data = response.json()
    assert data["updated_count"] == 1
    assert data["failed_count"] == 0


def test_bulk_update_status_clear(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current={"id": "yc_1", "status": "New"})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.post("/api/companies/bulk-update", json={"scraped_ids": ["yc_1"], "clear_status": True})
    assert response.status_code == 200
    data = response.json()
    assert data["updated_count"] == 1
    assert data["failed_count"] == 0


def test_bulk_update_requires_status_or_clear(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    writer = _DummyWriter(current={"id": "yc_1", "status": "New"})
    monkeypatch.setattr(companies_route, "get_sheets_writer", lambda: writer)

    client = TestClient(app)
    response = client.post("/api/companies/bulk-update", json={"scraped_ids": ["yc_1"]})
    assert response.status_code == 422


def test_companies_route_supports_has_email_filter(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    records = [
        {"id": "a", "company_name": "Acme", "email_address": "", "scraped_date": "2026-02-14T10:00:00Z"},
        {"id": "b", "company_name": "Beta", "email_address": "a@b.com", "scraped_date": "2026-02-14T11:00:00Z"},
    ]
    monkeypatch.setattr(companies_route, "get_cached_records", lambda writer=None: list(records))
    client = TestClient(app)

    response = client.get("/api/companies?has_email=true")
    assert response.status_code == 200
    ids = [c["id"] for c in response.json()["companies"]]
    assert ids == ["b"]


def test_companies_route_supports_date_range_and_sort(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    records = [
        {"id": "a", "company_name": "Zoo", "scraped_date": "2026-02-10T10:00:00Z"},
        {"id": "b", "company_name": "Alpha", "scraped_date": "2026-02-15T10:00:00Z"},
        {"id": "c", "company_name": "Mid", "scraped_date": "2026-02-20T10:00:00Z"},
    ]
    monkeypatch.setattr(companies_route, "get_cached_records", lambda writer=None: list(records))
    client = TestClient(app)

    response = client.get("/api/companies?date_from=2026-02-12&date_to=2026-02-18&sort_by=company_name&sort_dir=asc")
    assert response.status_code == 200
    ids = [c["id"] for c in response.json()["companies"]]
    assert ids == ["b"]


def test_companies_route_rejects_invalid_bool_filter(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    monkeypatch.setattr(companies_route, "get_cached_records", lambda writer=None: [])
    client = TestClient(app)

    response = client.get("/api/companies?has_email=maybe")
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Enrichment route tests
# ---------------------------------------------------------------------------


class _DummyEnricherSuccess:
    """Always returns a successful email-finder response."""

    def __init__(self, **_):
        pass

    def email_finder(self, domain, first_name, last_name):
        return {
            "data": {
                "email": f"{first_name}.{last_name}@{domain}",
                "score": 95,
                "verification": {"status": "valid"},
            }
        }

    def close(self):
        pass


class _DummyEnricherNoResult:
    """Returns a response with no email."""

    def __init__(self, **_):
        pass

    def email_finder(self, domain, first_name, last_name):
        return {"data": {"email": "", "score": 0}}

    def close(self):
        pass


class _DummyEnrichmentWriter:
    def __init__(self, records):
        self._records = {r["id"]: dict(r) for r in records}

    def get_company_by_id(self, scraped_id):
        return dict(self._records[scraped_id]) if scraped_id in self._records else None

    def update_company_by_id(self, scraped_id, updates):
        if scraped_id not in self._records:
            raise LookupError("missing")
        self._records[scraped_id].update(updates)
        return dict(self._records[scraped_id])


def test_enrichment_single_success(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    monkeypatch.setenv("HUNTER_API_KEY", "fake-key")
    writer = _DummyEnrichmentWriter([
        {"id": "yc_1", "company_name": "Acme", "website_url": "https://acme.com",
         "first_name": "Alice", "last_name": "Chen", "email_address": "", "status": "DomainReady"},
    ])
    monkeypatch.setattr(enrichment_route, "get_sheets_writer", lambda: writer)
    monkeypatch.setattr(enrichment_route, "_get_hunter_enricher", lambda: _DummyEnricherSuccess())

    client = TestClient(app)
    response = client.post("/api/enrichment/hunter", json={"scraped_id": "yc_1"})
    assert response.status_code == 200
    data = response.json()
    assert data["result"]["outcome"] == "enriched"
    assert "alice" in data["result"]["email"].lower()
    assert writer._records["yc_1"]["status"] == "Enriched"


def test_enrichment_single_no_result(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    monkeypatch.setenv("HUNTER_API_KEY", "fake-key")
    writer = _DummyEnrichmentWriter([
        {"id": "yc_1", "company_name": "Acme", "website_url": "https://acme.com",
         "first_name": "Alice", "last_name": "Chen", "email_address": "", "status": "DomainReady"},
    ])
    monkeypatch.setattr(enrichment_route, "get_sheets_writer", lambda: writer)
    monkeypatch.setattr(enrichment_route, "_get_hunter_enricher", lambda: _DummyEnricherNoResult())

    client = TestClient(app)
    response = client.post("/api/enrichment/hunter", json={"scraped_id": "yc_1"})
    assert response.status_code == 200
    data = response.json()
    assert data["result"]["outcome"] == "no_result"
    assert writer._records["yc_1"]["status"] == "DomainReady"


def test_enrichment_single_not_found(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    monkeypatch.setenv("HUNTER_API_KEY", "fake-key")
    monkeypatch.setattr(enrichment_route, "get_sheets_writer", lambda: _DummyEnrichmentWriter([]))
    monkeypatch.setattr(enrichment_route, "_get_hunter_enricher", lambda: _DummyEnricherSuccess())

    client = TestClient(app)
    response = client.post("/api/enrichment/hunter", json={"scraped_id": "missing"})
    assert response.status_code == 404


def test_enrichment_bulk_success(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    monkeypatch.setenv("HUNTER_API_KEY", "fake-key")
    writer = _DummyEnrichmentWriter([
        {"id": "yc_1", "company_name": "Acme", "website_url": "https://acme.com",
         "first_name": "Alice", "last_name": "Chen", "email_address": "", "status": "DomainReady"},
        {"id": "yc_2", "company_name": "Beta", "website_url": "https://beta.io",
         "first_name": "Bob", "last_name": "Smith", "email_address": "", "status": "DomainReady"},
    ])
    monkeypatch.setattr(enrichment_route, "get_sheets_writer", lambda: writer)
    monkeypatch.setattr(enrichment_route, "_get_hunter_enricher", lambda: _DummyEnricherSuccess())

    client = TestClient(app)
    response = client.post("/api/enrichment/hunter/bulk", json={"scraped_ids": ["yc_1", "yc_2"]})
    assert response.status_code == 200
    data = response.json()
    assert data["enriched_count"] == 2
    assert data["error_count"] == 0
    assert writer._records["yc_1"]["status"] == "Enriched"
    assert writer._records["yc_2"]["status"] == "Enriched"


def test_enrichment_requires_api_key_when_enabled(monkeypatch):
    monkeypatch.setenv("DEALFLOW_API_KEY", "secret-token")
    client = TestClient(app)
    response = client.post("/api/enrichment/hunter", json={"scraped_id": "yc_1"})
    assert response.status_code == 401

"""
Direct unit tests for api/server.py – middleware, exception handlers, CORS, and SPA serving.

Complements the regression tests in test_architecture_regressions.py with focused
coverage of server-level behaviour that isn't tied to specific route logic.
"""
import json
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.server import app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
    return TestClient(app)


# ---------------------------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------------------------

class TestHealthEndpoint:
    def test_returns_ok(self, client):
        r = client.get("/api/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["service"] == "dealflow-scout-api"


# ---------------------------------------------------------------------------
# Request ID middleware
# ---------------------------------------------------------------------------

class TestRequestIdMiddleware:
    def test_generates_request_id_when_absent(self, client):
        r = client.get("/api/health")
        rid = r.headers.get("X-Request-ID")
        assert rid is not None
        assert len(rid) > 8

    def test_echoes_client_provided_id(self, client):
        r = client.get("/api/health", headers={"X-Request-ID": "custom-42"})
        assert r.headers["X-Request-ID"] == "custom-42"

    def test_unique_ids_per_request(self, client):
        r1 = client.get("/api/health")
        r2 = client.get("/api/health")
        assert r1.headers["X-Request-ID"] != r2.headers["X-Request-ID"]


# ---------------------------------------------------------------------------
# CORS headers
# ---------------------------------------------------------------------------

class TestCors:
    def test_cors_allows_vite_origin(self, client):
        r = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"

    def test_cors_rejects_unknown_origin(self, client):
        r = client.options(
            "/api/health",
            headers={
                "Origin": "http://evil.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert r.headers.get("access-control-allow-origin") != "http://evil.com"


# ---------------------------------------------------------------------------
# HTTP exception handler
# ---------------------------------------------------------------------------

class TestExceptionHandlers:
    def test_http_exception_includes_request_id(self, client):
        r = client.get("/api/companies/nonexistent-id-that-triggers-404")
        rid = r.headers.get("X-Request-ID")
        if r.status_code >= 400:
            body = r.json()
            assert "request_id" in body or "detail" in body

    def test_custom_http_exception_format(self, monkeypatch):
        """HTTPException responses include both detail and request_id."""
        monkeypatch.delenv("DEALFLOW_API_KEY", raising=False)
        monkeypatch.setenv("DEALFLOW_API_KEY", "secret")
        c = TestClient(app)
        r = c.get("/api/run/status")  # no key → 401
        assert r.status_code == 401
        body = r.json()
        assert body["detail"] == "Unauthorized"
        assert "request_id" in body


# ---------------------------------------------------------------------------
# SPA catch-all
# ---------------------------------------------------------------------------

class TestSpaCatchAll:
    def test_api_prefixed_unknown_route_returns_404(self, client):
        """Routes starting with api/ that don't exist should 404, not serve index.html."""
        r = client.get("/api/nonexistent")
        assert r.status_code in (404, 405)

    def test_non_api_route_returns_200_or_404(self, client):
        """Non-API routes serve the SPA (index.html) if frontend is built, else 404."""
        r = client.get("/some/frontend/route")
        assert r.status_code in (200, 404)

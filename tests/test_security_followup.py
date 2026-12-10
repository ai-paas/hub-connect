"""Regression tests for the security follow-up (remaining review items)."""
import json
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.auth import get_current_user
from app.core.config import Settings, settings as app_settings
from app.main import app
from tests.test_security_settings import DEV_PASSWORD, GOOD_KEY, make_settings

ROOT = Path(__file__).resolve().parents[1]


# --- .env.sample and API docs examples --------------------------------------

def test_env_sample_has_only_known_keys():
    # Settings forbids unknown keys, so a copied sample must load once secrets are filled in.
    settings = Settings(
        _env_file=ROOT / ".env.sample",
        HF_API_TOKEN="hf-test",
        SECRET_KEY=GOOD_KEY,
        ENVIRONMENT="development",
        ADMIN_PASSWORD=DEV_PASSWORD,
    )
    assert settings.is_development


def test_openapi_examples_hold_no_token_shaped_values():
    spec = json.dumps(app.openapi())
    assert not re.search(r"eyJ[A-Za-z0-9_-]{10,}", spec)


# --- 4. run.py: no auto-reload outside development ---------------------------

def test_production_runs_without_reload_in_one_process():
    from run import uvicorn_options
    opts = uvicorn_options(make_settings())
    assert opts["reload"] is False
    assert "workers" not in opts  # in-memory rate limits and upload state need one process
    assert opts["forwarded_allow_ips"] == "127.0.0.1"


def test_development_reloads_and_bind_address_is_configurable():
    from run import uvicorn_options
    opts = uvicorn_options(make_settings(ENVIRONMENT="development", HOST="127.0.0.1"))
    assert opts["reload"] is True
    assert opts["host"] == "127.0.0.1"


# --- 5. API docs only in development ------------------------------------------

@pytest.mark.parametrize("environment, flag, expected", [
    ("production", None, False),
    ("", None, False),
    ("development", None, True),
    ("production", True, True),
    ("development", False, False),
])
def test_api_docs_follow_environment_unless_set(environment, flag, expected):
    assert make_settings(ENVIRONMENT=environment, API_DOCS_ENABLED=flag).api_docs_enabled is expected


def test_app_wires_docs_to_the_setting():
    on = app_settings.api_docs_enabled
    assert app.docs_url == ("/docs" if on else None)
    assert app.redoc_url == ("/redoc" if on else None)
    assert app.openapi_url == ("/openapi.json" if on else None)


# --- 6. Auth on every route except the public ones ------------------------------

PUBLIC_PATHS = {
    "/", "/health", "/api/v1/auth/login", "/api/v1/tus/health",
    "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json",
}


def _requires_user(dependant):
    return any(d.call is get_current_user or _requires_user(d) for d in dependant.dependencies)


def _protected_routes():
    return [r for r in app.routes if isinstance(r, APIRoute) and r.path not in PUBLIC_PATHS]


def test_every_non_public_route_depends_on_current_user():
    routes = _protected_routes()
    assert len(routes) > 20
    assert [r.path for r in routes if not _requires_user(r.dependant)] == []


def test_every_non_public_route_rejects_a_request_without_token():
    app.dependency_overrides.pop(get_current_user, None)  # conftest bypasses auth by default
    client = TestClient(app)
    seen = {}
    for route in _protected_routes():
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        for method in route.methods - {"HEAD"}:
            seen[f"{method} {route.path}"] = client.request(method, path).status_code
    assert {k: v for k, v in seen.items() if v != 401} == {}


def _keys(obj):
    if isinstance(obj, dict):
        return set(obj) | set().union(*(_keys(v) for v in obj.values()))
    return set()


def test_public_health_holds_statuses_only():
    body = TestClient(app).get("/health").json()
    assert {"status", "services", "features"} <= set(body)
    assert not {"details", "host", "port", "redis_version", "error_message"} & _keys(body)


def test_public_tus_health_holds_no_redis_details():
    body = TestClient(app).get("/api/v1/tus/health").json()
    assert "redis_status" not in _keys(body)


def test_tus_protocol_routes_require_user_when_redis_is_configured(monkeypatch, tmp_path):
    import importlib
    from app.api import tus
    monkeypatch.setattr(app_settings, "REDIS_HOST", "localhost")
    monkeypatch.setattr(app_settings, "REDIS_PORT", 6379)
    monkeypatch.setattr(app_settings, "TUS_UPLOAD_DIR", str(tmp_path))
    try:
        configured = importlib.reload(tus).router
        routes = [r for r in configured.routes if isinstance(r, APIRoute) and r.path != "/health"]
        assert len(routes) >= 5
        assert [f"{r.methods} {r.path}" for r in routes if not _requires_user(r.dependant)] == []
    finally:
        monkeypatch.undo()
        importlib.reload(tus)

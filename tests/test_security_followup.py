"""Regression tests for the security follow-up (remaining review items)."""
import json
import logging
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.auth import get_current_user
from app.core.config import Settings, settings as app_settings
from app.main import app
from app.middleware.body_limit import BodySizeLimitMiddleware
from app.middleware.rate_limit import LOGIN_CALLS, RateLimitMiddleware
from tests.test_security_settings import DEV_PASSWORD, GOOD_HASH, GOOD_KEY, make_settings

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


# --- 9. Rate limit: spoofed forwarding headers do not help; login has its own limit ---

def _mini_app():
    mini = FastAPI()

    @mini.get("/ping")
    async def ping():
        return {"ok": True}

    @mini.post("/api/v1/auth/login")
    async def login():
        return {"ok": True}

    @mini.post("/upload")
    async def upload(file: UploadFile = File(...)):
        return {"size": file.size}

    @mini.post("/raw")
    async def raw(request: Request):
        return {"size": len(await request.body())}

    return mini


def _rate_limited_client(calls):
    mini = _mini_app()
    mini.add_middleware(RateLimitMiddleware, calls=calls, period=60)
    return TestClient(mini)


def test_forwarded_headers_do_not_reset_the_rate_limit():
    client = _rate_limited_client(calls=3)
    codes = [
        client.get("/ping", headers={"X-Forwarded-For": f"10.0.0.{i}", "X-Real-IP": f"10.1.0.{i}"}).status_code
        for i in range(5)
    ]
    assert codes == [200, 200, 200, 429, 429]


def test_login_has_its_own_lower_limit():
    client = _rate_limited_client(calls=1000)
    codes = [client.post("/api/v1/auth/login").status_code for _ in range(LOGIN_CALLS + 1)]
    assert codes[:-1] == [200] * LOGIN_CALLS and codes[-1] == 429
    assert client.get("/ping").status_code == 200  # other routes keep the normal limit


# --- 10. Audit log for login -----------------------------------------------------

def test_login_writes_audit_lines_without_the_password(caplog, monkeypatch):
    monkeypatch.setattr(app_settings, "ADMIN_PASSWORD_HASH", GOOD_HASH)
    wrong = "wrong-password-" + "x" * 20
    client = TestClient(app)
    with caplog.at_level(logging.INFO, logger="audit"):
        client.post("/api/v1/auth/login", data={"username": "admin\nAUDIT forged", "password": wrong})
        client.post("/api/v1/auth/login", data={"username": app_settings.ADMIN_USERNAME, "password": DEV_PASSWORD})
    lines = [r.getMessage() for r in caplog.records if r.name == "audit"]
    assert len(lines) == 2
    assert "outcome=failure" in lines[0] and "ip=testclient" in lines[0]
    assert "\n" not in lines[0]  # username is escaped, so it cannot forge a second line
    assert "outcome=success" in lines[1]
    assert not any(wrong in line or DEV_PASSWORD in line for line in lines)


# --- 11. Request body size limit --------------------------------------------------

def _body_limited_client(max_bytes):
    mini = _mini_app()
    mini.add_middleware(BodySizeLimitMiddleware, max_bytes=max_bytes)
    return TestClient(mini)


def _chunks(payload, size=512):
    for i in range(0, len(payload), size):
        yield payload[i:i + size]


def test_upload_over_the_limit_gets_413_by_content_length():
    client = _body_limited_client(1024)
    assert client.post("/upload", files={"file": ("a.bin", b"x" * 100)}).status_code == 200
    assert client.post("/upload", files={"file": ("a.bin", b"x" * 4096)}).status_code == 413


def test_streamed_bodies_without_length_are_cut_off():
    client = _body_limited_client(1024)
    raw = client.post("/raw", content=_chunks(b"x" * 4096), headers={"content-type": "application/octet-stream"})
    assert raw.status_code == 413
    boundary = "b0undary"
    multipart = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + b"x" * 4096 + f"\r\n--{boundary}--\r\n".encode()
    form = client.post("/upload", content=_chunks(multipart), headers={"content-type": f"multipart/form-data; boundary={boundary}"})
    assert form.status_code == 413


def test_app_applies_the_configured_body_limit():
    limits = [m.kwargs["max_bytes"] for m in app.user_middleware if m.cls is BodySizeLimitMiddleware]
    assert limits == [app_settings.MAX_UPLOAD_SIZE]


# --- 8. docker-compose: no privilege gain, no capabilities -------------------------

def test_compose_services_drop_capabilities_and_privilege_gain():
    import yaml
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert set(services) == {"redis", "hub-connect-api"}
    for name, svc in services.items():
        assert svc.get("cap_drop") == ["ALL"], name
        assert "no-new-privileges:true" in svc.get("security_opt", []), name

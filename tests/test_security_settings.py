"""Regression tests for the 2026-12-10 security review fixes.

1. SECRET_KEY must be a real random value (no examples, >= 32 bytes).
2. Outside ENVIRONMENT=development the admin login needs a bcrypt hash; plain text is refused.
3. download_dir only writes under DOWNLOAD_BASE_DIR.
7. Redis needs REDIS_PASSWORD outside development, passed outside the URL.
"""
import os
import secrets

import pytest
from fastapi import HTTPException
from passlib.context import CryptContext
from pydantic import ValidationError

from app.core.config import Settings
from app.services import auth_service
from app.services.markets.huggingface import async_huggingface_models as hf
from app.utils.helpers import resolve_download_dir

GOOD_KEY = secrets.token_urlsafe(48)
DEV_PASSWORD = "correct-horse-battery-staple"
GOOD_HASH = CryptContext(schemes=["bcrypt"], bcrypt__rounds=4).hash(DEV_PASSWORD)


def make_settings(**overrides):
    values = dict(
        _env_file=None,
        HF_API_TOKEN="hf-test",
        SECRET_KEY=GOOD_KEY,
        ENVIRONMENT="production",
        ADMIN_PASSWORD="",
        ADMIN_PASSWORD_HASH=GOOD_HASH,
        REDIS_HOST=None,
        REDIS_PASSWORD=None,
    )
    values.update(overrides)
    return Settings(**values)


# --- 1. SECRET_KEY ---------------------------------------------------------

def test_random_secret_key_is_accepted():
    assert make_settings().SECRET_KEY == GOOD_KEY


@pytest.mark.parametrize("bad_key", [
    "",
    "x" * 31,
    "a" * 64,  # repeated character
    "<jwt-secret-placeholder-value-for-the-hub-connect-api>",
    "your-secret-key-here-at-least-32-characters-long",
    "please-change-me-before-production-0123456789",
    "this-is-an-example-secret-key-0123456789abcdef",
    "${SECRET_KEY_FROM_ENVIRONMENT_SHOULD_BE_SET_HERE}",
])
def test_example_or_weak_secret_key_stops_startup(bad_key):
    with pytest.raises(ValidationError) as exc:
        make_settings(SECRET_KEY=bad_key)
    assert "SECRET_KEY" in str(exc.value)


def test_validation_error_does_not_echo_secret_value():
    leaked = "your-real-looking-secret-0123456789-abcdefghij"
    with pytest.raises(ValidationError) as exc:
        make_settings(SECRET_KEY=leaked)
    assert leaked not in str(exc.value)


# --- 2. ENVIRONMENT and admin credentials ----------------------------------

def test_missing_environment_means_production(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    values = dict(_env_file=None, HF_API_TOKEN="hf-test", SECRET_KEY=GOOD_KEY,
                  ADMIN_PASSWORD=DEV_PASSWORD, ADMIN_PASSWORD_HASH="")
    with pytest.raises(ValidationError, match="ADMIN_PASSWORD_HASH is required"):
        Settings(**values)


@pytest.mark.parametrize("env", ["", "production", "prod", "staging"])
def test_plain_password_is_refused_outside_development(env):
    with pytest.raises(ValidationError, match="ADMIN_PASSWORD_HASH is required"):
        make_settings(ENVIRONMENT=env, ADMIN_PASSWORD=DEV_PASSWORD, ADMIN_PASSWORD_HASH="")
    with pytest.raises(ValidationError, match="only allowed with ENVIRONMENT=development"):
        make_settings(ENVIRONMENT=env, ADMIN_PASSWORD=DEV_PASSWORD)


def test_production_with_bcrypt_hash_starts():
    assert make_settings().is_development is False


def test_non_bcrypt_hash_is_refused():
    with pytest.raises(ValidationError, match="bcrypt"):
        make_settings(ADMIN_PASSWORD_HASH="not-a-real-hash")


def test_development_plain_password_needs_15_chars():
    with pytest.raises(ValidationError, match="at least 15"):
        make_settings(ENVIRONMENT="development", ADMIN_PASSWORD="short-pass", ADMIN_PASSWORD_HASH="")
    assert make_settings(ENVIRONMENT="development", ADMIN_PASSWORD=DEV_PASSWORD, ADMIN_PASSWORD_HASH="").is_development


def test_login_uses_hash_and_ignores_plain_text_in_production(monkeypatch):
    s = auth_service.settings
    monkeypatch.setattr(s, "ENVIRONMENT", "production")
    monkeypatch.setattr(s, "ADMIN_USERNAME", "admin")
    monkeypatch.setattr(s, "ADMIN_PASSWORD_HASH", "")
    monkeypatch.setattr(s, "ADMIN_PASSWORD", DEV_PASSWORD)
    assert auth_service.authenticate_user("admin", DEV_PASSWORD) is False

    monkeypatch.setattr(s, "ADMIN_PASSWORD_HASH", GOOD_HASH)
    assert auth_service.authenticate_user("admin", DEV_PASSWORD) is True
    assert auth_service.authenticate_user("admin", DEV_PASSWORD + "x") is False
    assert auth_service.authenticate_user("someone", DEV_PASSWORD) is False


def test_login_plain_text_only_in_development(monkeypatch):
    s = auth_service.settings
    monkeypatch.setattr(s, "ENVIRONMENT", "development")
    monkeypatch.setattr(s, "ADMIN_USERNAME", "admin")
    monkeypatch.setattr(s, "ADMIN_PASSWORD_HASH", "")
    monkeypatch.setattr(s, "ADMIN_PASSWORD", DEV_PASSWORD)
    assert auth_service.authenticate_user("admin", DEV_PASSWORD) is True
    assert auth_service.authenticate_user("admin", "wrong") is False


# --- 3. download_dir -------------------------------------------------------

@pytest.fixture
def base_dir(monkeypatch, tmp_path):
    base = tmp_path / "downloads"
    base.mkdir()
    monkeypatch.setattr(hf.settings, "DOWNLOAD_BASE_DIR", str(base))
    return base


def test_download_dir_disabled_without_base(monkeypatch):
    monkeypatch.setattr(hf.settings, "DOWNLOAD_BASE_DIR", None)
    with pytest.raises(HTTPException) as exc:
        resolve_download_dir("models")
    assert exc.value.status_code == 400


@pytest.mark.parametrize("bad", [
    "/app", "/etc", os.path.abspath(os.sep), "~", "~/Downloads",
    "..", "../outside", "a/../../outside", "C:/Windows", "C:outside",
])
def test_download_dir_outside_base_is_rejected(base_dir, bad):
    with pytest.raises(HTTPException) as exc:
        resolve_download_dir(bad)
    assert exc.value.status_code == 400


def test_download_dir_relative_path_stays_under_base(base_dir):
    target = resolve_download_dir("models/bert")
    assert os.path.realpath(target) == os.path.realpath(base_dir / "models" / "bert")
    assert os.path.isdir(target)


def test_download_dir_symlink_escape_is_rejected(base_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        os.symlink(outside, base_dir / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this machine")
    with pytest.raises(HTTPException):
        resolve_download_dir("link")


async def test_model_download_checks_dir_before_downloading(base_dir):
    service = hf.AsyncHuggingFaceService.__new__(hf.AsyncHuggingFaceService)
    calls = []

    async def fake_hf_call(*args, **kwargs):
        calls.append(kwargs)
        return __file__

    service._async_hf_api_call = fake_hf_call
    with pytest.raises(HTTPException) as exc:
        await service.download_model_file("attacker/repo", "app/main.py", download_dir="/app")
    assert exc.value.status_code == 400
    assert calls == []

    result = await service.download_model_file("owner/repo", "app/main.py", download_dir="models/x")
    assert os.path.realpath(result["file_path"]) == os.path.realpath(base_dir / "models" / "x" / "app" / "main.py")


# --- 7. Redis password -----------------------------------------------------

def test_redis_without_password_is_refused_outside_development():
    with pytest.raises(ValidationError, match="REDIS_PASSWORD is required"):
        make_settings(REDIS_HOST="localhost", REDIS_PORT=6379)
    assert make_settings(REDIS_HOST="localhost", REDIS_PORT=6379, REDIS_PASSWORD="test-redis-password").REDIS_PASSWORD
    assert make_settings(
        ENVIRONMENT="development", ADMIN_PASSWORD=DEV_PASSWORD, ADMIN_PASSWORD_HASH="",
        REDIS_HOST="localhost", REDIS_PORT=6379,
    ).is_development


async def test_redis_password_is_passed_outside_the_url(monkeypatch):
    from app.services import redis_service as rs

    captured = {}

    def fake_from_url(url, **kwargs):
        captured.update(url=url, kwargs=kwargs)
        return object()

    monkeypatch.setattr(rs.redis.ConnectionPool, "from_url", fake_from_url)
    monkeypatch.setattr(rs.settings, "REDIS_HOST", "localhost")
    monkeypatch.setattr(rs.settings, "REDIS_PORT", 6379)
    monkeypatch.setattr(rs.settings, "REDIS_PASSWORD", "test-redis-password")
    monkeypatch.setattr(rs.settings, "REDIS_USERNAME", "hub-connect")
    service = rs.RedisService()

    async def ping_ok():
        return True

    monkeypatch.setattr(service, "ping", ping_ok)
    await service.initialize()
    assert captured["kwargs"]["password"] == "test-redis-password"
    assert captured["kwargs"]["username"] == "hub-connect"
    assert "test-redis-password" not in captured["url"]

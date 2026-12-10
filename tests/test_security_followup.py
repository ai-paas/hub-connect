"""Regression tests for the security follow-up (remaining review items)."""
import json
import re
from pathlib import Path

from app.core.config import Settings
from app.main import app
from tests.test_security_settings import DEV_PASSWORD, GOOD_KEY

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

"""
Shared test fixtures for all tests.
Provides auth bypass and common test utilities.
"""
import pytest
from dotenv import load_dotenv

# Load .env file before any app imports
load_dotenv()

from app.main import app
from app.core.auth import get_current_user


# Mock user for auth bypass
MOCK_USER = {"sub": "admin", "username": "admin"}


async def mock_get_current_user():
    """Override auth dependency to bypass JWT authentication in tests."""
    return MOCK_USER


@pytest.fixture(autouse=True)
def override_auth():
    """Auto-applied fixture that bypasses auth for all tests."""
    app.dependency_overrides[get_current_user] = mock_get_current_user
    yield
    app.dependency_overrides.clear()

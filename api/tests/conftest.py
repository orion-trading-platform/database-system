"""Pytest configuration and fixtures for API tests.

Auth tests run against CustomAuthService with the in-memory Bigtable mock and
InMemoryTokenStore, regardless of the AUTH_PROVIDER env var. This ensures
tests never hit real Bigtable or Redis.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from config import settings

# Force local in-memory mode for all tests
settings.use_local_db = True

from database import bigtable as bt  # noqa: E402
from database.redis import InMemoryTokenStore
from services.auth_factory import get_auth_service, _get_store
from services.custom_auth_service import CustomAuthService
from main import app  # noqa: E402


@pytest.fixture(autouse=True)
def mock_email_service():
    """Suppress all outbound email calls so tests never hit Resend."""
    with patch("services.custom_auth_service.send_welcome_email"), \
         patch("services.custom_auth_service.send_password_reset_email"), \
         patch("services.custom_auth_service.send_password_reset_confirmation_email"):
        yield


@pytest.fixture(autouse=True)
def reset_bigtable():
    """Reset in-memory Bigtable storage before and after each test."""
    bt.cleanup()
    yield
    bt.cleanup()


@pytest.fixture(scope="function")
def token_store():
    """Fresh in-memory token store per test."""
    return InMemoryTokenStore()


@pytest.fixture(scope="function")
def client(token_store, reset_bigtable):
    """Test client wired to CustomAuthService with in-memory Bigtable + token store."""

    def override_get_store():
        return token_store

    app.dependency_overrides[_get_store] = override_get_store
    app.dependency_overrides[get_auth_service] = lambda: CustomAuthService(
        store=token_store
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def auth_service(token_store):
    """Direct access to CustomAuthService for service-layer testing."""
    return CustomAuthService(store=token_store)


@pytest.fixture
def sample_user_data():
    """Sample user data for testing."""
    return {"email": "test@example.com", "password": "securepassword123"}


@pytest.fixture
def sample_ticker_data():
    """Create sample ticker in Bigtable."""
    ticker_key = b"ticker#AAPL"
    bt.write_row(
        bt.TABLE_TICKERS,
        ticker_key,
        {
            "company_name": "Apple Inc.",
            "sector": "Technology",
            "is_active": "True",
        },
    )
    return {
        "ticker_symbol": "AAPL",
        "company_name": "Apple Inc.",
        "sector": "Technology",
        "is_active": True,
    }

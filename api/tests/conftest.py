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
from database.redis import InMemoryTokenStore  # noqa: E402
from services.auth_factory import get_auth_service, _get_store  # noqa: E402
from services.custom_auth_service import CustomAuthService  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(autouse=True)
def mock_email_service():
    """Suppress all outbound email calls so tests never hit Resend."""
    with (
        patch("services.custom_auth_service.send_welcome_email"),
        patch("services.custom_auth_service.send_password_reset_email"),
        patch("services.custom_auth_service.send_password_reset_confirmation_email"),
    ):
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
def registered_user(auth_service):
    """Register and authenticate a fresh test user. Returns (user_id, token)."""
    import time

    email = f"test_{int(time.time() * 1_000_000)}@example.com"
    password = "testpass123"
    user = auth_service.register(email, password)
    token_pair = auth_service.login(email, password)
    return user.user_id, token_pair.access_token


@pytest.fixture
def authed_client(client, registered_user):
    """TestClient with Authorization header pre-set for the registered test user."""
    _, token = registered_user
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


@pytest.fixture
def seed_account():
    """Return a helper to create an account row in TABLE_ACCOUNTS owned by user_id."""

    def _seed(account_id: str, user_id: str) -> None:
        from database import bigtable as bt  # noqa: PLC0415

        bt.write_row(
            bt.TABLE_ACCOUNTS,
            bt.create_row_key("account", account_id),
            {"user_id": user_id, "balance": 0.0, "currency": "USD", "version": 0},
        )

    return _seed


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

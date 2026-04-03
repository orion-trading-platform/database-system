"""Pytest configuration and fixtures for API tests."""

import pytest
from fastapi.testclient import TestClient

from config import settings

# Force local in-memory mode for all tests
settings.use_local_db = True

from database import bigtable as bt  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(autouse=True)
def reset_bigtable():
    """Reset in-memory Bigtable storage before and after each test."""
    bt.cleanup()
    yield
    bt.cleanup()


@pytest.fixture(scope="function")
def client(reset_bigtable):
    """Create a test client."""
    with TestClient(app) as test_client:
        yield test_client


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

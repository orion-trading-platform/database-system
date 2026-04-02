"""Pytest configuration and fixtures for API tests.

Auth tests run against CustomAuthService with an in-memory SQLite DB and
InMemoryTokenStore, regardless of the AUTH_PROVIDER env var.  This ensures
tests never hit real Supabase or Redis.

Bigtable tests use the in-memory mock (USE_LOCAL_DB=true).
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config import settings

# Force local in-memory mode for all tests
settings.use_local_db = True

from database import bigtable as bt
from database.cloudsql import Base, get_db
from database.redis import InMemoryTokenStore
from services.auth_factory import get_auth_service, _get_store
from services.custom_auth_service import CustomAuthService
from main import app

TEST_DATABASE_URL = "sqlite://"


# ---------------------------------------------------------------------------
# Bigtable fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_bigtable():
    """Reset in-memory Bigtable storage before and after each test."""
    bt.cleanup()
    yield
    bt.cleanup()


# ---------------------------------------------------------------------------
# Auth fixtures (Cloud SQL + token store)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="function")
def test_db():
    """Create a fresh test database for each test."""
    engine = create_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Create all tables
    Base.metadata.create_all(bind=engine)

    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def token_store():
    """Fresh in-memory token store per test."""
    return InMemoryTokenStore()


@pytest.fixture(scope="function")
def client(test_db, token_store, reset_bigtable):
    """Test client wired to CustomAuthService with test DB + in-memory token store.

    Overrides get_db, _get_store, AND get_auth_service so that tests always
    use CustomAuthService — even when AUTH_PROVIDER=supabase in .env.
    """

    def override_get_db():
        try:
            yield test_db
        finally:
            pass

    def override_get_store():
        return token_store

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[_get_store] = override_get_store
    app.dependency_overrides[get_auth_service] = lambda: CustomAuthService(
        db=test_db, store=token_store
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def auth_service(test_db, token_store):
    """Direct access to CustomAuthService for service-layer testing."""
    return CustomAuthService(db=test_db, store=token_store)


# ---------------------------------------------------------------------------
# Shared data fixtures
# ---------------------------------------------------------------------------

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

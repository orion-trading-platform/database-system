"""Pytest configuration and fixtures for API tests.

All tests run against CustomAuthService with an in-memory SQLite DB and
InMemoryTokenStore, regardless of the AUTH_PROVIDER env var.  This ensures
tests never hit real Supabase or Redis.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database.cloudsql import Base, get_db
from database.redis import InMemoryTokenStore
from services.auth_factory import get_auth_service, _get_store
from services.custom_auth_service import CustomAuthService
from main import app


# Create in-memory SQLite database for testing
TEST_DATABASE_URL = "sqlite:///:memory:"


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
def client(test_db, token_store):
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


@pytest.fixture
def sample_user_data():
    """Sample user data for testing."""
    return {"email": "test@example.com", "password": "securepassword123"}


@pytest.fixture
def sample_ticker_data(test_db):
    """Create sample ticker in database."""
    from models.sql_models import Ticker

    ticker = Ticker(
        ticker_symbol="AAPL",
        company_name="Apple Inc.",
        sector="Technology",
        is_active=True,
    )
    test_db.add(ticker)
    test_db.commit()
    return ticker

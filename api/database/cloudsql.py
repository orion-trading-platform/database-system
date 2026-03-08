"""Cloud SQL database connection with local SQLite fallback."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker, declarative_base

from config import settings

Base = declarative_base()

# Global instances
_engine: Any = None
_connector: Any = None
_SessionLocal: sessionmaker | None = None


def _create_local_engine():
    """Create a local SQLite engine for development."""
    return create_engine(
        "sqlite:///./trading_platform.db",
        connect_args={"check_same_thread": False},
        echo=settings.debug,
    )


def _create_cloudsql_engine():
    """Create a Cloud SQL engine using the Python Connector."""
    from google.cloud.sql.connector import Connector

    global _connector
    if _connector is None:
        _connector = Connector()

    def get_connection():
        return _connector.connect(
            settings.cloudsql_instance_connection_name,
            "pg8000",
            user=settings.cloudsql_user,
            password=settings.cloudsql_password,
            db=settings.cloudsql_database,
        )

    return create_engine(
        "postgresql+pg8000://",
        creator=get_connection,
        pool_size=5,
        max_overflow=2,
        pool_timeout=30,
        pool_recycle=1800,
    )


def get_engine():
    """Get or create the SQLAlchemy engine."""
    global _engine
    if _engine is None:
        if settings.use_local_db:
            print("Using local SQLite database for development")
            _engine = _create_local_engine()
        else:
            print("Connecting to Cloud SQL")
            _engine = _create_cloudsql_engine()
    return _engine


def get_session_local() -> sessionmaker:
    """Get or create the session factory."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=get_engine()
        )
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session."""
    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def get_db_context() -> Generator[Session, None, None]:
    """Context manager for database session (for non-FastAPI use)."""
    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db():
    """Initialize database tables."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)


def cleanup():
    """Cleanup database connections."""
    global _engine, _connector
    if _engine is not None:
        _engine.dispose()
        _engine = None
    if _connector is not None:
        _connector.close()
        _connector = None

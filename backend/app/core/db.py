import sys
import os
from typing import Optional
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from app.core.config import settings, is_secure_environment, validate_database_configuration
from app.models import Base

POSTGRES_CONNECT_TIMEOUT_SECONDS = 5


def _resolve_database_url(database_url: Optional[str] = None) -> str:
    """
    Validates and returns the target database URL before engine creation.
    Rejects missing/empty URLs in all environments and enforces full A1
    security checks in staging/production without exposing credentials.
    """
    raw_url = settings.DATABASE_URL if database_url is None else database_url
    if raw_url is None or not str(raw_url).strip():
        raise RuntimeError(
            "CRITICAL DATABASE CONFIGURATION ERROR: DATABASE_URL is missing or empty. "
            "Startup aborted."
        )
    resolved = str(raw_url).strip()
    if is_secure_environment():
        validate_database_configuration(database_url=resolved)
    return resolved


def _build_engine(database_url: Optional[str] = None):
    """
    Constructs the SQLAlchemy engine with environment-appropriate pooling
    and explicit PostgreSQL connection timeout.
    """
    resolved_url = _resolve_database_url(database_url)
    url_lower = resolved_url.lower()
    is_postgres_url = url_lower.startswith(("postgresql://", "postgresql+"))
    is_sqlite_url = url_lower.startswith("sqlite")

    # Only default to in-memory SQLite for tests if DATABASE_URL is NOT PostgreSQL and USE_POSTGRES is NOT 1
    is_testing = "pytest" in sys.modules or os.getenv("TESTING") == "1"
    is_postgres_forced = os.getenv("USE_POSTGRES") == "1" or is_postgres_url

    if database_url is None and is_testing and not is_postgres_forced:
        return "sqlite://", create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

    if is_postgres_url:
        return resolved_url, create_engine(
            resolved_url,
            pool_pre_ping=True,
            connect_args={"connect_timeout": POSTGRES_CONNECT_TIMEOUT_SECONDS},
        )

    if is_sqlite_url:
        return resolved_url, create_engine(
            resolved_url,
            pool_pre_ping=True,
            connect_args={"check_same_thread": False},
        )

    return resolved_url, create_engine(
        resolved_url,
        pool_pre_ping=True,
    )


db_url, engine = _build_engine()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db(environment: Optional[str] = None):
    """
    Legacy helper for creating database tables in local development/test only.
    Strictly disabled in staging and production — Alembic ('alembic upgrade head')
    is the authoritative schema migration mechanism.
    """
    if is_secure_environment() or (environment is not None and is_secure_environment(environment)):
        raise RuntimeError(
            "Runtime schema creation (init_db) is disabled in staging and production environments. "
            "Run 'alembic upgrade head' instead."
        )
    Base.metadata.create_all(bind=engine)


def get_db():
    """
    FastAPI dependency yielding a database session.
    Rolls back uncommitted transactions on exception and always closes the session.
    """
    db: Session = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

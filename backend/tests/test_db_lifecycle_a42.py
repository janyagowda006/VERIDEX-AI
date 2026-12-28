"""Database initialization, engine, session, and transaction lifecycle tests (A4.2)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import db as db_module
from app.main import create_app
from app.models import Base, Investigation, User


def _make_isolated_sqlite_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    return engine


# 1. URL validation & engine configuration
@pytest.mark.parametrize("bad_url", ["", "   ", "\n\t"])
def test_resolve_database_url_rejects_blank(bad_url):
    with pytest.raises(RuntimeError, match="missing or empty"):
        db_module._resolve_database_url(bad_url)


def test_resolve_database_url_rejects_none_from_settings(monkeypatch):
    monkeypatch.setattr(db_module.settings, "DATABASE_URL", None)
    with pytest.raises(RuntimeError, match="missing or empty"):
        db_module._resolve_database_url()


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize(
    "bad_url",
    [
        "sqlite:///prod.db",
        "postgresql+psycopg2://realuser:TopSecretPass!@localhost:5432/veridex",
        "postgresql+psycopg2://veridex:veridex_pass@db.example.com:5432/veridex",
    ],
)
def test_resolve_database_url_enforces_secure_env_rules_without_leak(monkeypatch, env, bad_url):
    monkeypatch.setenv("ENVIRONMENT", env)
    with pytest.raises(RuntimeError, match="CRITICAL SECURITY CONFIGURATION ERROR") as exc_info:
        db_module._resolve_database_url(bad_url)
    assert "TopSecretPass!" not in str(exc_info.value)
    assert "veridex_pass" not in str(exc_info.value)


def test_build_engine_sets_postgres_connect_timeout_and_pre_ping(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    pg_url = "postgresql+psycopg2://appuser:s3cr3t@db.internal:5432/veridex_db"
    fake_engine = MagicMock()
    with patch("app.core.db.create_engine", return_value=fake_engine) as mock_create:
        resolved_url, eng = db_module._build_engine(pg_url)
    assert resolved_url == pg_url
    assert eng is fake_engine
    mock_create.assert_called_once_with(
        pg_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": db_module.POSTGRES_CONNECT_TIMEOUT_SECONDS},
    )


def test_build_engine_sets_sqlite_check_same_thread(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    sqlite_url = "sqlite:///example.db"
    fake_engine = MagicMock()
    with patch("app.core.db.create_engine", return_value=fake_engine) as mock_create:
        resolved_url, eng = db_module._build_engine(sqlite_url)
    assert resolved_url == sqlite_url
    assert eng is fake_engine
    mock_create.assert_called_once_with(
        sqlite_url,
        pool_pre_ping=True,
        connect_args={"check_same_thread": False},
    )


# 2. Alembic authority & production init_db guard
@pytest.mark.parametrize("env", ["staging", "production"])
def test_init_db_blocked_in_secure_environment(monkeypatch, env):
    monkeypatch.setenv("ENVIRONMENT", env)
    with patch.object(Base.metadata, "create_all") as mock_create_all:
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            db_module.init_db()
        # Even passing environment='development' cannot bypass a secure process.
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            db_module.init_db(environment="development")
        mock_create_all.assert_not_called()


def test_init_db_blocked_when_explicit_secure_arg_passed(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    with patch.object(Base.metadata, "create_all") as mock_create_all:
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            db_module.init_db(environment="production")
        mock_create_all.assert_not_called()


# 3. Session lifecycle, rollback, and closure
def test_get_db_closes_session_on_success(monkeypatch):
    fake_session = MagicMock()
    monkeypatch.setattr(db_module, "SessionLocal", lambda: fake_session)

    gen = db_module.get_db()
    yielded = next(gen)
    assert yielded is fake_session
    fake_session.close.assert_not_called()

    with pytest.raises(StopIteration):
        next(gen)
    fake_session.rollback.assert_not_called()
    fake_session.close.assert_called_once()


def test_get_db_rolls_back_and_closes_on_exception(monkeypatch):
    fake_session = MagicMock()
    monkeypatch.setattr(db_module, "SessionLocal", lambda: fake_session)

    gen = db_module.get_db()
    next(gen)
    with pytest.raises(ValueError, match="boom"):
        gen.throw(ValueError("boom"))
    fake_session.rollback.assert_called_once()
    fake_session.close.assert_called_once()


# 4. Transaction commit, rollback, IntegrityError, and session reuse
def test_transaction_commit_rollback_and_integrity_error_recovery():
    engine = _make_isolated_sqlite_engine()
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    now = datetime.now(timezone.utc)
    try:
        # Successful commit
        with Session() as s:
            s.add(
                User(
                    user_id="u-ok",
                    email="ok@example.com",
                    hashed_password="hash",
                    full_name="OK User",
                    role="ANALYST",
                    is_active=True,
                    created_at=now,
                )
            )
            s.commit()

        # Explicit rollback leaves no partial write
        with Session() as s:
            s.add(
                User(
                    user_id="u-rollback",
                    email="rollback@example.com",
                    hashed_password="hash",
                    full_name="Rollback User",
                    role="ANALYST",
                    is_active=True,
                    created_at=now,
                )
            )
            s.flush()
            s.rollback()
            assert s.get(User, "u-rollback") is None

        # IntegrityError (NOT NULL / FK violation) rolls back cleanly and session stays usable
        with Session() as s:
            s.add(
                Investigation(
                    investigation_id="inv-bad-fk",
                    question="Should fail FK",
                    status="COMPLETED",
                    review_status="PENDING",
                    owner_id="missing-user-id",
                    created_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                s.commit()
            s.rollback()

            # Session remains usable after rollback
            persisted = s.get(User, "u-ok")
            assert persisted is not None
            assert persisted.email == "ok@example.com"
            assert s.get(Investigation, "inv-bad-fk") is None
    finally:
        engine.dispose()


def test_independent_and_concurrent_session_isolation(tmp_path):
    # Use a file-backed SQLite DB (not StaticPool) so sessions hold distinct connections.
    db_file = tmp_path / "isolation.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    now = datetime.now(timezone.utc)
    try:
        s1 = Session()
        s2 = Session()
        try:
            assert s1 is not s2
            s1.add(
                User(
                    user_id="u-iso-1",
                    email="iso1@example.com",
                    hashed_password="hash",
                    full_name="Iso 1",
                    role="ANALYST",
                    is_active=True,
                    created_at=now,
                )
            )
            s1.flush()
            # Uncommitted work in s1 must not be visible in s2
            assert s2.get(User, "u-iso-1") is None
            s1.rollback()
        finally:
            s1.close()
            s2.close()

        def _worker(idx: int) -> str:
            with Session() as sess:
                uid = f"u-thread-{idx}"
                sess.add(
                    User(
                        user_id=uid,
                        email=f"thread{idx}@example.com",
                        hashed_password="hash",
                        full_name=f"Thread {idx}",
                        role="ANALYST",
                        is_active=True,
                        created_at=now,
                    )
                )
                sess.commit()
                return sess.get(User, uid).email

        with ThreadPoolExecutor(max_workers=4) as pool:
            emails = list(pool.map(_worker, range(4)))
        assert sorted(emails) == [f"thread{i}@example.com" for i in range(4)]
    finally:
        engine.dispose()


# 5. FastAPI lifespan disposal & sanitized readiness failure
def test_lifespan_disposes_engine_on_shutdown_when_not_overridden(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    app = create_app(environment="development")
    with patch.object(db_module.engine, "dispose") as mock_dispose:
        with TestClient(app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
            mock_dispose.assert_not_called()
        mock_dispose.assert_called_once()


def test_lifespan_skips_dispose_when_get_db_overridden(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    app = create_app(environment="development")
    fake_session = MagicMock()
    app.dependency_overrides[db_module.get_db] = lambda: fake_session
    with patch.object(db_module.engine, "dispose") as mock_dispose:
        with TestClient(app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
        mock_dispose.assert_not_called()


def test_ready_returns_sanitized_503_on_database_failure(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    app = create_app(environment="development")

    broken_session = MagicMock()
    broken_session.execute.side_effect = RuntimeError("postgresql://secret:pw@host/db refused")
    app.dependency_overrides[db_module.get_db] = lambda: broken_session

    with TestClient(app) as client:
        resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["database"] == "disconnected"
    assert "secret" not in str(body)
    assert "pw" not in str(body)
    assert "Traceback" not in str(body)

"""A1 production security gates; no remote services or real credentials."""
import secrets
from datetime import timedelta
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.main import create_app
from app.core.config import settings, validate_database_configuration, validate_jwt_secret_configuration
from app.core.auth import create_access_token, decode_access_token, get_password_hash, get_signing_secret, verify_password
from app.core.db import Base, get_db
from app.api.deps import seed_default_users_if_needed
from app.models.user import User
from app.models.investigation import InvestigationReview
from app.services.investigation_service import InvestigationService
from app.schemas.investigation import InvestigationReviewCreate
from app.schemas.ai import AskResponse
from scripts.bootstrap_admin import bootstrap_admin_user


@pytest.fixture
def auth_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("environment", ["production", "staging"])
@pytest.mark.parametrize("url", [
    "", "sqlite:///:memory:", "sqlite:///local.db",
    "mysql://user:pass@db.example.invalid/db",
    "postgresql://fixture:fixture@localhost/db",
    "postgresql://fixture:fixture@127.0.0.2/db",
    "postgresql://fixture:fixture@127.1/db",
    "postgresql://fixture:fixture@[::1]/db",
    "postgresql://fixture:fixture@db.example.invalid/db?host=localhost",
    "postgresql://veridex:veridex_pass@db.example.invalid/db",
    "postgresql://fixture:private-fixture-secret@[broken/db",
])
def test_db_config_rejects_insecure_urls_despite_env_flags(monkeypatch, environment, url):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_LOCAL_DB_IN_PROD", "1")
    with pytest.raises(RuntimeError) as error:
        validate_database_configuration(environment, url)
    assert "private-fixture-secret" not in str(error.value)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_db_config_valid_managed_and_isolated_explicit_only(environment):
    validate_database_configuration(environment, "postgresql+psycopg2://fixture:fixture@db.example.invalid/fixture?sslmode=require")
    validate_database_configuration(environment, "sqlite:///:memory:", allow_local_testing=True)
    with pytest.raises(RuntimeError):
        validate_database_configuration(environment, "sqlite:///local.db", allow_local_testing=True)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_secure_startup_cannot_be_bypassed_by_env_flags(monkeypatch, environment):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_LOCAL_DB_IN_PROD", "1")
    app = create_app(environment=environment, jwt_secret=secrets.token_urlsafe(48),
                     database_url="sqlite:///:memory:")
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        with TestClient(app):
            pass


def test_explicit_test_factory_requires_db_override():
    app = create_app(environment="production", jwt_secret=secrets.token_urlsafe(48),
                     database_url="sqlite:///:memory:", allow_local_db=True)
    with pytest.raises(RuntimeError, match="dependency override"):
        with TestClient(app):
            pass


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_blank_jwt_does_not_use_other_config(monkeypatch, environment):
    valid_secret = secrets.token_urlsafe(48)
    monkeypatch.setattr(settings, "JWT_SECRET", valid_secret)
    monkeypatch.setenv("JWT_SECRET", "")
    with pytest.raises(RuntimeError):
        validate_jwt_secret_configuration(environment)
    with pytest.raises(RuntimeError):
        get_signing_secret(environment)
    monkeypatch.setenv("JWT_SECRET", valid_secret)
    app = create_app(environment=environment, jwt_secret="")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


def test_invalid_runtime_environment_rejected(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "")
    app = create_app()
    with pytest.raises(RuntimeError, match="Invalid ENVIRONMENT"):
        with TestClient(app):
            pass


def test_seed_requires_explicit_opt_in(monkeypatch, auth_db):
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("ALLOW_DEV_DEMO_SEED", "0")
    assert seed_default_users_if_needed(auth_db, environment="development") is False
    assert auth_db.query(User).count() == 0
    monkeypatch.setenv("ALLOW_DEV_DEMO_SEED", "1")
    assert seed_default_users_if_needed(auth_db, environment="development") is True
    assert auth_db.query(User).count() == 4


def test_test_flag_cannot_seed_persistent_db(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "test-local.db"))
    db = sessionmaker(bind=engine)()
    try:
        assert seed_default_users_if_needed(db, environment="development", allow_test_seed=True) is False
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_secure_process_cannot_enable_demo_seeding(monkeypatch, environment):
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("ALLOW_DEV_DEMO_SEED", "1")
    db = MagicMock()
    assert seed_default_users_if_needed(db, environment="development", allow_test_seed=True) is False
    db.query.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_secure_auth_rejects_existing_demo_and_accepts_real_account(monkeypatch, auth_db, environment):
    # Create legacy demo rows intentionally in a local fixture before starting secure policy.
    assert seed_default_users_if_needed(auth_db, environment="development", allow_test_seed=True)
    password = secrets.token_urlsafe(24)
    auth_db.add(User(user_id="secure_fixture", email="secure-fixture@example.invalid", full_name="Secure fixture",
                     hashed_password=get_password_hash(password), role="ANALYST", is_active=True))
    auth_db.commit()
    secret = secrets.token_urlsafe(48)
    app = create_app(environment=environment, jwt_secret=secret,
                     database_url="sqlite:///:memory:", allow_local_db=True)
    app.dependency_overrides[get_db] = lambda: auth_db
    monkeypatch.setenv("ALLOW_DEV_MOCK_AUTH", "1")
    app.state.ALLOW_DEV_MOCK_AUTH = True

    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404
        assert client.get("/api/auth/me", headers={"X-Veridex-Mock-Role":"ADMIN"}).status_code == 401
        demo = client.post("/api/auth/login", json={"email":"analyst@veridex.ai", "password":"password123"})
        assert demo.status_code == 401
        demo_token = create_access_token({"user_id":"usr_analyst_01"}, secret_key=secret, environment=environment)
        assert client.get("/api/auth/me", headers={"Authorization":f"Bearer {demo_token}"}).status_code == 401

        login = client.post("/api/auth/login", json={"email":"secure-fixture@example.invalid", "password":password})
        assert login.status_code == 200
        header = {"Authorization":f"Bearer {login.json()['access_token']}"}
        assert client.get("/api/auth/me", headers=header).json()["user_id"] == "secure_fixture"
        # Signed claim is not authority; database role remains ANALYST.
        claimed_admin = create_access_token({"user_id":"secure_fixture", "role":"ADMIN"}, secret_key=secret, environment=environment)
        assert client.get("/db-status", headers={"Authorization":f"Bearer {claimed_admin}"}).status_code == 403
        for path in ("/tools/decompose", "/api/tools/decompose", "/tools/campaign-impact",
                     "/api/tools/campaign-impact", "/verify", "/api/verify"):
            assert client.post(path, json={}).status_code == 401


def test_zero_lifetime_token_rejected():
    token = create_access_token({"user_id":"fixture"}, expires_delta=timedelta(0))
    with pytest.raises(HTTPException) as error:
        decode_access_token(token)
    assert error.value.status_code == 401


def test_invalid_password_hash_cost_rejected():
    assert verify_password("fixture", "pbkdf2_sha256$2000001$" + "aa"*16 + "$" + "aa"*32) is False


def test_admin_bootstrap_rejects_demo_and_duplicate_email(auth_db):
    password = secrets.token_urlsafe(24)
    with pytest.raises(ValueError, match="Reserved"):
        bootstrap_admin_user(auth_db, "admin@veridex.ai", "Demo admin", password)
    with pytest.raises(ValueError, match="Reserved"):
        bootstrap_admin_user(auth_db, "real@example.invalid", "Admin", password, user_id="usr_admin_01")
    admin = bootstrap_admin_user(auth_db, "real@example.invalid", "Admin", password)
    assert admin.role == "ADMIN" and admin.is_active
    assert verify_password(password, admin.hashed_password)
    with pytest.raises(ValueError, match="already exists"):
        bootstrap_admin_user(auth_db, "REAL@example.invalid", "Duplicate", password)
    assert auth_db.query(User).count() == 1


def test_bootstrap_database_error_redacted(auth_db, monkeypatch):
    def fail():
        raise RuntimeError("fixture-sensitive-error")
    monkeypatch.setattr(auth_db, "commit", fail)
    with pytest.raises(RuntimeError) as error:
        bootstrap_admin_user(auth_db, "error@example.invalid", "Error fixture", secrets.token_urlsafe(24))
    assert "fixture-sensitive-error" not in str(error.value)
    assert auth_db.query(User).count() == 0


@pytest.mark.parametrize("status", ["FAILED", "IN_PROGRESS", "RUNNING", "LIMIT_REACHED"])
def test_service_rejects_ineligible_reviews(test_db_session, status):
    service = InvestigationService(test_db_session)
    inv = service.create_investigation(db=test_db_session, question="Lifecycle gate",
        response=AskResponse(success=True, question="Lifecycle gate", answer="Fixture", claims=[], evidence=[]),
        owner_id="usr_analyst_01")
    inv.status = status
    test_db_session.commit()
    with pytest.raises(ValueError, match="eligible"):
        service.update_review(inv.investigation_id, "APPROVED", reviewer_user_id="usr_reviewer_01")
    assert test_db_session.query(InvestigationReview).filter_by(investigation_id=inv.investigation_id).count() == 0


def test_service_requires_explicit_authorized_review_actor(test_db_session):
    service = InvestigationService(test_db_session)
    inv = service.create_investigation(db=test_db_session, question="Review identity gate",
        response=AskResponse(success=True, question="Review identity gate", answer="Fixture", claims=[], evidence=[]),
        owner_id="usr_analyst_01")
    req = InvestigationReviewCreate(review_status="APPROVED", reviewer_id="usr_admin_01")
    with pytest.raises(ValueError, match="Authenticated reviewer_user_id"):
        service.create_review(test_db_session, inv.investigation_id, req)
    with pytest.raises(ValueError, match="not authorized"):
        service.create_review(test_db_session, inv.investigation_id, req, reviewer_user_id="usr_auditor_01")
    review = service.create_review(test_db_session, inv.investigation_id, req, reviewer_user_id="usr_reviewer_01")
    assert review.reviewer_id == "usr_reviewer_01"

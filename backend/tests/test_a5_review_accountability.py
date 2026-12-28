"""
A5 — Human Approval Accountability verification tests (Track A, Wave 3).

Covers:
  1. Authorized REVIEWER can review an eligible investigation.
  2. Unauthorized ANALYST cannot review (HTTP 403).
  3. Self-review is blocked (HTTP 403).
  4. Spoofed client reviewer_id cannot override authenticated current_user.user_id.
  5. InvestigationReview + InvestigationAuditLog + enterprise AuditLogEntry persistence.
  6. Transaction rollback leaves zero partial review/audit rows on commit failure.
"""

from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token, get_password_hash
from app.core.db import get_db
from app.main import app
from app.models import Base
from app.models.audit_log import AuditLogEntry
from app.models.investigation import (
    Investigation,
    InvestigationAuditLog,
    InvestigationReview,
)
from app.models.user import User
from app.services.investigation_service import InvestigationService


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _ensure_user(db, user_id: str, email: str, role: str) -> User:
    u = db.query(User).filter_by(user_id=user_id).one_or_none()
    if u is None:
        u = User(
            user_id=user_id,
            email=email,
            hashed_password=get_password_hash("StrongTestPass!99"),
            full_name=f"Test {role}",
            role=role,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
    return u


def _auth_header(user: User) -> dict:
    tok = create_access_token({"user_id": user.user_id, "role": user.role, "email": user.email})
    return {"Authorization": f"Bearer {tok}"}


def _create_investigation(db, inv_id: str, owner_id: str, status: str = "COMPLETED") -> Investigation:
    inv = db.query(Investigation).filter_by(investigation_id=inv_id).one_or_none()
    if inv is None:
        inv = Investigation(
            investigation_id=inv_id,
            question="Which region grew fastest?",
            status=status,
            review_status="PENDING",
            owner_id=owner_id,
        )
        db.add(inv)
        db.commit()
        db.refresh(inv)
    return inv


def test_a5_reviewer_approves_and_spoofed_reviewer_id_is_ignored(db_session):
    client = TestClient(app)
    analyst = _ensure_user(db_session, "usr_a5_analyst", "a5_analyst@veridex.test", "ANALYST")
    reviewer = _ensure_user(db_session, "usr_a5_reviewer", "a5_reviewer@veridex.test", "REVIEWER")
    inv = _create_investigation(db_session, "inv_a5_spoof_check", analyst.user_id)

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        resp = client.post(
            f"/api/investigations/{inv.investigation_id}/review",
            headers=_auth_header(reviewer),
            json={
                "review_status": "APPROVED",
                "reviewer_id": "spoofed_admin_user",
                "review_notes": "Evidence checked against SQL.",
            },
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["review_status"] == "APPROVED"
    assert body["latest_review"]["reviewer_id"] == reviewer.user_id
    assert body["latest_review"]["reviewer_id"] != "spoofed_admin_user"

    rev_rows = db_session.query(InvestigationReview).filter_by(investigation_id=inv.investigation_id).all()
    assert len(rev_rows) == 1
    assert rev_rows[0].reviewer_id == reviewer.user_id

    inv_audits = db_session.query(InvestigationAuditLog).filter_by(investigation_id=inv.investigation_id).all()
    assert len(inv_audits) == 1
    assert inv_audits[0].event_type == "HUMAN_REVIEW_UPDATED"

    sec_audits = db_session.query(AuditLogEntry).filter_by(resource_id=inv.investigation_id, action_type="REVIEW_APPROVE").all()
    assert len(sec_audits) >= 1
    assert sec_audits[-1].user_id == reviewer.user_id


def test_a5_analyst_review_forbidden_and_self_review_blocked(db_session):
    client = TestClient(app)
    analyst = _ensure_user(db_session, "usr_a5_analyst2", "a5_analyst2@veridex.test", "ANALYST")
    reviewer = _ensure_user(db_session, "usr_a5_rev_owner", "a5_rev_owner@veridex.test", "REVIEWER")
    inv_analyst = _create_investigation(db_session, "inv_a5_rbac_block", analyst.user_id)
    inv_self = _create_investigation(db_session, "inv_a5_self_block", reviewer.user_id)

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        r_analyst = client.post(
            f"/api/investigations/{inv_analyst.investigation_id}/review",
            headers=_auth_header(analyst),
            json={"review_status": "APPROVED"},
        )
        r_self = client.post(
            f"/api/investigations/{inv_self.investigation_id}/review",
            headers=_auth_header(reviewer),
            json={"review_status": "APPROVED"},
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert r_analyst.status_code == 403
    assert r_self.status_code == 403
    assert "Self-Review Blocked" in r_self.json()["detail"]


def test_a5_update_review_rolls_back_on_commit_failure(db_session):
    analyst = _ensure_user(db_session, "usr_a5_rb_analyst", "a5_rb_analyst@veridex.test", "ANALYST")
    reviewer = _ensure_user(db_session, "usr_a5_rb_rev", "a5_rb_rev@veridex.test", "REVIEWER")
    inv = _create_investigation(db_session, "inv_a5_rollback", analyst.user_id)

    svc = InvestigationService(db_session)
    with patch.object(db_session, "commit", side_effect=RuntimeError("simulated DB failure")):
        with pytest.raises(RuntimeError, match="simulated DB failure"):
            svc.update_review(
                investigation_id=inv.investigation_id,
                review_decision="REJECTED",
                reviewer_notes="Should roll back cleanly.",
                reviewer_user_id=reviewer.user_id,
            )

    db_session.expire_all()
    refreshed = db_session.query(Investigation).filter_by(investigation_id=inv.investigation_id).one()
    assert refreshed.review_status == "PENDING"
    assert db_session.query(InvestigationReview).filter_by(investigation_id=inv.investigation_id).count() == 0
    assert db_session.query(InvestigationAuditLog).filter_by(investigation_id=inv.investigation_id).count() == 0

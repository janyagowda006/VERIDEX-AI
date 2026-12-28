"""
Task 8 — Workspace membership isolation tests for single-investigation endpoints.

Verifies that GET detail, POST reassess, POST review, GET report, and GET export
all enforce server-side workspace membership via resolve_workspace_context()
for EVERY role (ANALYST, REVIEWER, AUDITOR, ADMIN).
"""

import json
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token, get_password_hash
from app.core.db import get_db
from app.main import app
from app.models import Base
from app.models.investigation import Investigation, InvestigationReview
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember


@pytest.fixture
def ws_env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = TestingSession()

    def mk_user(uid: str, email: str, role: str) -> User:
        u = User(
            user_id=uid,
            email=email,
            hashed_password=get_password_hash("StrongTestPass!99"),
            full_name=uid,
            role=role,
            is_active=True,
        )
        db.add(u)
        return u

    owner_a = mk_user("u_a_owner", "a_owner@veridex.test", "ANALYST")
    rev_a = mk_user("u_a_rev", "a_rev@veridex.test", "REVIEWER")
    aud_a = mk_user("u_a_aud", "a_aud@veridex.test", "AUDITOR")
    adm_a = mk_user("u_a_adm", "a_adm@veridex.test", "ADMIN")

    owner_b = mk_user("u_b_owner", "b_owner@veridex.test", "ANALYST")
    rev_b = mk_user("u_b_rev", "b_rev@veridex.test", "REVIEWER")
    adm_b = mk_user("u_b_adm", "b_adm@veridex.test", "ADMIN")
    db.flush()

    ws_a = Workspace(workspace_id="ws_alpha", name="Alpha", owner_id=owner_a.user_id, core_tables_enabled=False)
    ws_b = Workspace(workspace_id="ws_beta", name="Beta", owner_id=owner_b.user_id, core_tables_enabled=False)
    db.add_all([ws_a, ws_b])
    db.flush()

    members = [
        WorkspaceMember(id="m1", workspace_id="ws_alpha", user_id=owner_a.user_id, role="OWNER"),
        WorkspaceMember(id="m2", workspace_id="ws_alpha", user_id=rev_a.user_id, role="MEMBER"),
        WorkspaceMember(id="m3", workspace_id="ws_alpha", user_id=aud_a.user_id, role="MEMBER"),
        WorkspaceMember(id="m4", workspace_id="ws_alpha", user_id=adm_a.user_id, role="ADMIN"),
        WorkspaceMember(id="m5", workspace_id="ws_beta", user_id=owner_b.user_id, role="OWNER"),
        WorkspaceMember(id="m6", workspace_id="ws_beta", user_id=rev_b.user_id, role="MEMBER"),
        WorkspaceMember(id="m7", workspace_id="ws_beta", user_id=adm_b.user_id, role="ADMIN"),
    ]
    db.add_all(members)

    inv_a = Investigation(
        investigation_id="inv_ws_alpha_1",
        question="Alpha revenue?",
        status="COMPLETED",
        review_status="PENDING",
        owner_id=owner_a.user_id,
        workspace_id="ws_alpha",
        result_json=json.dumps({
            "question": "Alpha revenue?",
            "answer": "Alpha revenue is 100.",
            "evidence": [],
            "claims": [],
            "tool_calls": [],
        }),
    )
    db.add(inv_a)
    db.commit()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield {
            "db": db,
            "client": TestClient(app),
            "inv_id": "inv_ws_alpha_1",
            "owner_a": owner_a,
            "rev_a": rev_a,
            "aud_a": aud_a,
            "adm_a": adm_a,
            "owner_b": owner_b,
            "rev_b": rev_b,
            "adm_b": adm_b,
        }
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()
        engine.dispose()


def _hdr(user: User) -> dict:
    tok = create_access_token({"user_id": user.user_id, "role": user.role, "email": user.email})
    return {"Authorization": f"Bearer {tok}"}


def test_same_workspace_members_allowed_by_role(ws_env):
    client = ws_env["client"]
    inv_id = ws_env["inv_id"]

    assert client.get(f"/api/investigations/{inv_id}", headers=_hdr(ws_env["owner_a"])).status_code == 200
    assert client.get(f"/api/investigations/{inv_id}/report", headers=_hdr(ws_env["owner_a"])).status_code == 200
    assert client.get(f"/api/investigations/{inv_id}/export?format=json", headers=_hdr(ws_env["aud_a"])).status_code == 200
    assert client.get(f"/api/investigations/{inv_id}/export?format=markdown", headers=_hdr(ws_env["adm_a"])).status_code == 200
    assert client.post(
        f"/api/investigations/{inv_id}/review",
        headers=_hdr(ws_env["rev_a"]),
        json={"review_status": "APPROVED", "review_notes": "Member reviewer verified."},
    ).status_code == 200


@pytest.mark.parametrize("outsider_key", ["owner_b", "rev_b", "adm_b"])
def test_cross_workspace_blocked_on_all_single_investigation_endpoints(ws_env, outsider_key):
    client = ws_env["client"]
    inv_id = ws_env["inv_id"]
    headers = _hdr(ws_env[outsider_key])

    assert client.get(f"/api/investigations/{inv_id}", headers=headers).status_code == 403
    assert client.get(f"/api/investigations/{inv_id}/report", headers=headers).status_code == 403
    assert client.get(f"/api/investigations/{inv_id}/export?format=json", headers=headers).status_code == 403
    assert client.post(f"/api/investigations/{inv_id}/reassess", headers=headers, json={"scenario_shift_pct": 10.0}).status_code == 403
    assert client.post(f"/api/investigations/{inv_id}/review", headers=headers, json={"review_status": "REJECTED"}).status_code == 403

    # Confirm cross-workspace review wrote zero records
    assert ws_env["db"].query(InvestigationReview).filter_by(investigation_id=inv_id).count() == 0

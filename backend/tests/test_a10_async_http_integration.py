"""
Async httpx integration tests for VERIDEX-AI V2 (A10.2 / REQ-CI-01).

Uses httpx.AsyncClient + ASGITransport directly (avoiding Starlette TestClient
deprecation warnings and Windows Python 3.14 event-loop hangs).
"""

from __future__ import annotations

import os
import tempfile

import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import seed_default_users_if_needed
from app.core.auth import get_password_hash
from app.core.db import get_db
from app.main import create_app
from app.models.business_data import Base
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.authorization import WorkspaceRole
from app.services.data_ingestion import ingest_csv_to_db
from app.services.workspace_service import get_or_create_default_workspace
from scripts.generate_data import generate_synthetic_data


@pytest.fixture(scope="module")
def async_env():
    from app.core.config import settings

    old_env = os.environ.get("ENVIRONMENT")
    old_seed = os.environ.get("ALLOW_DEV_DEMO_SEED")
    old_llm = os.environ.get("LLM_PROVIDER")
    old_settings_llm = settings.LLM_PROVIDER
    os.environ["ENVIRONMENT"] = "development"
    os.environ["ALLOW_DEV_DEMO_SEED"] = "true"
    os.environ["LLM_PROVIDER"] = "mock"
    settings.LLM_PROVIDER = "mock"

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    seed_default_users_if_needed(db, environment="development", allow_test_seed=True)
    with tempfile.TemporaryDirectory() as tmp:
        generate_synthetic_data(seed=42, output_dir=tmp)
        ingest_csv_to_db(tmp, db)

    analyst = db.query(User).filter(User.email == "analyst@veridex.ai").one()
    reviewer = db.query(User).filter(User.email == "reviewer@veridex.ai").one()
    ws_alpha = get_or_create_default_workspace(db, analyst)
    ws_alpha.core_tables_enabled = True
    db.commit()

    if not db.query(WorkspaceMember).filter_by(workspace_id=ws_alpha.workspace_id, user_id=reviewer.user_id).first():
        db.add(
            WorkspaceMember(
                id="mem_async_reviewer_alpha",
                workspace_id=ws_alpha.workspace_id,
                user_id=reviewer.user_id,
                role=WorkspaceRole.MEMBER.value,
            )
        )
        db.commit()

    outsider = User(
        user_id="usr_async_outsider",
        email="async_outsider@veridex.ai",
        hashed_password=get_password_hash("password123"),
        full_name="Async Outsider",
        role="ANALYST",
        is_active=True,
    )
    db.add(outsider)
    db.commit()
    db.refresh(outsider)
    get_or_create_default_workspace(db, outsider)

    app = create_app(environment="development")
    app.dependency_overrides[get_db] = lambda: db

    try:
        yield app
    finally:
        db.close()
        engine.dispose()
        if old_env is None:
            os.environ.pop("ENVIRONMENT", None)
        else:
            os.environ["ENVIRONMENT"] = old_env
        if old_seed is None:
            os.environ.pop("ALLOW_DEV_DEMO_SEED", None)
        else:
            os.environ["ALLOW_DEV_DEMO_SEED"] = old_seed
        if old_llm is None:
            os.environ.pop("LLM_PROVIDER", None)
        else:
            os.environ["LLM_PROVIDER"] = old_llm
        settings.LLM_PROVIDER = old_settings_llm


@pytest.mark.anyio
async def test_async_health_and_unauthenticated_protection(async_env):
    transport = httpx.ASGITransport(app=async_env)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        h = await client.get("/health")
        assert h.status_code == 200
        assert h.headers.get("X-Request-ID")

        # Protected routes must fail closed without a JWT
        for path in ("/api/auth/me", "/api/investigations", "/api/workspaces", "/api/data-sources"):
            r = await client.get(path)
            assert r.status_code == 401, f"Expected 401 for {path}, got {r.status_code}"


@pytest.mark.anyio
async def test_async_full_lifecycle_review_export_and_isolation(async_env):
    transport = httpx.ASGITransport(app=async_env)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        async def login(email: str, password: str) -> dict[str, str]:
            resp = await client.post("/api/auth/login", json={"email": email, "password": password})
            assert resp.status_code == 200
            return {"Authorization": f"Bearer {resp.json()['access_token']}"}

        analyst_h = await login("analyst@veridex.ai", "password123")
        reviewer_h = await login("reviewer@veridex.ai", "password123")
        outsider_h = await login("async_outsider@veridex.ai", "password123")

        me = await client.get("/api/auth/me", headers=analyst_h)
        assert me.status_code == 200
        assert me.json()["user_id"] == "usr_analyst_01"

        ask = await client.post(
            "/api/ask",
            headers=analyst_h,
            json={"question": "What is our gross revenue by region?", "max_turns": 3},
        )
        assert ask.status_code == 200
        inv_id = ask.json().get("investigation_id") or ask.json().get("metadata", {}).get("investigation_id")
        assert inv_id

        # Analyst cannot review (RBAC)
        analyst_rev = await client.post(
            f"/api/investigations/{inv_id}/review",
            headers=analyst_h,
            json={"review_status": "APPROVED"},
        )
        assert analyst_rev.status_code == 403

        # Reviewer approves; reviewer_id is derived from JWT (anti-spoofing)
        rev = await client.post(
            f"/api/investigations/{inv_id}/review",
            headers=reviewer_h,
            json={"review_status": "APPROVED", "reviewer_id": "spoofed_user", "review_notes": "Async httpx verified"},
        )
        assert rev.status_code == 200
        assert rev.json()["latest_review"]["review_status"] == "APPROVED"
        assert rev.json()["latest_review"]["reviewer_id"] == "usr_reviewer_01"
        assert rev.json()["workspace_id"] is not None

        # Analyst cannot export audit packages (RBAC: REVIEWER/AUDITOR/ADMIN only)
        analyst_exp = await client.get(f"/api/investigations/{inv_id}/export?format=json", headers=analyst_h)
        assert analyst_exp.status_code == 403

        # Reviewer exports JSON & Markdown preserving report version contract
        exp_json = await client.get(f"/api/investigations/{inv_id}/export?format=json", headers=reviewer_h)
        assert exp_json.status_code == 200
        assert exp_json.json()["veridex_report_version"] == "1.0"

        exp_md = await client.get(f"/api/investigations/{inv_id}/export?format=markdown", headers=reviewer_h)
        assert exp_md.status_code == 200
        assert inv_id in exp_md.text

        # Outsider workspace is denied on all single-investigation routes
        for method, path in (
            ("GET", f"/api/investigations/{inv_id}"),
            ("GET", f"/api/investigations/{inv_id}/report"),
            ("GET", f"/api/investigations/{inv_id}/export?format=json"),
            ("POST", f"/api/investigations/{inv_id}/reassess"),
            ("POST", f"/api/investigations/{inv_id}/review"),
        ):
            res = await client.request(
                method,
                path,
                headers=outsider_h,
                json={"review_status": "APPROVED", "shift_pct": 10} if method == "POST" else None,
            )
            assert res.status_code in (403, 404), f"Expected 403/404 for {method} {path}, got {res.status_code}"

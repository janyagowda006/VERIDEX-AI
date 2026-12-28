"""
Isolated E2E backend launcher for VERIDEX-AI V2 (A10.1).

Strictly for local/CI browser E2E testing against synthetic data.
Never uses production credentials or production databases.
"""

from __future__ import annotations

import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

# Ensure backend root is importable when executed directly
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _bootstrap_e2e_environment() -> tuple[str, str]:
    tmp_dir = tempfile.mkdtemp(prefix="veridex_e2e_")
    db_path = Path(tmp_dir) / "veridex_e2e.db"

    os.environ.setdefault("ENVIRONMENT", "development")
    os.environ.setdefault("ALLOW_DEV_DEMO_SEED", "true")
    os.environ.setdefault("ALLOW_DEV_MOCK_AUTH", "false")
    os.environ.setdefault("LLM_PROVIDER", "mock")
    os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(48))
    os.environ.setdefault("FRONTEND_ORIGIN", "http://127.0.0.1:4173,http://localhost:4173")
    os.environ["DATABASE_URL"] = os.environ.get("E2E_DATABASE_URL") or f"sqlite:///{db_path.as_posix()}"

    return tmp_dir, os.environ["DATABASE_URL"]


def _seed_e2e_database() -> None:
    from sqlalchemy.orm import sessionmaker

    from alembic import command
    from alembic.config import Config
    from app.api.deps import seed_default_users_if_needed
    from app.core.auth import get_password_hash
    from app.core.db import engine
    from app.models.user import User
    from app.models.workspace import Workspace, WorkspaceMember
    from app.schemas.authorization import WorkspaceRole
    from app.services.data_ingestion import ingest_csv_to_db
    from app.services.workspace_service import get_or_create_default_workspace
    from scripts.generate_data import generate_synthetic_data

    # Run real forward Alembic migrations for clean schema parity
    alembic_ini = BACKEND_ROOT / "alembic.ini"
    if alembic_ini.exists():
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
        cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
        command.upgrade(cfg, "head")

    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        seeded = seed_default_users_if_needed(db, environment="development", allow_test_seed=False)
        if not seeded:
            raise RuntimeError("Failed to seed E2E accounts (ensure ENVIRONMENT=development and ALLOW_DEV_DEMO_SEED=true on local/CI DB).")

        # Populate synthetic retail dataset once
        from app.models.business_data import Customer

        if db.query(Customer).count() == 0:
            with tempfile.TemporaryDirectory(prefix="veridex_e2e_csv_") as csv_tmp:
                generate_synthetic_data(seed=42, output_dir=csv_tmp)
                ingest_csv_to_db(csv_tmp, db)

        # Ensure default workspace for analyst has core_tables_enabled=True
        # and reviewer is a member so HITL approval works across accounts.
        analyst = db.query(User).filter(User.email == "analyst@veridex.ai").one()
        reviewer = db.query(User).filter(User.email == "reviewer@veridex.ai").one()
        auditor = db.query(User).filter(User.email == "auditor@veridex.ai").one()

        ws_alpha = get_or_create_default_workspace(db, analyst)
        ws_alpha.core_tables_enabled = True
        db.commit()

        for shared_user in (reviewer, auditor):
            exists = (
                db.query(WorkspaceMember)
                .filter(
                    WorkspaceMember.workspace_id == ws_alpha.workspace_id,
                    WorkspaceMember.user_id == shared_user.user_id,
                )
                .first()
            )
            if not exists:
                db.add(
                    WorkspaceMember(
                        id=f"mem_{ws_alpha.workspace_id[:8]}_{shared_user.user_id}",
                        workspace_id=ws_alpha.workspace_id,
                        user_id=shared_user.user_id,
                        role=WorkspaceRole.MEMBER.value,
                    )
                )
        db.commit()

        # Provision an isolated second-tenant user in a separate workspace for negative E2E checks
        outsider = db.query(User).filter(User.email == "outsider@veridex.ai").first()
        if not outsider:
            outsider = User(
                user_id="usr_outsider_e2e",
                email="outsider@veridex.ai",
                hashed_password=get_password_hash("password123"),
                full_name="Eve Outsider",
                role="ANALYST",
                is_active=True,
            )
            db.add(outsider)
            db.commit()
            db.refresh(outsider)

        ws_beta = db.query(Workspace).filter(Workspace.owner_id == outsider.user_id).first()
        if not ws_beta:
            ws_beta = get_or_create_default_workspace(db, outsider)
            ws_beta.core_tables_enabled = False
            db.commit()
    finally:
        db.close()


def main() -> None:
    tmp_dir, _db_url = _bootstrap_e2e_environment()
    port = int(os.environ.get("E2E_BACKEND_PORT", "8000"))
    try:
        _seed_e2e_database()
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_level="warning")
    finally:
        if not os.environ.get("E2E_DATABASE_URL"):
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()

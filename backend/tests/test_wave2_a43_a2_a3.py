"""Track A Wave 2 tests for A4.3 (003 migration), A2 (workspace/C4 isolation), and A3 (ingestion/CRUD)."""

from datetime import datetime, timezone
import io
from unittest.mock import patch

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import seed_default_users_if_needed
from app.core.auth import create_access_token, get_password_hash
from app.core.db import get_db
from app.main import create_app
from app.models import Base, DatasetRegistry, User, Workspace
from app.services.data_ingestion import process_uploaded_dataset
from app.services.schema_introspection import get_database_schema
from app.services.workspace_service import (
    get_or_create_default_workspace,
    resolve_authorized_data_context,
)


def _make_wave2_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()
    now = datetime.now(timezone.utc)
    u1 = User(
        user_id="usr_a",
        email="alice@example.com",
        hashed_password=get_password_hash("StrongPass!1"),
        full_name="Alice",
        role="ANALYST",
        is_active=True,
        created_at=now,
    )
    u2 = User(
        user_id="usr_b",
        email="bob@example.com",
        hashed_password=get_password_hash("StrongPass!2"),
        full_name="Bob",
        role="ANALYST",
        is_active=True,
        created_at=now,
    )
    db.add_all([u1, u2])
    db.commit()
    return engine, db, u1, u2


def _bearer(user: User) -> dict:
    token = create_access_token(
        {"user_id": user.user_id, "email": user.email, "role": user.role},
        environment="development",
    )
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# A4.3 — Forward Migration 002 -> 003 & Legacy Quarantine
# ---------------------------------------------------------------------------


def test_a43_migration_002_to_003_preserves_legacy_rows_and_quarantines_workspace(tmp_path, monkeypatch):
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "a43.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)

    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.attributes["configure_logger"] = False

    command.upgrade(cfg, "002_reconcile_schema_drift")
    engine = create_engine(db_url)
    try:
        now = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc).isoformat()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (user_id, email, hashed_password, full_name, role, is_active, created_at) "
                    "VALUES ('u1', 'u1@example.com', 'pw', 'U1', 'ANALYST', 1, :now)"
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO investigations (investigation_id, question, status, review_status, created_at, owner_id) "
                    "VALUES ('inv-leg', 'Legacy Q', 'COMPLETED', 'PENDING', :now, 'u1')"
                ),
                {"now": now},
            )

        command.upgrade(cfg, "003_v2_workspaces_datasets")
        insp = inspect(engine)
        assert {"workspaces", "workspace_members", "dataset_registry"}.issubset(set(insp.get_table_names()))
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "003_v2_workspaces_datasets"
            # Legacy investigation preserved with workspace_id=NULL (quarantined)
            ws_val = conn.execute(
                text("SELECT workspace_id FROM investigations WHERE investigation_id='inv-leg'")
            ).scalar()
            assert ws_val is None

        # Downgrade 003 -> 002 -> 003 preserves legacy rows
        command.downgrade(cfg, "002_reconcile_schema_drift")
        assert "workspaces" not in inspect(engine).get_table_names()
        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM investigations")).scalar() == 1
        command.upgrade(cfg, "head")
        assert "dataset_registry" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# A2 — Workspace Isolation, Real C4 Resolver & Schema Introspection
# ---------------------------------------------------------------------------


def test_a2_default_workspace_core_tables_disabled_and_cross_workspace_denied():
    engine, db, u1, u2 = _make_wave2_db()
    app = create_app(environment="development")
    app.dependency_overrides[get_db] = lambda: db
    try:
        ws1 = get_or_create_default_workspace(db, u1)
        ws2 = get_or_create_default_workspace(db, u2)
        assert ws1.workspace_id != ws2.workspace_id
        assert ws1.core_tables_enabled is False

        # C4 context starts empty (no core tables, no uploads)
        ctx1 = resolve_authorized_data_context(db, u1)
        assert ctx1.allowed_tables == ()
        assert ctx1.core_tables_enabled is False

        # Upload CSV as Alice into Alice's workspace
        with TestClient(app) as client:
            up = client.post(
                "/api/data-sources/upload",
                headers=_bearer(u1),
                files={"file": ("alice_sales.csv", b"region,amount\nNorth,100\n", "text/csv")},
            )
            assert up.status_code == 201, up.text
            alice_table = up.json()["table_name"]
            alice_ds_id = up.json()["dataset_id"]
            assert up.json()["column_count"] == 2
            assert up.json()["row_count"] == 1

            # Alice sees ONLY her uploaded table in schema and dataset list
            sc_a = client.get("/api/tools/sql-schema", headers=_bearer(u1))
            assert sc_a.status_code == 200
            assert [t["name"] for t in sc_a.json()["tables"]] == [alice_table]

            ds_a = client.get("/api/data-sources", headers=_bearer(u1))
            assert ds_a.status_code == 200
            assert [d["dataset_id"] for d in ds_a.json()] == [alice_ds_id]

            # Bob cannot see Alice's dataset or schema
            sc_b = client.get("/api/tools/sql-schema", headers=_bearer(u2))
            assert sc_b.status_code == 200
            assert sc_b.json()["tables"] == []

            ds_b = client.get("/api/data-sources", headers=_bearer(u2))
            assert ds_b.status_code == 200
            assert ds_b.json() == []

            # Cross-workspace header attempts MUST return 403
            assert client.get(
                "/api/data-sources",
                headers={**_bearer(u2), "X-Workspace-Id": ws1.workspace_id},
            ).status_code == 403
            assert client.get(
                "/api/tools/sql-schema",
                headers={**_bearer(u2), "X-Workspace-Id": ws1.workspace_id},
            ).status_code == 403
            assert client.post(
                "/api/tools/sql-query",
                headers={**_bearer(u2), "X-Workspace-Id": ws1.workspace_id},
                json={"sql": f"SELECT * FROM {alice_table}", "max_rows": 10},
            ).status_code == 403
            assert client.get(
                f"/api/investigations?workspace_id={ws1.workspace_id}",
                headers=_bearer(u2),
            ).status_code == 403

            # Empty C4 fails closed on POST /api/tools/sql-query
            denied_sql = client.post(
                "/api/tools/sql-query",
                headers=_bearer(u2),
                json={"sql": "SELECT 1", "max_rows": 5},
            )
            assert denied_sql.status_code == 200
            assert denied_sql.json()["success"] is False
            assert denied_sql.json()["error_type"] == "UNAUTHORIZED_TABLE"

            # Bob cannot delete Alice's dataset
            assert client.delete(f"/api/data-sources/{alice_ds_id}", headers=_bearer(u2)).status_code == 404

            # Alice can delete her own dataset and table is dropped
            del_res = client.delete(f"/api/data-sources/{alice_ds_id}", headers=_bearer(u1))
            assert del_res.status_code == 200
            assert alice_table not in inspect(engine).get_table_names()
            assert db.query(DatasetRegistry).filter_by(dataset_id=alice_ds_id).first() is None
    finally:
        db.close()
        engine.dispose()


def test_a2_schema_introspection_fails_closed_on_error():
    engine, db, u1, _ = _make_wave2_db()
    try:
        assert get_database_schema(db).tables == []
        ws = get_or_create_default_workspace(db, u1)
        ws.core_tables_enabled = True
        db.commit()
        ctx = resolve_authorized_data_context(db, u1)
        assert "customers" in ctx.allowed_tables
        with patch("app.services.schema_introspection.inspect", side_effect=RuntimeError("boom")):
            assert get_database_schema(db, auth_context=ctx).tables == []
    finally:
        db.close()
        engine.dispose()


# ---------------------------------------------------------------------------
# A3 — Multi-Sheet Excel, Encoding Fallback, Formula Neutralization, Atomicity
# ---------------------------------------------------------------------------


def test_a3_multisheet_excel_skips_empty_and_neutralizes_formulas():
    engine, db, u1, _ = _make_wave2_db()
    try:
        ws = get_or_create_default_workspace(db, u1)
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            pd.DataFrame({"note": ["@SUM(1,2)", "ok"], "amount": [10.5, -2.0]}).to_excel(
                writer, index=False, sheet_name="Sales"
            )
            pd.DataFrame({"item": ["A", "B"], "qty": [1, 3]}).to_excel(
                writer, index=False, sheet_name="Inventory"
            )
            pd.DataFrame(columns=["empty_col"]).to_excel(writer, index=False, sheet_name="Blank")

        res = process_uploaded_dataset(
            file_bytes=buf.getvalue(),
            filename="workbook.xlsx",
            db=db,
            workspace_id=ws.workspace_id,
            owner_id=u1.user_id,
        )
        assert len(res["sheets"]) == 2
        assert {s["sheet_name"] for s in res["sheets"]} == {"Sales", "Inventory"}
        assert all(s["column_count"] == 2 and s["row_count"] == 2 for s in res["sheets"])

        sales_tbl = next(s["table_name"] for s in res["sheets"] if s["sheet_name"] == "Sales")
        with engine.connect() as conn:
            rows = conn.execute(text(f'SELECT note, amount FROM "{sales_tbl}"')).fetchall()
        assert rows[0][0] == "'@SUM(1,2)"
        assert rows[0][1] == pytest.approx(10.5)
        assert rows[1][1] == pytest.approx(-2.0)  # Numeric negative preserved!

        # Also verify CSV '=' / '+' / '@' formula prefixes neutralized while numbers remain numeric
        csv_res = process_uploaded_dataset(
            file_bytes=b"note,val\n=CMD|' /C calc'!A0,-5.5\n+1+1,12\n",
            filename="formulas.csv",
            db=db,
            workspace_id=ws.workspace_id,
            owner_id=u1.user_id,
        )
        with engine.connect() as conn:
            c_rows = conn.execute(text(f'SELECT note, val FROM "{csv_res["table_name"]}"')).fetchall()
        assert c_rows[0][0] == "'=CMD|' /C calc'!A0"
        assert c_rows[0][1] == pytest.approx(-5.5)
        assert c_rows[1][0] == "'+1+1"
        assert c_rows[1][1] == pytest.approx(12)
    finally:
        db.close()
        engine.dispose()


def test_a3_csv_latin1_fallback_mime_check_and_unique_collision_resistance():
    engine, db, u1, _ = _make_wave2_db()
    try:
        ws = get_or_create_default_workspace(db, u1)
        latin1_bytes = "city,sales\nZürich,120\n".encode("latin-1")

        r1 = process_uploaded_dataset(
            latin1_bytes, "cities.csv", db, workspace_id=ws.workspace_id, owner_id=u1.user_id, content_type="text/csv"
        )
        r2 = process_uploaded_dataset(
            latin1_bytes, "cities.csv", db, workspace_id=ws.workspace_id, owner_id=u1.user_id, content_type="text/csv"
        )
        # Never replaces existing table
        assert r1["table_name"] != r2["table_name"]
        assert r1["column_count"] == 2 and r1["row_count"] == 1

        # Reject mismatched dangerous MIME type
        with pytest.raises(ValueError, match="Unsupported MIME type"):
            process_uploaded_dataset(
                b"a,b\n1,2\n", "evil.csv", db, workspace_id=ws.workspace_id, owner_id=u1.user_id, content_type="text/html"
            )
    finally:
        db.close()
        engine.dispose()


def test_a3_atomic_rollback_drops_table_if_registry_commit_fails():
    engine, db, u1, _ = _make_wave2_db()
    try:
        ws = get_or_create_default_workspace(db, u1)
        before_tables = set(inspect(engine).get_table_names())
        with patch.object(db, "commit", side_effect=RuntimeError("db commit fail")):
            with pytest.raises(ValueError, match="Database ingestion error"):
                process_uploaded_dataset(
                    b"a,b\n1,2\n",
                    "rollback_me.csv",
                    db,
                    workspace_id=ws.workspace_id,
                    owner_id=u1.user_id,
                )
        after_tables = set(inspect(engine).get_table_names())
        assert after_tables == before_tables
        assert db.query(DatasetRegistry).count() == 0
    finally:
        db.close()
        engine.dispose()

"""Alembic forward migration tests for A4.1 schema-drift reconciliation."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.models import Base, Investigation, InvestigationAuditLog

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ALEMBIC_DIR = BACKEND_DIR / "alembic"

EXPECTED_TABLES = {
    "alembic_version",
    "audit_logs",
    "customers",
    "dataset_registry",
    "investigation_audit_logs",
    "investigation_reviews",
    "investigation_turns",
    "investigations",
    "order_items",
    "orders",
    "products",
    "users",
    "workspace_members",
    "workspaces",
}


def _make_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    return cfg


def _get_version(engine) -> str | None:
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _seed_revision_001_data(engine) -> None:
    """Populate pre-existing data under 001_initial_schema, including NULL review_status."""
    now = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc).isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO users (user_id, email, hashed_password, full_name, role, is_active, created_at)
                VALUES ('usr-1', 'analyst@example.com', 'hashed-pw', 'Test Analyst', 'ANALYST', 1, :now)
                """
            ),
            {"now": now},
        )
        conn.execute(
            text(
                """
                INSERT INTO customers (customer_id, customer_name, region, customer_segment, signup_date, acquisition_channel)
                VALUES ('cust-1', 'Acme', 'North', 'Enterprise', '2026-01-15', 'Direct')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO products (product_id, product_name, category, unit_price, cost_per_unit)
                VALUES ('prod-1', 'Widget', 'Hardware', 100.00, 40.00)
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO orders (order_id, customer_id, order_date, sales_channel, order_status, discount)
                VALUES ('ord-1', 'cust-1', '2026-06-01', 'Online', 'Completed', 0.05)
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO order_items (order_item_id, order_id, product_id, quantity, unit_price)
                VALUES ('oi-1', 'ord-1', 'prod-1', 2, 100.00)
                """
            )
        )
        # Seed NULL, PENDING, APPROVED, REJECTED, FLAGGED rows.
        investigations = [
            ("inv-null-1", "Why did Q3 dip?", "COMPLETED", None),
            ("inv-null-2", "Why did Q4 spike?", "COMPLETED", None),
            ("inv-pending", "Pending review check", "COMPLETED", "PENDING"),
            ("inv-approved", "Approved check", "COMPLETED", "APPROVED"),
            ("inv-rejected", "Rejected check", "COMPLETED", "REJECTED"),
            ("inv-flagged", "Flagged check", "REQUIRES_REVIEW", "FLAGGED"),
        ]
        for inv_id, question, status, review_status in investigations:
            conn.execute(
                text(
                    """
                    INSERT INTO investigations (
                        investigation_id, question, status, review_status, created_at, owner_id
                    ) VALUES (:id, :q, :s, :rs, :now, 'usr-1')
                    """
                ),
                {"id": inv_id, "q": question, "s": status, "rs": review_status, "now": now},
            )
        conn.execute(
            text(
                """
                INSERT INTO investigation_reviews (
                    review_id, investigation_id, review_status, reviewer_id, review_notes, reviewed_at
                ) VALUES ('rev-1', 'inv-approved', 'APPROVED', 'usr-rev-1', 'Verified', :now)
                """
            ),
            {"now": now},
        )
        conn.execute(
            text(
                """
                INSERT INTO investigation_turns (
                    turn_id, investigation_id, turn_number, user_question, execution_time_ms, result_json, created_at
                ) VALUES ('turn-1', 'inv-null-1', 1, 'Why did Q3 dip?', 125.5, '{}', :now)
                """
            ),
            {"now": now},
        )
        conn.execute(
            text(
                """
                INSERT INTO audit_logs (
                    id, timestamp, user_id, user_role, action_type, resource_id, status, ip_address, details
                ) VALUES ('aud-1', :now, 'usr-1', 'ANALYST', 'LOGIN', NULL, 'SUCCESS', '10.0.0.1', 'ok')
                """
            ),
            {"now": now},
        )


def test_migration_chain_single_head_preserves_001():
    cfg = _make_config("sqlite:///:memory:")
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["003_v2_workspaces_datasets"]
    rev_003 = script.get_revision("003_v2_workspaces_datasets")
    assert rev_003.down_revision == "002_reconcile_schema_drift"
    rev_002 = script.get_revision("002_reconcile_schema_drift")
    assert rev_002.down_revision == "001_initial_schema"
    rev_001 = script.get_revision("001_initial_schema")
    assert rev_001.down_revision is None


def test_fresh_database_upgrade_to_head(tmp_path, monkeypatch):
    db_file = tmp_path / "fresh.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)

    cfg = _make_config(db_url)
    command.upgrade(cfg, "002_reconcile_schema_drift")

    engine = create_engine(db_url)
    try:
        assert _get_version(engine) == "002_reconcile_schema_drift"

        inspector = inspect(engine)
        # Check schema table sets explicitly at revision 002 before upgrading to 003
        assert "investigation_audit_logs" in inspector.get_table_names()

        # investigation_audit_logs columns, PK, FK, indexes
        ial_cols = {c["name"]: c for c in inspector.get_columns("investigation_audit_logs")}
        assert set(ial_cols.keys()) == {
            "audit_id",
            "investigation_id",
            "event_type",
            "review_status",
            "reviewer_notes",
            "created_at",
            "event_metadata_json",
        }
        assert ial_cols["audit_id"]["nullable"] is False
        assert ial_cols["investigation_id"]["nullable"] is False
        assert ial_cols["event_type"]["nullable"] is False
        assert ial_cols["created_at"]["nullable"] is False
        assert ial_cols["review_status"]["nullable"] is True
        assert ial_cols["reviewer_notes"]["nullable"] is True
        assert ial_cols["event_metadata_json"]["nullable"] is True

        ial_pk = inspector.get_pk_constraint("investigation_audit_logs")
        assert ial_pk["constrained_columns"] == ["audit_id"]

        ial_fks = inspector.get_foreign_keys("investigation_audit_logs")
        assert len(ial_fks) == 1
        assert ial_fks[0]["referred_table"] == "investigations"
        assert ial_fks[0]["constrained_columns"] == ["investigation_id"]
        assert ial_fks[0]["options"].get("ondelete") == "CASCADE"

        ial_indexes = {idx["name"] for idx in inspector.get_indexes("investigation_audit_logs")}
        assert ial_indexes == {
            "ix_investigation_audit_logs_audit_id",
            "ix_investigation_audit_logs_investigation_id",
            "ix_investigation_audit_logs_event_type",
            "ix_investigation_audit_logs_created_at",
        }

        # Missing ORM indexes added
        review_indexes = {idx["name"] for idx in inspector.get_indexes("investigation_reviews")}
        assert "ix_investigation_reviews_reviewed_at" in review_indexes

        turn_indexes = {idx["name"] for idx in inspector.get_indexes("investigation_turns")}
        assert "ix_investigation_turns_created_at" in turn_indexes

        # investigations.review_status is NOT NULL with default
        inv_cols = {c["name"]: c for c in inspector.get_columns("investigations")}
        assert inv_cols["review_status"]["nullable"] is False

        # Compare metadata against head (003_v2_workspaces_datasets)
        command.upgrade(cfg, "head")
        assert _get_version(engine) == "003_v2_workspaces_datasets"
        inspector = inspect(engine)
        # Check schema table sets explicitly at revision 002 before upgrading to 003
        assert "investigation_audit_logs" in inspector.get_table_names()
        with engine.connect() as conn:
            mc = MigrationContext.configure(conn, opts={"compare_type": True})
            diffs = compare_metadata(mc, Base.metadata)
        unexpected_diffs = [
            d for d in diffs
            if not (
                isinstance(d, tuple)
                and d[0] in ("remove_fk", "add_fk")
                and d[1].table.name in ("investigation_reviews", "investigation_turns")
            )
        ]
        assert unexpected_diffs == [], f"Unexpected schema drift after 002: {unexpected_diffs}"

        # ORM round-trip for Investigation + InvestigationAuditLog
        Session = sessionmaker(bind=engine)
        with Session() as session:
            inv = Investigation(
                investigation_id="inv-orm-1",
                question="Does ORM round-trip work?",
                status="COMPLETED",
            )
            audit = InvestigationAuditLog(
                audit_id="ial-1",
                investigation_id="inv-orm-1",
                event_type="CREATED",
                review_status="PENDING",
                reviewer_notes="Auto-created",
                event_metadata_json={"source": "test"},
            )
            session.add_all([inv, audit])
            session.commit()

            fetched = session.get(Investigation, "inv-orm-1")
            assert fetched.review_status == "PENDING"
            assert len(fetched.audit_logs) == 1
            assert fetched.audit_logs[0].event_metadata_json == {"source": "test"}
    finally:
        engine.dispose()


@pytest.mark.parametrize("enforce_fk_pragma", [False, True])
def test_upgrade_from_001_preserves_data_and_backfills_null_review_status(
    tmp_path, monkeypatch, enforce_fk_pragma
):
    db_file = tmp_path / f"upgrade_fk_{int(enforce_fk_pragma)}.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)

    cfg = _make_config(db_url)
    command.upgrade(cfg, "001_initial_schema")

    engine = create_engine(db_url)
    if enforce_fk_pragma:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    try:
        assert _get_version(engine) == "001_initial_schema"
        _seed_revision_001_data(engine)

        # Upgrade via provided connection when testing PRAGMA foreign_keys=ON
        if enforce_fk_pragma:
            with engine.connect() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "002_reconcile_schema_drift")
                fk_after = conn.execute(text("PRAGMA foreign_keys")).scalar()
                assert fk_after == 1
        else:
            command.upgrade(cfg, "002_reconcile_schema_drift")

        assert _get_version(engine) == "002_reconcile_schema_drift"

        with engine.connect() as conn:
            # Verify NULL review_status backfilled to PENDING and non-NULL preserved
            rows = dict(
                conn.execute(
                    text("SELECT investigation_id, review_status FROM investigations")
                ).fetchall()
            )
            assert rows == {
                "inv-null-1": "PENDING",
                "inv-null-2": "PENDING",
                "inv-pending": "PENDING",
                "inv-approved": "APPROVED",
                "inv-rejected": "REJECTED",
                "inv-flagged": "FLAGGED",
            }

            # Verify all related records survived without cascade deletion or data loss
            assert conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM customers")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM products")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM order_items")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM investigation_reviews")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM investigation_turns")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM audit_logs")).scalar() == 1

            # Verify default applies when omitting review_status
            now = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc).isoformat()
            conn.execute(
                text(
                    """
                    INSERT INTO investigations (investigation_id, question, status, created_at)
                    VALUES ('inv-default', 'Default check', 'IN_PROGRESS', :now)
                    """
                ),
                {"now": now},
            )
            assert (
                conn.execute(
                    text("SELECT review_status FROM investigations WHERE investigation_id='inv-default'")
                ).scalar()
                == "PENDING"
            )
            conn.commit()

        # Verify NOT NULL constraint is enforced on investigations.review_status
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        INSERT INTO investigations (investigation_id, question, status, review_status, created_at)
                        VALUES ('inv-bad-null', 'Must fail', 'IN_PROGRESS', NULL, :now)
                        """
                    ),
                    {"now": datetime.now(timezone.utc).isoformat()},
                )
    finally:
        engine.dispose()


def test_downgrade_and_reupgrade_roundtrip(tmp_path, monkeypatch):
    db_file = tmp_path / "roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)

    cfg = _make_config(db_url)
    command.upgrade(cfg, "001_initial_schema")
    engine = create_engine(db_url)
    try:
        _seed_revision_001_data(engine)
        command.upgrade(cfg, "002_reconcile_schema_drift")
        assert _get_version(engine) == "002_reconcile_schema_drift"

        command.downgrade(cfg, "001_initial_schema")
        assert _get_version(engine) == "001_initial_schema"
        inspector = inspect(engine)
        assert "investigation_audit_logs" not in inspector.get_table_names()
        assert "ix_investigation_reviews_reviewed_at" not in {
            i["name"] for i in inspector.get_indexes("investigation_reviews")
        }
        assert "ix_investigation_turns_created_at" not in {
            i["name"] for i in inspector.get_indexes("investigation_turns")
        }
        inv_cols = {c["name"]: c for c in inspector.get_columns("investigations")}
        assert inv_cols["review_status"]["nullable"] is True
        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM investigations")).scalar() == 6
            assert conn.execute(text("SELECT COUNT(*) FROM investigation_reviews")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM investigation_turns")).scalar() == 1

        # Re-upgrade cleanly
        command.upgrade(cfg, "002_reconcile_schema_drift")
        assert _get_version(engine) == "002_reconcile_schema_drift"
        inspector = inspect(engine)
        assert "investigation_audit_logs" in inspector.get_table_names()
        assert {c["name"]: c for c in inspector.get_columns("investigations")}["review_status"]["nullable"] is False
    finally:
        engine.dispose()


def test_alembic_env_rejects_empty_url(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DATABASE_URL", "   ")
    cfg = _make_config("driver://user:pass@localhost/dbname")
    with pytest.raises(RuntimeError, match="missing or empty"):
        command.upgrade(cfg, "head", sql=True)


@pytest.mark.parametrize(
    "bad_url",
    [
        "sqlite:///local.db",
        "postgresql+psycopg2://realuser:SuperSecret!@localhost:5432/prod_db",
        "postgresql+psycopg2://veridex:veridex_pass@db.example.com:5432/prod_db",
    ],
)
def test_alembic_env_rejects_insecure_url_in_production(monkeypatch, bad_url):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", bad_url)
    cfg = _make_config("driver://user:pass@localhost/dbname")
    with pytest.raises(RuntimeError, match="CRITICAL SECURITY CONFIGURATION ERROR") as exc_info:
        command.upgrade(cfg, "head", sql=True)
    assert "SuperSecret!" not in str(exc_info.value)
    assert "veridex_pass" not in str(exc_info.value)


def test_alembic_offline_postgresql_sql_and_percent_encoded_password(monkeypatch, capsys):
    url = "postgresql+psycopg2://migrator:p%40ssword%21@db.example.com:5432/veridex_prod"
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", url)

    cfg = _make_config("driver://user:pass@localhost/dbname")
    command.upgrade(cfg, "001_initial_schema:002_reconcile_schema_drift", sql=True)

    sql_output = capsys.readouterr().out
    assert "CREATE TABLE investigation_audit_logs" in sql_output
    assert "UPDATE investigations SET review_status='PENDING' WHERE investigations.review_status IS NULL" in sql_output
    assert "ALTER TABLE investigations ALTER COLUMN review_status SET NOT NULL" in sql_output
    assert "CREATE INDEX ix_investigation_reviews_reviewed_at" in sql_output
    assert "CREATE INDEX ix_investigation_turns_created_at" in sql_output
    assert "p@ssword!" not in sql_output
    assert "p%40ssword%21" not in sql_output

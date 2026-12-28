"""
VERIDEX-AI V2 — Turnkey Live PostgreSQL 16 Verification Runner for J1.

This script is intentionally NOT named ``test_*.py`` so pytest does not collect
it as a skipped test when no isolated PostgreSQL 16 database is available.

Usage (isolated non-production PostgreSQL 16 database ONLY):
    $env:TEST_POSTGRES_RO_URL = "postgresql+psycopg2://veridex_ro:<pwd>@<host>:5432/veridex_test"
    backend\\.venv\\Scripts\\python.exe backend/tests/verify_j1_pg16_live.py

Prerequisites (run as DB admin on the isolated test DB first):
    - Tables public.customers, public.products, public.orders, public.order_items
      populated with synthetic test data.
    - Internal table public.users present (for denial verification).
    - Role veridex_ro configured with:
        search_path = public
        default_transaction_read_only = on
        statement_timeout = '3000ms'
        SELECT ONLY on approved analytical tables; ZERO grants on internal tables.

NEVER run against production credentials or production business data.
"""

import os
import sys
import time
from pathlib import Path
from typing import Callable, List, Tuple

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.schemas.authorization import AuthorizedDataContext
from app.schemas.sql_tool import SQLQueryRequest
from app.tools.sql_tool import execute_read_only_sql


def _assert_no_leaks(msg: str, url: str) -> None:
    lower = (msg or "").lower()
    for bad in ("postgresql://", "psycopg2", "password", "traceback", "/etc/", "c:\\"):
        if bad in lower:
            raise AssertionError(f"Sanitized error leaked forbidden token {bad!r}: {msg!r}")
    if "@" in url:
        creds_host = url.split("://", 1)[-1].split("/", 1)[0]
        for part in creds_host.replace(":", "@").split("@"):
            if part and len(part) >= 4 and part.lower() in lower:
                raise AssertionError(f"Sanitized error leaked connection segment: {msg!r}")


def run_live_verification(db_url: str) -> int:
    if not db_url.startswith("postgresql"):
        print("ABORT: TEST_POSTGRES_RO_URL must be a PostgreSQL URL.", file=sys.stderr)
        return 2

    engine = create_engine(db_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    auto_engine = create_engine(db_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    AutoSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=auto_engine)

    ctx = AuthorizedDataContext(
        workspace_id="ws_pg16_verify",
        user_id="usr_pg16_verify",
        allowed_tables=("customers", "products", "orders", "order_items"),
        core_tables_enabled=True,
    )

    checks: List[Tuple[str, Callable[[], None]]] = []

    def check(name: str):
        def _wrap(fn: Callable[[], None]):
            checks.append((name, fn))
            return fn
        return _wrap

    @check("1. Role search_path == public")
    def _():
        with SessionLocal() as db:
            sp = db.execute(text("SHOW search_path")).scalar()
            assert str(sp).strip() == "public", f"Expected search_path='public', got {sp!r}"

    @check("2. Role default_transaction_read_only == on")
    def _():
        with SessionLocal() as db:
            ro = db.execute(text("SHOW default_transaction_read_only")).scalar()
            assert str(ro).strip().lower() == "on", f"Expected default_transaction_read_only='on', got {ro!r}"

    @check("3. Role statement_timeout == 3s")
    def _():
        with SessionLocal() as db:
            st = db.execute(text("SHOW statement_timeout")).scalar()
            assert str(st).strip() in ("3s", "3000ms"), f"Expected 3s/3000ms, got {st!r}"

    @check("4. SELECT on authorized table succeeds")
    def _():
        with SessionLocal() as db:
            res = execute_read_only_sql(
                db,
                SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 3", max_rows=10),
                auth_context=ctx,
            )
            assert res.success is True, res.error_message
            assert 0 < res.row_count <= 3

    @check("5. SET LOCAL statement_timeout = 3000 & real query cancellation + recovery")
    def _():
        # Uses an expensive self-recursive CTE (allowed by J1) — NOT pg_sleep (blocked by J1).
        slow_sql = (
            "WITH RECURSIVE spin AS ("
            "  SELECT 1 AS n UNION ALL SELECT n + 1 FROM spin WHERE n < 200000000"
            ") SELECT COUNT(*) AS cnt FROM spin"
        )
        t0 = time.perf_counter()
        with SessionLocal() as db:
            res = execute_read_only_sql(
                db,
                SQLQueryRequest(sql=slow_sql, max_rows=5),
                auth_context=ctx,
                _timeout_seconds=0.5,
            )
            elapsed = time.perf_counter() - t0
            assert res.success is False, "Expected timeout failure"
            assert res.error_type == "TIMEOUT", f"Expected TIMEOUT, got {res.error_type}: {res.error_message}"
            assert elapsed < 3.5, f"Cancellation took too long: {elapsed:.2f}s"
            _assert_no_leaks(res.error_message or "", db_url)

            # Session recovery after timeout rollback
            after = execute_read_only_sql(
                db,
                SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1", max_rows=5),
                auth_context=ctx,
            )
            assert after.success is True, f"Session failed to recover: {after.error_message}"

    @check("6. Autocommit connection rejected (fail closed)")
    def _():
        with AutoSessionLocal() as db:
            res = execute_read_only_sql(
                db,
                SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1"),
                auth_context=ctx,
            )
            assert res.success is False
            assert res.error_type == "EXECUTION_ERROR"
            _assert_no_leaks(res.error_message or "", db_url)

    @check("7. Internal table denied at AST layer AND DB role level")
    def _():
        with SessionLocal() as db:
            res = execute_read_only_sql(
                db,
                SQLQueryRequest(sql="SELECT * FROM users LIMIT 1"),
                auth_context=ctx,
            )
            assert res.success is False
            assert res.error_type == "UNAUTHORIZED_TABLE"
            _assert_no_leaks(res.error_message or "", db_url)

            try:
                db.execute(text("SELECT 1 FROM public.users LIMIT 1"))
                raise AssertionError("DB role unexpectedly had SELECT on public.users")
            except Exception as exc:
                db.rollback()
                pgcode = getattr(getattr(exc, "orig", None), "pgcode", None)
                assert pgcode == "42501", f"Expected SQLSTATE 42501, got {pgcode}: {exc}"

    @check("8. Unauthorized table denied by C4")
    def _():
        limited = AuthorizedDataContext(
            workspace_id="ws_pg16_verify",
            user_id="usr_pg16_verify",
            allowed_tables=("customers",),
            core_tables_enabled=True,
        )
        with SessionLocal() as db:
            res = execute_read_only_sql(
                db,
                SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT 1"),
                auth_context=limited,
            )
            assert res.success is False
            assert res.error_type == "UNAUTHORIZED_TABLE"

    @check("9. Writes & DDL denied at AST layer AND DB role level")
    def _():
        with SessionLocal() as db:
            for q in ("DELETE FROM orders", "CREATE TABLE bad_tbl (id INT)"):
                res = execute_read_only_sql(db, SQLQueryRequest(sql=q), auth_context=ctx)
                assert res.success is False
                assert res.error_type == "UNSAFE_SQL"
            try:
                db.execute(text("CREATE TABLE bad_tbl (id INT)"))
                raise AssertionError("DB role unexpectedly allowed CREATE TABLE")
            except Exception as exc:
                db.rollback()
                pgcode = getattr(getattr(exc, "orig", None), "pgcode", None)
                assert pgcode in ("25006", "42501"), f"Expected 25006/42501, got {pgcode}: {exc}"

    @check("10. Oversized LIMIT, FETCH FIRST, and UNION capped")
    def _():
        with SessionLocal() as db:
            for q in (
                "SELECT order_id FROM orders LIMIT 999999",
                "SELECT order_id FROM orders FETCH FIRST 5000 ROWS ONLY",
                "SELECT customer_id FROM customers UNION ALL SELECT customer_id FROM orders LIMIT 999999",
            ):
                res = execute_read_only_sql(
                    db,
                    SQLQueryRequest(sql=q, max_rows=5),
                    auth_context=ctx,
                )
                assert res.success is True, f"{q} failed: {res.error_message}"
                assert res.row_count == 5
                assert res.metadata.truncated is True

    @check("11. Missing identifier returns sanitized UNKNOWN_IDENTIFIER")
    def _():
        missing_ctx = AuthorizedDataContext(
            workspace_id="ws_pg16_verify",
            user_id="usr_pg16_verify",
            allowed_tables=("nonexistent_pg_tbl",),
            core_tables_enabled=False,
        )
        with SessionLocal() as db:
            res = execute_read_only_sql(
                db,
                SQLQueryRequest(sql="SELECT * FROM nonexistent_pg_tbl LIMIT 1"),
                auth_context=missing_ctx,
            )
            assert res.success is False
            assert res.error_type == "UNKNOWN_IDENTIFIER"
            _assert_no_leaks(res.error_message or "", db_url)

    passed = 0
    failed = 0
    for name, fn in checks:
        try:
            fn()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            failed += 1

    engine.dispose()
    auto_engine.dispose()
    print(f"\nPostgreSQL 16 Live Verification Summary: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    url = os.environ.get("TEST_POSTGRES_RO_URL", "").strip()
    if not url:
        print(
            "TEST_POSTGRES_RO_URL is not set. Live PostgreSQL 16 verification NOT executed.",
            file=sys.stderr,
        )
        sys.exit(2)
    sys.exit(run_live_verification(url))

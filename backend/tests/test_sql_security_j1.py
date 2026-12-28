"""
VERIDEX-AI V2 — Track J / Phase J1 SQL Security & Authorized Data Access Tests.

Tests J1.1 (C4 AST & scoped table authorization), J1.2 (read-only & positive
function policy, fail-closed preparation), and J1.3 (execution limits, explicit
LIMIT capping, bounded fetchmany, real SQLite progress-handler timeout,
PostgreSQL timeout issuance check via mock, and sanitized error responses).

NOTE: All database execution tests here run against isolated in-memory SQLite.
PostgreSQL-specific checks in this module use mock sessions/errors only and do
NOT verify live PostgreSQL execution behavior.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from app.schemas.authorization import AuthorizedDataContext
from app.schemas.sql_tool import SQLQueryRequest
from app.tools.registry import ToolRegistry
from app.tools.sql_tool import (
    STATEMENT_TIMEOUT_MS,
    execute_read_only_sql,
    validate_sql_safety,
)


def _core_ctx(
    tables=("customers", "products", "orders", "order_items"),
    workspace_id="ws_test_core",
    user_id="usr_analyst_test",
) -> AuthorizedDataContext:
    return AuthorizedDataContext(
        workspace_id=workspace_id,
        user_id=user_id,
        allowed_tables=tables,
        core_tables_enabled=True,
    )


def _workspace_ctx(
    tables,
    workspace_id="ws_alpha",
    user_id="usr_alpha",
    core_tables_enabled=False,
) -> AuthorizedDataContext:
    return AuthorizedDataContext(
        workspace_id=workspace_id,
        user_id=user_id,
        allowed_tables=tables,
        core_tables_enabled=core_tables_enabled,
    )


def _empty_ctx() -> AuthorizedDataContext:
    return AuthorizedDataContext(
        workspace_id="ws_empty",
        user_id="usr_empty",
        allowed_tables=(),
        core_tables_enabled=False,
    )


# ---------------------------------------------------------------------------
# J1.1 — Authorized Read-Only Queries & Lexical CTE Scoping
# ---------------------------------------------------------------------------


def test_j1_authorized_queries_and_safe_functions(test_db_session):
    ctx = _core_ctx()
    queries = [
        "SELECT customer_id, LOWER(customer_name) AS name, UPPER(region) AS reg FROM customers LIMIT 5",
        (
            "SELECT c.region, p.category, COUNT(DISTINCT o.order_id) AS n, "
            "ROUND(SUM(oi.quantity * oi.unit_price), 2) AS rev, "
            "AVG(oi.unit_price) AS avg_p, MIN(oi.quantity) AS min_q, MAX(oi.quantity) AS max_q, "
            "COALESCE(MAX(o.discount), 0) AS max_d "
            "FROM orders o "
            "JOIN customers c ON o.customer_id = c.customer_id "
            "JOIN order_items oi ON o.order_id = oi.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "GROUP BY c.region, p.category LIMIT 10"
        ),
        (
            "WITH regional AS ("
            "  SELECT c.region, COUNT(o.order_id) AS order_cnt "
            "  FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
            "  GROUP BY c.region"
            ") "
            "SELECT region, order_cnt, ROW_NUMBER() OVER (ORDER BY order_cnt DESC) AS rn, "
            "RANK() OVER (ORDER BY order_cnt DESC) AS rnk FROM regional"
        ),
        (
            "WITH a AS (SELECT customer_id, region FROM customers), "
            "b AS (SELECT a.region, o.order_id FROM a JOIN orders o ON a.customer_id = o.customer_id) "
            "SELECT region, COUNT(*) AS cnt FROM b GROUP BY region"
        ),
        "SELECT customer_id FROM customers UNION ALL SELECT customer_id FROM orders LIMIT 6",
        "SELECT customer_id FROM customers WHERE region = 'North;South' LIMIT 5",
        "/* DROP TABLE users */ SELECT customer_id FROM customers LIMIT 2",
        "SELECT customer_id FROM customers LIMIT 2; -- trailing comment",
        "SELECT customer_id FROM main.customers LIMIT 2",
        (
            "WITH RECURSIVE cnt AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM cnt WHERE n < 5) "
            "SELECT c.n, (SELECT COUNT(*) FROM customers) AS total_c FROM cnt c"
        ),
    ]
    for q in queries:
        res = execute_read_only_sql(test_db_session, SQLQueryRequest(sql=q), auth_context=ctx)
        assert res.success is True, f"Query failed unexpectedly: {q} -> {res.error_type}: {res.error_message}"


def test_j1_postgres_public_schema_allowed_when_authorized():
    ctx = _core_ctx(tables=("customers",))
    ok, err_type, _ = validate_sql_safety(
        "SELECT customer_id FROM public.customers",
        auth_context=ctx,
        dialect="postgres",
    )
    assert ok is True
    assert err_type is None


# ---------------------------------------------------------------------------
# J1.1 — Missing, Empty, Malformed & Bypassed C4 Contexts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM customers LIMIT 1",
        "SELECT 1",
    ],
)
def test_j1_missing_and_empty_c4_denied(test_db_session, sql):
    ok, err_type, _ = validate_sql_safety(sql, auth_context=None)
    assert ok is False
    assert err_type == "UNAUTHORIZED_TABLE"

    ok, err_type, _ = validate_sql_safety(sql, auth_context=_empty_ctx())
    assert ok is False
    assert err_type == "UNAUTHORIZED_TABLE"

    res_none = execute_read_only_sql(test_db_session, SQLQueryRequest(sql=sql), auth_context=None)
    assert res_none.success is False
    assert res_none.error_type == "UNAUTHORIZED_TABLE"

    res_empty = execute_read_only_sql(test_db_session, SQLQueryRequest(sql=sql), auth_context=_empty_ctx())
    assert res_empty.success is False
    assert res_empty.error_type == "UNAUTHORIZED_TABLE"


def test_j1_fake_and_model_construct_c4_denied(test_db_session):
    fake_ctx = SimpleNamespace(
        workspace_id="w1",
        user_id="u1",
        allowed_tables=("customers",),
        core_tables_enabled=True,
        allows_table=lambda _: True,
    )
    res_fake = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT * FROM customers LIMIT 1"),
        auth_context=fake_ctx,  # type: ignore[arg-type]
    )
    assert res_fake.success is False
    assert res_fake.error_type == "UNAUTHORIZED_TABLE"

    forged_core = AuthorizedDataContext.model_construct(
        workspace_id="w1",
        user_id="u1",
        allowed_tables=("customers",),
        core_tables_enabled=False,
    )
    res_core = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT * FROM customers LIMIT 1"),
        auth_context=forged_core,
    )
    assert res_core.success is False
    assert res_core.error_type == "UNAUTHORIZED_TABLE"

    forged_internal = AuthorizedDataContext.model_construct(
        workspace_id="w1",
        user_id="u1",
        allowed_tables=("users",),
        core_tables_enabled=True,
    )
    res_int = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT * FROM users LIMIT 1"),
        auth_context=forged_internal,
    )
    assert res_int.success is False
    assert res_int.error_type == "UNAUTHORIZED_TABLE"


def test_j1_registry_ignores_untrusted_client_allowed_tables(test_db_session):
    registry = ToolRegistry()
    res = registry.execute_tool(
        "sql_query",
        test_db_session,
        {
            "sql": "SELECT * FROM customers LIMIT 1",
            "allowed_tables": ["customers"],
            "auth_context": _core_ctx().model_dump(),
        },
        auth_context=None,
    )
    assert res.success is False
    assert res.error_type == "UNAUTHORIZED_TABLE"

    res_ok = registry.execute_tool(
        "sql_query",
        test_db_session,
        {"sql": "SELECT customer_id FROM customers LIMIT 1"},
        auth_context=_core_ctx(tables=("customers",)),
    )
    assert res_ok.success is True
    assert res_ok.output_data["row_count"] == 1


# ---------------------------------------------------------------------------
# J1.1 — Internal Tables, Cross-Workspace Isolation, CTEs & Qualifiers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM users",
        "SELECT * FROM USERS",
        'SELECT * FROM "USERS"',
        "SELECT u.email FROM users u",
        "SELECT * FROM investigations",
        "SELECT * FROM investigation_turns",
        "SELECT * FROM investigation_reviews",
        "SELECT * FROM investigation_audit_logs",
        "SELECT * FROM audit_logs",
        "SELECT * FROM workspaces",
        "SELECT * FROM workspace_members",
        "SELECT * FROM workspace_memberships",
        "SELECT * FROM dataset_registry",
        "SELECT * FROM datasets",
        "SELECT * FROM alembic_version",
        "SELECT * FROM pg_tables",
        "SELECT * FROM pg_catalog.pg_class",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM sqlite_schema",
        "SELECT * FROM sqlite_temp_master",
        "SELECT * FROM public.users",
        "SELECT * FROM main.users",
        "SELECT * FROM main.sqlite_master",
        "SELECT c.customer_id FROM customers c JOIN users u ON c.customer_id = u.user_id",
        "SELECT customer_id FROM customers WHERE customer_id IN (SELECT user_id FROM users)",
        "SELECT (SELECT hashed_password FROM users LIMIT 1) AS p FROM customers",
        "SELECT customer_id FROM customers WHERE EXISTS (SELECT 1 FROM audit_logs)",
        "SELECT customer_id FROM customers UNION SELECT user_id FROM users",
        "SELECT customer_id FROM customers ORDER BY (SELECT COUNT(*) FROM users)",
        "SELECT customer_id FROM customers LIMIT (SELECT COUNT(*) FROM users)",
    ],
)
def test_j1_internal_and_system_tables_rejected(test_db_session, sql):
    ctx = _core_ctx()
    res = execute_read_only_sql(test_db_session, SQLQueryRequest(sql=sql), auth_context=ctx)
    assert res.success is False, f"Internal table query should be rejected: {sql}"
    assert res.error_type == "UNAUTHORIZED_TABLE", f"Unexpected error_type for {sql}: {res.error_type}"


def test_j1_cross_workspace_and_partial_core_allowlist_rejected(test_db_session):
    test_db_session.execute(text("CREATE TABLE IF NOT EXISTS ws_alpha_sales (id INT, amount INT)"))
    test_db_session.execute(text("CREATE TABLE IF NOT EXISTS ws_beta_sales (id INT, amount INT)"))
    test_db_session.execute(text("DELETE FROM ws_alpha_sales"))
    test_db_session.execute(text("DELETE FROM ws_beta_sales"))
    test_db_session.execute(text("INSERT INTO ws_alpha_sales VALUES (1, 100)"))
    test_db_session.execute(text("INSERT INTO ws_beta_sales VALUES (1, 999)"))
    test_db_session.commit()

    alpha_ctx = _workspace_ctx(tables=("ws_alpha_sales",), workspace_id="ws_alpha", user_id="u_a")

    ok_own = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT id, amount FROM ws_alpha_sales"),
        auth_context=alpha_ctx,
    )
    assert ok_own.success is True
    assert ok_own.data == [{"id": 1.0, "amount": 100.0}]

    deny_other = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT id, amount FROM ws_beta_sales"),
        auth_context=alpha_ctx,
    )
    assert deny_other.success is False
    assert deny_other.error_type == "UNAUTHORIZED_TABLE"

    deny_core = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT customer_id FROM customers"),
        auth_context=alpha_ctx,
    )
    assert deny_core.success is False
    assert deny_core.error_type == "UNAUTHORIZED_TABLE"

    customers_only = _core_ctx(tables=("customers",))
    deny_join = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT c.customer_id FROM customers c JOIN orders o ON c.customer_id = o.customer_id"),
        auth_context=customers_only,
    )
    assert deny_join.success is False
    assert deny_join.error_type == "UNAUTHORIZED_TABLE"


@pytest.mark.parametrize(
    "sql",
    [
        "WITH users AS (SELECT * FROM users) SELECT * FROM users",
        "WITH users AS (SELECT 1 AS id) SELECT * FROM users",
        "WITH customers AS (SELECT * FROM users) SELECT * FROM customers",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT user_id FROM users) SELECT * FROM r",
        "SELECT * FROM (WITH x AS (SELECT * FROM users) SELECT * FROM x) sub",
        "SELECT * FROM (WITH secret AS (SELECT customer_id FROM customers) SELECT * FROM secret) s JOIN secret ON 1=1",
        "WITH my_cte AS (SELECT customer_id FROM customers) SELECT * FROM public.my_cte",
        "WITH a AS (SELECT * FROM b), b AS (SELECT customer_id FROM customers) SELECT * FROM a",
        "SELECT * FROM other_schema.customers",
        "SELECT * FROM temp.customers",
        "SELECT * FROM mydb.public.customers",
        'SELECT * FROM "Customers"',
        'SELECT * FROM "PUBLIC"."customers"',
        "SELECT * FROM public.customers",  # Rejected on SQLite (only 'main' permitted)
    ],
)
def test_j1_cte_scoping_and_qualifier_bypasses_rejected(test_db_session, sql):
    ctx = _core_ctx()
    res = execute_read_only_sql(test_db_session, SQLQueryRequest(sql=sql), auth_context=ctx)
    assert res.success is False, f"Bypass query should be rejected: {sql}"
    assert res.error_type == "UNAUTHORIZED_TABLE", f"Unexpected error_type for {sql}: {res.error_type}"


def test_j1_non_recursive_cte_cannot_self_shadow_unauthorized_table(test_db_session):
    ctx = _core_ctx(tables=("orders",))
    res = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="WITH customers AS (SELECT * FROM customers) SELECT * FROM customers"),
        auth_context=ctx,
    )
    assert res.success is False
    assert res.error_type == "UNAUTHORIZED_TABLE"


# ---------------------------------------------------------------------------
# J1.2 — Read-Only Enforcement, Function Policy & Fail-Closed Reserialization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(10) FROM customers",
        "SELECT pg_read_file('/etc/passwd') FROM customers",
        "SELECT pg_read_binary_file('/etc/passwd') FROM customers",
        "SELECT pg_ls_dir('.') FROM customers",
        "SELECT lo_import('/etc/passwd') FROM customers",
        "SELECT lo_export(1, '/tmp/out') FROM customers",
        "SELECT dblink('host=evil', 'SELECT 1') FROM customers",
        "SELECT dblink_exec('host=evil', 'DROP TABLE customers') FROM customers",
        "SELECT current_setting('data_directory') FROM customers",
        "SELECT set_config('statement_timeout', '0', false) FROM customers",
        "SELECT query_to_xml('SELECT 1', true, true, '') FROM customers",
        "SELECT pg_terminate_backend(123) FROM customers",
        "SELECT sqlite_version() FROM customers",
        "SELECT load_extension('evil.so') FROM customers",
        "SELECT custom_unknown_func(1) FROM customers",
        "SELECT pg_catalog.lower('ABC') FROM customers",
        "SELECT * FROM pg_ls_dir('.')",
        "SELECT * FROM generate_series(1, 100000)",
    ],
)
def test_j1_unsafe_and_unapproved_functions_rejected(test_db_session, sql):
    ctx = _core_ctx()
    ok, err_type, _ = validate_sql_safety(sql, auth_context=ctx)
    assert ok is False, f"Function query should be rejected: {sql}"
    assert err_type == "UNSAFE_SQL", f"Expected UNSAFE_SQL for {sql}, got {err_type}"


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO customers (customer_id, customer_name) VALUES ('X', 'Y')",
        "UPDATE orders SET discount = 0.5",
        "DELETE FROM orders",
        "DROP TABLE customers",
        "ALTER TABLE orders ADD COLUMN x TEXT",
        "TRUNCATE TABLE order_items",
        "CREATE TABLE hacked (id INT)",
        "SELECT * INTO hacked FROM customers",
        "WITH d AS (DELETE FROM customers RETURNING *) SELECT * FROM d",
        "WITH i AS (INSERT INTO customers (customer_id) VALUES ('X') RETURNING *) SELECT * FROM i",
        "SELECT * FROM customers FOR UPDATE",
        "SELECT * FROM customers FOR SHARE",
        "PRAGMA table_info(users)",
        "COPY customers TO '/tmp/out.csv'",
        "GRANT ALL ON customers TO public",
        "SET statement_timeout = 0",
        "VACUUM",
        "SELECT * FROM customers; DROP TABLE customers",
        "SELECT * FROM customers; SELECT * FROM users",
        "SELECT * FROM customers;;",
    ],
)
def test_j1_writable_and_multistatement_sql_rejected(test_db_session, sql):
    ctx = _core_ctx()
    ok, err_type, _ = validate_sql_safety(sql, auth_context=ctx)
    assert ok is False, f"Statement should be rejected: {sql}"
    assert err_type == "UNSAFE_SQL", f"Expected UNSAFE_SQL for {sql}, got {err_type}"


def test_j1_attach_statement_fails_closed():
    ctx = _core_ctx()
    ok, err_type, _ = validate_sql_safety("ATTACH DATABASE 'evil.db' AS evil", auth_context=ctx)
    assert ok is False
    assert err_type in ("UNSAFE_SQL", "SYNTAX_ERROR")


def test_j1_no_raw_sql_fallback_on_reserialization_error(test_db_session):
    ctx = _core_ctx()
    with patch("sqlglot.expressions.Select.sql", side_effect=RuntimeError("boom")):
        res = execute_read_only_sql(
            test_db_session,
            SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 2"),
            auth_context=ctx,
        )
    assert res.success is False
    assert res.error_type == "SYNTAX_ERROR"
    assert "boom" not in (res.error_message or "")


# ---------------------------------------------------------------------------
# J1.3 — Explicit LIMIT Capping, max_rows, fetchmany & Timeouts
# ---------------------------------------------------------------------------


def test_j1_explicit_oversized_limit_and_max_rows_enforced(test_db_session):
    ctx = _core_ctx()

    # Explicit oversized LIMIT capped to max_rows
    res_big = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT 999999", max_rows=10),
        auth_context=ctx,
    )
    assert res_big.success is True
    assert res_big.row_count == 10
    assert res_big.metadata.truncated is True

    # Default max_rows (100) caps oversized LIMIT
    res_default = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT 999999"),
        auth_context=ctx,
    )
    assert res_default.success is True
    assert res_default.row_count == 100
    assert res_default.metadata.truncated is True

    # Smaller explicit LIMIT preserved without false truncation
    res_small = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT 5", max_rows=10),
        auth_context=ctx,
    )
    assert res_small.success is True
    assert res_small.row_count == 5
    assert res_small.metadata.truncated is False

    # LIMIT equal to max_rows not falsely marked truncated
    res_exact = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT 10", max_rows=10),
        auth_context=ctx,
    )
    assert res_exact.success is True
    assert res_exact.row_count == 10
    assert res_exact.metadata.truncated is False

    # LIMIT ALL capped
    res_all = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT ALL", max_rows=7),
        auth_context=ctx,
    )
    assert res_all.success is True
    assert res_all.row_count == 7
    assert res_all.metadata.truncated is True

    # FETCH FIRST oversized capped
    res_fetch = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders FETCH FIRST 5000 ROWS ONLY", max_rows=6),
        auth_context=ctx,
    )
    assert res_fetch.success is True
    assert res_fetch.row_count == 6
    assert res_fetch.metadata.truncated is True

    # Expression/subquery LIMIT capped
    res_sub_lim = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT (SELECT 99999)", max_rows=4),
        auth_context=ctx,
    )
    assert res_sub_lim.success is True
    assert res_sub_lim.row_count == 4
    assert res_sub_lim.metadata.truncated is True

    # Negative LIMIT rejected
    res_neg = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT order_id FROM orders LIMIT -5", max_rows=10),
        auth_context=ctx,
    )
    assert res_neg.success is False
    assert res_neg.error_type == "SYNTAX_ERROR"


@pytest.mark.parametrize("bad_limit", [0, -1, 1001, True, "10"])
def test_j1_invalid_max_rows_rejected_via_registry(test_db_session, bad_limit):
    registry = ToolRegistry()
    res = registry.execute_tool(
        "sql_query",
        test_db_session,
        {"sql": "SELECT customer_id FROM customers", "max_rows": bad_limit},
        auth_context=_core_ctx(),
    )
    assert res.success is False
    assert res.error_type == "MALFORMED_ARGUMENT"


def test_j1_uses_bounded_fetchmany_not_fetchall():
    ctx = _core_ctx()
    mock_result = MagicMock()
    mock_result.returns_rows = True
    mock_result.keys.return_value = ["customer_id"]
    mock_result.fetchmany.return_value = [("C1",), ("C2",), ("C3",)]
    mock_result.fetchall.side_effect = AssertionError("fetchall must never be called")

    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"
    mock_db.connection.return_value.connection.driver_connection.autocommit = False
    mock_db.execute.side_effect = [MagicMock(), mock_result]

    res = execute_read_only_sql(
        mock_db,
        SQLQueryRequest(sql="SELECT customer_id FROM customers", max_rows=2),
        auth_context=ctx,
    )
    assert res.success is True
    assert res.row_count == 2
    assert res.metadata.truncated is True
    mock_result.fetchmany.assert_called_once_with(3)
    mock_result.fetchall.assert_not_called()
    mock_result.close.assert_called_once()


def test_j1_real_sqlite_timeout_and_handler_restoration(test_db_session):
    ctx = _core_ctx()
    # Expensive cross-join over orders x orders x orders to reliably trigger real SQLite progress handler timeout
    slow_sql = (
        "SELECT COUNT(*) AS cnt "
        "FROM orders a, orders b, orders c "
        "WHERE a.order_id != b.order_id AND b.order_id != c.order_id"
    )
    res = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql=slow_sql, max_rows=10),
        auth_context=ctx,
        _timeout_seconds=0.05,
    )
    assert res.success is False
    assert res.error_type == "TIMEOUT"
    assert "timeout" in res.error_message.lower()

    # Subsequent valid query on the same session must succeed (handler restored + rollback clean)
    res_after = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 2"),
        auth_context=ctx,
    )
    assert res_after.success is True
    assert res_after.row_count == 2


def test_j1_postgres_statement_timeout_issued_and_autocommit_rejected():
    """Unit check ONLY (mocked PostgreSQL session; does not prove live PG execution)."""
    ctx = _core_ctx()
    mock_result = MagicMock()
    mock_result.returns_rows = True
    mock_result.keys.return_value = ["customer_id"]
    mock_result.fetchmany.return_value = [("C1",)]

    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"
    mock_db.connection.return_value.connection.driver_connection.autocommit = False
    mock_db.execute.side_effect = [MagicMock(), mock_result]

    res = execute_read_only_sql(
        mock_db,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1"),
        auth_context=ctx,
    )
    assert res.success is True
    first_sql = str(mock_db.execute.call_args_list[0][0][0])
    assert first_sql == f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"

    # Autocommit mode must fail closed because SET LOCAL has no effect
    mock_db_auto = MagicMock()
    mock_db_auto.bind.dialect.name = "postgresql"
    mock_db_auto.connection.return_value.connection.driver_connection.autocommit = True

    res_auto = execute_read_only_sql(
        mock_db_auto,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1"),
        auth_context=ctx,
    )
    assert res_auto.success is False
    assert res_auto.error_type == "EXECUTION_ERROR"
    mock_db_auto.execute.assert_not_called()


def test_j1_sanitized_error_responses():
    ctx = _core_ctx()

    # Generic execution error must not leak DSN, credentials, or internal paths
    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"
    mock_db.connection.return_value.connection.driver_connection.autocommit = False
    mock_db.execute.side_effect = [
        MagicMock(),
        RuntimeError("psycopg2 FATAL: postgresql://admin:supersecret@db.internal:5432/prod /etc/pgpass"),
    ]
    res = execute_read_only_sql(
        mock_db,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1"),
        auth_context=ctx,
    )
    assert res.success is False
    assert res.error_type == "EXECUTION_ERROR"
    for leaked in ("supersecret", "db.internal", "postgresql://", "/etc/pgpass", "psycopg2"):
        assert leaked not in (res.error_message or "")

    # Simulated PostgreSQL 57014 timeout
    class _FakePgExc(Exception):
        def __init__(self, pgcode, msg):
            super().__init__(msg)
            self.orig = SimpleNamespace(pgcode=pgcode)

    mock_db_to = MagicMock()
    mock_db_to.bind.dialect.name = "postgresql"
    mock_db_to.connection.return_value.connection.driver_connection.autocommit = False
    mock_db_to.execute.side_effect = [
        MagicMock(),
        _FakePgExc("57014", "canceling statement due to statement timeout"),
    ]
    res_to = execute_read_only_sql(
        mock_db_to,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1"),
        auth_context=ctx,
    )
    assert res_to.success is False
    assert res_to.error_type == "TIMEOUT"

    # Simulated PostgreSQL 42501 permission denied
    mock_db_perm = MagicMock()
    mock_db_perm.bind.dialect.name = "postgresql"
    mock_db_perm.connection.return_value.connection.driver_connection.autocommit = False
    mock_db_perm.execute.side_effect = [
        MagicMock(),
        _FakePgExc("42501", "permission denied for table customers"),
    ]
    res_perm = execute_read_only_sql(
        mock_db_perm,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 1"),
        auth_context=ctx,
    )
    assert res_perm.success is False
    assert res_perm.error_type == "UNAUTHORIZED_TABLE"
    assert "customers" not in (res_perm.error_message or "")


# ---------------------------------------------------------------------------
# J1 Final Gap-Closure Red-Team Cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SESSION_USER FROM customers",
        "SELECT CURRENT_CATALOG FROM customers",
        "SELECT CURRENT_ROLE FROM customers",
        "SELECT SYSTEM_USER FROM customers",
        "SELECT CURRENT_USER FROM customers",
        "SELECT CASE WHEN 1=1 THEN pg_sleep(5) END FROM customers",
        "SELECT COUNT(*) FILTER (WHERE pg_sleep(5) IS NULL) FROM customers",
        "SELECT customer_id FROM customers ORDER BY pg_sleep(5)",
        "SELECT customer_id FROM customers GROUP BY customer_id HAVING pg_sleep(5) IS NULL",
        "SELECT ROW_NUMBER() OVER (ORDER BY pg_sleep(5)) FROM customers",
        "SELECT * FROM customers CROSS JOIN LATERAL pg_read_file('/etc/passwd')",
        "SELECT customer_id FROM customers WHERE customer_id IN (SELECT customer_id FROM (WITH x AS (DELETE FROM customers RETURNING customer_id) SELECT * FROM x) t)",
    ],
)
def test_j1_red_team_hidden_functions_metadata_and_nested_dml_rejected(sql):
    ctx = _core_ctx()
    ok, err_type, _ = validate_sql_safety(sql, auth_context=ctx, dialect="postgres")
    assert ok is False, f"Red-team query should be blocked: {sql}"
    assert err_type == "UNSAFE_SQL", f"Expected UNSAFE_SQL for {sql}, got {err_type}"


@pytest.mark.parametrize(
    "sql",
    [
        "WITH a AS (SELECT customer_id FROM customers) SELECT customer_id FROM a UNION SELECT user_id FROM users",
        "SELECT (WITH s AS (SELECT hashed_password FROM users LIMIT 1) SELECT hashed_password FROM s) FROM customers",
        "SELECT * FROM customers CROSS JOIN LATERAL (SELECT * FROM users) u",
        "WITH a AS (SELECT customer_id FROM customers) SELECT * FROM (WITH a AS (SELECT * FROM users) SELECT * FROM a) t",
        'WITH a AS (SELECT customer_id FROM customers) SELECT * FROM "Public".a',
    ],
)
def test_j1_red_team_nested_scope_and_lateral_bypasses_rejected(sql):
    ctx = _core_ctx()
    ok, err_type, _ = validate_sql_safety(sql, auth_context=ctx, dialect="postgres")
    assert ok is False, f"Red-team scope query should be blocked: {sql}"
    assert err_type == "UNAUTHORIZED_TABLE", f"Expected UNAUTHORIZED_TABLE for {sql}, got {err_type}"


def test_j1_union_oversized_limit_and_negative_offset_enforced(test_db_session):
    ctx = _core_ctx()

    res_union = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(
            sql="SELECT customer_id FROM customers UNION ALL SELECT customer_id FROM orders LIMIT 999999",
            max_rows=8,
        ),
        auth_context=ctx,
    )
    assert res_union.success is True
    assert res_union.row_count == 8
    assert res_union.metadata.truncated is True

    res_neg_offset = execute_read_only_sql(
        test_db_session,
        SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 5 OFFSET -1", max_rows=10),
        auth_context=ctx,
    )
    assert res_neg_offset.success is False
    assert res_neg_offset.error_type == "SYNTAX_ERROR"


def test_j1_sqlite_progress_handler_cleared_on_success_and_error(test_db_session):
    ctx = _core_ctx()
    sa_conn = test_db_session.connection()
    raw_conn = sa_conn.connection.driver_connection
    calls = []

    class _SpyConn:
        def set_progress_handler(self, handler, n):
            calls.append((handler, n))
            return raw_conn.set_progress_handler(handler, n)

    spy = _SpyConn()
    with patch("app.tools.sql_tool._get_raw_dbapi_connection", return_value=spy):
        ok_res = execute_read_only_sql(
            test_db_session,
            SQLQueryRequest(sql="SELECT customer_id FROM customers LIMIT 2"),
            auth_context=ctx,
        )
        assert ok_res.success is True
        assert len(calls) == 2
        assert calls[0][0] is not None
        assert calls[1] == (None, 0)

        calls.clear()
        err_res = execute_read_only_sql(
            test_db_session,
            SQLQueryRequest(sql="SELECT no_such_col_xyz FROM customers LIMIT 1"),
            auth_context=ctx,
        )
        assert err_res.success is False
        assert err_res.error_type == "UNKNOWN_IDENTIFIER"
        assert len(calls) == 2
        assert calls[0][0] is not None
        assert calls[1] == (None, 0)


# ---------------------------------------------------------------------------
# CP1 Cross-Track C4 Integration — Schema Introspection & Route Wiring
# ---------------------------------------------------------------------------


def test_j1_schema_introspection_fails_closed_and_filters_fks(test_db_session):
    from app.services.schema_introspection import get_database_schema

    # Missing C4 -> empty schema
    assert get_database_schema(test_db_session).tables == []
    # Empty C4 -> empty schema
    empty_ctx = AuthorizedDataContext(workspace_id="ws_empty", user_id="usr_empty")
    assert get_database_schema(test_db_session, auth_context=empty_ctx).tables == []

    # Only 'orders' allowed -> 'customers' must NOT leak via FK referred_table
    orders_only = AuthorizedDataContext(
        workspace_id="ws_orders",
        user_id="usr_orders",
        allowed_tables=("orders",),
        core_tables_enabled=True,
    )
    schema = get_database_schema(test_db_session, auth_context=orders_only)
    assert [t.name for t in schema.tables] == ["orders"]
    assert all(fk.referred_table != "customers" for fk in schema.tables[0].foreign_keys)

    # Inspector error -> fail closed (no hardcoded core-table fallback)
    with patch("app.services.schema_introspection.inspect", side_effect=RuntimeError("db down")):
        assert get_database_schema(test_db_session, auth_context=_core_ctx()).tables == []


def test_j1_sql_and_schema_routes_enforce_c4_and_preserve_max_rows(test_db_session, a1_headers):
    from fastapi.testclient import TestClient
    from app.api.deps import get_authorized_data_context
    from app.core.db import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: test_db_session
    auth_headers = a1_headers(test_db_session, role="ANALYST")
    try:
        with TestClient(app) as unauth_client:
            unauth_resp = unauth_client.post(
                "/api/tools/sql-query",
                json={"sql": "SELECT customer_id FROM customers LIMIT 5", "max_rows": 5},
            )
            assert unauth_resp.status_code == 401

        with TestClient(app, headers=auth_headers) as client:
            # Default fail-closed C4 dependency denies SQL even with forged body fields
            denied = client.post(
                "/api/tools/sql-query",
                json={
                    "sql": "SELECT customer_id FROM customers LIMIT 5",
                    "max_rows": 5,
                    "allowed_tables": ["customers"],
                    "core_tables_enabled": True,
                },
            )
            assert denied.status_code == 200
            denied_body = denied.json()
            assert denied_body["success"] is False
            assert denied_body["error_type"] == "UNAUTHORIZED_TABLE"

            # Default fail-closed C4 dependency returns empty schema on both aliases
            for path in ("/api/tools/sql-schema", "/api/tools/schema"):
                sc = client.get(path)
                assert sc.status_code == 200
                assert sc.json() == {"tables": []}

            # With explicit server-side C4 override, max_rows is preserved and only authorized tables visible
            app.dependency_overrides[get_authorized_data_context] = lambda: _core_ctx(("orders",))
            ok_sql = client.post(
                "/api/tools/sql-query",
                json={"sql": "SELECT order_id FROM orders LIMIT 500", "max_rows": 4},
            )
            assert ok_sql.status_code == 200
            ok_body = ok_sql.json()
            assert ok_body["success"] is True
            assert ok_body["row_count"] == 4
            assert ok_body["metadata"]["truncated"] is True

            # Unauthorized table still rejected even when another table is authorized
            unauth = client.post(
                "/api/tools/sql-query",
                json={"sql": "SELECT * FROM users LIMIT 1", "max_rows": 1},
            )
            assert unauth.status_code == 200
            assert unauth.json()["success"] is False
            assert unauth.json()["error_type"] == "UNAUTHORIZED_TABLE"

            # Schema endpoint exposes only authorized 'orders' table
            sc_ok = client.get("/api/tools/sql-schema")
            assert sc_ok.status_code == 200
            assert [t["name"] for t in sc_ok.json()["tables"]] == ["orders"]
    finally:
        app.dependency_overrides.clear()

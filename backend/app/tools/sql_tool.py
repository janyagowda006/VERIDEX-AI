import hashlib
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

import sqlglot
import sqlglot.expressions as exp
from sqlalchemy import text
from sqlglot.tokens import TokenType

from app.schemas.authorization import (
    CORE_BUSINESS_TABLES,
    INTERNAL_TABLES,
    TABLE_IDENTIFIER,
    AuthorizedDataContext,
)
from app.schemas.sql_tool import QueryMetadata, SQLQueryRequest, SQLQueryResult

logger = logging.getLogger(__name__)

# Result and timeout limits (J1.3)
DEFAULT_MAX_ROWS: int = 100
ABSOLUTE_MAX_ROWS: int = 1000
STATEMENT_TIMEOUT_MS: int = 3000
STATEMENT_TIMEOUT_SECONDS: float = 3.0
SQLITE_PROGRESS_HANDLER_INSTRUCTIONS: int = 1000

# Protected internal and system table classification (J1.1)
PROTECTED_INTERNAL_TABLES: FrozenSet[str] = frozenset(
    INTERNAL_TABLES
    | {
        "investigation_audit_logs",
        "schema_migrations",
        "spatial_ref_sys",
        "sqlite_master",
        "sqlite_schema",
        "sqlite_temp_master",
        "sqlite_temp_schema",
    }
)
PROTECTED_TABLE_PREFIXES: Tuple[str, ...] = ("investigation", "pg_", "sqlite_")

BLOCKED_SCHEMAS: FrozenSet[str] = frozenset(
    {
        "pg_catalog",
        "information_schema",
        "pg_toast",
        "temp",
        "sys",
        "mysql",
        "performance_schema",
    }
)
BLOCKED_SCHEMA_PREFIXES: Tuple[str, ...] = ("pg_", "sqlite_")

# Unqualified SQL system-info special value expressions (parsed as exp.Column in SQLGlot 23)
BLOCKED_SYSTEM_VALUE_COLUMNS: FrozenSet[str] = frozenset(
    {
        "session_user",
        "current_catalog",
        "current_role",
        "system_user",
    }
)

ALLOWED_SCHEMAS_BY_DIALECT: Dict[str, FrozenSet[str]] = {
    "postgres": frozenset({"public"}),
    "sqlite": frozenset({"main"}),
}

# Approved read-only analytical root statement nodes (J1.2)
ALLOWED_STATEMENT_ROOTS: Tuple[type, ...] = (
    exp.Select,
    exp.Union,
    exp.Intersect,
    exp.Except,
)

# Prohibited AST node types for strict read-only enforcement (J1.2)
_PROHIBITED_NODE_NAMES: Tuple[str, ...] = (
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Drop",
    "Create",
    "TruncateTable",
    "Alter",
    "AlterTable",
    "AlterColumn",
    "Command",
    "Into",
    "Pragma",
    "Set",
    "Use",
    "Grant",
    "Revoke",
    "Copy",
    "LoadData",
    "Lock",
    "Comment",
    "Transaction",
    "Commit",
    "Rollback",
    "Cache",
    "Uncache",
    "Analyze",
    "Refresh",
    "Show",
    "Describe",
    "Export",
    "Kill",
    "Clone",
    "Attach",
    "Detach",
    "Vacuum",
    "Reindex",
    "Explain",
    "Prepare",
    "Execute",
    "Deallocate",
    "Call",
    "Do",
    "Listen",
    "Notify",
    "Discard",
    "Declare",
)
PROHIBITED_AST_NODES: Tuple[type, ...] = tuple(
    node_cls
    for name in _PROHIBITED_NODE_NAMES
    if (node_cls := getattr(exp, name, None)) is not None
    and isinstance(node_cls, type)
)

# Explicit positive function policy (J1.2)
_ALLOWED_FUNC_CLASS_NAMES: Tuple[str, ...] = (
    # Aggregations
    "Count",
    "Sum",
    "Avg",
    "Min",
    "Max",
    "GroupConcat",
    "Stddev",
    "StddevPop",
    "StddevSamp",
    "Variance",
    "VariancePop",
    "ApproxDistinct",
    "AnyValue",
    "LogicalAnd",
    "LogicalOr",
    # Null / conditional
    "Coalesce",
    "Nullif",
    "If",
    # Math
    "Abs",
    "Round",
    "Floor",
    "Ceil",
    "Sign",
    "Sqrt",
    "Pow",
    "Ln",
    "Log",
    "Exp",
    "Mod",
    "Greatest",
    "Least",
    "Trunc",
    # String
    "Lower",
    "Upper",
    "Length",
    "Trim",
    "Substring",
    "Concat",
    "ConcatWs",
    "Left",
    "Right",
    "Pad",
    "Repeat",
    "Reverse",
    "Replace",
    "StrPosition",
    "Initcap",
    "SplitPart",
    "Overlay",
    # Date / time
    "CurrentDate",
    "CurrentTime",
    "CurrentTimestamp",
    "Extract",
    "DateTrunc",
    "TimestampTrunc",
    "DateDiff",
    "DateAdd",
    "DateSub",
    "DateFromParts",
    "TimeToStr",
    "StrToTime",
    "StrToDate",
    "TsOrDsToDate",
    "TimeStrToDate",
    "UnixToTime",
    "Year",
    "Month",
    "Day",
    "Quarter",
    "Week",
    # Window / ranking
    "RowNumber",
    "Lag",
    "Lead",
    "Rank",
    "DenseRank",
    "PercentRank",
    "CumeDist",
    "Ntile",
    "FirstValue",
    "LastValue",
    "NthValue",
    # Safe type conversion
    "Cast",
    "TryCast",
    "SafeCast",
    "ToChar",
    "ToDate",
    "ToNumber",
)
ALLOWED_FUNC_TYPES: FrozenSet[type] = frozenset(
    node_cls
    for name in _ALLOWED_FUNC_CLASS_NAMES
    if (node_cls := getattr(exp, name, None)) is not None
    and isinstance(node_cls, type)
)

# Explicit allowlist for functions SQLGlot parses as exp.Anonymous (exact lowercase names)
ALLOWED_ANONYMOUS_FUNCTIONS: FrozenSet[str] = frozenset(
    {
        # Window / ranking
        "rank",
        "dense_rank",
        "percent_rank",
        "cume_dist",
        "ntile",
        "first_value",
        "last_value",
        "nth_value",
        # String
        "replace",
        "btrim",
        "ltrim",
        "rtrim",
        "lpad",
        "rpad",
        "left",
        "right",
        "position",
        "strpos",
        "instr",
        "char_length",
        "character_length",
        "octet_length",
        "initcap",
        "split_part",
        "substr",
        "substring",
        "printf",
        "concat",
        "concat_ws",
        "repeat",
        "reverse",
        "translate",
        # Math
        "abs",
        "round",
        "floor",
        "ceil",
        "ceiling",
        "trunc",
        "sign",
        "mod",
        "power",
        "pow",
        "sqrt",
        "exp",
        "ln",
        "log",
        "log10",
        "greatest",
        "least",
        # Aggregations
        "stddev",
        "stddev_samp",
        "stddev_pop",
        "var_samp",
        "var_pop",
        "variance",
        "percentile_cont",
        "percentile_disc",
        "median",
        "corr",
        "covar_samp",
        "covar_pop",
        "string_agg",
        "group_concat",
        "bool_and",
        "bool_or",
        "count_if",
        # Null / conditional
        "coalesce",
        "nullif",
        "ifnull",
        "nvl",
        "iif",
        # Date / time
        "strftime",
        "julianday",
        "date_trunc",
        "date_part",
        "to_char",
        "to_date",
        "to_number",
        "date",
        "datetime",
        "time",
        "age",
        "now",
        "year",
        "month",
        "day",
        "quarter",
        "week",
        "dow",
        "doy",
        "epoch",
        "typeof",
    }
)


def _normalize_dialect(dialect: Optional[str]) -> str:
    if dialect and dialect.lower().startswith("sqlite"):
        return "sqlite"
    return "postgres"


def _is_protected_table_name(name_lower: str) -> bool:
    return name_lower in PROTECTED_INTERNAL_TABLES or name_lower.startswith(
        PROTECTED_TABLE_PREFIXES
    )


def _is_blocked_schema_name(schema_lower: str) -> bool:
    return schema_lower in BLOCKED_SCHEMAS or schema_lower.startswith(
        BLOCKED_SCHEMA_PREFIXES
    )


def _is_quoted_mixed_case(node: Any) -> bool:
    return (
        isinstance(node, exp.Identifier)
        and bool(node.quoted)
        and isinstance(node.this, str)
        and node.this != node.this.lower()
    )


def _check_single_statement_tokens(
    cleaned_sql: str,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Tokenizes SQL to reject multiple statements separated by semicolons while
    allowing semicolons inside string literals and a single trailing semicolon.
    """
    try:
        tokens = sqlglot.tokenize(cleaned_sql, dialect="postgres")
    except Exception:
        return False, "SYNTAX_ERROR", "Invalid SQL syntax. Query could not be tokenized."

    if not tokens:
        return False, "SYNTAX_ERROR", "Empty SQL query provided."

    semicolon_indices = [
        idx for idx, tok in enumerate(tokens) if tok.token_type == TokenType.SEMICOLON
    ]
    if len(semicolon_indices) > 1:
        return (
            False,
            "UNSAFE_SQL",
            "Multi-statement queries separated by semicolons are strictly prohibited.",
        )
    if len(semicolon_indices) == 1 and semicolon_indices[0] != len(tokens) - 1:
        return (
            False,
            "UNSAFE_SQL",
            "Multi-statement queries separated by semicolons are strictly prohibited.",
        )

    return True, None, None


def _parse_single_readonly_ast(
    cleaned_sql: str,
) -> Tuple[Optional[exp.Expression], Optional[str], Optional[str]]:
    """
    Parses SQL into a single AST and verifies read-only structural and function safety.
    Does not check table authorization; callers must subsequently run _authorize_ast_tables.
    """
    if not isinstance(cleaned_sql, str) or not cleaned_sql.strip():
        return None, "SYNTAX_ERROR", "Empty SQL query provided."

    sql_text = cleaned_sql.strip()

    # Guard 1: Multi-statement rejection via lexer tokens
    tok_ok, tok_err_type, tok_err_msg = _check_single_statement_tokens(sql_text)
    if not tok_ok:
        return None, tok_err_type, tok_err_msg

    # Guard 2: Parse strictly into AST (fail closed)
    try:
        parsed_list = sqlglot.parse(sql_text, read="postgres")
    except sqlglot.errors.ParseError:
        return None, "SYNTAX_ERROR", "Invalid SQL syntax. Query could not be parsed."
    except Exception:
        return None, "SYNTAX_ERROR", "Invalid SQL syntax. Query could not be parsed."

    non_semicolon = [
        stmt
        for stmt in parsed_list
        if stmt is not None and not isinstance(stmt, exp.Semicolon)
    ]
    if len(non_semicolon) == 0:
        return None, "SYNTAX_ERROR", "Could not parse SQL query expression."
    if len(non_semicolon) > 1:
        return (
            None,
            "UNSAFE_SQL",
            "Multi-statement queries separated by semicolons are strictly prohibited.",
        )

    parsed = non_semicolon[0]

    # Guard 3: Root statement must be an approved read-only analytical query
    root_check = parsed
    while isinstance(root_check, exp.Subquery):
        root_check = root_check.this

    if not isinstance(root_check, ALLOWED_STATEMENT_ROOTS):
        return (
            None,
            "UNSAFE_SQL",
            "Only SELECT read-only queries are allowed.",
        )

    # Guard 4: Recursive AST walk for prohibited nodes, locking clauses, and function policy
    for node in parsed.walk():
        if isinstance(node, PROHIBITED_AST_NODES):
            node_type = node.key.upper() if getattr(node, "key", None) else type(node).__name__
            return (
                None,
                "UNSAFE_SQL",
                f"Prohibited SQL operation detected: '{node_type}'.",
            )

        # Reject SELECT ... INTO and locking clauses explicitly
        if isinstance(node, exp.Select):
            if node.args.get("into") is not None:
                return (
                    None,
                    "UNSAFE_SQL",
                    "Prohibited SQL operation detected: 'INTO'.",
                )
            if node.args.get("locks"):
                return (
                    None,
                    "UNSAFE_SQL",
                    "Prohibited SQL locking clause detected.",
                )

        # Reject schema-qualified function calls (e.g., pg_catalog.pg_sleep(...))
        if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Func):
            return (
                None,
                "UNSAFE_SQL",
                "Schema-qualified SQL functions are not permitted.",
            )

        # Reject table-valued function invocations in FROM/JOIN clauses
        if isinstance(node, exp.Table) and not isinstance(node.this, exp.Identifier):
            return (
                None,
                "UNSAFE_SQL",
                "Table-valued functions and non-identifier table references are not permitted.",
            )

        # Reject unqualified, unquoted SQL system-info special values (e.g., SESSION_USER, CURRENT_CATALOG)
        if (
            isinstance(node, exp.Column)
            and isinstance(node.this, exp.Identifier)
            and not node.this.quoted
            and not str(node.table or "").strip()
            and not str(node.db or "").strip()
            and not str(node.catalog or "").strip()
            and str(node.name or "").strip().lower() in BLOCKED_SYSTEM_VALUE_COLUMNS
        ):
            return (
                None,
                "UNSAFE_SQL",
                "System metadata expressions are not permitted.",
            )

        # Positive function allowlist (exact class match or explicit anonymous allowlist)
        if isinstance(node, exp.Func):
            if isinstance(node, exp.Anonymous):
                fn_name = (node.name or "").strip().lower()
                if not fn_name or fn_name not in ALLOWED_ANONYMOUS_FUNCTIONS:
                    return (
                        None,
                        "UNSAFE_SQL",
                        f"Unapproved SQL function detected: '{fn_name or 'unknown'}'.",
                    )
            elif type(node) not in ALLOWED_FUNC_TYPES:
                fn_label = node.key.lower() if getattr(node, "key", None) else type(node).__name__
                return (
                    None,
                    "UNSAFE_SQL",
                    f"Unapproved SQL function detected: '{fn_label}'.",
                )

    return parsed, None, None


def _authorize_physical_table(
    table_node: exp.Table,
    auth_context: AuthorizedDataContext,
    norm_dialect: str,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Validates a single physical exp.Table reference against internal/system blocks,
    schema/catalog restrictions, core-table flag, and exact C4 allowlist membership.
    """
    # Block any catalog qualifier (e.g., db.schema.table or attached database)
    catalog_node = table_node.args.get("catalog")
    if catalog_node is not None and str(table_node.catalog or "").strip():
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Cross-database or catalog-qualified table references are not permitted.",
        )

    # Validate optional schema qualifier
    db_node = table_node.args.get("db")
    if db_node is not None and str(table_node.db or "").strip():
        raw_schema = str(table_node.db).strip()
        schema_lower = raw_schema.lower()
        if _is_quoted_mixed_case(db_node):
            return (
                False,
                "UNAUTHORIZED_TABLE",
                "Query references an unauthorized schema qualifier.",
            )
        if _is_blocked_schema_name(schema_lower):
            return (
                False,
                "UNAUTHORIZED_TABLE",
                "Access to system schemas is strictly prohibited.",
            )
        allowed_schemas = ALLOWED_SCHEMAS_BY_DIALECT.get(
            norm_dialect, frozenset({"public"})
        )
        if schema_lower not in allowed_schemas:
            return (
                False,
                "UNAUTHORIZED_TABLE",
                "Query references an unauthorized schema qualifier.",
            )

    # Validate table identifier
    ident_node = table_node.this
    if not isinstance(ident_node, exp.Identifier):
        return (
            False,
            "UNSAFE_SQL",
            "Non-identifier table references are not permitted.",
        )

    raw_table = str(table_node.name or "").strip()
    if not raw_table:
        return (
            False,
            "UNSAFE_SQL",
            "Empty or invalid table reference detected.",
        )

    table_lower = raw_table.lower()

    # Always block internal and system tables regardless of casing or qualification
    if _is_protected_table_name(table_lower):
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Access to internal or system tables is strictly prohibited.",
        )

    # Reject quoted mixed-case identifiers (in PostgreSQL "Customers" != customers)
    if _is_quoted_mixed_case(ident_node):
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Query references an unauthorized table.",
        )

    if not TABLE_IDENTIFIER.fullmatch(table_lower):
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Query references an unauthorized or invalid table identifier.",
        )

    # Defense-in-depth against model_construct()/model_copy(update=...) bypasses
    if table_lower in CORE_BUSINESS_TABLES and not auth_context.core_tables_enabled:
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Core business table access is not enabled for this authorization context.",
        )

    if not auth_context.allows_table(table_lower):
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Query references a table not authorized for this workspace context.",
        )

    return True, None, None


def _authorize_ast_scoped(
    node: exp.Expression,
    auth_context: AuthorizedDataContext,
    norm_dialect: str,
    visible_ctes: FrozenSet[str],
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Recursively validates table authorization while respecting lexical CTE scoping.
    CTE names only apply to unqualified table references declared within their owning scope.
    """
    # Handle CTE scope introduction on query nodes carrying a WITH clause
    with_node = node.args.get("with") if isinstance(node, exp.Expression) else None
    current_ctes: Set[str] = set(visible_ctes)

    if isinstance(with_node, exp.With):
        is_recursive = bool(with_node.args.get("recursive"))
        for cte in with_node.expressions:
            if not isinstance(cte, exp.CTE):
                return (
                    False,
                    "UNSAFE_SQL",
                    "Invalid CTE construct detected.",
                )
            cte_ident = cte.args.get("alias")
            cte_name_raw = ""
            if isinstance(cte_ident, exp.TableAlias):
                cte_name_raw = str(cte_ident.name or "").strip()
            else:
                cte_name_raw = str(cte.alias_or_name or "").strip()

            cte_name_lower = cte_name_raw.lower()
            if not cte_name_lower:
                return (
                    False,
                    "SYNTAX_ERROR",
                    "CTE definition is missing a valid alias.",
                )

            if _is_protected_table_name(cte_name_lower):
                return (
                    False,
                    "UNAUTHORIZED_TABLE",
                    "CTE names may not shadow internal or system tables.",
                )

            # In non-recursive WITH, a CTE cannot reference itself (so self-names
            # inside its own body are validated as physical tables against C4).
            inner_ctes = set(current_ctes)
            if is_recursive:
                inner_ctes.add(cte_name_lower)

            ok, err_type, err_msg = _authorize_ast_scoped(
                cte.this, auth_context, norm_dialect, frozenset(inner_ctes)
            )
            if not ok:
                return ok, err_type, err_msg

            current_ctes.add(cte_name_lower)

    frozen_current = frozenset(current_ctes)

    # Check if this node is a table reference
    if isinstance(node, exp.Table):
        has_qualifier = bool(str(node.catalog or "").strip()) or bool(
            str(node.db or "").strip()
        )
        ident_node = node.this
        raw_name = str(node.name or "").strip()
        name_lower = raw_name.lower()

        # Unqualified table reference matching a visible CTE alias in lexical scope
        if (
            not has_qualifier
            and isinstance(ident_node, exp.Identifier)
            and not _is_quoted_mixed_case(ident_node)
            and name_lower in frozen_current
        ):
            return True, None, None

        return _authorize_physical_table(node, auth_context, norm_dialect)

    # Recurse into children (skipping 'with' which we already validated above)
    for arg_key, arg_val in node.args.items():
        if arg_key == "with":
            continue
        if isinstance(arg_val, exp.Expression):
            ok, err_type, err_msg = _authorize_ast_scoped(
                arg_val, auth_context, norm_dialect, frozen_current
            )
            if not ok:
                return ok, err_type, err_msg
        elif isinstance(arg_val, list):
            for item in arg_val:
                if isinstance(item, exp.Expression):
                    ok, err_type, err_msg = _authorize_ast_scoped(
                        item, auth_context, norm_dialect, frozen_current
                    )
                    if not ok:
                        return ok, err_type, err_msg

    return True, None, None


def _validate_auth_context(
    auth_context: Optional[AuthorizedDataContext],
) -> Tuple[bool, Optional[str], Optional[str]]:
    if auth_context is None or not isinstance(auth_context, AuthorizedDataContext):
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "Authorized data context is required to execute analytical SQL.",
        )
    if not auth_context.allowed_tables:
        return (
            False,
            "UNAUTHORIZED_TABLE",
            "No analytical tables are authorized for this workspace context.",
        )
    return True, None, None


def _validate_and_parse(
    raw_sql: str,
    auth_context: Optional[AuthorizedDataContext],
    dialect: Optional[str] = "postgres",
) -> Tuple[Optional[exp.Expression], Optional[str], Optional[str]]:
    """
    Full fail-closed validation pipeline:
    1. Single-statement and AST read-only/function safety validation
    2. Mandatory C4 AuthorizedDataContext presence & non-empty allowlist check
    3. Lexical CTE-scoped physical table authorization
    """
    parsed, err_type, err_msg = _parse_single_readonly_ast(raw_sql)
    if parsed is None:
        return None, err_type, err_msg

    ctx_ok, ctx_err_type, ctx_err_msg = _validate_auth_context(auth_context)
    if not ctx_ok:
        return None, ctx_err_type, ctx_err_msg

    norm_dialect = _normalize_dialect(dialect)
    auth_ok, auth_err_type, auth_err_msg = _authorize_ast_scoped(
        parsed, auth_context, norm_dialect, frozenset()
    )
    if not auth_ok:
        return None, auth_err_type, auth_err_msg

    return parsed, None, None


def validate_sql_safety(
    raw_sql: str,
    auth_context: Optional[AuthorizedDataContext] = None,
    *,
    dialect: Optional[str] = "postgres",
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Validates that a SQL string is syntactically valid, strictly read-only,
    uses only approved SQL functions, and references only C4-authorized tables.
    Returns (is_valid, error_type, error_message).
    """
    if not isinstance(raw_sql, str):
        return False, "SYNTAX_ERROR", "SQL query must be a string."

    parsed, err_type, err_msg = _validate_and_parse(
        raw_sql, auth_context=auth_context, dialect=dialect
    )
    if parsed is None:
        return False, err_type, err_msg
    return True, None, None


def _validate_max_rows(raw_max_rows: Any) -> Tuple[Optional[int], Optional[str], Optional[str]]:
    if raw_max_rows is None:
        return DEFAULT_MAX_ROWS, None, None
    if isinstance(raw_max_rows, bool) or not isinstance(raw_max_rows, int):
        return (
            None,
            "SYNTAX_ERROR",
            f"Invalid max_rows value; must be an integer between 1 and {ABSOLUTE_MAX_ROWS}.",
        )
    if raw_max_rows < 1 or raw_max_rows > ABSOLUTE_MAX_ROWS:
        return (
            None,
            "SYNTAX_ERROR",
            f"Invalid max_rows value; must be an integer between 1 and {ABSOLUTE_MAX_ROWS}.",
        )
    return raw_max_rows, None, None


def _extract_literal_int(expr: Any) -> Optional[int]:
    if isinstance(expr, exp.Literal) and expr.is_int:
        try:
            return int(expr.this)
        except (TypeError, ValueError):
            return None
    if isinstance(expr, exp.Neg) and isinstance(expr.this, exp.Literal) and expr.this.is_int:
        try:
            return -int(expr.this.this)
        except (TypeError, ValueError):
            return None
    return None


def _apply_row_limit(
    parsed: exp.Expression,
    effective_limit: int,
    sqlglot_dialect: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Enforces a strict outer row bound (effective_limit + 1 for truncation detection)
    on the parsed AST, including queries with explicit oversized LIMIT, LIMIT ALL,
    expression LIMIT, FETCH FIRST, and set operations. Fails closed on any error.
    """
    probe_limit = effective_limit + 1
    try:
        capped_ast = parsed.copy()

        # Unwrap outer redundant parens/subquery only when checking limit metadata
        target = capped_ast
        while isinstance(target, exp.Subquery) and isinstance(target.this, ALLOWED_STATEMENT_ROOTS):
            target = target.this

        offset_node = target.args.get("offset")
        if isinstance(offset_node, exp.Offset):
            offset_lit = _extract_literal_int(offset_node.expression)
            if offset_lit is not None and offset_lit < 0:
                return None, "SYNTAX_ERROR", "OFFSET value must be non-negative."

        limit_node = target.args.get("limit")
        if limit_node is None:
            target.set("limit", exp.Limit(expression=exp.Literal.number(probe_limit)))
        elif isinstance(limit_node, exp.Limit):
            lit = _extract_literal_int(limit_node.expression)
            if lit is not None:
                if lit < 0:
                    return None, "SYNTAX_ERROR", "LIMIT value must be non-negative."
                if lit > effective_limit:
                    target.set(
                        "limit", exp.Limit(expression=exp.Literal.number(probe_limit))
                    )
            else:
                # Non-literal LIMIT (e.g., LIMIT ALL, subquery, expression):
                # replace with strict probe_limit so neither engine executes unbounded.
                target.set(
                    "limit", exp.Limit(expression=exp.Literal.number(probe_limit))
                )
        elif isinstance(limit_node, exp.Fetch):
            lit = _extract_literal_int(limit_node.args.get("count"))
            if lit is not None:
                if lit < 0:
                    return None, "SYNTAX_ERROR", "FETCH count must be non-negative."
                bounded = min(lit, probe_limit)
            else:
                bounded = probe_limit
            target.set("limit", exp.Limit(expression=exp.Literal.number(bounded)))
        else:
            return (
                None,
                "UNSAFE_SQL",
                "Unsupported row-limit clause detected.",
            )

        sql_to_execute = capped_ast.sql(dialect=sqlglot_dialect)
        if not sql_to_execute or not sql_to_execute.strip():
            return (
                None,
                "SYNTAX_ERROR",
                "Query could not be safely prepared for execution.",
            )

        # Defense-in-depth: verify reserialized SQL still parses as a single read-only AST
        recheck = sqlglot.parse(sql_to_execute, read=sqlglot_dialect)
        recheck_stmts = [
            s for s in recheck if s is not None and not isinstance(s, exp.Semicolon)
        ]
        if len(recheck_stmts) != 1:
            return (
                None,
                "SYNTAX_ERROR",
                "Query could not be safely validated after preparation.",
            )
        recheck_root = recheck_stmts[0]
        while isinstance(recheck_root, exp.Subquery):
            recheck_root = recheck_root.this
        if not isinstance(recheck_root, ALLOWED_STATEMENT_ROOTS):
            return (
                None,
                "UNSAFE_SQL",
                "Query could not be safely validated after preparation.",
            )

        return sql_to_execute, None, None
    except Exception:
        return (
            None,
            "SYNTAX_ERROR",
            "Query could not be safely validated and prepared for execution.",
        )


def _get_raw_dbapi_connection(sa_conn: Any) -> Any:
    fairy = getattr(sa_conn, "connection", None)
    if fairy is None:
        return None
    driver_conn = getattr(fairy, "driver_connection", None)
    if driver_conn is not None:
        return driver_conn
    return getattr(fairy, "connection", None)


def _detect_dialect_name(db: Any) -> str:
    bind = getattr(db, "bind", None)
    if bind is None and hasattr(db, "get_bind"):
        try:
            bind = db.get_bind()
        except Exception:
            bind = None
    if bind is not None and getattr(bind, "dialect", None) is not None:
        return str(bind.dialect.name or "postgres").lower()
    return "postgres"


def _classify_execution_error(exc: Exception, timed_out: bool) -> Tuple[str, str]:
    """
    Maps database exceptions to standardized C7 error types with sanitized messages.
    Never exposes raw driver messages, credentials, hostnames, file paths, or stack traces.
    """
    if timed_out:
        return (
            "TIMEOUT",
            f"Query execution cancelled: exceeded {STATEMENT_TIMEOUT_SECONDS:.1f} second statement timeout limit.",
        )

    orig = getattr(exc, "orig", None)
    pgcode = getattr(orig, "pgcode", None) if orig is not None else None
    err_lower = str(exc).lower()

    if (
        pgcode == "57014"
        or "canceling statement due to statement timeout" in err_lower
        or "statement timeout" in err_lower
        or "query_canceled" in err_lower
        or "interrupted" in err_lower
    ):
        return (
            "TIMEOUT",
            f"Query execution cancelled: exceeded {STATEMENT_TIMEOUT_SECONDS:.1f} second statement timeout limit.",
        )

    if (
        pgcode in ("42P01", "42703")
        or "does not exist" in err_lower
        or "no such table" in err_lower
        or "no such column" in err_lower
        or "undefined column" in err_lower
        or "undefined table" in err_lower
    ):
        return (
            "UNKNOWN_IDENTIFIER",
            "Database query error: referenced table or column does not exist.",
        )

    if pgcode == "42501" or "permission denied" in err_lower:
        return (
            "UNAUTHORIZED_TABLE",
            "Database access denied for the requested query.",
        )

    if pgcode == "25006" or "read-only transaction" in err_lower or "readonly" in err_lower:
        return (
            "UNSAFE_SQL",
            "Write operations are prohibited in read-only execution mode.",
        )

    return (
        "EXECUTION_ERROR",
        "Database execution error: query could not be completed.",
    )


def execute_read_only_sql(
    db: Any,
    request: Any = None,
    auth_context: Optional[AuthorizedDataContext] = None,
    *,
    _timeout_seconds: float = STATEMENT_TIMEOUT_SECONDS,
) -> SQLQueryResult:
    """
    Executes a read-only SQL query safely against PostgreSQL (or SQLite dev/test)
    with mandatory C4 AuthorizedDataContext enforcement, AST/function validation,
    statement timeout, bounded fetch size, and sanitized error responses.

    Supports legacy parameter ordering: execute_read_only_sql(db, request, auth_context=...)
    or execute_read_only_sql(request, db, auth_context=...).
    Never extracts auth_context or allowed_tables from the request payload.
    """
    if isinstance(db, (str, SQLQueryRequest)) and not isinstance(
        request, (str, SQLQueryRequest)
    ):
        db, request = request, db

    raw_sql = ""
    raw_max_rows: Any = DEFAULT_MAX_ROWS

    if isinstance(request, str):
        raw_sql = request.strip()
    elif isinstance(request, SQLQueryRequest):
        raw_sql = request.sql.strip() if isinstance(request.sql, str) else ""
        raw_max_rows = request.max_rows
    elif request is not None and hasattr(request, "sql"):
        raw_sql = str(request.sql).strip()
        raw_max_rows = getattr(request, "max_rows", DEFAULT_MAX_ROWS)
    else:
        return SQLQueryResult(
            success=False,
            sql="",
            error_type="SYNTAX_ERROR",
            error_message="Empty SQL query provided.",
        )

    # Validate max_rows strictly (never trust unvalidated values)
    effective_limit, lim_err_type, lim_err_msg = _validate_max_rows(raw_max_rows)
    if effective_limit is None:
        return SQLQueryResult(
            success=False,
            sql=raw_sql,
            error_type=lim_err_type,
            error_message=lim_err_msg,
        )

    # Determine target dialect from DB bind
    dialect_name = _detect_dialect_name(db)
    sqlglot_dialect = _normalize_dialect(dialect_name)

    # Step 1: Fail-closed AST safety, function policy, and C4 table authorization
    parsed, err_type, err_msg = _validate_and_parse(
        raw_sql, auth_context=auth_context, dialect=sqlglot_dialect
    )
    if parsed is None:
        return SQLQueryResult(
            success=False,
            sql=raw_sql,
            error_type=err_type,
            error_message=err_msg,
        )

    # Step 2: Bounded LIMIT rewriting and fail-closed SQL reserialization
    sql_to_execute, prep_err_type, prep_err_msg = _apply_row_limit(
        parsed, effective_limit, sqlglot_dialect
    )
    if sql_to_execute is None:
        return SQLQueryResult(
            success=False,
            sql=raw_sql,
            error_type=prep_err_type,
            error_message=prep_err_msg,
        )

    # Bound internal timeout override so callers cannot raise timeout past 3.0s
    bounded_timeout_s = STATEMENT_TIMEOUT_SECONDS
    if isinstance(_timeout_seconds, (int, float)) and not isinstance(_timeout_seconds, bool):
        if 0 < float(_timeout_seconds) <= STATEMENT_TIMEOUT_SECONDS:
            bounded_timeout_s = float(_timeout_seconds)
    bounded_timeout_ms = max(1, min(STATEMENT_TIMEOUT_MS, int(bounded_timeout_s * 1000)))

    start_time = time.perf_counter()
    query_timestamp = datetime.now(timezone.utc).isoformat()
    query_hash = hashlib.sha256(raw_sql.encode("utf-8")).hexdigest()

    sqlite_raw_conn = None
    sqlite_handler_installed = False
    timed_out = False
    result = None

    try:
        if sqlglot_dialect == "postgres":
            # Guard against PostgreSQL AUTOCOMMIT where SET LOCAL has no effect
            sa_conn = db.connection()
            raw_conn = _get_raw_dbapi_connection(sa_conn)
            if raw_conn is not None and bool(getattr(raw_conn, "autocommit", False)):
                return SQLQueryResult(
                    success=False,
                    sql=raw_sql,
                    error_type="EXECUTION_ERROR",
                    error_message="Database execution error: transactional timeout enforcement is unavailable.",
                )
            # Apply genuine PostgreSQL statement timeout inside current transaction
            db.execute(text(f"SET LOCAL statement_timeout = {bounded_timeout_ms}"))
        elif sqlglot_dialect == "sqlite" and hasattr(db, "connection"):
            sa_conn = db.connection()
            raw_conn = _get_raw_dbapi_connection(sa_conn)
            if raw_conn is not None and hasattr(raw_conn, "set_progress_handler"):
                sqlite_raw_conn = raw_conn
                deadline = time.monotonic() + bounded_timeout_s

                def _sqlite_progress_handler() -> int:
                    nonlocal timed_out
                    if time.monotonic() >= deadline:
                        timed_out = True
                        return 1
                    return 0

                sqlite_raw_conn.set_progress_handler(
                    _sqlite_progress_handler,
                    SQLITE_PROGRESS_HANDLER_INSTRUCTIONS,
                )
                sqlite_handler_installed = True

        result = db.execute(text(sql_to_execute))
        columns = list(result.keys()) if result.returns_rows else []
        rows_fetched = (
            result.fetchmany(effective_limit + 1) if result.returns_rows else []
        )

        # If SQLite progress handler tripped right at fetch boundary, treat as timeout
        if timed_out:
            try:
                db.rollback()
            except Exception:
                pass
            return SQLQueryResult(
                success=False,
                sql=raw_sql,
                error_type="TIMEOUT",
                error_message=f"Query execution cancelled: exceeded {STATEMENT_TIMEOUT_SECONDS:.1f} second statement timeout limit.",
            )

        execution_time_ms = round((time.perf_counter() - start_time) * 1000, 2)

        truncated = len(rows_fetched) > effective_limit
        final_rows = rows_fetched[:effective_limit]

        data_dicts: List[Dict[str, Any]] = []
        for r in final_rows:
            row_dict: Dict[str, Any] = {}
            for col_name, val in zip(columns, r):
                if hasattr(val, "isoformat"):
                    row_dict[col_name] = val.isoformat()
                elif hasattr(val, "__float__"):
                    row_dict[col_name] = float(val)
                else:
                    row_dict[col_name] = val
            data_dicts.append(row_dict)

        metadata = QueryMetadata(
            execution_time_ms=execution_time_ms,
            row_count=len(data_dicts),
            columns=columns,
            truncated=truncated,
            query_hash=query_hash,
            timestamp=query_timestamp,
        )

        return SQLQueryResult(
            success=True,
            sql=raw_sql,
            data=data_dicts,
            columns=columns,
            row_count=len(data_dicts),
            metadata=metadata,
        )

    except Exception as exc:
        logger.warning(
            "SQL tool execution failed (type=%s, dialect=%s)",
            type(exc).__name__,
            sqlglot_dialect,
        )
        try:
            db.rollback()
        except Exception:
            pass
        mapped_type, mapped_msg = _classify_execution_error(exc, timed_out=timed_out)
        return SQLQueryResult(
            success=False,
            sql=raw_sql,
            error_type=mapped_type,
            error_message=mapped_msg,
        )
    finally:
        if result is not None:
            try:
                result.close()
            except Exception:
                pass
        if sqlite_handler_installed and sqlite_raw_conn is not None:
            try:
                sqlite_raw_conn.set_progress_handler(None, 0)
            except Exception:
                pass

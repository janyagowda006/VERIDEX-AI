from typing import Optional

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.schemas.authorization import (
    AuthorizedDataContext,
    CORE_BUSINESS_TABLES,
    INTERNAL_TABLES,
)
from app.schemas.sql_tool import SchemaContext, TableSchema, ColumnSchema, ForeignKeySchema

EXCLUDED_SYSTEM_TABLES = set(INTERNAL_TABLES) | {
    "investigation_audit_logs",
    "workspaces",
    "workspace_members",
    "workspace_memberships",
    "dataset_registry",
    "datasets",
    "alembic_version",
}

CORE_TABLE_ORDER = ("customers", "products", "orders", "order_items")


def _is_internal_table(table_name: str) -> bool:
    name = (table_name or "").strip().lower()
    return (
        not name
        or name in EXCLUDED_SYSTEM_TABLES
        or name.startswith(("investigation", "pg_", "sqlite_"))
    )


def _validate_schema_auth_context(
    auth_context: Optional[AuthorizedDataContext],
) -> Optional[frozenset[str]]:
    """
    Validates C4 AuthorizedDataContext fail-closed.
    Returns exact authorized lowercase table names, or None if access is denied.
    """
    if auth_context is None or not isinstance(auth_context, AuthorizedDataContext):
        return None
    if not auth_context.allowed_tables:
        return None
    if not isinstance(auth_context.core_tables_enabled, bool):
        return None

    try:
        # Defense-in-depth against model_construct()/model_copy(update=...) bypasses.
        validated = AuthorizedDataContext.model_validate(auth_context.model_dump())
    except Exception:
        return None

    allowed = set()
    for tbl in validated.allowed_tables:
        if _is_internal_table(tbl):
            return None
        if not validated.core_tables_enabled and tbl in CORE_BUSINESS_TABLES:
            return None
        allowed.add(tbl)
    return frozenset(allowed) if allowed else None


def get_database_schema(
    db: Session,
    auth_context: Optional[AuthorizedDataContext] = None,
) -> SchemaContext:
    """
    Deterministically introspects ONLY authorized database tables, columns,
    primary keys, and foreign keys within the server-resolved C4 context.

    Fails closed (returns empty SchemaContext) when:
    - auth_context is missing, empty, or invalid
    - schema inspection raises an exception
    Never exposes internal/system tables or unauthorized FK targets.
    """
    allowed_tables = _validate_schema_auth_context(auth_context)
    if not allowed_tables:
        return SchemaContext(tables=[])

    try:
        bind = db.get_bind()
        inspector = inspect(bind)
        all_table_names = inspector.get_table_names()
    except Exception:
        return SchemaContext(tables=[])

    # Intersect physical tables with exact C4 allowlist and exclude internal/system tables.
    target_tables = [
        t for t in all_table_names
        if t in allowed_tables and not _is_internal_table(t)
    ]

    ordered_tables = [t for t in CORE_TABLE_ORDER if t in target_tables]
    ordered_tables.extend(sorted(t for t in target_tables if t not in CORE_TABLE_ORDER))

    tables: list[TableSchema] = []
    for table_name in ordered_tables:
        try:
            if not inspector.has_table(table_name):
                continue
            columns_info = inspector.get_columns(table_name)
            pk_constraint = inspector.get_pk_constraint(table_name)
            pk_cols = set(pk_constraint.get("constrained_columns", []))
            fk_constraints = inspector.get_foreign_keys(table_name)
        except Exception:
            return SchemaContext(tables=[])

        col_schemas: list[ColumnSchema] = [
            ColumnSchema(
                name=col["name"],
                type=str(col["type"]),
                nullable=bool(col.get("nullable", True)),
                primary_key=col["name"] in pk_cols,
            )
            for col in columns_info
        ]

        fk_schemas: list[ForeignKeySchema] = []
        for fk in fk_constraints:
            referred_table = fk.get("referred_table", "")
            # Do not leak unauthorized or internal table names via foreign-key metadata.
            if referred_table not in allowed_tables or _is_internal_table(referred_table):
                continue
            fk_schemas.append(
                ForeignKeySchema(
                    constrained_columns=fk.get("constrained_columns", []),
                    referred_table=referred_table,
                    referred_columns=fk.get("referred_columns", []),
                )
            )

        tables.append(
            TableSchema(
                name=table_name,
                columns=col_schemas,
                foreign_keys=fk_schemas,
            )
        )

    return SchemaContext(tables=tables)

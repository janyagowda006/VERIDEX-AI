"""Acceptance tests for shared V2 authorization contracts."""

import pytest
from pydantic import ValidationError

from app.schemas.authorization import (
    AuthorizedDataContext,
    WorkspaceContext,
    WorkspaceRole,
)


def make_context(**overrides):
    values = {
        "workspace_id": "workspace-001",
        "user_id": "user-001",
    }
    values.update(overrides)
    return AuthorizedDataContext(**values)


def test_valid_workspace_context():
    ctx = WorkspaceContext(
        workspace_id="workspace-001",
        name="Personal workspace",
        owner_id="user-001",
        role="OWNER",
    )
    assert ctx.role == WorkspaceRole.OWNER


def test_invalid_workspace_role_rejected():
    with pytest.raises(ValidationError):
        WorkspaceContext(
            workspace_id="workspace-001",
            name="Personal workspace",
            owner_id="user-001",
            role="UNKNOWN",
        )


def test_workspace_context_is_immutable():
    ctx = WorkspaceContext(
        workspace_id="workspace-001",
        name="Personal workspace",
        owner_id="user-001",
        role="OWNER",
    )
    with pytest.raises(ValidationError):
        ctx.workspace_id = "another-workspace"


def test_empty_allowlist_denies_all_access():
    ctx = make_context()
    assert ctx.allowed_tables == ()
    assert not ctx.allows_table("orders")
    assert not ctx.allows_table("uploaded_sales")


def test_core_tables_disabled_by_default():
    assert make_context().core_tables_enabled is False


def test_explicit_uploaded_table_access():
    ctx = make_context(allowed_tables=["uploaded_sales"])
    assert ctx.allows_table("uploaded_sales")
    assert not ctx.allows_table("uploaded_other")


def test_core_table_requires_explicit_enablement():
    with pytest.raises(ValidationError):
        make_context(allowed_tables=["orders"])


def test_explicit_core_table_access():
    ctx = make_context(
        allowed_tables=["orders"],
        core_tables_enabled=True,
    )
    assert ctx.allows_table("orders")
    assert not ctx.allows_table("customers")


def test_core_enablement_does_not_grant_implicit_access():
    ctx = make_context(core_tables_enabled=True)
    assert not ctx.allows_table("orders")


@pytest.mark.parametrize("table", [
    "users",
    "investigations",
    "investigation_turns",
    "investigation_reviews",
    "audit_logs",
    "alembic_version",
    "workspaces",
    "dataset_registry",
    "pg_catalog",
    "sqlite_master",
])
def test_internal_tables_rejected(table):
    with pytest.raises(ValidationError):
        make_context(
            allowed_tables=[table],
            core_tables_enabled=True,
        )


@pytest.mark.parametrize("table", [
    "",
    "*",
    "public.orders",
    "orders; DROP TABLE users",
    "orders JOIN users",
    "ORDERS",
    "orders--",
    "a" * 64,
])
def test_invalid_table_identifiers_rejected(table):
    with pytest.raises(ValidationError):
        make_context(allowed_tables=[table])


@pytest.mark.parametrize("field", ["workspace_id", "user_id"])
def test_blank_identity_rejected(field):
    with pytest.raises(ValidationError):
        make_context(**{field: "   "})


def test_unexpected_fields_rejected():
    with pytest.raises(ValidationError):
        make_context(is_admin=True)


def test_allowlist_is_deterministic_and_unique():
    ctx = make_context(
        allowed_tables=[
            "uploaded_z",
            "uploaded_a",
            "uploaded_z",
        ]
    )
    assert ctx.allowed_tables == (
        "uploaded_a",
        "uploaded_z",
    )


def test_authorization_context_is_immutable():
    ctx = make_context(allowed_tables=["uploaded_sales"])
    with pytest.raises(ValidationError):
        ctx.allowed_tables = ("users",)


def test_authorization_context_json_roundtrip():
    ctx = make_context(allowed_tables=["uploaded_sales"])
    restored = AuthorizedDataContext.model_validate_json(
        ctx.model_dump_json()
    )
    assert restored == ctx


def test_boolean_coercion_rejected():
    with pytest.raises(ValidationError):
        make_context(core_tables_enabled="true")


def test_required_identity_cannot_be_omitted():
    with pytest.raises(ValidationError):
        AuthorizedDataContext(workspace_id="workspace-001")


def test_exact_table_membership():
    ctx = make_context(allowed_tables=["uploaded_sales"])
    assert not ctx.allows_table("uploaded_sales_backup")
    assert not ctx.allows_table("UPLOADED_SALES")
    assert not ctx.allows_table("public.uploaded_sales")

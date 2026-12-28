"""Shared internal authorization contracts for VERIDEX V2.

These models carry server-resolved authorization information.
They do not authenticate users or establish database permissions.
Never construct them directly from untrusted request payloads.
"""

import re
from enum import Enum

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


CORE_BUSINESS_TABLES = frozenset({
    "customers",
    "products",
    "orders",
    "order_items",
    "campaigns",
    "campaign_exposures",
})

INTERNAL_TABLES = frozenset({
    "users",
    "investigations",
    "investigation_turns",
    "investigation_reviews",
    "audit_logs",
    "alembic_version",
    "workspaces",
    "workspace_members",
    "workspace_memberships",
    "dataset_registry",
    "datasets",
})

TABLE_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class WorkspaceRole(str, Enum):
    OWNER = "OWNER"
    MEMBER = "MEMBER"
    ADMIN = "ADMIN"


class WorkspaceContext(BaseModel):
    """Server-resolved workspace membership context."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )

    workspace_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    owner_id: str = Field(min_length=1, max_length=128)
    role: WorkspaceRole


class AuthorizedDataContext(BaseModel):
    """Explicit table authorization for one user and workspace.

    An empty allowlist grants no analytical table access.
    Core business tables require explicit authorization.
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )

    workspace_id: str = Field(min_length=1, max_length=128)
    user_id: str = Field(min_length=1, max_length=128)
    allowed_tables: tuple[str, ...] = Field(default_factory=tuple)
    core_tables_enabled: bool = Field(default=False, strict=True)

    @field_validator("allowed_tables")
    @classmethod
    def validate_allowed_tables(
        cls, tables: tuple[str, ...]
    ) -> tuple[str, ...]:
        for table in tables:
            if not TABLE_IDENTIFIER.fullmatch(table):
                raise ValueError("Invalid analytical table identifier")

            if (
                table in INTERNAL_TABLES
                or table.startswith(("investigation", "pg_", "sqlite_"))
            ):
                raise ValueError("Internal tables cannot be authorized")

        return tuple(sorted(set(tables)))

    @model_validator(mode="after")
    def validate_core_table_access(self):
        if not self.core_tables_enabled:
            if CORE_BUSINESS_TABLES.intersection(self.allowed_tables):
                raise ValueError(
                    "Core business table access is not enabled"
                )
        return self

    def allows_table(self, table_name: str) -> bool:
        """Check exact membership in the authorized table allowlist."""
        return table_name in self.allowed_tables

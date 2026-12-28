"""Server-side workspace resolution, membership checks, and C4 AuthorizedDataContext builder (A2)."""

from typing import List, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.dataset import DatasetRegistry
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.schemas.authorization import (
    AuthorizedDataContext,
    CORE_BUSINESS_TABLES,
    INTERNAL_TABLES,
    TABLE_IDENTIFIER,
    WorkspaceContext,
    WorkspaceRole,
)

# Physical native analytical tables present in ORM metadata.
NATIVE_CORE_TABLES = ("customers", "products", "orders", "order_items")


def _is_safe_analytical_table(table_name: str) -> bool:
    name = (table_name or "").strip()
    return (
        bool(TABLE_IDENTIFIER.fullmatch(name))
        and name not in INTERNAL_TABLES
        and not name.startswith(("investigation", "pg_", "sqlite_"))
    )


def _to_workspace_context(ws: Workspace, role_str: str) -> WorkspaceContext:
    try:
        ws_role = WorkspaceRole(str(role_str).upper())
    except ValueError:
        ws_role = WorkspaceRole.MEMBER
    return WorkspaceContext(
        workspace_id=ws.workspace_id,
        name=ws.name,
        owner_id=ws.owner_id,
        role=ws_role,
    )


def get_or_create_default_workspace(db: Session, user: User) -> Workspace:
    """
    Returns the user's owned default workspace, creating it (with OWNER membership)
    if missing. core_tables_enabled defaults to False so shared core tables require
    explicit server-side enablement.
    """
    existing = (
        db.query(Workspace)
        .filter(Workspace.owner_id == user.user_id)
        .order_by(Workspace.created_at.asc())
        .first()
    )
    if existing:
        # Ensure OWNER membership row exists for consistency
        mem = (
            db.query(WorkspaceMember)
            .filter(
                WorkspaceMember.workspace_id == existing.workspace_id,
                WorkspaceMember.user_id == user.user_id,
            )
            .first()
        )
        if not mem:
            db.add(
                WorkspaceMember(
                    id=str(uuid.uuid4()),
                    workspace_id=existing.workspace_id,
                    user_id=user.user_id,
                    role=WorkspaceRole.OWNER.value,
                )
            )
            db.commit()
            db.refresh(existing)
        return existing

    ws_id = str(uuid.uuid4())
    display_name = (user.full_name or user.email.split("@")[0] or "User").strip()
    ws = Workspace(
        workspace_id=ws_id,
        name=f"{display_name} Workspace",
        owner_id=user.user_id,
        core_tables_enabled=False,
    )
    member = WorkspaceMember(
        id=str(uuid.uuid4()),
        workspace_id=ws_id,
        user_id=user.user_id,
        role=WorkspaceRole.OWNER.value,
    )
    db.add(ws)
    db.add(member)
    try:
        db.commit()
        db.refresh(ws)
    except Exception:
        db.rollback()
        raise
    return ws


def list_user_workspaces(db: Session, user: User) -> List[WorkspaceContext]:
    """Lists all workspaces where the authenticated user is a member."""
    get_or_create_default_workspace(db, user)
    rows = (
        db.query(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.workspace_id)
        .filter(WorkspaceMember.user_id == user.user_id)
        .order_by(Workspace.created_at.asc())
        .all()
    )
    return [_to_workspace_context(ws, role) for ws, role in rows]


def resolve_workspace_context(
    db: Session,
    user: User,
    workspace_id: Optional[str] = None,
) -> WorkspaceContext:
    """
    Resolves and authorizes a single workspace for the authenticated user.
    - When workspace_id is omitted: returns/creates the user's personal default workspace.
    - When workspace_id is supplied: treated strictly as an untrusted ID verified against
      WorkspaceMember. Missing or unauthorized workspace returns HTTP 403 (fail closed).
    """
    if workspace_id is None or not str(workspace_id).strip():
        ws = get_or_create_default_workspace(db, user)
        return _to_workspace_context(ws, WorkspaceRole.OWNER.value)

    target_id = str(workspace_id).strip()
    row = (
        db.query(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.workspace_id)
        .filter(
            Workspace.workspace_id == target_id,
            WorkspaceMember.user_id == user.user_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You are not authorized to access the requested workspace.",
        )
    ws, role = row
    return _to_workspace_context(ws, role)


def resolve_authorized_data_context(
    db: Session,
    user: User,
    workspace_id: Optional[str] = None,
) -> AuthorizedDataContext:
    """
    Builds the canonical immutable C4 AuthorizedDataContext strictly from
    server-side workspace membership and DatasetRegistry records.
    """
    ws_ctx = resolve_workspace_context(db, user, workspace_id=workspace_id)
    ws = db.query(Workspace).filter(Workspace.workspace_id == ws_ctx.workspace_id).first()
    if not ws:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Workspace could not be verified.",
        )

    core_enabled = bool(ws.core_tables_enabled is True)

    registry_tables = [
        row[0]
        for row in db.query(DatasetRegistry.table_name)
        .filter(DatasetRegistry.workspace_id == ws.workspace_id)
        .all()
    ]

    allowed: set[str] = set()
    for tbl in registry_tables:
        if not _is_safe_analytical_table(tbl):
            continue
        if not core_enabled and tbl in CORE_BUSINESS_TABLES:
            continue
        allowed.add(tbl)

    if core_enabled:
        for core_tbl in NATIVE_CORE_TABLES:
            if _is_safe_analytical_table(core_tbl):
                allowed.add(core_tbl)

    return AuthorizedDataContext(
        workspace_id=ws.workspace_id,
        user_id=user.user_id,
        allowed_tables=tuple(sorted(allowed)),
        core_tables_enabled=core_enabled,
    )

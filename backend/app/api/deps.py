import os
from typing import Optional
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.core.config import settings, normalize_environment, SECURE_ENVIRONMENTS
from app.core.db import get_db
from app.core.auth import decode_access_token, get_password_hash
from app.models.user import User
from app.schemas.authorization import AuthorizedDataContext, WorkspaceContext
from app.services.workspace_service import (
    resolve_authorized_data_context,
    resolve_workspace_context,
)

security_scheme = HTTPBearer(auto_error=False)

DEFAULT_USERS = [
    {
        "user_id": "usr_analyst_01",
        "email": "analyst@veridex.ai",
        "password": "password123",
        "full_name": "Alice Analyst",
        "role": "ANALYST"
    },
    {
        "user_id": "usr_reviewer_01",
        "email": "reviewer@veridex.ai",
        "password": "password123",
        "full_name": "Bob Reviewer",
        "role": "REVIEWER"
    },
    {
        "user_id": "usr_auditor_01",
        "email": "auditor@veridex.ai",
        "password": "password123",
        "full_name": "Carol Auditor",
        "role": "AUDITOR"
    },
    {
        "user_id": "usr_admin_01",
        "email": "admin@veridex.ai",
        "password": "password123",
        "full_name": "Dave Admin",
        "role": "ADMIN"
    }
]


def _resolve_request_environment(request: Optional[Request] = None) -> str:
    process_env = normalize_environment()
    raw_env = getattr(request.app.state, "ENVIRONMENT", None) if request is not None else None
    env = normalize_environment(raw_env) if raw_env is not None else process_env
    if process_env in SECURE_ENVIRONMENTS and env not in SECURE_ENVIRONMENTS:
        return process_env
    return env


def is_demo_identity(user_id: str, email: str) -> bool:
    return any(
        str(user_id or "").casefold() == entry["user_id"].casefold()
        or str(email or "").strip().casefold() == entry["email"].casefold()
        for entry in DEFAULT_USERS
    )


def _configured_flag(name: str) -> bool:
    value = os.environ.get(name)
    if value is not None:
        return value.strip().lower() in ("1", "true", "yes")
    return getattr(settings, name, False) is True


def _is_mock_auth_enabled(request: Request, env: str) -> bool:
    """
    Dev/test header mock auth is strictly disabled in staging/production,
    and even in development/test requires explicit opt-in configuration.
    """
    if env in SECURE_ENVIRONMENTS:
        return False
    app_flag = getattr(request.app.state, "ALLOW_DEV_MOCK_AUTH", None)
    if app_flag is not None:
        return app_flag is True
    return _configured_flag("ALLOW_DEV_MOCK_AUTH")


def seed_default_users_if_needed(
    db: Session,
    environment: Optional[str] = None,
    allow_test_seed: Optional[bool] = None
) -> bool:
    """
    Seeds demo accounts only in explicitly enabled local development or isolated in-memory tests.
    Strictly disabled in production and staging, including when test flags are present.
    Never performs runtime schema creation (Base.metadata.create_all).
    Returns True if seeding was executed, False if blocked by environment rules.
    """
    env = normalize_environment(environment)
    is_test_opt_in = (
        bool(allow_test_seed)
        if allow_test_seed is not None
        else os.environ.get("TESTING", "").strip().lower() in ("1", "true", "yes")
    )
    if env in SECURE_ENVIRONMENTS or normalize_environment() in SECURE_ENVIRONMENTS:
        return False
    if not is_test_opt_in and not (env == "development" and _configured_flag("ALLOW_DEV_DEMO_SEED")):
        return False

    try:
        bind = db.get_bind()
        url = getattr(bind, "url", None) or bind.engine.url
        # TESTING may only seed isolated in-memory SQLite. An explicit dev opt-in
        # may additionally seed a local SQLite file or loopback PostgreSQL.
        if is_test_opt_in:
            if url.get_backend_name() != "sqlite" or url.database not in (None, "", ":memory:"):
                return False
        elif url.get_backend_name() != "sqlite" and not (
            url.get_backend_name() == "postgresql"
            and url.host in ("localhost", "127.0.0.1", "::1")
        ):
            return False

        existing = db.query(User.user_id).filter(User.email == "analyst@veridex.ai").first()
        if not existing:
            sp = db.begin_nested()
            try:
                for u_data in DEFAULT_USERS:
                    if not db.query(User.user_id).filter(User.email == u_data["email"]).first():
                        new_user = User(
                            user_id=u_data["user_id"],
                            email=u_data["email"],
                            hashed_password=get_password_hash(u_data["password"]),
                            full_name=u_data["full_name"],
                            role=u_data["role"],
                            is_active=True
                        )
                        db.add(new_user)
                sp.commit()
                db.commit()
            except Exception:
                sp.rollback()
                db.rollback()
                return False
        return True
    except Exception:
        db.rollback()
        return False


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db)
) -> User:
    """
    Extracts and verifies the authenticated user from a Bearer JWT token
    (or explicitly enabled non-production mock headers).
    Never implicitly grants unauthenticated administrator access,
    never performs database schema creation, and always resolves
    authoritative role/active state from the database user record.
    """
    env = _resolve_request_environment(request)

    token: Optional[str] = None
    auth_header = request.headers.get("Authorization")
    if credentials and credentials.credentials:
        token = credentials.credentials.strip()
    elif auth_header is not None:
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

    mock_user_id = request.headers.get("X-Veridex-Mock-User-Id")
    mock_role = request.headers.get("X-Veridex-Mock-Role")
    no_auth_fallback = request.headers.get("X-Veridex-No-Auth-Fallback")

    if not token and not no_auth_fallback and (mock_user_id or mock_role):
        if _is_mock_auth_enabled(request, env):
            user = None
            if mock_user_id:
                user = db.query(User).filter(User.user_id == mock_user_id).first()
            elif mock_role and mock_role in ("ANALYST", "REVIEWER", "AUDITOR", "ADMIN"):
                user = db.query(User).filter(User.role == mock_role).first()
            if user and user.is_active:
                return user

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    signing_secret = getattr(request.app.state, "JWT_SECRET", None)
    if signing_secret is None:
        signing_secret = os.environ.get("JWT_SECRET", settings.JWT_SECRET)
    payload = decode_access_token(token, secret_key=signing_secret, environment=env)
    user_id = payload.get("user_id")
    if not isinstance(user_id, str) or not user_id.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.user_id == user_id.strip()).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if env in SECURE_ENVIRONMENTS and is_demo_identity(user.user_id, user.email):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is not permitted in this environment",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def require_roles(*allowed_roles: str):
    """
    Dependency generator for authoritative server-side RBAC role checking.
    Uses the database-backed current_user.role, ignoring any token role claim.
    ADMIN role is permitted on all RBAC-guarded endpoints.
    """
    def dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role == "ADMIN" or current_user.role in allowed_roles:
            return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User with role '{current_user.role}' is not authorized to access this resource."
        )
    return dependency


def get_active_workspace(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkspaceContext:
    """
    Resolves and authorizes the caller's active workspace server-side.
    Any X-Workspace-Id header or workspace_id query parameter is treated strictly
    as an untrusted ID verified against WorkspaceMember.
    """
    raw_ws_id = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
    return resolve_workspace_context(db, current_user, workspace_id=raw_ws_id)


def get_authorized_data_context(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ANALYST", "ADMIN")),
) -> AuthorizedDataContext:
    """
    Canonical server-resolved C4 AuthorizedDataContext dependency backed by
    Workspace, WorkspaceMember, and DatasetRegistry.
    Never trusts client- or LLM-supplied allowed_tables or core_tables_enabled.
    """
    raw_ws_id = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
    return resolve_authorized_data_context(db, current_user, workspace_id=raw_ws_id)

"""
Controlled administrator bootstrap script for VERIDEX-AI.

Creates an initial ADMIN account safely in environments where demo account
auto-seeding is disabled (staging, production, or hardened deployments).

Security invariants:
  - Passwords are NEVER accepted as CLI arguments, committed to code, or logged.
  - Password must come from an environment variable (default: VERIDEX_BOOTSTRAP_ADMIN_PASSWORD)
    or an interactive hidden terminal prompt (getpass).
  - Enforces minimum length and rejects known weak/demo passwords.
  - Existing accounts are never silently overwritten.
"""

import argparse
import getpass
import os
import sys
import uuid
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

# Ensure backend root is importable when invoked as a script
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.core.auth import get_password_hash  # noqa: E402
from app.core.db import SessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.api.deps import is_demo_identity  # noqa: E402

MIN_ADMIN_PASSWORD_LENGTH = 12
DISALLOWED_BOOTSTRAP_PASSWORDS = frozenset({
    "password123",
    "admin123",
    "changeme123",
    "veridex123456",
    "password1234",
})


def validate_bootstrap_password(password: str) -> None:
    """Validates administrator bootstrap password policy without exposing the value."""
    if not isinstance(password, str) or not password.strip():
        raise ValueError("Bootstrap password must not be empty.")
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Bootstrap password must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters long."
        )
    if password.strip().lower() in DISALLOWED_BOOTSTRAP_PASSWORDS:
        raise ValueError("Bootstrap password is on the disallowed weak password list.")


def bootstrap_admin_user(
    db: Session,
    email: str,
    full_name: str,
    password: str,
    user_id: Optional[str] = None,
) -> User:
    """
    Creates an active ADMIN user in the supplied database session.
    Refuses to overwrite an existing user with the same email or user_id.
    """
    clean_email = (email or "").strip().lower()
    clean_name = (full_name or "").strip()
    if not clean_email or "@" not in clean_email:
        raise ValueError("A valid administrator email address is required.")
    if not clean_name:
        raise ValueError("Administrator full_name is required.")

    validate_bootstrap_password(password)

    resolved_user_id = (user_id or "").strip() or f"usr_admin_{uuid.uuid4().hex[:10]}"
    if is_demo_identity(resolved_user_id, clean_email):
        raise ValueError("Reserved demo identity cannot be bootstrapped.")
    existing_email = db.query(User).filter(func.lower(User.email) == clean_email).first()
    if existing_email is not None:
        raise ValueError(f"User with email '{clean_email}' already exists.")

    existing_id = db.query(User).filter(User.user_id == resolved_user_id).first()
    if existing_id is not None:
        raise ValueError(f"User with user_id '{resolved_user_id}' already exists.")

    admin_user = User(
        user_id=resolved_user_id,
        email=clean_email,
        hashed_password=get_password_hash(password),
        full_name=clean_name,
        role="ADMIN",
        is_active=True,
    )
    try:
        db.add(admin_user)
        db.commit()
        db.refresh(admin_user)
    except Exception:
        db.rollback()
        raise RuntimeError("Administrator bootstrap database operation failed.") from None
    return admin_user


def _resolve_password_from_env_or_prompt(password_env: str) -> str:
    env_secret = os.environ.get(password_env)
    if env_secret:
        return env_secret
    if not sys.stdin.isatty():
        raise ValueError(
            f"Password environment variable '{password_env}' is not set and stdin is not interactive."
        )
    first = getpass.getpass("Enter new ADMIN password (input hidden): ")
    confirm = getpass.getpass("Confirm new ADMIN password (input hidden): ")
    if first != confirm:
        raise ValueError("Entered passwords do not match.")
    return first


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Safely bootstrap an initial VERIDEX-AI ADMIN user."
    )
    parser.add_argument("--email", required=True, help="Administrator email address.")
    parser.add_argument("--full-name", required=True, help="Administrator display name.")
    parser.add_argument(
        "--user-id",
        default=None,
        help="Optional explicit user_id (auto-generated if omitted).",
    )
    parser.add_argument(
        "--password-env",
        default="VERIDEX_BOOTSTRAP_ADMIN_PASSWORD",
        help="Name of environment variable holding the bootstrap password (default: VERIDEX_BOOTSTRAP_ADMIN_PASSWORD).",
    )
    args = parser.parse_args(argv)

    try:
        password = _resolve_password_from_env_or_prompt(args.password_env)
        db = SessionLocal()
        try:
            user = bootstrap_admin_user(
                db=db,
                email=args.email,
                full_name=args.full_name,
                password=password,
                user_id=args.user_id,
            )
            print(f"Bootstrapped ADMIN user: user_id={user.user_id}, email={user.email}, role={user.role}")
            return 0
        finally:
            db.close()
    except Exception:
        print("Bootstrap failed. Check input, account availability and database configuration.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

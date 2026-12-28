import base64
import hashlib
import hmac
import json
import math
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from fastapi import HTTPException, status
from app.core.config import (
    KNOWN_INSECURE_JWT_SECRET,
    SECURE_ENVIRONMENTS,
    normalize_environment,
    settings,
    validate_jwt_secret_configuration,
)

# PBKDF2-HMAC-SHA256 Password Hashing
SALT_BYTES = 16
LEGACY_ITERATIONS = 100000
PBKDF2_ITERATIONS = 600000
HASH_SCHEME_PREFIX = "pbkdf2_sha256"


def get_password_hash(password: str) -> str:
    """
    Generates a secure PBKDF2-HMAC-SHA256 hash formatted as
    pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>.
    """
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")
    salt = os.urandom(SALT_BYTES)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"{HASH_SCHEME_PREFIX}${PBKDF2_ITERATIONS}${salt.hex()}${derived.hex()}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verifies a plain password against either:
      - Versioned pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>, or
      - Legacy <salt_hex>:<hash_hex> (100,000 iterations) for existing accounts.
    """
    try:
        if not isinstance(plain_password, str) or not isinstance(hashed_password, str):
            return False

        if hashed_password.startswith(f"{HASH_SCHEME_PREFIX}$"):
            parts = hashed_password.split("$", 3)
            if len(parts) != 4:
                return False
            _, iter_str, salt_hex, hash_hex = parts
            iterations = int(iter_str)
            if not LEGACY_ITERATIONS <= iterations <= 2_000_000:
                return False
            salt = bytes.fromhex(salt_hex)
            expected_hash = bytes.fromhex(hash_hex)
            if len(salt) != SALT_BYTES or len(expected_hash) != 32:
                return False
            derived = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt, iterations)
            return hmac.compare_digest(derived, expected_hash)

        if ":" not in hashed_password:
            return False
        salt_hex, hash_hex = hashed_password.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(hash_hex)
        if len(salt) != SALT_BYTES or len(expected_hash) != 32:
            return False
        derived = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt, LEGACY_ITERATIONS)
        return hmac.compare_digest(derived, expected_hash)
    except Exception:
        return False


def _b64encode_url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("utf-8")


def _b64decode_url(data_str: str) -> bytes:
    padding = "=" * (4 - (len(data_str) % 4))
    if len(padding) == 4:
        padding = ""
    return base64.urlsafe_b64decode(data_str + padding)


def get_signing_secret(
    environment: Optional[str] = None,
    explicit_secret: Optional[str] = None
) -> bytes:
    """
    Retrieves the JWT signing secret, enforcing staging and production safeguards.
    In staging/production mode:
      - Validates that JWT_SECRET is configured, meets length/entropy rules,
        and is not a known default/placeholder.
      - Fails fast with RuntimeError if validation fails.
    In development/test mode:
      - Allows fallback to KNOWN_INSECURE_JWT_SECRET if no secret is explicitly set.
    Never prints or exposes secret values.
    """
    env = normalize_environment(environment)
    secret = explicit_secret if explicit_secret is not None else (os.environ.get("JWT_SECRET", settings.JWT_SECRET))

    validate_jwt_secret_configuration(environment=env, secret=secret)

    if env in SECURE_ENVIRONMENTS:
        return str(secret).strip().encode("utf-8")

    fallback = secret or KNOWN_INSECURE_JWT_SECRET
    return str(fallback).encode("utf-8")


def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None,
    secret_key: Optional[str] = None,
    environment: Optional[str] = None
) -> str:
    """
    Creates a base64url HMAC-SHA256 (HS256) JWT access token.
    Uses get_signing_secret() to enforce environment safeguards.
    """
    to_encode = data.copy()
    if expires_delta is not None:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=getattr(settings, "JWT_ACCESS_TOKEN_EXPIRE_MINUTES", 1440))

    to_encode.update({"exp": int(expire.timestamp())})

    header = {"alg": "HS256", "typ": "JWT"}

    header_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    payload_bytes = json.dumps(to_encode, separators=(",", ":")).encode("utf-8")

    encoded_header = _b64encode_url(header_bytes)
    encoded_payload = _b64encode_url(payload_bytes)

    signature_input = f"{encoded_header}.{encoded_payload}".encode("utf-8")
    secret = get_signing_secret(environment=environment, explicit_secret=secret_key)
    signature = hmac.new(secret, signature_input, hashlib.sha256).digest()
    encoded_signature = _b64encode_url(signature)

    return f"{encoded_header}.{encoded_payload}.{encoded_signature}"


def decode_access_token(
    token: str,
    secret_key: Optional[str] = None,
    environment: Optional[str] = None
) -> dict:
    """
    Decodes and verifies an HS256 JWT token string.
    Raises HTTPException(401) on invalid/malformed/expired token.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not isinstance(token, str) or not token.strip():
        raise credentials_exception

    parts = token.strip().split(".")
    if len(parts) != 3 or any(not p for p in parts):
        raise credentials_exception

    encoded_header, encoded_payload, encoded_signature = parts

    # Verify HMAC-SHA256 signature first
    signature_input = f"{encoded_header}.{encoded_payload}".encode("utf-8")
    secret = get_signing_secret(environment=environment, explicit_secret=secret_key)
    expected_signature = hmac.new(secret, signature_input, hashlib.sha256).digest()

    try:
        actual_signature = _b64decode_url(encoded_signature)
        if not hmac.compare_digest(expected_signature, actual_signature):
            raise credentials_exception
    except Exception:
        raise credentials_exception

    # Validate JWT header algorithm
    try:
        header = json.loads(_b64decode_url(encoded_header).decode("utf-8"))
        if not isinstance(header, dict) or header.get("alg") != "HS256":
            raise credentials_exception
    except Exception:
        raise credentials_exception

    # Decode payload
    try:
        payload_bytes = _b64decode_url(encoded_payload)
        payload = json.loads(payload_bytes.decode("utf-8"))
        if not isinstance(payload, dict):
            raise credentials_exception
    except Exception:
        raise credentials_exception

    # Verify expiration
    exp = payload.get("exp")
    if (
        type(exp) not in (int, float)
        or (isinstance(exp, float) and not math.isfinite(exp))
        or time.time() >= exp
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload

import math
import ipaddress
import socket
import os
from collections import Counter
from typing import FrozenSet, List, Optional
from urllib.parse import urlparse, parse_qs, unquote
from pydantic_settings import BaseSettings, SettingsConfigDict

VALID_ENVIRONMENTS: FrozenSet[str] = frozenset({"development", "test", "staging", "production"})
SECURE_ENVIRONMENTS: FrozenSet[str] = frozenset({"staging", "production"})
MIN_JWT_SECRET_LENGTH = 32

KNOWN_INSECURE_JWT_SECRET = "veridex_secret_key_phase_95h_jwt_auth_key"
INSECURE_DEFAULT_DATABASE_URL = "postgresql+psycopg2://veridex:veridex_pass@localhost:5432/veridex_db"

KNOWN_WEAK_SECRET_VALUES: FrozenSet[str] = frozenset({
    KNOWN_INSECURE_JWT_SECRET.lower(),
    "changeme",
    "secret",
    "password",
    "veridex_super_secret_jwt_key_change_in_production_32bytes!",
    "your_jwt_secret_here",
    "replace_with_strong_random_secret",
    "default_secret_key_please_change_me",
})

WEAK_SECRET_SUBSTRINGS = (
    "changeme",
    "change_in_production",
    "placeholder",
    "your_jwt_secret",
    "replace_with",
    "veridex_super_secret",
    "insecure_default",
)


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables or .env file.
    Default values ensure local development can initialize cleanly;
    staging and production require explicit secure configuration.
    """
    PROJECT_NAME: str = "VERIDEX-AI"
    PORT: int = 8000
    DATABASE_URL: str = INSECURE_DEFAULT_DATABASE_URL
    FRONTEND_ORIGIN: Optional[str] = None
    LLM_PROVIDER: str = "gemini"  # "gemini" or "mock"
    LLM_API_KEY: Optional[str] = None
    LLM_MODEL: Optional[str] = "gemini-2.5-flash"
    ENVIRONMENT: str = "development"
    JWT_SECRET: Optional[str] = None
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    ALLOW_DEV_DEMO_SEED: bool = False
    ALLOW_DEV_MOCK_AUTH: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    @property
    def cors_origins(self) -> List[str]:
        origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000"
        ]
        if self.FRONTEND_ORIGIN:
            for item in self.FRONTEND_ORIGIN.split(","):
                clean = item.strip()
                if clean and clean not in origins:
                    origins.append(clean)
        return origins


settings = Settings()


def normalize_environment(environment: Optional[str] = None) -> str:
    """
    Strictly validates and normalizes runtime ENVIRONMENT.
    Unknown or misspelled values fail fast rather than silently activating development mode.
    """
    if environment is not None:
        raw = str(environment)
    elif "ENVIRONMENT" in os.environ:
        raw = os.environ["ENVIRONMENT"]
    else:
        raw = getattr(settings, "ENVIRONMENT", "development")

    env = str(raw).strip().lower()
    if env not in VALID_ENVIRONMENTS:
        raise RuntimeError(
            f"CRITICAL SECURITY CONFIGURATION ERROR: Invalid ENVIRONMENT '{env}'. "
            f"Allowed values are {', '.join(sorted(VALID_ENVIRONMENTS))}. Startup aborted."
        )
    return env


def is_secure_environment(environment: Optional[str] = None) -> bool:
    """Returns True for production and staging environments."""
    return normalize_environment(environment) in SECURE_ENVIRONMENTS


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _is_low_entropy_or_predictable_secret(secret_str: str) -> Optional[str]:
    """
    Checks whether a JWT signing secret is a known placeholder, periodic,
    sequential, or low-entropy value without returning or logging the secret.
    """
    sec_lower = secret_str.lower()
    if sec_lower in KNOWN_WEAK_SECRET_VALUES:
        return "known weak placeholder"

    for marker in WEAK_SECRET_SUBSTRINGS:
        if marker in sec_lower:
            return "placeholder pattern"

    if len(set(secret_str)) < 10:
        return "insufficient character diversity"

    sec_len = len(secret_str)
    for period in range(1, min(9, (sec_len // 2) + 1)):
        if secret_str == (secret_str[:period] * ((sec_len // period) + 1))[:sec_len]:
            return "predictable repeated pattern"

    sequential_steps = sum(
        1 for idx in range(sec_len - 1)
        if abs(ord(secret_str[idx + 1]) - ord(secret_str[idx])) == 1
    )
    if sec_len > 1 and (sequential_steps / (sec_len - 1)) >= 0.75:
        return "predictable sequential pattern"

    if _shannon_entropy(secret_str) < 3.0:
        return "insufficient entropy"

    return None


def validate_jwt_secret_configuration(
    environment: Optional[str] = None,
    secret: Optional[str] = None
) -> None:
    """
    Validates JWT secret configuration against staging and production security rules.
    Fails fast with RuntimeError if running in staging/production with missing,
    known-default, short, or weak/low-entropy secrets.
    Never logs, prints, or exposes the actual secret value.
    """
    env = normalize_environment(environment)
    jwt_sec = secret if secret is not None else (os.environ.get("JWT_SECRET", settings.JWT_SECRET))

    if env in SECURE_ENVIRONMENTS:
        if not jwt_sec or not str(jwt_sec).strip():
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: JWT_SECRET environment variable is missing. "
                "Production startup aborted. A strong, random signing secret must be configured."
            )
        sec_str = str(jwt_sec).strip()
        if sec_str == KNOWN_INSECURE_JWT_SECRET:
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: Known insecure default JWT_SECRET detected. "
                "Production startup aborted. A unique, random signing secret must be configured for production."
            )
        if len(sec_str) < MIN_JWT_SECRET_LENGTH:
            raise RuntimeError(
                f"CRITICAL SECURITY CONFIGURATION ERROR: JWT_SECRET must be at least {MIN_JWT_SECRET_LENGTH} characters "
                f"in {env} mode. Production startup aborted."
            )
        weak_reason = _is_low_entropy_or_predictable_secret(sec_str)
        if weak_reason:
            raise RuntimeError(
                f"CRITICAL SECURITY CONFIGURATION ERROR: Weak JWT_SECRET rejected ({weak_reason}). "
                "Production startup aborted. Configure a cryptographically random signing secret."
            )


def validate_database_configuration(
    environment: Optional[str] = None,
    database_url: Optional[str] = None,
    allow_local_testing: Optional[bool] = None
) -> None:
    """
    Validates DATABASE_URL for staging and production startups.
    Rejects missing URLs, default local credentials, SQLite, and localhost targets
    unless explicitly permitted for isolated production-like local testing.
    Never exposes credential values in exceptions or logs.
    """
    env = normalize_environment(environment)
    if env not in SECURE_ENVIRONMENTS:
        return

    raw_db = database_url if database_url is not None else os.environ.get("DATABASE_URL", settings.DATABASE_URL)
    if not raw_db or not str(raw_db).strip():
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: DATABASE_URL is missing in secure environment. Production startup aborted.")

    db_str = str(raw_db).strip()
    # Only a trusted in-process test factory may explicitly request this.
    # TESTING and ALLOW_LOCAL_DB_IN_PROD environment variables never bypass it.
    if allow_local_testing is True and db_str in ("sqlite://", "sqlite:///:memory:"):
        return

    try:
        parsed = urlparse(db_str)
        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
        port = parsed.port
        password = unquote(parsed.password or "")
        username = unquote(parsed.username or "")
        query = parse_qs(parsed.query, keep_blank_values=True)
    except (ValueError, UnicodeError):
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: Invalid DATABASE_URL. Production startup aborted.") from None

    if parsed.scheme not in ("postgresql", "postgresql+psycopg2"):
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: A PostgreSQL DATABASE_URL is required in secure environments.")
    if not hostname or not parsed.path.strip("/") or not username:
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: DATABASE_URL must include a host, database and user.")
    if username == "veridex" and password in ("veridex_pass", "change_me_local_db_pass"):
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: Default database credentials are not permitted.")
    if set(key.lower() for key in query) & {"host", "hostaddr", "port", "dbname", "user", "password", "service", "servicefile"}:
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: DATABASE_URL query may not override connection identity.")

    local = hostname == "localhost" or hostname.endswith(".localhost")
    try:
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            # inet_aton parses alternative literal IPv4 forms without DNS lookups.
            address = ipaddress.ip_address(socket.inet_aton(hostname))
        mapped = getattr(address, "ipv4_mapped", None)
        local = local or address.is_loopback or address.is_unspecified or bool(mapped and (mapped.is_loopback or mapped.is_unspecified))
    except (ValueError, OSError):
        pass
    if local:
        raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: Localhost DATABASE_URL is not permitted in secure environments.")

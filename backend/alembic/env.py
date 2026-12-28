import sys
import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

# Ensure backend root directory is in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Import Base and all SQLAlchemy models directly without triggering app.core.db
# engine creation at Alembic import time.
from app.core.config import settings, validate_database_configuration
from app.models import Base

PLACEHOLDER_SQLALCHEMY_URL = "driver://user:pass@localhost/dbname"

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config


def _resolve_database_url() -> str:
    """Resolve and validate the target database URL for Alembic migrations."""
    configured_url = config.get_main_option("sqlalchemy.url")
    if "DATABASE_URL" in os.environ:
        raw_url = os.environ["DATABASE_URL"]
    elif configured_url and configured_url.strip() != PLACEHOLDER_SQLALCHEMY_URL:
        raw_url = configured_url
    else:
        raw_url = settings.DATABASE_URL

    if raw_url is None or not str(raw_url).strip():
        raise RuntimeError(
            "CRITICAL DATABASE CONFIGURATION ERROR: DATABASE_URL is missing or empty. "
            "Migration aborted."
        )

    db_url = str(raw_url).strip()
    validate_database_configuration(database_url=db_url)
    return db_url


def _escape_config_url(url: str) -> str:
    """Escape percent characters before storing a URL in configparser."""
    return url.replace("%", "%%")


# Interpret the config file for Python logging.
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _configure_and_run_migrations(connection, *, offline: bool = False, url: str = "") -> None:
    """Configure Alembic context with SQLite batch compatibility and run migrations."""
    if offline:
        is_sqlite = url.lower().startswith("sqlite")
        context.configure(
            url=url,
            target_metadata=target_metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
            render_as_batch=is_sqlite,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    is_sqlite = connection.dialect.name == "sqlite"
    restore_sqlite_fk = False
    raw_sqlite_conn = None
    if is_sqlite and not connection.in_transaction():
        # Read/toggle PRAGMA foreign_keys on the DBAPI connection before SQLAlchemy
        # autobegins a transaction, because SQLite ignores changes inside one.
        raw_sqlite_conn = getattr(connection.connection, "driver_connection", None)
        if raw_sqlite_conn is not None and not getattr(raw_sqlite_conn, "in_transaction", False):
            cur = raw_sqlite_conn.execute("PRAGMA foreign_keys")
            fk_row = cur.fetchone()
            if fk_row and fk_row[0]:
                # Prevent SQLite batch table rebuilds from cascade-deleting child rows.
                raw_sqlite_conn.execute("PRAGMA foreign_keys = OFF")
                restore_sqlite_fk = True

    try:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=is_sqlite,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        if restore_sqlite_fk and raw_sqlite_conn is not None:
            violations = raw_sqlite_conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(
                    f"SQLite foreign key integrity check failed after migration ({len(violations)} violation(s))."
                )
    finally:
        if restore_sqlite_fk and raw_sqlite_conn is not None:
            raw_sqlite_conn.execute("PRAGMA foreign_keys = ON")


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    db_url = _resolve_database_url()
    config.set_main_option("sqlalchemy.url", _escape_config_url(db_url))
    url = config.get_main_option("sqlalchemy.url")
    _configure_and_run_migrations(None, offline=True, url=url)


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    provided_connection = config.attributes.get("connection")
    if provided_connection is not None:
        _configure_and_run_migrations(provided_connection, offline=False)
        return

    db_url = _resolve_database_url()
    config.set_main_option("sqlalchemy.url", _escape_config_url(db_url))

    engine_kwargs = {"poolclass": pool.NullPool}
    if db_url.lower().startswith("sqlite"):
        engine_kwargs["connect_args"] = {"check_same_thread": False}

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        **engine_kwargs,
    )

    with connectable.connect() as connection:
        _configure_and_run_migrations(connection, offline=False)
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

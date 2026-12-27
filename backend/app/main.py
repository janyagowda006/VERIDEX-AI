import os
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import (
    settings,
    normalize_environment,
    SECURE_ENVIRONMENTS,
    is_secure_environment,
    validate_database_configuration,
    validate_jwt_secret_configuration,
)
from app.api.routes import router as api_router
from app.core.db import get_db


def _app_setting(app: FastAPI, name: str):
    value = getattr(app.state, name, None)
    return value if value is not None else os.environ.get(name, getattr(settings, name))


@asynccontextmanager
async def lifespan(app: FastAPI):
    env = normalize_environment(_app_setting(app, "ENVIRONMENT"))
    process_env = normalize_environment()
    if process_env in SECURE_ENVIRONMENTS and env not in SECURE_ENVIRONMENTS:
        raise RuntimeError("Secure process cannot start a development application.")
    secret = _app_setting(app, "JWT_SECRET")
    db_url = _app_setting(app, "DATABASE_URL")
    local_flag = getattr(app.state, "ALLOW_LOCAL_DB_IN_PROD", None) is True
    validate_jwt_secret_configuration(environment=env, secret=secret)
    if local_flag and env in SECURE_ENVIRONMENTS and get_db not in app.dependency_overrides:
        raise RuntimeError("Isolated production-like testing requires an explicit dependency override.")
    validate_database_configuration(environment=env, database_url=db_url, allow_local_testing=local_flag)
    # Use exactly the validated configuration for subsequent requests.
    app.state.ENVIRONMENT = env
    app.state.JWT_SECRET = secret
    app.state.DATABASE_URL = db_url
    yield


def create_app(
    environment: Optional[str] = None,
    jwt_secret: Optional[str] = None,
    database_url: Optional[str] = None,
    allow_local_db: Optional[bool] = None,
) -> FastAPI:
    """
    Factory creating a configured FastAPI application instance.
    Useful for testing, production entrypoints, and startup verification.
    """
    raw_env = environment if environment is not None else os.environ.get("ENVIRONMENT", settings.ENVIRONMENT)
    try:
        disable_docs = is_secure_environment(raw_env)
    except RuntimeError:
        # Defer strict environment failure until lifespan startup so startup tests can assert RuntimeError consistently,
        # while failing closed by disabling public API docs on unknown environment strings.
        disable_docs = True

    app_instance = FastAPI(
        title=settings.PROJECT_NAME,
        description="Evidence-First AI Decision Intelligence Platform",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if disable_docs else "/docs",
        redoc_url=None if disable_docs else "/redoc",
        openapi_url=None if disable_docs else "/openapi.json",
    )

    app_instance.state.ENVIRONMENT = raw_env
    if jwt_secret is not None:
        app_instance.state.JWT_SECRET = jwt_secret
    if database_url is not None:
        app_instance.state.DATABASE_URL = database_url
    if allow_local_db is not None:
        app_instance.state.ALLOW_LOCAL_DB_IN_PROD = allow_local_db

    # Configure CORS Middleware (TASK-BE-01)
    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"]
    )

    # Include API routes
    app_instance.include_router(api_router)

    @app_instance.get("/")
    def root():
        """
        Root endpoint confirming service identity.
        """
        return {
            "project": settings.PROJECT_NAME,
            "message": "VERIDEX Backend Service Running",
            "phase": "Phase 1 - Project Foundation"
        }

    return app_instance


# Default application instance for uvicorn and module imports
app = create_app()

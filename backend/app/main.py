import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import (
    settings,
    normalize_environment,
    SECURE_ENVIRONMENTS,
    is_secure_environment,
    validate_database_configuration,
    validate_jwt_secret_configuration,
)
from app.core.logging import (
    SlidingWindowRateLimiter,
    configure_structured_logging,
    request_id_var,
    sanitize_request_id,
)
from app.api.routes import router as api_router
from app.core.db import engine, get_db

_obs_logger = configure_structured_logging()

_RATE_LIMITED_PATHS = {
    "/api/auth/login": "login_rate_limiter",
    "/api/ask": "ask_rate_limiter",
}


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
    try:
        yield
    finally:
        if get_db not in app.dependency_overrides:
            engine.dispose()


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

    app_instance.state.login_rate_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60)
    app_instance.state.ask_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60)

    @app_instance.middleware("http")
    async def request_correlation_and_rate_limit(request: Request, call_next):
        req_id = sanitize_request_id(request.headers.get("X-Request-ID")) or uuid.uuid4().hex
        token = request_id_var.set(req_id)
        start = time.perf_counter()
        try:
            # Enforce bounded sliding-window rate limits on sensitive POST endpoints
            if request.method == "POST" and request.url.path in _RATE_LIMITED_PATHS:
                if getattr(request.app.state, "DISABLE_RATE_LIMIT", False) is not True:
                    limiter: SlidingWindowRateLimiter = getattr(request.app.state, _RATE_LIMITED_PATHS[request.url.path])
                    client_ip = request.client.host if request.client else "unknown"
                    allowed, retry_after = limiter.check(client_ip, request.url.path)
                    if not allowed:
                        resp = JSONResponse(
                            status_code=429,
                            content={
                                "detail": "Rate limit exceeded. Please retry later.",
                                "request_id": req_id,
                            },
                            headers={"Retry-After": str(retry_after), "X-Request-ID": req_id},
                        )
                        return resp

            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            _obs_logger.info(
                "http_request method=%s path=%s status=%s duration_ms=%.2f",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
            return response
        finally:
            request_id_var.reset(token)

    @app_instance.exception_handler(Exception)
    async def sanitized_unhandled_exception_handler(request: Request, exc: Exception):
        req_id = request_id_var.get("-")
        _obs_logger.error(
            "unhandled_exception method=%s path=%s exc_type=%s",
            request.method,
            request.url.path,
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": req_id},
            headers={"X-Request-ID": req_id} if req_id != "-" else {},
        )

    # Configure CORS Middleware (TASK-BE-01)
    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Request-ID"]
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

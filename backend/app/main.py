"""SB TELECOME API entry point."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.responses import FileResponse, JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.auth import router as auth_router
from app.config import settings
from app.database import engine
from app.device_licenses import router as device_license_router
from app.firmware import router as firmware_router
from app.routers import router as router_catalog
from app.hotspot import router as hotspot_router


def _assert_database_migrations_current() -> None:
    alembic_config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    expected_heads = set(ScriptDirectory.from_config(alembic_config).get_heads())
    with engine.connect() as connection:
        current_heads = set(MigrationContext.configure(connection).get_current_heads())
    if not expected_heads or current_heads != expected_heads:
        raise RuntimeError("Database migrations are missing or outdated; run `alembic upgrade head`.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize shared infrastructure; production fails closed without migrations or Redis."""
    app.state.redis = None
    if settings.app_env.lower() != "test":
        _assert_database_migrations_current()
    if production and (
        settings.firmware_storage_dir is None
        or not settings.firmware_storage_dir.is_dir()
        or not os.access(settings.firmware_storage_dir, os.W_OK)
    ):
        raise RuntimeError("FIRMWARE_STORAGE_DIR must be an existing writable persistent directory.")
    if settings.redis_url:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
        await redis_client.ping()
        app.state.redis = redis_client
    elif settings.app_env.lower() == "production":
        raise RuntimeError("REDIS_URL is required in production for shared rate limiting.")
    try:
        yield
    finally:
        if app.state.redis is not None:
            await app.state.redis.aclose()


production = settings.app_env.lower() == "production"
app = FastAPI(
    title="SB TELECOME API",
    version="0.5.0",
    description="Backend foundation for router and hotspot management.",
    lifespan=lifespan,
    docs_url=None if production else "/docs",
    redoc_url=None if production else "/redoc",
    openapi_url=None if production else "/openapi.json",
)
static_directory = Path(__file__).resolve().parent / "static"
app.mount("/admin/assets", StaticFiles(directory=static_directory), name="admin-assets")

if production:
    allowed_hosts = [host.strip() for host in os.environ.get("ALLOWED_HOSTS", "").split(",") if host.strip()]
    if not allowed_hosts:
        raise RuntimeError("Set ALLOWED_HOSTS before starting in production.")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    app.add_middleware(HTTPSRedirectMiddleware)


@app.middleware("http")
async def security_and_rate_limit(request: Request, call_next):
    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is not None:
        client_ip = request.client.host if request.client else "unknown"
        is_login = request.url.path == "/auth/token" and request.method == "POST"
        limit, window = (5, 60) if is_login else (120, 60)
        bucket = f"sbtelecome:ratelimit:{'login' if is_login else 'api'}:{client_ip}"
        count = await redis_client.incr(bucket)
        if count == 1:
            await redis_client.expire(bucket, window)
        if count > limit:
            ttl = await redis_client.ttl(bucket)
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please try again later."},
                headers={"Retry-After": str(max(ttl, 1))},
            )

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    if request.url.path == "/admin":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; object-src 'none'; "
            "frame-ancestors 'none'; form-action 'self'; script-src 'self'; style-src 'self'"
        )
    if production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


app.include_router(auth_router)
app.include_router(router_catalog)
app.include_router(hotspot_router)
app.include_router(device_license_router)
app.include_router(firmware_router)


@app.get("/admin", include_in_schema=False)
def admin_interface() -> FileResponse:
    return FileResponse(static_directory / "admin.html")


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="Database unavailable") from error
    return {"status": "ok", "service": "sb-telecome-api", "version": "0.5.0"}

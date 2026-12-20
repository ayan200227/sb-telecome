"""SB TELECOME API entry point."""

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from redis.asyncio import Redis
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.auth import router as auth_router
from app.config import settings
from app.database import Base, engine
from app.routers import router as router_catalog
from app.hotspot import router as hotspot_router
from app.agent import router as agent_router
from app.audit_api import router as audit_router
from app.customers import router as customers_router
from app.database import SessionLocal
from app.devices import router as devices_router
from app.firmware import router as firmware_router
from app.hotspot_sessions import expire_sessions, router as sessions_router
from app.payments import router as payments_router


async def _sweep_sessions_forever(interval: int) -> None:
    """Periodically expire finished hotspot sessions and queue router deauthorizations."""
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(_sweep_once)
        except Exception:  # keep the loop alive; the next tick retries
            pass


def _sweep_once() -> None:
    with SessionLocal() as db:
        expire_sessions(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize shared infrastructure; production fails closed without Redis."""
    # Production schema changes go through Alembic migrations; the app never creates tables there.
    if settings.app_env.lower() != "production":
        Base.metadata.create_all(bind=engine)
    app.state.redis = None
    if settings.redis_url:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
        await redis_client.ping()
        app.state.redis = redis_client
    elif settings.app_env.lower() == "production":
        raise RuntimeError("REDIS_URL is required in production for shared rate limiting.")
    sweeper = None
    if settings.session_sweep_seconds > 0 and settings.app_env.lower() != "test":
        sweeper = asyncio.create_task(_sweep_sessions_forever(settings.session_sweep_seconds))
    try:
        yield
    finally:
        if sweeper is not None:
            sweeper.cancel()
        if app.state.redis is not None:
            await app.state.redis.aclose()


production = settings.app_env.lower() == "production"
app = FastAPI(
    title="SB TELECOME API",
    version="0.7.0",
    description="Router and hotspot management platform backend.",
    lifespan=lifespan,
    docs_url=None if production else "/docs",
    redoc_url=None if production else "/redoc",
    openapi_url=None if production else "/openapi.json",
)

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
    if request.url.path.startswith(("/admin", "/portal")):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
    if production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


app.include_router(auth_router)
app.include_router(router_catalog)
app.include_router(hotspot_router)
app.include_router(sessions_router)
app.include_router(devices_router)
app.include_router(agent_router)
app.include_router(customers_router)
app.include_router(payments_router)
app.include_router(firmware_router)
app.include_router(audit_router)
app.mount("/admin", StaticFiles(directory=Path(__file__).parent / "static" / "admin", html=True), name="admin-ui")
app.mount("/portal", StaticFiles(directory=Path(__file__).parent / "static" / "portal", html=True), name="customer-portal")


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "sb-telecome-api", "version": "0.7.0"}


@app.get("/health/ready", tags=["system"])
async def readiness_check(request: Request):
    """Readiness for load balancers and monitoring: checks the database and, when configured, Redis."""
    checks: dict[str, str] = {}
    try:
        await asyncio.to_thread(_ping_database)
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is not None:
        try:
            await redis_client.ping()
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "error"
    ready = all(value == "ok" for value in checks.values())
    return JSONResponse(status_code=200 if ready else 503, content={"status": "ready" if ready else "not_ready", "checks": checks})


def _ping_database() -> None:
    from sqlalchemy import text

    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

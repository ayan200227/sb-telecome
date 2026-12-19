"""SB TELECOME API entry point."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.auth import router as auth_router
from app.config import settings
from app.database import Base, engine
from app.routers import router as router_catalog
from app.hotspot import router as hotspot_router
from app.businesses import router as businesses_router
from app.payments import router as payments_router
from app.network_nodes import router as network_nodes_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize shared infrastructure; production fails closed without Redis."""
    if settings.app_env.lower() != "production":
        Base.metadata.create_all(bind=engine)
    app.state.redis = None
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
    if production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


app.include_router(auth_router)
app.include_router(router_catalog)
app.include_router(hotspot_router)
app.include_router(businesses_router)
app.include_router(payments_router)
app.include_router(network_nodes_router)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "sb-telecome-api", "version": "0.5.0"}

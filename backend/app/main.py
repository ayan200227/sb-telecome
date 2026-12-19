"""SB TELECOME API entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.auth import router as auth_router
from app.database import Base, engine
from app.routers import router as router_catalog


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create starter tables; production should use Alembic migrations."""
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="SB TELECOME API",
    version="0.3.0",
    description="Backend foundation for router and hotspot management.",
    lifespan=lifespan,
)
app.include_router(auth_router)
app.include_router(router_catalog)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "sb-telecome-api", "version": "0.3.0"}

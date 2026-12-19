"""SB TELECOME API entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.auth import router as auth_router
from app.database import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create the initial schema for the starter deployment.

    Production deployments should move schema changes to Alembic migrations.
    """
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="SB TELECOME API",
    version="0.2.0",
    description="Backend foundation for router and hotspot management.",
    lifespan=lifespan,
)
app.include_router(auth_router)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """Return a lightweight process health status."""
    return {"status": "ok", "service": "sb-telecome-api", "version": "0.2.0"}

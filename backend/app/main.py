"""SB TELECOME API entry point."""

from fastapi import FastAPI

app = FastAPI(
    title="SB TELECOME API",
    version="0.1.0",
    description="Backend foundation for router and hotspot management.",
)


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """Return a lightweight process health status."""
    return {"status": "ok", "service": "sb-telecome-api", "version": "0.1.0"}

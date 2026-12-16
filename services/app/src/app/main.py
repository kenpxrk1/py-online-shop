from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.router import api_router
from app.util.admin_bootstrap import create_admin_account_if_needed


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_admin_account_if_needed()
    yield


app = FastAPI(
    title="Py Online Shop",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    """Check API availability."""
    return {"status": "ok"}

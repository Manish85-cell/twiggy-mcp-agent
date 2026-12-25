"""FastAPI application entry point."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import engine, get_db, init_db
from app.mcp_server import mcp_mount, mcp_session_manager
from app.models import Dish, Restaurant
from app.routers import auth, chat, commerce, group_orders
from app.seed import seed_database
from app.services.guardrails import GuardrailViolationError
from app.services.simulator import shutdown_simulator

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if settings.JWT_SECRET == "dev-secret-change-me":
        logger.warning("JWT_SECRET is the public default; set a strong value before deploying")
    await init_db()
    await seed_database()
    try:
        async with mcp_session_manager():
            yield
    finally:
        await shutdown_simulator()
        await engine.dispose()


app = FastAPI(title="Twiggy Genie API", version="0.4.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)

app.include_router(auth.router)
app.include_router(commerce.router)
app.include_router(group_orders.router)
app.include_router(chat.router)


@app.exception_handler(GuardrailViolationError)
async def guardrail_handler(_request: Request, exc: GuardrailViolationError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "error_code": exc.code, "details": exc.details},
    )


@app.get("/health", tags=["health"])
async def health(db: AsyncSession = Depends(get_db)) -> dict:
    restaurants = await db.scalar(select(func.count()).select_from(Restaurant))
    dishes = await db.scalar(select(func.count()).select_from(Dish))
    return {"status": "ok", "restaurants": restaurants, "dishes": dishes}


# Keep this last: it serves the MCP endpoint at /mcp.
app.router.routes.append(mcp_mount)

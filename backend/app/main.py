"""FastAPI application entry point."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import engine, get_db, init_db
from app.models import Dish, Restaurant
from app.routers import auth
from app.seed import seed_database

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if settings.JWT_SECRET == "dev-secret-change-me":
        logger.warning("JWT_SECRET is the public default; set a strong value before deploying")
    await init_db()
    await seed_database()
    yield
    await engine.dispose()


app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)

app.include_router(auth.router)


@app.get("/health", tags=["health"])
async def health(db: AsyncSession = Depends(get_db)) -> dict:
    restaurants = await db.scalar(select(func.count()).select_from(Restaurant))
    dishes = await db.scalar(select(func.count()).select_from(Dish))
    return {"status": "ok", "restaurants": restaurants, "dishes": dishes}

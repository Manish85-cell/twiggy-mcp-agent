"""Async SQLAlchemy engine, session factory and schema initialisation."""
from collections.abc import AsyncGenerator
from typing import Any
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


class Base(DeclarativeBase):
    pass


def _build_engine():
    url = settings.get_async_database_url()
    options: dict[str, Any] = {"pool_pre_ping": True}

    if url.startswith("postgresql+asyncpg"):
        options["pool_recycle"] = 300
        # Transaction poolers (Neon "-pooler", Supabase, PgBouncer) cannot reuse
        # prepared statements across connections.
        raw = settings.DATABASE_URL.lower()
        if any(marker in raw for marker in ("-pooler", "pooler.supabase", "pgbouncer=true")):
            options["connect_args"] = {
                "statement_cache_size": 0,
                "prepared_statement_cache_size": 0,
                "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4().hex}__",
            }

    new_engine = create_async_engine(url, **options)

    if url.startswith("sqlite"):

        @event.listens_for(new_engine.sync_engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return new_engine


engine = _build_engine()
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session


async def init_db() -> None:
    from app import models  # noqa: F401  (registers tables on Base.metadata)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

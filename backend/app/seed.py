"""Idempotent dataset seeder. Run directly with: python -m app.seed (from backend/)."""
import asyncio
import json
import logging
import os
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal, engine, init_db
from app.models import Dish, Restaurant

logger = logging.getLogger(__name__)

DATASET_DIR_NAME = "twiggy_genie_v1"


def find_data_dir() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / DATASET_DIR_NAME,  # repository root
        here.parents[1] / DATASET_DIR_NAME,  # backend/
        Path.cwd() / DATASET_DIR_NAME,
        Path.cwd().parent / DATASET_DIR_NAME,
    ]
    override = os.getenv("TWIGGY_DATA_DIR")
    if override:
        candidates.insert(0, Path(override))

    for candidate in candidates:
        if (candidate / "restaurants.json").is_file() and (candidate / "dishes.json").is_file():
            return candidate

    searched = ", ".join(str(path) for path in candidates)
    raise FileNotFoundError(f"Dataset folder not found. Searched: {searched}")


def _load_rows(path: Path, model: type) -> list[dict]:
    columns = [column.name for column in model.__table__.columns]
    with path.open(encoding="utf-8") as handle:
        records = json.load(handle)
    return [{name: record[name] for name in columns} for record in records]


async def seed_database() -> bool:
    """Insert the dataset in one transaction. Return False if already seeded."""
    async with SessionLocal() as session:
        if await session.scalar(select(Restaurant.id).limit(1)) is not None:
            logger.info("Restaurants already present; skipping seed")
            return False

        data_dir = find_data_dir()
        restaurants = _load_rows(data_dir / "restaurants.json", Restaurant)
        dishes = _load_rows(data_dir / "dishes.json", Dish)
        try:
            await session.execute(insert(Restaurant), restaurants)
            await session.execute(insert(Dish), dishes)
            await session.commit()
        except IntegrityError:
            await session.rollback()
            if await session.scalar(select(Restaurant.id).limit(1)) is None:
                raise
            logger.info("Another process seeded the database first")
            return False

    logger.info("Seeded %d restaurants and %d dishes", len(restaurants), len(dishes))
    return True


async def _main() -> None:
    await init_db()
    seeded = await seed_database()
    await engine.dispose()
    print("Seed complete." if seeded else "Already seeded; nothing to do.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_main())

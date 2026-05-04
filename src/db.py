from __future__ import annotations

import asyncpg
from loguru import logger
from pathlib import Path

from src.config import settings

_pool: asyncpg.Pool | None = None

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=2,
            max_size=10,
        )
        logger.info("Database pool created")
    return _pool


async def run_migrations() -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            logger.info(f"Running migration: {sql_file.name}")
            sql = sql_file.read_text()
            await conn.execute(sql)
    logger.info("Migrations complete")


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("Database pool closed")

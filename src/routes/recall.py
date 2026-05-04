from __future__ import annotations

from fastapi import APIRouter
from loguru import logger

from src.db import get_pool
from src.models import RecallRequest, RecallResponse

router = APIRouter()


@router.post("/recall", response_model=RecallResponse)
async def recall_memories(req: RecallRequest):
    pool = await get_pool()

    # Check if any memories exist for this user
    async with pool.acquire() as conn:
        count = await conn.fetchval(
            "SELECT COUNT(*) FROM memories WHERE user_id = $1 AND active = true",
            req.user_id,
        )

    # v0: no extraction pipeline, so memories table is always empty.
    # Return empty context (cold-session contract).
    # v1+ will add hybrid retrieval here.
    if count == 0:
        return RecallResponse(context="", citations=[])

    # Placeholder for v1+ retrieval pipeline
    return RecallResponse(context="", citations=[])

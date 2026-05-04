from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Response
from loguru import logger

from src.db import get_pool
from src.models import TurnRequest, TurnResponse

router = APIRouter()


@router.post("/turns", response_model=TurnResponse, status_code=201)
async def ingest_turn(req: TurnRequest):
    turn_id = str(uuid.uuid4())
    pool = await get_pool()

    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO turns (id, session_id, user_id, messages, metadata)
            VALUES ($1, $2, $3, $4::jsonb, $5::jsonb)
            """,
            uuid.UUID(turn_id),
            req.session_id,
            req.user_id,
            json.dumps([m.model_dump() for m in req.messages]),
            json.dumps(req.metadata or {}),
        )

    logger.info(
        f"Turn {turn_id} ingested for user={req.user_id} session={req.session_id}"
    )

    # Run extraction pipeline (synchronous — required by contract)
    from src.extraction import run_extraction

    messages_dicts = [m.model_dump() for m in req.messages]
    inserted = await run_extraction(
        turn_id=turn_id,
        session_id=req.session_id,
        user_id=req.user_id,
        messages=messages_dicts,
    )
    logger.info(f"Turn {turn_id}: {len(inserted)} memories created")

    return TurnResponse(id=turn_id)

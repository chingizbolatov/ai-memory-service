from __future__ import annotations

from fastapi import APIRouter, Response

from src.db import get_pool

router = APIRouter()


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str):
    pool = await get_pool()

    async with pool.acquire() as conn:
        # Delete memories first (FK to turns)
        await conn.execute("DELETE FROM memories WHERE session_id = $1", session_id)
        await conn.execute("DELETE FROM turns WHERE session_id = $1", session_id)

    return Response(status_code=204)

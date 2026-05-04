from __future__ import annotations

from fastapi import APIRouter, Response

from src.db import get_pool
from src.models import MemoriesResponse, MemoryOut

router = APIRouter()


@router.get("/users/{user_id}/memories", response_model=MemoriesResponse)
async def get_user_memories(user_id: str):
    pool = await get_pool()

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, session_id, scope, type, subject, predicate, value,
                   confidence, evidence, source_turn, supersedes, active,
                   created_at, updated_at
            FROM memories
            WHERE user_id = $1
            ORDER BY active DESC, type, predicate, created_at DESC
            """,
            user_id,
        )

    memories = [
        MemoryOut(
            id=str(r["id"]),
            session_id=r["session_id"],
            scope=r["scope"],
            type=r["type"],
            subject=r["subject"],
            predicate=r["predicate"],
            value=r["value"],
            confidence=r["confidence"],
            evidence=r["evidence"],
            source_turn=str(r["source_turn"]),
            supersedes=str(r["supersedes"]) if r["supersedes"] else None,
            active=r["active"],
            created_at=r["created_at"].isoformat(),
            updated_at=r["updated_at"].isoformat(),
        )
        for r in rows
    ]

    return MemoriesResponse(memories=memories)


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: str):
    pool = await get_pool()

    async with pool.acquire() as conn:
        # Delete memories first (FK to turns)
        await conn.execute("DELETE FROM memories WHERE user_id = $1", user_id)
        await conn.execute("DELETE FROM turns WHERE user_id = $1", user_id)

    return Response(status_code=204)

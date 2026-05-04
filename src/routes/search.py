from __future__ import annotations

from fastapi import APIRouter

from src.db import get_pool
from src.models import SearchRequest, SearchResponse, SearchResult
from src.llm.openai_client import embed_text
from loguru import logger

router = APIRouter()


@router.post("/search", response_model=SearchResponse)
async def search_memories(req: SearchRequest):
    pool = await get_pool()

    # Check if any memories exist
    async with pool.acquire() as conn:
        count = await conn.fetchval(
            "SELECT COUNT(*) FROM memories WHERE user_id = $1 AND active = true",
            req.user_id,
        )

    if count == 0:
        return SearchResponse(results=[])

    # Embed query
    try:
        query_embedding = embed_text(req.query)
    except Exception as e:
        logger.error(f"Search embedding failed: {e}")
        return SearchResponse(results=[])

    # Dense retrieval with optional session filter
    async with pool.acquire() as conn:
        if req.session_id:
            rows = await conn.fetch(
                """
                SELECT id, type, subject, predicate, value, confidence, evidence,
                       1 - (embedding <=> $1::vector) AS score
                FROM memories
                WHERE user_id = $2
                  AND active = true
                  AND (scope = 'user' OR session_id = $3)
                  AND embedding IS NOT NULL
                ORDER BY embedding <=> $1::vector
                LIMIT $4
                """,
                str(query_embedding),
                req.user_id,
                req.session_id,
                req.limit,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT id, type, subject, predicate, value, confidence, evidence,
                       1 - (embedding <=> $1::vector) AS score
                FROM memories
                WHERE user_id = $2
                  AND active = true
                  AND embedding IS NOT NULL
                ORDER BY embedding <=> $1::vector
                LIMIT $3
                """,
                str(query_embedding),
                req.user_id,
                req.limit,
            )

    results = [
        SearchResult(
            memory_id=str(r["id"]),
            type=r["type"],
            subject=r["subject"],
            predicate=r["predicate"],
            value=r["value"],
            confidence=r["confidence"],
            evidence=r["evidence"],
            score=round(float(r["score"]), 4),
        )
        for r in rows
    ]

    return SearchResponse(results=results)

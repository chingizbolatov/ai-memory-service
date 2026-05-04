from __future__ import annotations

from fastapi import APIRouter
from loguru import logger

from src.db import get_pool
from src.models import SearchRequest, SearchResponse, SearchResult
from src.llm.openai_client import embed_text
from src.retrieval import hybrid_retrieve

router = APIRouter()


@router.post("/search", response_model=SearchResponse)
async def search_memories(req: SearchRequest):
    pool = await get_pool()

    user_id = req.user_id or ""

    # Check if any memories exist
    async with pool.acquire() as conn:
        count = await conn.fetchval(
            "SELECT COUNT(*) FROM memories WHERE user_id = $1 AND active = true",
            user_id,
        )

    if count == 0:
        return SearchResponse(results=[])

    # Embed query
    try:
        query_embedding = embed_text(req.query)
    except Exception as e:
        logger.error(f"Search embedding failed: {e}")
        return SearchResponse(results=[])

    # Hybrid retrieval: dense + lexical + RRF
    async with pool.acquire() as conn:
        rows = await hybrid_retrieve(
            conn,
            query_text=req.query,
            query_embedding=query_embedding,
            user_id=user_id,
            session_id=req.session_id,
            limit=req.limit,
        )

    results = [
        SearchResult(
            content=_format_memory_content(r),
            score=round(r["rrf_score"], 4),
            session_id=r["session_id"],
            timestamp=r["created_at"].isoformat(),
            metadata={
                "type": r["type"],
                "subject": r["subject"],
                "predicate": r["predicate"],
                "confidence": r["confidence"],
            },
        )
        for r in rows
    ]

    return SearchResponse(results=results)


def _format_memory_content(row: dict) -> str:
    """Format a memory row into a content string for search results."""
    pred = row["predicate"].replace("_", " ")
    return f"{pred}: {row['value']} (evidence: \"{row['evidence']}\")"

from __future__ import annotations

from fastapi import APIRouter
from loguru import logger

from src.db import get_pool
from src.models import RecallRequest, RecallResponse, Citation
from src.llm.openai_client import embed_text, embed_texts
from src.llm.anthropic_client import rewrite_query, rerank_memories
from src.retrieval import multi_query_hybrid_retrieve
from src.context import assemble_context

router = APIRouter()


@router.post("/recall", response_model=RecallResponse)
async def recall_memories(req: RecallRequest):
    pool = await get_pool()
    user_id = req.user_id or ""

    async with pool.acquire() as conn:
        count = await conn.fetchval(
            "SELECT COUNT(*) FROM memories WHERE user_id = $1 AND active = true",
            user_id,
        )

    if count == 0:
        return RecallResponse(context="", citations=[])

    # Step 1: Query rewriting
    try:
        query_variants = rewrite_query(req.query)
    except Exception as e:
        logger.error(f"Query rewriting failed: {e}")
        query_variants = [req.query]

    # Step 2: Embed all query variants
    try:
        query_embeddings = embed_texts(query_variants)
    except Exception as e:
        logger.error(f"Query embedding failed: {e}")
        return RecallResponse(context="", citations=[])

    # Step 3: Multi-query hybrid retrieval (dense + lexical per variant, RRF fusion)
    async with pool.acquire() as conn:
        rows = await multi_query_hybrid_retrieve(
            conn,
            query_variants=query_variants,
            query_embeddings=query_embeddings,
            user_id=user_id,
            session_id=req.session_id,
            limit=20,
        )

    if not rows:
        return RecallResponse(context="", citations=[])

    # Step 4: LLM reranking (top-20 -> top-K, filters irrelevant)
    try:
        reranked = rerank_memories(req.query, rows, min_score=2)
    except Exception as e:
        logger.error(f"Reranking failed: {e}")
        reranked = rows  # Fall back to RRF order

    if not reranked:
        return RecallResponse(context="", citations=[])

    # Step 5: Context assembly with token budget and supersession history
    async with pool.acquire() as conn:
        context, citation_dicts = await assemble_context(
            ranked_memories=reranked,
            query=req.query,
            max_tokens=req.max_tokens,
            conn=conn,
            user_id=user_id,
            session_id=req.session_id,
        )

    citations = [
        Citation(
            turn_id=c["turn_id"],
            score=c["score"],
            snippet=c["snippet"],
        )
        for c in citation_dicts
    ]

    return RecallResponse(context=context, citations=citations)

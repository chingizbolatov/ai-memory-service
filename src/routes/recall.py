from __future__ import annotations

from fastapi import APIRouter
from loguru import logger

from src.db import get_pool
from src.models import RecallRequest, RecallResponse, Citation
from src.llm.openai_client import embed_text
from src.retrieval import hybrid_retrieve

router = APIRouter()


@router.post("/recall", response_model=RecallResponse)
async def recall_memories(req: RecallRequest):
    pool = await get_pool()

    async with pool.acquire() as conn:
        # Cold-session guard
        count = await conn.fetchval(
            "SELECT COUNT(*) FROM memories WHERE user_id = $1 AND active = true",
            req.user_id,
        )

    if count == 0:
        return RecallResponse(context="", citations=[])

    # Embed the query
    try:
        query_embedding = embed_text(req.query)
    except Exception as e:
        logger.error(f"Query embedding failed: {e}")
        return RecallResponse(context="", citations=[])

    # Hybrid retrieval: dense + lexical + RRF fusion
    async with pool.acquire() as conn:
        rows = await hybrid_retrieve(
            conn,
            query_text=req.query,
            query_embedding=query_embedding,
            user_id=req.user_id,
            session_id=req.session_id,
            limit=20,
        )

    if not rows:
        return RecallResponse(context="", citations=[])

    # Build context markdown
    user_facts = [r for r in rows if r["scope"] == "user"]
    session_facts = [r for r in rows if r["scope"] == "session"]

    context_parts = []
    citations = []

    if user_facts:
        context_parts.append("## Known facts about this user")
        for r in user_facts:
            line = f"- {_format_fact(r)}"
            context_parts.append(line)
            citations.append(Citation(
                turn_id=str(r["source_turn"]),
                score=round(r["rrf_score"], 4),
                snippet=r["evidence"],
            ))

    if session_facts:
        context_parts.append("\n## Relevant from recent conversations")
        for r in session_facts:
            date_str = r["created_at"].strftime("%Y-%m-%d")
            line = f"- [{date_str}] {_format_fact(r)}"
            context_parts.append(line)
            citations.append(Citation(
                turn_id=str(r["source_turn"]),
                score=round(r["rrf_score"], 4),
                snippet=r["evidence"],
            ))

    context = "\n".join(context_parts)

    return RecallResponse(context=context, citations=citations)


def _format_fact(row) -> str:
    """Format a memory row into a human-readable string."""
    pred = row["predicate"].replace("_", " ")
    value = row["value"]

    predicate_formats = {
        "works_at": f"Works at {value}",
        "role_at_work": f"Role: {value}",
        "lives_in": f"Lives in {value}",
        "has_pet": f"Has a pet named {value}",
        "pet_breed": f"Pet breed: {value}",
        "allergic_to": f"Allergic to {value}",
        "dietary_restriction": f"Dietary restriction: {value}",
        "likes": f"Likes {value}",
        "dislikes": f"Dislikes {value}",
        "prefers": f"Prefers {value}",
        "studied_at": f"Studied at {value}",
        "born_in": f"Born in {value}",
        "has_child": f"Has a child: {value}",
        "has_spouse": f"Has a spouse: {value}",
        "speaks_language": f"Speaks {value}",
    }

    return predicate_formats.get(
        row["predicate"],
        f"{pred}: {value}"
    )

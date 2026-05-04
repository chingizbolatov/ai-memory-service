"""
Retrieval module: dense, lexical, and RRF fusion.

Shared by /recall and /search endpoints.
"""
from __future__ import annotations

from collections import defaultdict

from loguru import logger


async def dense_retrieve(
    conn,
    query_embedding: list[float],
    user_id: str,
    session_id: str | None,
    limit: int = 30,
) -> list[tuple[str, float]]:
    """
    Dense (cosine similarity) retrieval over memories.
    Returns list of (memory_id, score) sorted by relevance.
    """
    if session_id:
        rows = await conn.fetch(
            """
            SELECT id::text, 1 - (embedding <=> $1::vector) AS score
            FROM memories
            WHERE user_id = $2
              AND active = true
              AND (scope = 'user' OR session_id = $3)
              AND embedding IS NOT NULL
            ORDER BY embedding <=> $1::vector
            LIMIT $4
            """,
            str(query_embedding),
            user_id,
            session_id,
            limit,
        )
    else:
        rows = await conn.fetch(
            """
            SELECT id::text, 1 - (embedding <=> $1::vector) AS score
            FROM memories
            WHERE user_id = $2
              AND active = true
              AND embedding IS NOT NULL
            ORDER BY embedding <=> $1::vector
            LIMIT $3
            """,
            str(query_embedding),
            user_id,
            limit,
        )
    return [(r["id"], float(r["score"])) for r in rows]


async def lexical_retrieve(
    conn,
    query_text: str,
    user_id: str,
    session_id: str | None,
    limit: int = 30,
) -> list[tuple[str, float]]:
    """
    Lexical (tsvector/BM25-like) retrieval over memories.
    Returns list of (memory_id, score) sorted by relevance.
    """
    if session_id:
        rows = await conn.fetch(
            """
            SELECT id::text, ts_rank_cd(tsv, plainto_tsquery('english', $1)) AS score
            FROM memories
            WHERE user_id = $2
              AND active = true
              AND (scope = 'user' OR session_id = $3)
              AND tsv @@ plainto_tsquery('english', $1)
            ORDER BY score DESC
            LIMIT $4
            """,
            query_text,
            user_id,
            session_id,
            limit,
        )
    else:
        rows = await conn.fetch(
            """
            SELECT id::text, ts_rank_cd(tsv, plainto_tsquery('english', $1)) AS score
            FROM memories
            WHERE user_id = $2
              AND active = true
              AND tsv @@ plainto_tsquery('english', $1)
            ORDER BY score DESC
            LIMIT $3
            """,
            query_text,
            user_id,
            limit,
        )
    return [(r["id"], float(r["score"])) for r in rows]


def rrf_fuse(
    rankings: list[list[str]],
    k: int = 60,
) -> list[tuple[str, float]]:
    """
    Reciprocal Rank Fusion across multiple ranked lists.
    Returns list of (memory_id, rrf_score) sorted descending by score.
    """
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


async def hybrid_retrieve(
    conn,
    query_text: str,
    query_embedding: list[float],
    user_id: str,
    session_id: str | None,
    limit: int = 20,
) -> list[dict]:
    """
    Full hybrid retrieval: dense + lexical + RRF fusion, then fetch full rows.
    Returns list of memory row dicts with added 'rrf_score'.
    """
    # Run both retrievals
    dense_results = await dense_retrieve(conn, query_embedding, user_id, session_id)
    lexical_results = await lexical_retrieve(conn, query_text, user_id, session_id)

    logger.info(
        f"Retrieval: dense={len(dense_results)}, lexical={len(lexical_results)}"
    )

    # Extract ranked ID lists for RRF
    dense_ids = [doc_id for doc_id, _ in dense_results]
    lexical_ids = [doc_id for doc_id, _ in lexical_results]

    # Fuse
    fused = rrf_fuse([dense_ids, lexical_ids])
    top_ids = [doc_id for doc_id, _ in fused[:limit]]

    if not top_ids:
        return []

    # Fetch full rows for top-K
    rows = await fetch_memories_by_ids(conn, top_ids)

    # Attach RRF scores and sort by fused rank
    score_map = dict(fused)
    result = []
    for r in rows:
        row_dict = dict(r)
        row_dict["rrf_score"] = score_map.get(str(r["id"]), 0.0)
        result.append(row_dict)

    result.sort(key=lambda x: x["rrf_score"], reverse=True)
    return result


async def fetch_memories_by_ids(conn, memory_ids: list[str]) -> list:
    """Fetch full memory rows by a list of IDs."""
    if not memory_ids:
        return []

    rows = await conn.fetch(
        """
        SELECT id, user_id, session_id, scope, type, subject, predicate,
               value, confidence, evidence, source_turn, supersedes,
               active, created_at, updated_at
        FROM memories
        WHERE id = ANY($1::uuid[])
        """,
        memory_ids,
    )
    return rows

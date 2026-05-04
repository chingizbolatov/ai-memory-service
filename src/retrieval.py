"""
Retrieval module: dense, lexical, RRF fusion, and multi-query hybrid.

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
    """Dense (cosine similarity) retrieval. Returns (memory_id, score) pairs."""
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
    """Lexical (tsvector/BM25-like) retrieval. Returns (memory_id, score) pairs."""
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
    """Reciprocal Rank Fusion across multiple ranked lists."""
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
    """Single-query hybrid retrieval: dense + lexical + RRF, fetch full rows."""
    dense_results = await dense_retrieve(conn, query_embedding, user_id, session_id)
    lexical_results = await lexical_retrieve(conn, query_text, user_id, session_id)

    dense_ids = [doc_id for doc_id, _ in dense_results]
    lexical_ids = [doc_id for doc_id, _ in lexical_results]

    fused = rrf_fuse([dense_ids, lexical_ids])
    top_ids = [doc_id for doc_id, _ in fused[:limit]]

    if not top_ids:
        return []

    rows = await fetch_memories_by_ids(conn, top_ids)
    score_map = dict(fused)
    result = []
    for r in rows:
        row_dict = dict(r)
        row_dict["rrf_score"] = score_map.get(str(r["id"]), 0.0)
        result.append(row_dict)

    result.sort(key=lambda x: x["rrf_score"], reverse=True)
    return result


async def multi_query_hybrid_retrieve(
    conn,
    query_variants: list[str],
    query_embeddings: list[list[float]],
    user_id: str,
    session_id: str | None,
    limit: int = 20,
) -> list[dict]:
    """
    Multi-query hybrid retrieval: run hybrid per query variant,
    RRF-fuse all ranked lists, fetch full rows for top-K.
    """
    all_rankings = []

    for query_text, query_embedding in zip(query_variants, query_embeddings):
        dense_results = await dense_retrieve(conn, query_embedding, user_id, session_id)
        lexical_results = await lexical_retrieve(conn, query_text, user_id, session_id)

        all_rankings.append([doc_id for doc_id, _ in dense_results])
        all_rankings.append([doc_id for doc_id, _ in lexical_results])

    logger.info(f"Multi-query: {len(query_variants)} variants, {len(all_rankings)} rankings")

    fused = rrf_fuse(all_rankings)
    top_ids = [doc_id for doc_id, _ in fused[:limit]]

    if not top_ids:
        return []

    rows = await fetch_memories_by_ids(conn, top_ids)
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

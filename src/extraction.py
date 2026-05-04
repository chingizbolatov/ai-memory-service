"""
Extraction pipeline: extract memories from a turn, embed, check supersession,
insert, and build memory graph links.

Called synchronously from POST /turns after raw turn is persisted.
"""
from __future__ import annotations

import uuid

from loguru import logger

from src.db import get_pool
from src.llm.anthropic_client import extract_memories, arbiter_decide, ExtractedMemory
from src.llm.openai_client import embed_text


async def run_extraction(
    turn_id: str,
    session_id: str,
    user_id: str,
    messages: list[dict],
) -> list[str]:
    """
    Full extraction pipeline for a single turn.
    Returns list of inserted memory IDs.
    """
    # Step 1: Extract structured memories via Haiku
    try:
        extracted = extract_memories(messages)
    except Exception as e:
        logger.error(f"Extraction failed for turn {turn_id}: {e}")
        return []

    if not extracted:
        logger.info(f"No memories extracted from turn {turn_id}")
        return []

    # Step 2: Embed and insert each memory
    inserted_ids = []
    for mem in extracted:
        try:
            memory_id = await _process_single_memory(
                mem, turn_id, session_id, user_id
            )
            if memory_id:
                inserted_ids.append(memory_id)
        except Exception as e:
            logger.error(
                f"Failed to process memory {mem.predicate}={mem.value} "
                f"for turn {turn_id}: {e}"
            )
            continue

    # Step 3: Build memory graph links
    if len(inserted_ids) > 1:
        try:
            await _create_intra_turn_links(inserted_ids)
        except Exception as e:
            logger.error(f"Failed to create intra-turn links: {e}")

    if inserted_ids:
        try:
            await _create_cross_turn_links(inserted_ids, user_id)
        except Exception as e:
            logger.error(f"Failed to create cross-turn links: {e}")

    logger.info(
        f"Turn {turn_id}: extracted {len(extracted)}, inserted {len(inserted_ids)}"
    )
    return inserted_ids


async def _process_single_memory(
    mem: ExtractedMemory,
    turn_id: str,
    session_id: str,
    user_id: str,
) -> str | None:
    """Process a single extracted memory: embed, supersession check, insert."""

    embed_text_str = f"{mem.predicate}: {mem.value}"
    try:
        embedding = embed_text(embed_text_str)
    except Exception as e:
        logger.error(f"Embedding failed for '{embed_text_str}': {e}")
        raise

    pool = await get_pool()
    memory_id = str(uuid.uuid4())

    async with pool.acquire() as conn:
        # Supersession check for user-scoped memories
        superseded_id = None
        if mem.scope == "user":
            action, superseded_id = await _check_supersession(
                conn, user_id, mem, embedding
            )

            if action == "merge":
                logger.info(f"Merged: {mem.predicate}={mem.value} (duplicate)")
                return None

        # Build tsvector content
        tsv_content = f"{mem.value} {mem.evidence}"

        # Insert the new memory
        await conn.execute(
            """
            INSERT INTO memories (
                id, user_id, session_id, scope, type, subject, predicate,
                value, confidence, evidence, embedding, tsv,
                source_turn, supersedes, active, created_at, updated_at
            ) VALUES (
                $1, $2, $3, $4, $5, $6, $7,
                $8, $9, $10, $11::vector, to_tsvector('english', $12),
                $13, $14, true, now(), now()
            )
            """,
            uuid.UUID(memory_id),
            user_id,
            session_id,
            mem.scope,
            mem.type,
            mem.subject,
            mem.predicate,
            mem.value,
            mem.confidence,
            mem.evidence,
            str(embedding),
            tsv_content,
            uuid.UUID(turn_id),
            uuid.UUID(superseded_id) if superseded_id else None,
        )

    return memory_id


async def _create_intra_turn_links(memory_ids: list[str]) -> None:
    """Link all memories extracted from the same turn to each other."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        for i, src in enumerate(memory_ids):
            for tgt in memory_ids[i + 1:]:
                await conn.execute(
                    """
                    INSERT INTO memory_links (source_id, target_id, link_type, strength)
                    VALUES ($1, $2, 'same_turn', 1.0)
                    ON CONFLICT (source_id, target_id, link_type) DO NOTHING
                    """,
                    uuid.UUID(src),
                    uuid.UUID(tgt),
                )
                # Bidirectional
                await conn.execute(
                    """
                    INSERT INTO memory_links (source_id, target_id, link_type, strength)
                    VALUES ($1, $2, 'same_turn', 1.0)
                    ON CONFLICT (source_id, target_id, link_type) DO NOTHING
                    """,
                    uuid.UUID(tgt),
                    uuid.UUID(src),
                )
    logger.info(f"Created {len(memory_ids) * (len(memory_ids) - 1)} intra-turn links")


async def _create_cross_turn_links(new_ids: list[str], user_id: str) -> None:
    """
    Link new memories to semantically similar recent memories for the same user.
    Uses embedding similarity > 0.7 against the last 20 active memories.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        new_id_set = set(new_ids)
        links_created = 0

        for new_id in new_ids:
            # Find similar existing memories (not from this batch)
            similar = await conn.fetch(
                """
                SELECT m2.id::text,
                       1 - (m1.embedding <=> m2.embedding) AS sim
                FROM memories m1, memories m2
                WHERE m1.id = $1
                  AND m2.user_id = $2
                  AND m2.id != m1.id
                  AND m2.active = true
                  AND m2.embedding IS NOT NULL
                  AND m1.embedding IS NOT NULL
                  AND 1 - (m1.embedding <=> m2.embedding) > 0.7
                ORDER BY sim DESC
                LIMIT 5
                """,
                uuid.UUID(new_id),
                user_id,
            )

            for row in similar:
                target_id = row["id"]
                if target_id in new_id_set:
                    continue  # Already linked via intra-turn
                strength = min(1.0, float(row["sim"]))
                await conn.execute(
                    """
                    INSERT INTO memory_links (source_id, target_id, link_type, strength)
                    VALUES ($1, $2, 'same_topic', $3)
                    ON CONFLICT (source_id, target_id, link_type) DO NOTHING
                    """,
                    uuid.UUID(new_id),
                    uuid.UUID(target_id),
                    strength,
                )
                # Bidirectional
                await conn.execute(
                    """
                    INSERT INTO memory_links (source_id, target_id, link_type, strength)
                    VALUES ($1, $2, 'same_topic', $3)
                    ON CONFLICT (source_id, target_id, link_type) DO NOTHING
                    """,
                    uuid.UUID(target_id),
                    uuid.UUID(new_id),
                    strength,
                )
                links_created += 1

        if links_created > 0:
            logger.info(f"Created {links_created} cross-turn topic links")


async def _check_supersession(
    conn,
    user_id: str,
    new_mem: ExtractedMemory,
    new_embedding: list[float],
) -> tuple[str, str | None]:
    """
    Check if a new memory supersedes an existing one.
    Returns: (action, superseded_memory_id or None).
    """
    candidates = await conn.fetch(
        """
        SELECT id, predicate, value, evidence, confidence,
               created_at,
               1 - (embedding <=> $1::vector) AS cosine_sim
        FROM memories
        WHERE user_id = $2
          AND subject = $3
          AND active = true
          AND scope = 'user'
          AND (
              predicate = $4
              OR (embedding IS NOT NULL AND 1 - (embedding <=> $1::vector) > 0.80)
          )
        ORDER BY cosine_sim DESC NULLS LAST
        LIMIT 5
        """,
        str(new_embedding),
        user_id,
        new_mem.subject,
        new_mem.predicate,
    )

    if not candidates:
        return "coexist", None

    if new_mem.is_correction:
        best = candidates[0]
        old_id = str(best["id"])
        await _apply_supersession(conn, old_id)
        logger.info(
            f"Correction: superseded {best['predicate']}={best['value']} "
            f"with {new_mem.predicate}={new_mem.value}"
        )
        return "supersede", old_id

    for candidate in candidates:
        try:
            decision = arbiter_decide(
                existing_predicate=candidate["predicate"],
                existing_value=candidate["value"],
                existing_evidence=candidate["evidence"],
                existing_created=candidate["created_at"].isoformat(),
                new_predicate=new_mem.predicate,
                new_value=new_mem.value,
                new_evidence=new_mem.evidence,
            )
        except Exception as e:
            logger.error(f"Arbiter failed: {e}")
            continue

        action = decision.get("action", "coexist")
        reason = decision.get("reason", "")

        if action == "supersede":
            old_id = str(candidate["id"])
            await _apply_supersession(conn, old_id)
            logger.info(
                f"Superseded: {candidate['predicate']}={candidate['value']} -> "
                f"{new_mem.predicate}={new_mem.value} ({reason})"
            )
            return "supersede", old_id
        elif action == "merge":
            logger.info(
                f"Merge: {new_mem.predicate}={new_mem.value} "
                f"matches existing ({reason})"
            )
            return "merge", None

    return "coexist", None


async def _apply_supersession(conn, old_memory_id: str) -> None:
    """Mark an existing memory as inactive (superseded)."""
    await conn.execute(
        """
        UPDATE memories
        SET active = false, updated_at = now()
        WHERE id = $1
        """,
        uuid.UUID(old_memory_id),
    )

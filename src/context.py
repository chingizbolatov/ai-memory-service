"""
Context assembly: format retrieved memories into markdown context
with token budget, priority ordering, and supersession history.
"""
from __future__ import annotations

import uuid

import tiktoken
from loguru import logger

_enc = tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_enc.encode(text))


async def assemble_context(
    ranked_memories: list[dict],
    query: str,
    max_tokens: int,
    conn,
    user_id: str,
    session_id: str,
) -> tuple[str, list[dict]]:
    """
    Assemble markdown context from ranked memories with token budget.

    Returns (context_string, citations_list).

    Priority:
    1. User-scoped facts (with supersession history inline)
    2. Query-relevant from reranked retrieval
    3. Recent turns of this session (if budget left)
    """
    budget = max_tokens
    used_ids = set()
    context_parts = []
    citations = []

    # Separate by scope
    user_facts = [r for r in ranked_memories if r["scope"] == "user"]
    session_facts = [r for r in ranked_memories if r["scope"] == "session"]

    # Priority 1: User-scoped facts with supersession history
    if user_facts:
        header = "## Known facts about this user"
        header_cost = count_tokens(header) + 1  # +1 for newline
        if header_cost <= budget:
            context_parts.append(header)
            budget -= header_cost

            for r in user_facts:
                fact_text = await _format_fact_with_history(r, conn)
                line = f"- {fact_text}"
                cost = count_tokens(line) + 1
                if cost <= budget:
                    context_parts.append(line)
                    budget -= cost
                    used_ids.add(str(r["id"]))
                    citations.append({
                        "turn_id": str(r["source_turn"]),
                        "score": round(r.get("rrf_score", r.get("rerank_score", 0)), 4),
                        "snippet": r["evidence"],
                    })
                else:
                    break

    # Priority 2: Session-scoped facts
    if session_facts and budget > 50:
        header = "\n## Relevant from recent conversations"
        header_cost = count_tokens(header) + 1
        if header_cost <= budget:
            context_parts.append(header)
            budget -= header_cost

            for r in session_facts:
                if str(r["id"]) in used_ids:
                    continue
                date_str = r["created_at"].strftime("%Y-%m-%d")
                fact_text = _format_fact(r)
                line = f"- [{date_str}] {fact_text}"
                cost = count_tokens(line) + 1
                if cost <= budget:
                    context_parts.append(line)
                    budget -= cost
                    used_ids.add(str(r["id"]))
                    citations.append({
                        "turn_id": str(r["source_turn"]),
                        "score": round(r.get("rrf_score", r.get("rerank_score", 0)), 4),
                        "snippet": r["evidence"],
                    })
                else:
                    break

    # Priority 3: Recent turns of this session (if budget left)
    if budget > 200 and session_id:
        recent_turns = await conn.fetch(
            """
            SELECT id, messages, created_at
            FROM turns
            WHERE session_id = $1
            ORDER BY created_at DESC
            LIMIT 2
            """,
            session_id,
        )
        if recent_turns:
            turn_header = "\n## Recent conversation context"
            turn_header_cost = count_tokens(turn_header) + 1
            if turn_header_cost <= budget:
                added_turns = False
                turn_lines = []
                for turn in recent_turns:
                    import json
                    messages = json.loads(turn["messages"]) if isinstance(turn["messages"], str) else turn["messages"]
                    for msg in messages:
                        if msg.get("role") == "user":
                            date_str = turn["created_at"].strftime("%Y-%m-%d")
                            line = f"- [{date_str}] {msg['content'][:150]}"
                            cost = count_tokens(line) + 1
                            if cost <= budget - turn_header_cost:
                                turn_lines.append(line)
                                budget -= cost
                                added_turns = True

                if added_turns:
                    context_parts.append(turn_header)
                    budget -= turn_header_cost
                    context_parts.extend(turn_lines)

    context = "\n".join(context_parts)
    return context, citations


async def _format_fact_with_history(row: dict, conn) -> str:
    """Format a fact with supersession history inline if available."""
    base = _format_fact(row)

    # Check if this fact superseded something
    if row.get("supersedes"):
        try:
            old = await conn.fetchrow(
                """
                SELECT predicate, value, created_at
                FROM memories
                WHERE id = $1
                """,
                row["supersedes"] if isinstance(row["supersedes"], uuid.UUID) else uuid.UUID(str(row["supersedes"])),
            )
            if old:
                date_str = row["created_at"].strftime("%Y-%m-%d")
                old_value = old["value"]
                old_pred = old["predicate"].replace("_", " ")
                return f"{base} (updated {date_str}; previously {old_pred}: {old_value})"
        except Exception as e:
            logger.warning(f"Failed to fetch supersession history: {e}")

    return base


def _format_fact(row) -> str:
    """Format a memory row into a human-readable string."""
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
        "lived_in_previously": f"Previously lived in {value}",
        "moved_from": f"Moved from {value}",
    }

    pred = row["predicate"].replace("_", " ")
    return predicate_formats.get(row["predicate"], f"{pred}: {value}")

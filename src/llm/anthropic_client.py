from __future__ import annotations

import json
from dataclasses import dataclass

import anthropic
from loguru import logger

from src.config import settings

EXTRACTION_TOOL = {
    "name": "record_memories",
    "description": "Record structured memories extracted from a conversation turn.",
    "input_schema": {
        "type": "object",
        "properties": {
            "memories": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {
                            "type": "string",
                            "enum": ["fact", "preference", "opinion", "event", "correction"],
                        },
                        "subject": {
                            "type": "string",
                            "description": "Usually 'user'. Other entities allowed if relevant (e.g., 'user_spouse', 'user_company').",
                        },
                        "predicate": {
                            "type": "string",
                            "description": (
                                "snake_case. Examples: works_at, lives_in, has_pet, allergic_to, "
                                "likes, dislikes, started_job_at, moved_from, role_at_work, "
                                "has_child, has_spouse, speaks_language, born_in, studied_at. "
                                "Be consistent across turns — prefer existing predicates if the topic recurs."
                            ),
                        },
                        "value": {"type": "string"},
                        "confidence": {
                            "type": "number",
                            "description": (
                                "0.0-1.0. Implicit facts and ambiguous statements get lower confidence (0.5-0.7). "
                                "Direct first-person statements get higher confidence (0.8-1.0)."
                            ),
                        },
                        "evidence": {
                            "type": "string",
                            "description": "Exact quote from the turn supporting this memory. Required for citation.",
                        },
                        "scope": {
                            "type": "string",
                            "enum": ["user", "session"],
                            "description": (
                                "'user' for durable facts (employment, location, family, allergies, durable preferences). "
                                "'session' for context tied to this conversation only (debugging this React bug, planning this trip)."
                            ),
                        },
                        "is_correction_of_previous": {
                            "type": "boolean",
                            "description": (
                                "True if this turn explicitly corrects something stated earlier "
                                "('actually I meant X', 'sorry, not Y, I meant X')."
                            ),
                        },
                    },
                    "required": [
                        "type", "subject", "predicate", "value",
                        "confidence", "evidence", "scope", "is_correction_of_previous",
                    ],
                },
            }
        },
        "required": ["memories"],
    },
}

EXTRACTION_SYSTEM = """\
You extract structured memories from conversation turns for an AI agent's long-term memory.
You MUST call the record_memories tool exactly once.

Rules:
1. Extract ONLY claims grounded in the user's words. Do not infer beyond evidence.
2. Catch IMPLICIT facts. "Walking Biscuit this morning" implies has_pet=Biscuit (type=fact).
   "My standup at Notion" implies works_at=Notion (type=fact).
3. CORRECTIONS within a turn: if the user says "I work at Stripe — sorry, Notion",
   emit ONE memory works_at=Notion with is_correction_of_previous=true. Do NOT emit the wrong fact.
4. Use 'session' scope for context only meaningful in this conversation
   (debugging context, immediate plans). Use 'user' scope for durable facts
   (employment, residence, allergies, durable preferences, family, pets).
5. Use the SAME predicate for the same topic across turns. Prefer 'works_at' over
   inventing 'employed_by'. Predicates I commonly expect:
   works_at, role_at_work, lives_in, lived_in_previously, has_pet, pet_breed,
   has_child, has_spouse, allergic_to, dietary_restriction, likes, dislikes,
   prefers, speaks_language, born_in, studied_at.
6. If nothing memorable in the turn, return memories: [].
7. Multi-message turns: extract from all messages, but treat user statements as
   higher-confidence than assistant restatements.
8. For pet details: extract separate memories for pet name (has_pet), breed (pet_breed),
   and age if mentioned.

Return only the tool call. No prose."""

ARBITER_SYSTEM = """\
You decide how a new memory relates to an existing one. Both are about the same user.
Return ONLY valid JSON: {"action": "supersede" | "coexist" | "merge", "reason": "one short sentence"}.

Choose:
- "supersede": the new memory replaces the old one (employment changed, address changed, opinion reversed).
- "coexist": both are simultaneously true (user has two pets, multiple allergies, multiple skills).
- "merge": the new memory is the same fact restated; keep the old one, no insertion needed.

Rules:
- If predicates match and values differ for something that can only have one value (works_at, lives_in, role_at_work), choose "supersede".
- If predicates match and values differ for something additive (has_pet, allergic_to, likes), choose "coexist".
- If the values are essentially the same fact, choose "merge"."""

REWRITER_SYSTEM = """\
You expand a user query into 1-3 retrieval queries to find relevant memories in a memory store.
Return ONLY valid JSON: {"queries": ["...", ...]}.

Rules:
- If the query is multi-hop ("user with the dog named Biscuit lives where?"), decompose into sub-queries: ["pet name Biscuit", "user residence city"].
- If the query is short or context-poor, add 1 paraphrase.
- If the query is already specific and concrete, return it unchanged as a single-element array.
- Maximum 3 queries. Keep each query concise (under 15 words)."""

RERANKER_SYSTEM = """\
Score how relevant each memory is to the user's query. Return ONLY valid JSON.
Format: {"scores": [{"index": 0, "score": 8, "reason": "..."}, ...]}

Scoring guide:
- 9-10: Directly answers the query
- 6-8: Strongly relevant, provides useful context
- 3-5: Tangentially related
- 1-2: Barely relevant
- 0: Completely irrelevant to the query

Be strict. If a memory has nothing to do with the query, score it 0."""


@dataclass
class ExtractedMemory:
    type: str
    subject: str
    predicate: str
    value: str
    confidence: float
    evidence: str
    scope: str
    is_correction: bool


_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


def _parse_json_response(text: str) -> dict | list | None:
    """Parse JSON from LLM response, stripping markdown code fences if present."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.warning(f"Failed to parse JSON: {text[:200]}")
        return None


def extract_memories(messages: list[dict]) -> list[ExtractedMemory]:
    """Extract structured memories from conversation messages using Haiku 4.5."""
    client = _get_client()

    formatted = "\n".join(
        f"[{m['role']}]: {m['content']}" for m in messages
    )

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        temperature=0,
        system=EXTRACTION_SYSTEM,
        tools=[EXTRACTION_TOOL],
        tool_choice={"type": "tool", "name": "record_memories"},
        messages=[
            {"role": "user", "content": f"Extract memories from this conversation turn:\n\n{formatted}"}
        ],
    )

    for block in response.content:
        if block.type == "tool_use" and block.name == "record_memories":
            raw_memories = block.input.get("memories", [])
            results = []
            for m in raw_memories:
                results.append(ExtractedMemory(
                    type=m["type"],
                    subject=m["subject"],
                    predicate=m["predicate"],
                    value=m["value"],
                    confidence=max(0.0, min(1.0, m["confidence"])),
                    evidence=m["evidence"],
                    scope=m["scope"],
                    is_correction=m.get("is_correction_of_previous", False),
                ))
            logger.info(f"Extracted {len(results)} memories")
            return results

    logger.warning("No tool_use block in extraction response")
    return []


def arbiter_decide(
    existing_predicate: str,
    existing_value: str,
    existing_evidence: str,
    existing_created: str,
    new_predicate: str,
    new_value: str,
    new_evidence: str,
) -> dict:
    """LLM arbiter: decide if new memory supersedes, coexists, or merges with existing."""
    client = _get_client()

    prompt = (
        f"EXISTING: {existing_predicate}={existing_value}, "
        f'evidence="{existing_evidence}", recorded {existing_created}\n'
        f"NEW: {new_predicate}={new_value}, "
        f'evidence="{new_evidence}", recorded now\n\n'
        f"Return JSON with action and reason."
    )

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=256,
        temperature=0,
        system=ARBITER_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )

    result = _parse_json_response(response.content[0].text)
    if result is None or result.get("action") not in ("supersede", "coexist", "merge"):
        logger.warning(f"Arbiter returned unexpected: {response.content[0].text[:200]}")
        return {"action": "coexist", "reason": "fallback: could not parse arbiter response"}
    return result


def rewrite_query(query: str) -> list[str]:
    """Expand a query into 1-3 retrieval variants using Haiku."""
    client = _get_client()

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=256,
        temperature=0,
        system=REWRITER_SYSTEM,
        messages=[{"role": "user", "content": f"Query: {query}"}],
    )

    result = _parse_json_response(response.content[0].text)
    if result is None or "queries" not in result:
        logger.warning(f"Rewriter failed, using original query")
        return [query]

    queries = result["queries"][:3]  # Max 3
    if not queries:
        return [query]

    logger.info(f"Query rewritten: {query!r} -> {queries}")
    return queries


def rerank_memories(query: str, memories: list[dict], min_score: int = 2) -> list[dict]:
    """
    Rerank memories by relevance to query using Haiku LLM-as-judge.
    Returns memories sorted by score, filtered by min_score.
    """
    if not memories:
        return []

    client = _get_client()

    # Format memories for the prompt
    memory_lines = []
    for i, m in enumerate(memories):
        memory_lines.append(
            f"{i}. {m['predicate']}: {m['value']} (evidence: \"{m['evidence']}\")"
        )
    memories_text = "\n".join(memory_lines)

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1024,
        temperature=0,
        system=RERANKER_SYSTEM,
        messages=[
            {"role": "user", "content": f"Query: {query}\n\nMemories:\n{memories_text}"}
        ],
    )

    result = _parse_json_response(response.content[0].text)
    if result is None or "scores" not in result:
        logger.warning("Reranker failed, returning original order")
        return memories

    # Map scores to memories
    score_map = {}
    for entry in result["scores"]:
        idx = entry.get("index", -1)
        score = entry.get("score", 0)
        if 0 <= idx < len(memories):
            score_map[idx] = score

    # Attach scores and filter
    scored = []
    for i, m in enumerate(memories):
        m_copy = dict(m)
        m_copy["rerank_score"] = score_map.get(i, 0)
        if m_copy["rerank_score"] >= min_score:
            scored.append(m_copy)

    scored.sort(key=lambda x: x["rerank_score"], reverse=True)
    logger.info(f"Reranked: {len(memories)} -> {len(scored)} (min_score={min_score})")
    return scored

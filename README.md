# Memory Service

A memory service for AI agents that extracts structured facts from conversations, tracks fact evolution over time, and retrieves relevant context using hybrid search.

## Quick Start

```bash
# Copy and fill in API keys
cp .env.example .env

# Boot (Postgres + app on :8080)
docker compose up -d --build

# Health check
curl http://localhost:8080/health

# Smoke test: ingest + cross-session recall
curl -X POST http://localhost:8080/turns -H 'Content-Type: application/json' \
  -d '{"session_id":"s1","user_id":"u1","messages":[{"role":"user","content":"I work at Notion as a PM"}]}'

curl -X POST http://localhost:8080/recall -H 'Content-Type: application/json' \
  -d '{"session_id":"s2","user_id":"u1","query":"Where does the user work?"}'

# Run tests and eval
docker compose exec app pytest -x tests/
docker compose exec app python tests/eval.py
```

## Architecture

```mermaid
graph TB
    subgraph "FastAPI (port 8080)"
        TURNS[POST /turns] --> PERSIST[Persist raw turn]
        PERSIST --> EXTRACT[Extract memories<br/>Haiku 4.5 tool_use]
        EXTRACT --> EMBED[Embed memories<br/>OpenAI 3-small]
        EMBED --> SUPERSEDE[Supersession check<br/>Haiku arbiter]
        SUPERSEDE --> INSERT[Insert into memories]

        RECALL[POST /recall] --> REWRITE[Query rewriting<br/>Haiku 4.5]
        REWRITE --> HYBRID[Hybrid retrieval<br/>dense + lexical]
        HYBRID --> RRF[RRF fusion]
        RRF --> RERANK[LLM reranking<br/>Haiku 4.5]
        RERANK --> ASSEMBLE[Context assembly<br/>token budget]
    end

    subgraph "PostgreSQL 16 + pgvector"
        TURNS_T[(turns)]
        MEM_T[(memories<br/>embedding vector 1536<br/>tsv tsvector)]
    end

    INSERT --> MEM_T
    PERSIST --> TURNS_T
    HYBRID --> MEM_T
```

## API Contract

| Method | Path | Status | Description |
|--------|------|--------|-------------|
| GET | `/health` | 200 | Liveness/readiness check |
| POST | `/turns` | 201 | Ingest turn, extract memories synchronously |
| POST | `/recall` | 200 | Retrieve context with hybrid search + reranking |
| POST | `/search` | 200 | Structured memory search |
| GET | `/users/{id}/memories` | 200 | List all memories with supersession chain |
| DELETE | `/sessions/{id}` | 204 | Delete session data |
| DELETE | `/users/{id}` | 204 | Delete user data |

**Cold-session rule:** `/recall` returns `{"context":"","citations":[]}` for unknown users. Never an error.

**Cross-session scoping:** User-scoped facts (employment, location, pets) are returned across all sessions. Session-scoped facts (debugging context) stay within their session.

## Design Decisions

**Single Postgres for everything.** pgvector handles dense retrieval, tsvector handles lexical, and relational tables handle the supersession chain. No Redis, no Qdrant, no external vector store. One database means one consistency boundary, one backup, one connection pool. Inspectable and defensible.

**Structured extraction, not raw chunks.** Every memory is a typed triple: `(subject, predicate, value)` with confidence, evidence, and scope. This is the core differentiator from "store embeddings of message chunks." The `/users/{id}/memories` endpoint returns clean rows a human reviewer can audit.

**LLM arbiter for supersession.** Exact predicate matching misses cases like "works_at" vs "started_job_at." The arbiter (one Haiku call) decides supersede/coexist/merge. Old facts are marked `active=false` with a `supersedes` chain — never deleted.

**Hybrid retrieval + RRF.** Dense cosine handles semantic similarity; lexical tsvector handles exact keyword matches (names, places). RRF fusion gives the best of both without tuning weights.

**Query rewriting for multi-hop.** "What city does the user with the dog named Biscuit live in?" decomposes into `["pet name Biscuit", "user residence city"]`, each running independent hybrid retrieval before fusion.

**Token-budget context assembly.** Priority: (1) user-scoped facts with supersession history inline, (2) query-relevant memories, (3) recent session turns. tiktoken enforces the budget.

## Extraction Pipeline

On every `POST /turns`:

1. **Persist** raw turn (always, for citation and audit)
2. **Extract** via Haiku 4.5 with `tool_use` — forces structured JSON output with type, predicate, value, confidence, evidence, scope
3. **Embed** each memory as `"{predicate}: {value}"` via OpenAI text-embedding-3-small
4. **Supersession check** — find candidates (same user, same subject, matching predicate or >0.80 cosine similarity), then LLM arbiter decides relationship
5. **Insert** with tsvector populated for lexical search

Implicit facts are caught: "walking Biscuit before my standup at Notion" extracts `has_pet=Biscuit`, `works_at=Notion`, `lives_in=Brooklyn`.

## Failure Modes

- **LLM extraction fails:** Turn is still persisted (raw data preserved). `/turns` returns 201. Extraction errors are logged. Next turn can still extract.
- **Embedding API down:** `/turns` fails the extraction step but raw turn is saved. `/recall` returns empty context (no embedding to query with).
- **Arbiter returns nonsense:** Falls back to "coexist" — safe default that never loses data.
- **Reranker fails:** Falls back to RRF ordering — still good retrieval, just not LLM-curated.
- **Query rewriter fails:** Uses the original query as-is — still runs hybrid retrieval.
- **Oversize request:** 413 via middleware (1MB limit).
- **Bad auth:** 401 if `MEMORY_AUTH_TOKEN` is set and header doesn't match.

## Testing

- `tests/test_contract.py` — 17 tests covering every endpoint shape, status code, and error case
- `tests/test_smoke_higgsfield.py` — 5 tests replicating the challenge smoke test including cross-session recall
- `tests/eval.py` — 5 scenarios (13 probes) measuring recall@5, supersession correctness, noise rejection, latency
- `fixtures/scenarios.json` — contradiction, implicit facts, multi-hop, noise resistance, in-turn correction

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `OPENAI_API_KEY` | Yes | For text-embedding-3-small |
| `ANTHROPIC_API_KEY` | Yes | For Haiku 4.5 extraction/reranking |
| `MEMORY_AUTH_TOKEN` | No | If set, requires `Authorization: Bearer <token>` |
| `DATABASE_URL` | No | Auto-configured by docker-compose |

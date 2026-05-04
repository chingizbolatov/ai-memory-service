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
  -d '{"session_id":"s1","user_id":"u1","messages":[{"role":"user","content":"I work at Notion as a PM"}],"timestamp":"2025-03-15T10:30:00Z","metadata":{}}'

curl -X POST http://localhost:8080/recall -H 'Content-Type: application/json' \
  -d '{"session_id":"s2","user_id":"u1","query":"Where does the user work?","max_tokens":512}'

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
        HYBRID --> GRAPH[Graph expansion<br/>1-hop traversal]
        GRAPH --> RRF[RRF fusion<br/>dense + lexical + graph]
        RRF --> RERANK[LLM reranking<br/>Haiku 4.5]
        RERANK --> ASSEMBLE[Context assembly<br/>token budget]
    end

    subgraph "PostgreSQL 16 + pgvector"
        TURNS_T[(turns)]
        MEM_T[(memories<br/>embedding vector 1536<br/>tsv tsvector)]
        LINKS_T[(memory_links<br/>graph edges)]
    end

    INSERT --> MEM_T
    INSERT --> LINKS_T
    PERSIST --> TURNS_T
    HYBRID --> MEM_T
    GRAPH --> LINKS_T
```

Single FastAPI process backed by one Postgres instance. The ingest path (left) runs synchronously: persist the raw turn, extract structured memories via LLM, embed them, check for supersession, insert, and build graph links between co-occurring memories. The recall path (right) rewrites the query, runs hybrid retrieval (dense + lexical), expands results via a memory relationship graph (1-hop traversal), fuses all signals via RRF, reranks with an LLM judge, and assembles context under a token budget.

## Backing Store Choice

**PostgreSQL 16 + pgvector + tsvector.** One database does everything: pgvector handles dense vector similarity (HNSW index, 1536-dim embeddings), tsvector handles lexical/BM25-style retrieval (GIN index), and relational tables handle the supersession chain with foreign keys. No Redis, no Qdrant, no external vector store.

Why not a dedicated vector DB? For this scale (single user, a few concurrent sessions), Postgres is sufficient and eliminates an entire consistency boundary. One database means one backup, one connection pool, one place to debug. The tradeoff is that a dedicated vector DB would scale better horizontally — but §12 says that's out of scope.

## Extraction Pipeline

On every `POST /turns`:

1. **Persist** raw turn (always, for citation and audit trail)
2. **Extract** via Claude Haiku 4.5 with `tool_use` — forces structured JSON output with type, subject, predicate, value, confidence, evidence, scope
3. **Embed** each memory as `"{predicate}: {value}"` via OpenAI text-embedding-3-small
4. **Supersession check** — find candidates (same user, same subject, matching predicate or >0.80 cosine similarity), then LLM arbiter decides the relationship
5. **Insert** with tsvector populated for lexical search

**What we extract:** Personal facts (employment, location, family, pets), preferences and opinions, corrections ("sorry, I meant X"), implicit facts ("walking Biscuit this morning" → has_pet=Biscuit, implied routine). Each memory is a typed triple `(subject, predicate, value)` with confidence score and exact evidence quote.

**What we miss:** We don't summarize conversation arcs or derive higher-order patterns ("user tends to ask about X when stressed"). We also don't extract temporal qualifiers well — "I used to work at Stripe" gets the right predicate but the confidence/scope distinction is imperfect.

## Recall Strategy

`POST /recall` runs a 6-step pipeline:

1. **Query rewriting** — one Haiku call decomposes multi-hop queries into 1-3 sub-queries. "What city does the user with the dog named Biscuit live in?" becomes `["pet name Biscuit", "user residence city"]`.
2. **Multi-query hybrid retrieval** — each sub-query runs both dense (pgvector cosine, top-30) and lexical (tsvector ts_rank_cd, top-30) retrieval with cross-session scoping: `(scope='user' OR session_id=request.session_id)`.
3. **Memory graph expansion** — the top-10 results seed a 1-hop graph traversal over `memory_links`. Memories extracted from the same turn or with high embedding similarity (>0.7) are linked at ingestion time. This turns multi-hop recall from "hope RRF finds both facts" into a structural graph walk. Graph-discovered memories are fed as a third signal into RRF.
4. **RRF fusion** — Reciprocal Rank Fusion (k=60) merges all ranked lists (dense + lexical + graph) into a single ordering.
5. **LLM reranking** — Haiku scores the top-20 memories 0-10 for query relevance. Anything below 2 is dropped (noise rejection).
6. **Context assembly** — token budget (tiktoken, cl100k_base) with priority ordering: (1) user-scoped facts with supersession history inline, (2) query-relevant memories from reranking, (3) recent session turns if budget remains.

When budget is tight, user-scoped facts always win. These are the stable facts a follow-up question most likely depends on. Query-relevant memories come next because they're what the reranker identified as directly useful. Recent turns are lowest priority — they provide conversational continuity but are the first to be cut.

## Fact Evolution

**Contradiction handling:** When a new memory is extracted (e.g., `works_at=Notion`), the supersession check finds candidates with matching predicates or high embedding similarity (>0.80). An LLM arbiter then decides:
- **Supersede:** new fact replaces old ("works at Stripe" → "works at Notion"). Old row set `active=false`, new row's `supersedes` field links to the old ID.
- **Coexist:** both are simultaneously true ("has_pet=Biscuit" and "has_pet=Whiskers" — user has two pets).
- **Merge:** same fact restated — skip insertion.

The supersession chain is walkable via `/users/{id}/memories` and surfaced inline in `/recall` context: "Works at Notion (updated 2025-03-15; previously works at: Stripe)".

**In-turn corrections:** "I work at Stripe — sorry, I meant Notion" — the extraction prompt emits only the corrected fact with `is_correction_of_previous=true`, which triggers supersession of any matching existing memory.

**Opinion evolution:** Gradual opinion shifts ("I love TypeScript" → "TypeScript generics are annoying" → "TypeScript is fine for big projects") are handled via the arbiter's coexist/supersede logic. For single-valued opinions (one clear stance), the arbiter supersedes. For nuanced evolution, both may coexist as separate opinion-type memories. This is a known limitation — we don't synthesize opinion arcs into summaries. A future improvement would be an opinion-merging step that consolidates coexisting opinions into a single nuanced statement.

## Tradeoffs

**Optimized for:** Extraction quality, recall precision, and defensibility in review. Every memory is structured, typed, and traceable to its source turn.

**Gave up:** Latency. The recall path makes 3 Haiku calls (rewriter + reranker + embedding) per request, pushing p95 to ~4 seconds. This is well under the 60-second timeout but slower than a pure vector lookup. For production, the rewriter and reranker could be replaced with a fine-tuned small model or cached.

**Gave up:** Horizontal scalability. Single Postgres, single FastAPI worker. Fine for the eval's scale; would need connection pooling (PgBouncer) and read replicas for production traffic.

**Gave up:** Offline extraction. Everything is synchronous in the `/turns` request path. This means ingestion takes 3-8 seconds (LLM calls). An async queue would improve `/turns` latency but violate the synchronous correctness constraint.

## Failure Modes

- **LLM extraction fails:** Turn is still persisted (raw data preserved). `/turns` returns 201. Extraction errors are logged. Next turn can still extract.
- **Embedding API down:** Extraction step fails but raw turn is saved. `/recall` returns empty context (no embedding to query with).
- **Arbiter returns nonsense:** Falls back to "coexist" — safe default that never loses data.
- **Reranker fails:** Falls back to RRF ordering — still good retrieval, just not LLM-curated.
- **Query rewriter fails:** Uses the original query as-is — still runs hybrid retrieval.
- **No data / cold session:** Returns `{"context": "", "citations": []}` — never errors.
- **Oversize request:** 413 via middleware (1MB limit).
- **Bad auth:** 401 if `MEMORY_AUTH_TOKEN` is set and header doesn't match.
- **Missing API keys:** Extraction and embedding calls fail; turns are persisted but no memories extracted. Service stays up.

## How to Run the Tests

```bash
# Boot the service
docker compose up -d --build

# Run all 45 tests
docker compose exec app pytest tests/ -v

# Run individual test suites
docker compose exec app pytest tests/test_contract.py -v      # 17 contract tests
docker compose exec app pytest tests/test_smoke_higgsfield.py -v  # 6 smoke tests (§7 verbatim)
docker compose exec app pytest tests/test_persistence.py -v    # 2 persistence tests
docker compose exec app pytest tests/test_concurrency.py -v    # 2 concurrency tests (20 concurrent requests)
docker compose exec app pytest tests/test_robustness.py -v     # 18 robustness tests (unicode, tool msgs, nullable)

# Run recall quality eval (5 scenarios, 13 probes)
docker compose exec app python tests/eval.py
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `OPENAI_API_KEY` | Yes | For text-embedding-3-small |
| `ANTHROPIC_API_KEY` | Yes | For Claude Haiku 4.5 extraction/reranking |
| `MEMORY_AUTH_TOKEN` | No | If set, requires `Authorization: Bearer <token>` |
| `DATABASE_URL` | No | Auto-configured by docker-compose |

# CHANGELOG

## v0 — Skeleton, contract, baseline

**What changed:** Initial scaffold. FastAPI + Postgres 16 + pgvector. All 7 endpoints
implemented with correct contract shapes: `/turns` persists raw turns, `/recall` returns
empty context (no extraction yet), `/search` returns empty, `/users/{id}/memories` returns
empty, DELETE endpoints cascade correctly. Request middleware handles logging with request_id,
body size limits (413), and optional auth (401).

**Why:** Need a baseline number before any optimization. The fixture and eval loop are the
eyes of the project — without them, every change is a guess. Per the brief: "candidates who
build a quality fixture early and run it after every change produce measurably better submissions."

**Result:**
- recall@5: 0.00 (expected — no extraction pipeline, memories table is always empty)
- supersession_correctness: 0.00 (not implemented yet)
- noise_rejection: 1.00 (empty context = no hallucination, trivially correct)
- p95 /turns latency: 13ms (no LLM calls)
- p95 /recall latency: 6ms
- 22/22 tests passing (contract + smoke)

**Next:** Real extraction in v1 — Haiku 4.5 structured extraction with tool_use,
OpenAI embeddings, supersession check. Without typed memories, `/users/{id}/memories`
looks like a red flag to reviewers, and recall stays at zero.

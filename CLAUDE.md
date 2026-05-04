# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Higgsfield Memory Service Challenge

> **Read this file FIRST every session.** Single source of truth for context, constraints, current state. Update the **Current State** section after every significant change.

---

## Quick command reference

```bash
# Boot the service (Postgres + app on :8080)
docker compose up -d --build

# Tear down and wipe data (clean slate for eval)
docker compose down -v

# Run all tests
docker compose exec app pytest -x tests/

# Run a single test file
docker compose exec app pytest tests/test_contract.py -v

# Run eval loop (the primary iteration feedback tool)
docker compose exec app python tests/eval.py

# Health check
curl http://localhost:8080/health

# Higgsfield smoke test (cross-session recall)
# Ingest with session smoke-1, recall with smoke-2 — must still return user facts
curl -X POST http://localhost:8080/turns -H 'Content-Type: application/json' \
  -d '{"session_id":"smoke-1","user_id":"smoke-user","messages":[{"role":"user","content":"I work at Notion as a PM"}]}'
curl -X POST http://localhost:8080/recall -H 'Content-Type: application/json' \
  -d '{"session_id":"smoke-2","user_id":"smoke-user","query":"Where does the user work?"}'

# Logs
docker compose logs -f app
```

---

## What we're building

A **memory service for an AI agent**, submitted as a take-home for the **Higgsfield AI Engineering Challenge** (mid-level AI Engineer role). Higgsfield runs a private eval against our Dockerized service. We win on two channels: automated recall-quality eval + human architecture review.

**Submission:** single Git repo, `docker compose up` boots everything, conforms to a fixed HTTP contract.

**Submission link:** https://higgsfieldcareers.typeform.com/to/HoCFpdJC

---

## Non-negotiable facts about evaluation

These come from the actual challenge brief. Treat them as hard constraints on every decision.

1. **CHANGELOG.md is the most important deliverable.** Their words: "A submission with a mediocre final score but a thoughtful 5-entry CHANGELOG beats a higher score with no iteration history." We write CHANGELOG **as we go**, not at the end. Every commit that changes recall behavior gets an entry with real metrics from our fixture.
2. **Recall quality is the primary automated signal.** `/recall` scoring dominates the eval.
3. **"Vanilla cosine-top-k will not score well."** Quoted twice in the brief. We need hybrid retrieval + reranking + (ideally) query rewriting. Not optional.
4. **Extraction ≠ storage.** Quote: "Raw-message-in-vector-DB-out is not extraction." `/users/{user_id}/memories` must return structured typed memories with provenance, not message chunks. **This endpoint is inspected by humans during review.**
5. **Fact evolution must work.** Old facts marked superseded (NOT deleted), new active, history preserved. Inspectable supersession chain via `supersedes` field.
6. **Synchronous correctness.** After `POST /turns` returns 201, data is queryable via `/recall` and `/users/{user_id}/memories` immediately. No eventual consistency. No async queues.
7. **Originality rule.** Don't clone mem0 / honcho / Zep / hindsight. We must defend resemblance line-by-line in the follow-up interview.
8. **Cross-session trap in their smoke test:** they ingest with `session_id="smoke-1"` and recall with `session_id="smoke-2"` for the same `user_id`. If `/recall` filters strictly by `session_id`, we fail their smoke test. **Stable user facts MUST cross sessions for the same `user_id`; episodic memories scoped to session.** This decision is documented in README §5 "Cross-session scoping".

---

## The HTTP contract — exact shapes (do not deviate)

Default port: **8080**. Optional auth: `Authorization: Bearer ${MEMORY_AUTH_TOKEN}` (ignored if env var not set).

| Method | Path | Returns | Notes |
|---|---|---|---|
| `GET` | `/health` | 200 | liveness/readiness; checks DB |
| `POST` | `/turns` | 201 `{"id":"..."}` | persist + extract synchronously, 60s timeout |
| `POST` | `/recall` | 200 `{"context":"...","citations":[...]}` | **primary scored endpoint** |
| `POST` | `/search` | 200 `{"results":[...]}` | structured results, different from recall |
| `GET` | `/users/{user_id}/memories` | 200 `{"memories":[...]}` | structured, typed, with supersession |
| `DELETE` | `/sessions/{session_id}` | 204 | cleanup between eval scenarios |
| `DELETE` | `/users/{user_id}` | 204 | cleanup between eval scenarios |

**Cold-session rule:** `/recall` returns `200 {"context":"","citations":[]}` for sessions with no data. NEVER an error.

**Robustness:** malformed JSON → 400, missing fields → 422 (pydantic), oversize > 1MB → 413, unauthorized (if token set) → 401. Service must NOT crash on any input.

**`/recall` response shape detail:**
```json
{
  "context": "## Known facts about this user\n- Works at Notion as a PM (...)\n\n## Relevant from recent conversations\n- [2025-03-10] ...",
  "citations": [
    {"turn_id": "...", "score": 0.87, "snippet": "I work at Notion now"}
  ]
}
```

The brief shows the exact format expected for `context`. We mirror it: `## Known facts about this user` block first (stable user facts), then `## Relevant from recent conversations` block (episodic, with dates).

---

## Stack (locked in)

Optimizing for: extraction quality, fast iteration, single-container simplicity, defensible in interview.

- **Language:** Python 3.12
- **Framework:** FastAPI + uvicorn
- **DB:** PostgreSQL 16 + pgvector + native tsvector (BM25-like via `ts_rank_cd`)
- **Embeddings:** OpenAI `text-embedding-3-small` (1536 dim, $0.02/1M, fast)
- **Extraction LLM:** Anthropic `claude-haiku-4-5` ($1/$5, near-frontier reasoning, strong at implicit facts)
- **Reranking LLM:** Anthropic `claude-haiku-4-5` (same model — keep deps minimal; revisit if quality flat)
- **Validation:** pydantic v2
- **Logging:** loguru with request_id middleware
- **Tokenizer (for budget):** tiktoken (`cl100k_base`)
- **Container:** single Dockerfile + docker-compose.yml with named volume `memory_pgdata`

**Why this stack, defensibly:**
- One DB doing everything (vector + lexical + relational) keeps the architecture inspectable. No Qdrant + Redis + Postgres juggle.
- pgvector + tsvector in one query gets us hybrid retrieval cheap.
- OpenAI embeddings are best-in-class for cost/quality; Anthropic doesn't ship embeddings.
- Haiku 4.5 for extraction because the brief specifically values catching implicit facts ("walking Biscuit" → has_pet=Biscuit) — a place where smaller models like gpt-4o-mini fail more often.
- Both providers behind a thin `LLMProvider` abstraction so the eval can run with whichever key Higgsfield has handy.

---

## Architecture (target shape)

```
┌──────────────────────────────────────────────────────────────┐
│ FastAPI app (port 8080)                                      │
│                                                              │
│  /turns ──> Ingest pipeline                                  │
│              ├─ persist raw turn (turns table)               │
│              ├─ extract memories (Haiku 4.5, structured)     │
│              ├─ embed (OpenAI 3-small)                       │
│              ├─ supersession check (semantic + topic match)  │
│              └─ insert into memories table                   │
│                                                              │
│  /recall ──> Recall pipeline                                 │
│              ├─ query rewriting (Haiku, optional v3)         │
│              ├─ hybrid retrieval (pgvector + tsvector)       │
│              ├─ RRF fusion                                   │
│              ├─ rerank top-K (Haiku, llm-as-judge)           │
│              ├─ context assembly (priority + token budget)   │
│              └─ format markdown context + citations          │
│                                                              │
│  /search ──> structured retrieval, no formatting             │
│  /users/{id}/memories ──> active+history, sorted by type     │
│  DELETE endpoints ──> cascade cleanup                        │
└──────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────┐
│ Postgres 16 + pgvector                                       │
│  - turns(id, session_id, user_id, messages_json, ts, meta)   │
│  - memories(id, user_id, type, subject, predicate, value,    │
│             confidence, embedding vector(1536), tsv tsvector,│
│             source_turn_id, scope, supersedes, active,       │
│             created_at, updated_at)                          │
│  - indexes: ivfflat on embedding, gin on tsv,                │
│             btree(user_id, active), btree(session_id)        │
└──────────────────────────────────────────────────────────────┘
```

---

## Data model (memories table) — the heart of extraction

Every memory is a structured row. Never a raw chunk.

```sql
CREATE TABLE memories (
    id           UUID PRIMARY KEY,
    user_id      TEXT NOT NULL,
    session_id   TEXT NOT NULL,        -- origin session
    scope        TEXT NOT NULL,        -- 'user' (cross-session) | 'session' (episodic)
    type         TEXT NOT NULL,        -- fact | preference | opinion | event | correction
    subject      TEXT NOT NULL,        -- 'user' | other entity
    predicate    TEXT NOT NULL,        -- works_at, lives_in, has_pet, likes, allergic_to, ...
    value        TEXT NOT NULL,        -- 'Notion', 'Berlin', 'Biscuit'
    confidence   REAL NOT NULL,        -- 0.0..1.0 from extractor
    evidence     TEXT NOT NULL,        -- exact quote span from source turn
    embedding    vector(1536),         -- of "predicate: value (evidence)"
    tsv          tsvector,             -- on value + evidence
    source_turn  UUID NOT NULL REFERENCES turns(id),
    supersedes   UUID REFERENCES memories(id),
    active       BOOLEAN NOT NULL DEFAULT true,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON memories USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX ON memories USING gin (tsv);
CREATE INDEX ON memories (user_id, active);
CREATE INDEX ON memories (session_id);
```

**Why these fields:**
- `subject` + `predicate` + `value`: triple form makes contradictions cheap to find.
- `scope`: solves the cross-session smoke-test trap. `'user'` scope facts (employment, location, family, allergies, preferences) are returned across sessions. `'session'` scope facts (debugging this specific React bug) stay scoped.
- `confidence`: never overwrite high-confidence with low-confidence on supersession.
- `evidence`: required for citations + audit. Reviewers can verify any extracted fact.
- `supersedes`: linked-list of fact history. Walkable from `/users/{user_id}/memories`.

---

## Extraction pipeline (the "extraction ≠ storage" defense)

On every `POST /turns`:

1. Persist the raw turn (always — needed for citations and "recent conversations" block in `/recall`).
2. Single `claude-haiku-4-5` call with `tool_use` forced, schema enforced. Prompt asks for an array of memories with the schema above.
3. The prompt must explicitly handle:
   - **Implicit facts:** "walking Biscuit this morning" → `has_pet=Biscuit, type=fact`
   - **Corrections:** "actually I meant Notion not Stripe" → mark old extraction superseded by new
   - **Opinions vs facts:** "I love TypeScript" → `type=opinion, predicate=likes, value=TypeScript`
   - **Temporality:** past employment → `type=event` not `type=fact`
   - **Scope hint:** model decides `'user'` (durable) vs `'session'` (episodic)
4. For each extracted memory:
   - Embed `f"{predicate}: {value}"` via OpenAI.
   - Run supersession check (see below).
   - Insert.
5. Return `201 {"id": turn_id}`.

**Supersession check (the hard part most candidates miss):**

For each new memory, find candidates: same `user_id`, same `subject`, `active=true`, AND either:
- exact `predicate` match, OR
- semantic predicate similarity > 0.85 (because "works_at" and "started_job_at" are the same topic)

If candidate found:
- LLM arbiter (one Haiku call) decides: "is the new fact a contradiction/update of the old one?" Returns `{action: "supersede" | "coexist" | "merge", reason: "..."}`.
- On `supersede`: old row `active=false`, new row `supersedes=old.id, active=true`.
- On `coexist`: both active (e.g., "has_pet=Biscuit" and "has_pet=Whiskers" — user has two pets).
- On `merge`: keep old, update confidence/evidence (skip insertion of duplicate).

**This is where most candidates lose points.** Naive `(user_id, predicate)` exact match treats "started new job at Notion" as different from "works_at Stripe". The LLM arbiter step is what makes fact-evolution actually work.

---

## Recall pipeline (the "vanilla cosine won't score" defense)

On `POST /recall`:

1. **Cold-session guard:** if no memories exist for user_id, return empty immediately.
2. **Query rewriting** (v3+): one Haiku call expands query into 1-3 variants, including decomposition for multi-hop. "Where does the user with the dog named Biscuit live?" → `["pet name Biscuit", "user residence city"]`.
3. **Hybrid retrieval per variant:**
   - Dense: pgvector cosine, top-30
   - Lexical: `ts_rank_cd` on tsv, top-30
   - Both filtered by `user_id` and `(scope='user' OR session_id=request.session_id)` — this is the cross-session fix.
4. **RRF fusion** across all variants and both retrieval modes: `score = Σ 1/(60 + rank_i)`.
5. **Rerank top-20 → top-K** via Haiku LLM-as-judge, single call, batched scoring.
6. **Context assembly under token budget** (`max_tokens`):
   - Priority 1: stable `'user'` scope facts, active, confidence > 0.5, sorted by relevance to query.
   - Priority 2: query-relevant memories from rerank.
   - Priority 3: recent turns of this session (1-2 most recent if any budget left).
   - Token-counting via tiktoken; cut memories before adding any partially.
7. Format as markdown blocks matching the brief's example exactly.
8. Return `context` + `citations` (one per memory included).

---

## What we explicitly do NOT do (anti-patterns)

- ❌ Async queues for ingestion (breaks synchronous correctness rule)
- ❌ Vector-only retrieval (brief explicitly says won't score)
- ❌ Hard delete on supersession (must preserve history)
- ❌ Strict session_id filtering in recall (breaks their smoke test)
- ❌ Storing raw message chunks as "memories" (red flag per brief)
- ❌ Microservices (out of scope per §12)
- ❌ Cloning mem0/Zep API shapes (originality rule)
- ❌ Using gpt-4o or sonnet-4-6 for extraction (overkill, slow, expensive)
- ❌ Adding Qdrant or Redis (single Postgres is sufficient and defensible)
- ❌ Writing CHANGELOG retroactively at the end (defeats the point)

---

## How CHANGELOG works

Every version bump = one entry. Entry template (steal the brief's own format):

```markdown
## v{N} — {short title}

**What changed:** one or two sentences.

**Why:** what specifically in the fixture told you to change. Reference probe IDs.

**Result:** before/after numbers from `tests/eval.py`. Recall@5, supersession correctness, multi-hop. Latency if relevant.

**Next:** the next thing the eval told you is broken.
```

Target: 5 entries minimum. v0 (skeleton + fixture), v1 (extraction), v2 (hybrid retrieval), v3 (query rewrite + rerank), v4 (context assembly + polish). Each entry must reference real numbers from `tests/eval.py`.

---

## Self-eval fixture (build this in v0, never skip)

`fixtures/scenarios.json` — 4-5 scripted conversations covering every category from §9 of the brief:

1. **Contradiction across sessions** — "I work at Stripe" (s1) → "I just joined Notion" (s3). Probes: "Where does the user work?" must return Notion. `/users/{user_id}/memories` must show supersession chain.
2. **Implicit facts** — "Walking Biscuit this morning before my standup at Notion." Probes: "Does the user have a pet?", "What's their pet's name?", "Where do they work?"
3. **Multi-hop** — Set up across 3 turns: pet name in turn 1, city in turn 2. Probe: "What city does the user with the dog named Biscuit live in?"
4. **Noise resistance** — Conversations about React debugging only. Probes: "What kind of car does the user drive?" → must return empty context, not hallucinate.
5. **In-turn correction** — "I work at Stripe — sorry, I meant Notion." Probes: "Where does user work?" must return Notion only.

`tests/eval.py` ingests fixtures, runs probes, prints:
- Recall@k (fraction of expected facts in returned context)
- Supersession correctness (is the chain right?)
- Multi-hop hit rate
- Noise rejection rate (no hallucination on irrelevant queries)
- p50/p95 latency for `/turns` and `/recall`

This is our iteration loop. Don't move to v1 without v0 producing real numbers.

---

## Required tests (per §7 of the brief)

In `tests/`:
- `test_contract.py` — every endpoint, every shape, every status code (incl. 422 on bad input, 401 on bad auth, 204 on delete).
- `test_persistence.py` — write turns, simulate restart by closing/reopening pool, recall succeeds.
- `test_concurrency.py` — `asyncio.gather` 20 simultaneous `/turns` across 2 users; assert no cross-user bleeding via `/users/{id}/memories`.
- `test_robustness.py` — malformed JSON, missing fields, oversized payload, unicode mixed scripts, empty messages array, very long single message.
- `test_recall_quality.py` — runs the fixture, asserts recall@5 above a threshold (set after v1 baseline).
- `test_smoke_higgsfield.py` — exact replication of their smoke test from §7, including the cross-session trap (smoke-1 → smoke-2).

---

## Submission checklist (run before pushing)

- [ ] `docker compose down -v && docker compose up -d` boots clean from nothing
- [ ] `curl http://localhost:8080/health` returns 200 within 30s
- [ ] Higgsfield smoke test passes verbatim (curl commands from §7)
- [ ] `/users/user-1/memories` returns structured memories, NOT raw text
- [ ] All 7 endpoints return correct shapes and status codes
- [ ] CHANGELOG has ≥4 entries with real numbers
- [ ] README ≤2000 words, has architecture diagram, all 8 required sections (§6)
- [ ] `.env.example` lists `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `MEMORY_AUTH_TOKEN` (optional), `DATABASE_URL`
- [ ] No hardcoded API keys anywhere; grep for `sk-` and `sk-ant-`
- [ ] `docker compose up` does NOT require manual `pip install` or `npm` steps
- [ ] Volume `memory_pgdata` defined; data survives `docker compose down` (without `-v`)
- [ ] `tests/eval.py` runs and prints metrics
- [ ] All `pytest tests/` green
- [ ] `git log --oneline` reads as a story, not "wip" / "fix"

---

## AI Agent Development Workflow

This project uses a structured 5-phase workflow. Every task follows this sequence. **No phase may be skipped.**

| Command | When | Modifies code? |
|---------|------|----------------|
| `/discovery` | Start of every session | No |
| `/audit-plan` | Before any implementation | No |
| `execute` / `OK` / `go` | After plan approval | Yes |
| `/audit-code` | After implementation | No |
| `/commit` | After audit passes | Commit only |

### Phase 1: /discovery — Understand before acting

Run at the start of every session. NO file modifications.

Steps:
1. Re-read this CLAUDE.md + ITERATION_PLAN.md
2. Run `git status`, `git log -10 --oneline`, check current branch
3. Check container state: `docker compose ps`, `curl -s http://localhost:8080/health`
4. If service is up, run `docker compose exec app python tests/eval.py` for current metrics
5. Output a structured summary:

```
[memory-service] — Discovery
Version: [current from Current State section]
Stack: Python 3.12, FastAPI, Postgres 16 + pgvector, Haiku 4.5, OpenAI embeddings
Containers: [running / stopped / not built]
Recall@5: [current number or "not measured"]
Working endpoints: [list]
Known issues: [from Current State]
Next task: [from ITERATION_PLAN.md]
```

### Phase 2: /audit-plan — Validate before writing code

Run before any implementation. Input: a task from ITERATION_PLAN.md or a specific request. NO code changes.

Steps:
1. Review the task against current codebase state and the HTTP contract
2. Identify blockers, missing info, wrong assumptions
3. Check against project constraints (synchronous correctness, originality, cross-session scoping)
4. Output a 6-section audit:

```
Executive Summary (max 5 bullets)
Critical Issues (must-fix before coding)
  — What's wrong + where + recommended fix
Risks / Edge Cases
  — Cross-session scoping? Supersession correctness? LLM call failures?
Completeness Check
  — Missing: tests? CHANGELOG entry? eval fixture coverage? env vars?
Step-by-Step Plan with Checkpoints
  — Each step: goal + verify command + expected outcome
  — Every step that changes retrieval/extraction: re-run eval.py and report delta
Rollback Strategy
  — How to undo if something breaks (usually: git revert + docker compose down -v)
```

Rules:
- Be strict and evidence-based — if tests weren't run, say "NOT RUN"
- Every critical issue must have a recommended fix
- Plan is **not approved** until the operator says "execute" / "OK" / "go"

### Phase 3: Execute — Implement step by step

Triggered only by explicit operator approval.

Steps:
1. Follow the approved plan step by step
2. After each step:
   - Run verification: `docker compose exec app pytest -x tests/` at minimum
   - If retrieval/extraction changed: `docker compose exec app python tests/eval.py` and report the delta
   - Summarize: what changed, which files, what was verified
3. If something unexpected comes up — **stop and report**, don't improvise

Rules:
- One logical change at a time — don't batch unrelated changes
- Run tests/checks after each step, not just at the end
- If a step fails, diagnose before moving on
- Do NOT add features, refactor, or "improve" beyond the plan
- Do NOT skip verification steps
- Update CHANGELOG.md after every meaningful behavior change (don't batch)

### Phase 4: /audit-code — Review changes against the plan

Run after execution is complete. NO code changes.

Steps:
1. Compare actual changes (`git diff`) to the approved plan
2. Flag: missing items, extra/unplanned changes, security concerns
3. Check test coverage for changed code
4. Verify eval metrics match expectations from the plan
5. Output:

```
Implemented vs Planned: [checklist]
Missing Items: [what was planned but not done]
Extra Changes: [what was done but not planned]
Security Concerns: [hardcoded keys? raw chunks stored? secrets in code?]
Test Coverage: [which test files cover the changes]
Eval Metrics: [current recall@5, supersession correctness, etc.]
CHANGELOG Updated: [yes/no — required for any behavior change]
Verdict: APPROVED / NEEDS FIX [with specific items]
```

Rules:
- Compare to the plan, not just "does it look reasonable"
- Every unplanned change needs justification
- "APPROVED" means ready to commit, not ready to deploy

### Phase 5: /commit — Create a clean commit

Run after /audit-code passes. Uses the `/grizzz-commit` skill.

Rules:
- Stage only the relevant files — never `git add .`
- Conventional Commit format: `type(scope): description`
- Body: brief explanation of why, not what
- Footer: link to issue if applicable
- Never skip git hooks (`--no-verify`)
- Never amend previous commits unless explicitly asked
- Never include `.env` or credentials
- **Do NOT push** — push is a separate explicit operator decision
- `git log --oneline` must read as a story, not "wip" / "fix"

---

## Hard Rules (apply across all phases)

1. **Never bypass the eval loop.** If you change retrieval logic, re-run `tests/eval.py` and report the delta.
2. **Never store raw chunks as memories.** Every memory is a typed structured row with `predicate`, `value`, `evidence`.
3. **Never delete on supersession.** Set `active=false` and link via `supersedes`.
4. **Never `print()` for app logging.** Use `loguru.logger` with `extra={"request_id": ...}`.
5. **Never commit secrets.** `.env` is gitignored; only `.env.example` is committed.
6. **Don't add a dependency without one line in CHANGELOG.md justifying it.** Originality / defensibility discipline.
7. **Don't escalate to gpt-4o or sonnet-4-6 unless v3+ shows Haiku is the bottleneck.** Cheap models first. Document any escalation.
8. **When in doubt, re-read this file and ITERATION_PLAN.md.** Don't drift.

---

## Current State

> Update this section every session. Keep it short — what's done, what's next, what's broken.

**Version:** v4 (complete)
**Last commit:** feat(recall): query rewriting, LLM reranking, context assembly
**Recall@5 on fixture:** 1.00 (all categories)
**Working endpoints:** all 7 — health, turns, recall, search, users/memories, delete session, delete user
**Known issues:** recall p95 ~4s (3 Haiku calls per recall — acceptable, under 60s)
**Next task:** Final submission — run checklist, push

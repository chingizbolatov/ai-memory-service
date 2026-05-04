# ITERATION_PLAN.md — How to ship this in 2 days

This is the playbook. Five versions, each with a clear deliverable, a clear exit criterion, and a CHANGELOG entry. **Do not start vN+1 until vN is committed and `tests/eval.py` shows numbers.**

The whole point of this plan: by the time you submit, your CHANGELOG tells a real story of measured iteration. That is the most important deliverable per the brief.

---

## Mental model

```
v0  skeleton + fixture + eval     →  baseline number (probably bad, that's fine)
v1  real extraction               →  the "extraction ≠ storage" win
v2  hybrid retrieval (RRF)        →  beats vanilla cosine
v3  query rewrite + LLM rerank    →  multi-hop + edge cases
v4  context assembly + polish     →  matches the brief's example output exactly
```

Time budget guideline (2 focused days = ~16 hours):
- v0: 3-4 hours
- v1: 4-5 hours
- v2: 2-3 hours
- v3: 2-3 hours
- v4: 2-3 hours

If you fall behind, **cut v3 features (query rewrite first), not v0 fixture or v1 extraction**. The fixture is your eyes; extraction is the human-review centerpiece.

---

## v0 — Skeleton, contract, fixture, eval loop

**Goal:** by end of v0, you can run `docker compose up -d`, all 7 endpoints respond with correct shapes, you have a fixture, and `python tests/eval.py` prints a baseline recall@5 number (it will be low — the point is to *have* a number).

### Build order

1. **Repo scaffold.** `git init`, create the directory structure from §6 of the brief:
   ```
   memory-service/
   ├── README.md (stub for now)
   ├── CHANGELOG.md (with v0 entry pre-written for later fill-in)
   ├── docker-compose.yml
   ├── Dockerfile
   ├── .env.example
   ├── .gitignore (node_modules, __pycache__, .env, *.pyc)
   ├── pyproject.toml or requirements.txt
   ├── src/
   │   ├── main.py
   │   ├── config.py
   │   ├── db.py
   │   ├── models.py (pydantic schemas matching the contract)
   │   ├── routes/
   │   │   ├── turns.py
   │   │   ├── recall.py
   │   │   ├── search.py
   │   │   ├── users.py
   │   │   └── sessions.py
   │   ├── extraction.py (stub for v0, real in v1)
   │   ├── retrieval.py (stub for v0)
   │   ├── llm/
   │   │   ├── anthropic_client.py
   │   │   └── openai_client.py
   │   └── migrations/
   │       └── 001_init.sql
   ├── tests/
   │   ├── test_contract.py
   │   ├── test_smoke_higgsfield.py
   │   └── eval.py
   └── fixtures/
       └── scenarios.json
   ```

2. **docker-compose.yml.** Two services: `app` (your container) and `db` (postgres:16 with pgvector image — use `pgvector/pgvector:pg16`). Named volume `memory_pgdata` mounted at `/var/lib/postgresql/data`. App depends_on db with healthcheck. Port mapping 8080:8080. `restart: unless-stopped` on app for robustness.

3. **Dockerfile.** Python 3.12-slim base. Copy requirements, install, copy src, expose 8080, run uvicorn with 1 worker (no async-worker complications for the eval).

4. **DB init.** A simple migration runner: on app startup, run `001_init.sql` if tables missing. Schema: `turns`, `memories` (per CLAUDE.md). Enable `CREATE EXTENSION IF NOT EXISTS vector;` and `CREATE EXTENSION IF NOT EXISTS pg_trgm;`.

5. **Pydantic models.** Exactly mirror the brief's request/response shapes. Use `Field(strict=True)` and `extra="ignore"` on requests, `extra="forbid"` is too brittle for the eval's metadata field.

6. **All 7 endpoints, returning real but minimal behavior:**
   - `/health` → checks `SELECT 1` against db, returns 200/503.
   - `/turns` → persists raw turn into `turns` table. **No extraction yet.** Returns `201 {"id": ...}`.
   - `/recall` → cold path: returns empty. If turns exist for user_id, do simple-but-correct: pgvector cosine top-3 (just to have something working), format as markdown. *This baseline will be low recall and that's fine.*
   - `/search` → top-K cosine, structured response.
   - `/users/{user_id}/memories` → returns whatever's in `memories` table (will be empty in v0).
   - `DELETE /sessions/{id}` → cascade on `session_id`.
   - `DELETE /users/{id}` → cascade on `user_id`.

7. **fixtures/scenarios.json.** Define the 4-5 scenarios from CLAUDE.md. Format:
   ```json
   {
     "scenarios": [
       {
         "id": "contradiction-employment",
         "user_id": "fixture-user-1",
         "turns": [
           {
             "session_id": "s1",
             "messages": [
               {"role": "user", "content": "I work at Stripe as a senior engineer."},
               {"role": "assistant", "content": "..."}
             ],
             "timestamp": "2025-01-15T10:00:00Z"
           },
           {
             "session_id": "s3",
             "messages": [
               {"role": "user", "content": "I just joined Notion as a PM. Started Monday."},
               {"role": "assistant", "content": "..."}
             ],
             "timestamp": "2025-03-10T14:00:00Z"
           }
         ],
         "probes": [
           {
             "session_id": "s4",
             "query": "Where does the user work now?",
             "expected_in_context": ["Notion"],
             "expected_not_in_context": ["Stripe"],
             "category": "fact_evolution"
           },
           {
             "type": "memories_inspection",
             "expected_active_predicate_value": {"works_at": "Notion"},
             "expected_supersession_chain_length": 2
           }
         ]
       }
     ]
   }
   ```

8. **tests/eval.py.** Reads fixtures, hits the running service via httpx, computes:
   - `recall@5` per category (substring match: was the expected fact in the returned context?)
   - `supersession_correctness` (call `/users/{user_id}/memories`, check the chain)
   - `multi_hop_hit_rate`
   - `noise_rejection_rate` (irrelevant queries should return empty or non-hallucinated context)
   - p50/p95 latency

   Print as a table. Save JSON dump for diff between versions.

9. **tests/test_smoke_higgsfield.py.** Verbatim replication of their §7 smoke test, including the cross-session trap. **Run this constantly during dev.**

### v0 exit criterion

- [ ] `docker compose up -d` boots clean
- [ ] All 7 endpoints respond with valid shapes (even if recall is dumb)
- [ ] Higgsfield smoke test passes (their three curl commands)
- [ ] `python tests/eval.py` prints a baseline number
- [ ] CHANGELOG.md has v0 entry with that baseline number

### v0 CHANGELOG entry (template)

```markdown
## v0 — Skeleton, contract, baseline

**What changed:** Initial scaffold. FastAPI + Postgres + pgvector. All 7 endpoints
implemented with minimal behavior: /turns persists raw turns, /recall does naive
top-3 cosine over... nothing structured yet, since extraction is stubbed.

**Why:** Need a baseline number before any optimization. Per the brief, "candidates
who build a quality fixture early and run it after every change produce measurably
better submissions."

**Result:**
- recall@5: 0.XX (mostly because there's no structured extraction; recall finds
  whole turns, not facts)
- supersession_correctness: 0.00 (not implemented)
- multi_hop_hit_rate: 0.XX
- noise_rejection_rate: 0.XX (low — naive recall returns top-3 whether relevant or not)
- p95 /turns latency: XXms (no LLM calls yet)
- p95 /recall latency: XXms

**Next:** Real extraction in v1 — without typed memories, supersession is impossible
and /users/{user_id}/memories looks like a red flag to reviewers.
```

---

## v1 — Real extraction with structured outputs

**Goal:** `/users/{user_id}/memories` returns clean typed rows. Implicit facts are caught. Supersession across sessions works.

### Build order

1. **Anthropic client wrapper.** `src/llm/anthropic_client.py` with one function `extract_memories(turn) -> list[ExtractedMemory]` using `claude-haiku-4-5` and `tool_use` for guaranteed structured output.

2. **The extraction prompt.** This is the highest-leverage piece of code in the project. Draft below — iterate on it against your fixture.

   ```python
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
                               "enum": ["fact", "preference", "opinion", "event", "correction"]
                           },
                           "subject": {
                               "type": "string",
                               "description": "Usually 'user'. Other entities allowed if relevant (e.g., 'user_spouse', 'user_company')."
                           },
                           "predicate": {
                               "type": "string",
                               "description": "snake_case. Examples: works_at, lives_in, has_pet, allergic_to, likes, dislikes, started_job_at, moved_from. Be consistent across turns — prefer existing predicates if the topic recurs."
                           },
                           "value": {"type": "string"},
                           "confidence": {
                               "type": "number",
                               "minimum": 0.0,
                               "maximum": 1.0,
                               "description": "How sure are you. Implicit facts and ambiguous statements get lower confidence. Direct first-person statements get higher confidence."
                           },
                           "evidence": {
                               "type": "string",
                               "description": "Exact quote from the turn supporting this memory. Required for citation."
                           },
                           "scope": {
                               "type": "string",
                               "enum": ["user", "session"],
                               "description": "'user' for durable facts (employment, location, family, allergies, durable preferences). 'session' for context tied to this conversation only (debugging this React bug, planning this trip)."
                           },
                           "is_correction_of_previous": {
                               "type": "boolean",
                               "description": "True if this turn explicitly corrects something stated earlier ('actually I meant X', 'sorry, not Y, I meant X')."
                           }
                       },
                       "required": ["type", "subject", "predicate", "value", "confidence", "evidence", "scope", "is_correction_of_previous"]
                   }
               }
           },
           "required": ["memories"]
       }
   }

   EXTRACTION_SYSTEM = """\
   You extract structured memories from conversation turns for an AI agent's
   long-term memory. You MUST call the record_memories tool exactly once.

   Rules:
   1. Extract ONLY claims grounded in the user's words. Do not infer beyond evidence.
   2. Catch IMPLICIT facts. "Walking Biscuit this morning" implies has_pet=Biscuit.
      "My standup at Notion" implies works_at=Notion.
   3. CORRECTIONS within a turn: if the user says "I work at Stripe — sorry, Notion",
      emit ONE memory works_at=Notion with is_correction_of_previous=true.
   4. Use 'session' scope for context that's only meaningful in this conversation
      (debugging context, immediate plans). Use 'user' scope for durable facts
      (employment, residence, allergies, durable preferences, family).
   5. Use the SAME predicate for the same topic across turns. Prefer 'works_at' over
      inventing 'employed_by' if 'works_at' fits. Predicates I commonly expect:
      works_at, lives_in, lived_in_previously, has_pet, has_child, has_spouse,
      allergic_to, likes, dislikes, prefers, speaks_language, born_in, studied_at.
   6. If nothing memorable in the turn, return memories: [].
   7. Multi-message turns: extract from all messages, but treat user statements as
      higher-confidence than assistant restatements.

   Return only the tool call. No prose.
   """
   ```

3. **Wire extraction into `/turns`.** After persisting the raw turn:
   - Call `extract_memories(turn)`.
   - For each memory, embed `f"{predicate}: {value}"` via OpenAI.
   - Run supersession check (next step).
   - Insert into `memories`.

4. **Supersession check.** Two-stage:
   - **Stage 1 (cheap):** SQL query for candidates: same `user_id`, same `subject`, `active=true`, `scope='user'`, AND (exact predicate match OR cosine sim of predicate-embedding > 0.85).
   - **Stage 2 (LLM arbiter, only if candidate found):** one Haiku call with both old and new memory, asks `{action: "supersede" | "coexist" | "merge", reason: "..."}`. Apply.

   Arbiter prompt:
   ```
   You decide how a new memory relates to an existing one. Both are about the same user.

   EXISTING: {predicate}={value}, evidence="{evidence}", recorded {timestamp}
   NEW:      {predicate}={value}, evidence="{evidence}", recorded {timestamp}

   Choose:
   - "supersede": the new memory replaces the old one (employment changed, address changed, opinion reversed).
   - "coexist": both are simultaneously true (user has two pets; lived in NYC then Berlin where past is preserved as event).
   - "merge": the new memory is the same fact restated; keep the old one, no insertion needed.

   Return JSON: {"action": "...", "reason": "one short sentence"}.
   ```

5. **Update `/recall` to use memories table** instead of raw turns. Just dense-only for now. v2 adds hybrid.

6. **Update `/users/{user_id}/memories`** to return real structured rows, sorted by `(active DESC, type, predicate, created_at DESC)`. Include `supersedes` so the chain is walkable.

7. **Re-run `tests/eval.py`.** Number should jump significantly on `fact_evolution` and `extraction_quality` categories.

### v1 exit criterion

- [ ] `/users/fixture-user-1/memories` returns ≥4 structured rows after fixture ingest, all with `predicate`, `value`, `evidence`, `confidence`
- [ ] After ingesting both Stripe and Notion turns, the Stripe row has `active=false` and `supersedes` chain visible from the Notion row
- [ ] Implicit-fact probe ("Does user have a pet?" after only "walking Biscuit") returns Biscuit
- [ ] In-turn correction probe returns Notion only, not Stripe
- [ ] `eval.py` shows recall@5 noticeably up from v0 baseline

### v1 CHANGELOG entry

Real numbers from your eval. State the delta vs v0 and what specific probes improved.

---

## v2 — Hybrid retrieval with RRF

**Goal:** Lexical-heavy queries ("what's their dog's name?") beat semantic-only retrieval. Token-match cases fixed without losing semantic cases.

### Build order

1. **Add `tsv` column population.** On insert into `memories`: `tsv = to_tsvector('english', value || ' ' || evidence)`.

2. **Lexical retrieval.** Add a function that runs:
   ```sql
   SELECT id, ts_rank_cd(tsv, plainto_tsquery('english', $1)) AS score
   FROM memories
   WHERE user_id = $2 AND active = true
     AND (scope = 'user' OR session_id = $3)
     AND tsv @@ plainto_tsquery('english', $1)
   ORDER BY score DESC
   LIMIT 30;
   ```

3. **RRF fusion.** Combine dense top-30 and lexical top-30:
   ```python
   def rrf(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
       scores = defaultdict(float)
       for ranking in rankings:
           for rank, doc_id in enumerate(ranking, start=1):
               scores[doc_id] += 1.0 / (k + rank)
       return scores
   ```

4. **Use top-K from RRF in `/recall` and `/search`.** No reranking yet (that's v3).

5. **Re-run eval.** Watch the keyword-dependent probes specifically — pet names, place names, proper nouns.

### v2 exit criterion

- [ ] Probes targeting exact tokens (names, places) hit reliably
- [ ] Semantic probes (paraphrased queries) still hit
- [ ] eval.py recall@5 up vs v1
- [ ] CHANGELOG entry with concrete numbers and which probes improved

---

## v3 — Query rewriting + LLM reranking

**Goal:** Multi-hop queries work. Context-poor short queries get expanded. Top-K is high-quality, not just high-recall.

### Build order

1. **Query rewriter.** One Haiku call per `/recall`:
   ```
   You expand a user query into 1-3 retrieval queries to find relevant memories.
   - If the query is multi-hop ("user with the dog named Biscuit lives where?"),
     decompose: ["pet name Biscuit", "user residence city"].
   - If the query is short or context-poor, add 1 paraphrase.
   - If the query is already specific and concrete, return it unchanged.

   Return JSON: {"queries": ["...", "..."]}. Maximum 3 queries.
   ```

2. **Run hybrid retrieval per variant.** Pool all results, deduplicate by memory_id, RRF across all variants × both retrieval modes.

3. **LLM rerank top-20 → top-K.** One Haiku call:
   ```
   Score how relevant each memory is to the query, 0-10.

   Query: {query}

   Memories:
   1. {predicate}: {value} (evidence: "{evidence}")
   2. ...

   Return JSON: {"scores": [{"id": "...", "score": ..., "reason": "..."}, ...]}
   ```

   Sort by score, take top K (K = 5-8 depending on token budget).

4. **Cache the rewriter.** Same query within same session — reuse. Saves latency and tokens.

5. **Watch latency.** `/recall` is now doing 2 LLM calls + 2 retrievals. Should still be < 3s p95. If not, drop reranker scope to top-10.

### v3 exit criterion

- [ ] Multi-hop probe ("city of user with dog Biscuit") works
- [ ] Noise rejection rate up — irrelevant queries score zero in reranker, returned empty
- [ ] eval.py recall@5 up vs v2
- [ ] p95 `/recall` latency documented in CHANGELOG

---

## v4 — Context assembly + polish

**Goal:** `/recall` output looks exactly like the brief's example. Token budget respected. README and CHANGELOG ready for review.

### Build order

1. **Context assembly with explicit priority logic.**
   ```python
   def assemble_context(user_id, session_id, query, ranked_memories, max_tokens):
       budget = max_tokens
       known_facts = []  # Priority 1
       relevant_memories = []  # Priority 2
       recent_turns = []  # Priority 3

       # Priority 1: stable user facts
       stable = [m for m in fetch_active_user_facts(user_id)
                 if m.confidence > 0.5]
       stable_relevant = rerank_against_query(stable, query)[:6]
       for m in stable_relevant:
           cost = count_tokens(format_fact(m))
           if cost <= budget:
               known_facts.append(m)
               budget -= cost
           else:
               break

       # Priority 2: query-relevant from ranked retrieval
       for m in ranked_memories:
           if m.id in {f.id for f in known_facts}:
               continue
           cost = count_tokens(format_fact(m))
           if cost <= budget:
               relevant_memories.append(m)
               budget -= cost

       # Priority 3: recent turns of this session, only if budget left
       if budget > 200:
           for turn in fetch_recent_turns(session_id, limit=2):
               cost = count_tokens(format_turn(turn))
               if cost <= budget:
                   recent_turns.append(turn)
                   budget -= cost

       return format_markdown(known_facts, relevant_memories, recent_turns)
   ```

2. **Format exactly like the brief's example:**
   ```
   ## Known facts about this user
   - Works at Notion as a PM (updated 2025-03-15; previously at Stripe as engineer)
   - Vegetarian, allergic to shellfish
   - Has a dog named Biscuit
   - Prefers concise, direct answers

   ## Relevant from recent conversations
   - [2025-03-10] User was debugging React performance issue
   - [2025-03-14] User mentioned preparing for FAANG system design interview
   ```

   Note that "previously at Stripe as engineer" is a thing — when a fact has supersession history, surface it inline. This is the kind of detail reviewers notice.

3. **Robustness sweep.**
   - Wrap every endpoint in try/except → returns 4xx/5xx, never crashes.
   - Pydantic validates 422 on bad bodies.
   - Add a max body size middleware → 413 on oversize.
   - Test unicode: emoji, RTL text, mixed scripts.
   - Test empty messages array → still 201, just no extraction.
   - Test `metadata: null` and `metadata: {}` and missing `metadata` → all OK.

4. **Logging polish.** Every request gets a `request_id`. Log structured: method, path, request_id, user_id, duration_ms, status.

5. **README final pass.** Hit all 8 required sections from §6 of the brief. Architecture diagram (Mermaid). Specific tradeoffs called out. Failure modes documented.

6. **CHANGELOG final pass.** Five entries minimum. Real numbers throughout.

### v4 exit criterion

- [ ] Higgsfield smoke test passes verbatim
- [ ] All categories in eval.py at strong levels (define after v3 baseline)
- [ ] README reads in 5 minutes and a stranger can defend the design from it
- [ ] CHANGELOG tells a real story
- [ ] Submission checklist (CLAUDE.md) is fully checked

---

## Common pitfalls (don't fall into these)

1. **Spending v0 polishing.** v0 is a baseline. Ugly is fine. Numbers are not.
2. **Skipping the fixture to "save time".** Without the fixture you have no idea if changes help or hurt. You'll write a CHANGELOG full of vibes, which they explicitly call out as the failure mode.
3. **Letting the extraction prompt grow without testing.** Every change to the extraction prompt is a new git commit and new eval run. Treat the prompt like code.
4. **Optimizing latency in v1-v2.** Don't. Hit quality first. Optimize only if eval shows you're missing the 60s timeout.
5. **Adding a new retrieval mode without measuring.** Hybrid added — measured. RRF added — measured. Reranker added — measured. Each one needs a CHANGELOG entry with numbers.
6. **Forgetting the cross-session trap.** The smoke test ingests in `smoke-1` and recalls in `smoke-2`. Run their smoke test continuously.
7. **Async ingestion to "speed up" /turns.** Read the brief. They give you 60 seconds and explicitly say "don't waste time on async orchestration."
8. **Cloning mem0's API.** Read mem0 for ideas, but write your own contract internally. The originality rule will get checked in interview.
9. **Burying the supersession chain.** `/users/{user_id}/memories` should make supersession obvious. Group by predicate or sort active-first; show `supersedes` link clearly.
10. **A README that's a wall of text.** Diagram + 8 short sections. Each section answerable in 1-3 paragraphs. They specifically asked for 5-minute readability.

---

## When you're stuck

- **Recall is low and you don't know why.** Print the top-20 retrieved memories for a failing probe. Look at the actual rows. Is the right memory there but ranked low (rerank problem) or missing entirely (extraction or retrieval problem)?
- **Extraction is missing implicit facts.** Add 2-3 explicit examples to the system prompt. "If user says X, extract Y." Watch for false positives — too many examples can make extraction over-eager.
- **Supersession not triggering.** Print the candidate-finding SQL. Are you finding the old row at all? Is the predicate matching either exactly or via embedding?
- **Latency too high.** What's slow? Run `EXPLAIN ANALYZE` on the retrieval queries. Probably IVFFlat needs `lists` tuning, or you forgot a filter index.
- **Eval numbers are noisy run to run.** Set `temperature=0` on every Haiku call. Cache embeddings. Make sure you're truncating decimals consistently.

---

## When to stop

When you've hit v4 exit criteria and the CHANGELOG tells a coherent story, **stop**. Don't keep tuning. The marginal hours are better spent re-reading the brief one more time and double-checking the submission checklist.

The brief explicitly says they prefer thoughtful iteration over a higher final score. Your job is to ship a believable, defensible memory service with a real story behind it. Not a benchmark winner.

Good luck.

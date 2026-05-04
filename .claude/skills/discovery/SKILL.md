---
description: Repo discovery and session warm-up. Run at the start of every session to orient before acting.
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Bash
---

# /discovery — Understand before acting

Run this at the start of every session. **NO file modifications.**

## Steps

1. Re-read CLAUDE.md (especially "Current State" section) and ITERATION_PLAN.md
2. Check git state and container state:

!`git status 2>/dev/null || echo "not a git repo"`

!`git log -10 --oneline 2>/dev/null || echo "no commits yet"`

!`docker compose ps 2>/dev/null || echo "containers not running"`

3. If the service is up, check health and run the eval:
   - `curl -s http://localhost:8080/health`
   - `docker compose exec app python tests/eval.py` (if eval.py exists)
4. Check for open issues/PRs if `gh` is available: `gh issue list --limit 5`

## Output format

Produce exactly this structure:

```
[memory-service] -- Discovery
Version: [from Current State in CLAUDE.md]
Stack: Python 3.12, FastAPI, Postgres 16 + pgvector, Haiku 4.5, OpenAI embeddings
Containers: [running / stopped / not built]
Health: [200 / unreachable / not checked]
Recall@5: [current number or "not measured"]
Working endpoints: [list or "none yet"]
Known issues: [from Current State]
Next task: [from ITERATION_PLAN.md for current version]
```

## Rules

- NO file modifications during discovery
- NO assumptions -- read the code first
- Update the "Current State" section of CLAUDE.md only if it is clearly stale

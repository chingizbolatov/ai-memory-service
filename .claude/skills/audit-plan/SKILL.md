---
description: Validate a plan before writing any code. Use before any implementation task to catch problems early.
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Bash
---

# /audit-plan — Validate the plan before writing code

Input: a task from ITERATION_PLAN.md, an issue URL, or a proposed plan. **NO code changes.**

## Steps

1. Review the task requirements against the current codebase state
2. Cross-check against the HTTP contract in CLAUDE.md (exact shapes, status codes)
3. Identify blockers, missing info, wrong assumptions
4. Check against hard constraints: synchronous correctness, originality, cross-session scoping, fact evolution
5. Produce the 6-section audit below

## Output format

```
## Executive Summary (max 5 bullets)

## Critical Issues (must-fix before coding)
- What's wrong + where + recommended fix

## Risks / Edge Cases
- Cross-session scoping? Supersession correctness? LLM call failures? Cold-session?

## Completeness Check
- Missing: tests? CHANGELOG entry? eval fixture coverage? env vars? migration?

## Step-by-Step Plan with Checkpoints
1. [Goal] -- verify: [command] -- expected: [outcome]
   (Every step that changes retrieval/extraction MUST include: run eval.py, report delta)

## Rollback Strategy
- How to undo if something breaks
```

## Rules

- NO code changes during audit
- Be strict and evidence-based -- if tests weren't run, say "NOT RUN"
- Every critical issue must have a recommended fix
- Plan is **not approved** until the operator says "execute", "OK", or "go"
- Reference specific files and line numbers when identifying issues

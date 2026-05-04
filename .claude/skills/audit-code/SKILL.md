---
description: Review code changes against the approved plan after implementation is complete.
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Bash
---

# /audit-code — Review changes against the plan

Run after execution is complete. **NO code changes.**

## Steps

1. Get the diff:

!`git diff --stat 2>/dev/null || echo "no git repo or no changes"`

!`git diff --name-only 2>/dev/null`

2. Compare actual changes to the approved plan from Phase 2
3. Flag: missing items, extra/unplanned changes, security concerns
4. Check test coverage for changed code
5. Verify eval metrics if retrieval/extraction changed:
   - `docker compose exec app python tests/eval.py`
6. Check that CHANGELOG.md was updated for any behavior change

## Output format

```
## Implemented vs Planned
- [x] step 1 description
- [x] step 2 description
- [ ] step 3 description (MISSING)

## Missing Items
- [what was planned but not done]

## Extra Changes
- [what was done but not planned -- needs justification]

## Security Concerns
- Hardcoded keys? Raw chunks stored? Secrets in code? grep for sk- and sk-ant-

## Test Coverage
- [which test files cover the changes, what's not tested]

## Eval Metrics
- Recall@5: [number]
- Supersession correctness: [number]
- (other metrics as applicable)

## CHANGELOG Updated
- [yes/no -- REQUIRED for any behavior change]

## Verdict: APPROVED / NEEDS FIX
- [specific items if NEEDS FIX]
```

## Rules

- Compare to the plan, not just "does it look reasonable"
- Every unplanned change needs justification
- "APPROVED" means ready to commit, not ready to deploy
- Run `grep -r 'sk-' src/` and `grep -r 'sk-ant-' src/` to check for leaked keys

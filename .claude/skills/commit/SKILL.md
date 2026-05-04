---
description: Create a clean conventional commit after audit-code passes. Do not push.
disable-model-invocation: true
allowed-tools: Read, Bash
---

# /commit -- Create a clean commit

Run after /audit-code passes with APPROVED verdict.

## Steps

1. Check current state:

!`git status --short 2>/dev/null || echo "not a git repo"`

!`git log -3 --oneline 2>/dev/null || echo "no commits yet"`

2. Stage only the relevant files -- never `git add .` or `git add -A`
3. Write a Conventional Commit message:
   - Format: `type(scope): description`
   - Types: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`
   - Scopes for this project: `extraction`, `recall`, `search`, `api`, `db`, `eval`, `docker`, `config`
   - Body: brief explanation of **why**, not what (the diff shows what)
   - Footer: `Part of vN` referencing the ITERATION_PLAN version, and issue link if applicable
   - Required footer: `Co-Authored-By: Claude <noreply@anthropic.com>`
4. Create the commit
5. Do NOT push

## Rules

- Never skip git hooks (no `--no-verify`)
- Never amend previous commits unless explicitly asked
- Never include `.env` files or credentials
- Never auto-push -- push is a separate explicit operator decision
- `git log --oneline` must read as a story, not "wip" / "fix"
- Use a HEREDOC for the commit message to preserve formatting

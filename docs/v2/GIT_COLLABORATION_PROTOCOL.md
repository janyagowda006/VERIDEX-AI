# VERIDEX V2 — Git collaboration protocol

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

Main frozen at V1 anchor; preparation → integration → intelligence/platform. RC branch from approved CP5 integration only. No automatic push, merge, deployment, force push, reset --hard or clean -fd. Preserve untracked historical reports outside staged set.

## TL publication (only after TL08 review)
```powershell
git fetch origin
git branch --show-current
git rev-parse HEAD
git rev-parse origin/main
git status --short --untracked-files=all
# Confirm v2/preparation, V1 anchor and no unexpected changes.
git add -- backend/app/schemas/authorization.py backend/tests/test_authorization_contracts.py frontend/package.json frontend/package-lock.json docs/v2
# Verify exactly 22 intended paths: 17 Markdown + snapshot + 2 Python + 2 npm manifests.
git diff --cached --name-only
git diff --cached --check
git diff --cached --stat
git diff --cached
# Stop for explicit approval before commit/push.
```
After approval: commit `chore(v2): freeze CP0 contracts, security fixes and handoff`; record SHA. Check local and remote branch names before creation; if existing, stop rather than overwrite. Push preparation with explicit approval, create integration from exact approved SHA, create both track branches from same SHA, verify all three with git rev-parse and push each only with approval. Do not branch from moving main. Never stage .env, databases, old reports, credentials, build artifacts.

## Developer workflow
Fetch, verify origin URL, assigned branch and TL-provided CP0 SHA ancestry (`git merge-base --is-ancestor <CP0_SHA> HEAD`); check exit code. If dirty or wrong branch, stop. Work one phase at a time, review diff and tests, request permission to commit/push, then PR to v2/integration. TL merges after checkpoint review. Synchronize integration changes by reviewed merge, not rewriting shared history. Use `feat(j1): ...` / `fix(a1): ...`. No direct main PR until RC approved. Rollback by reviewed revert; preserve logs and commits.

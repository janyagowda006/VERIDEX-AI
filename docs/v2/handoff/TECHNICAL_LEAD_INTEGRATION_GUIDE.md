# VERIDEX V2 — Technical lead integration guide

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

## TL07–TL12
Final technical validation passed; install final corrected 17 Markdown files after backup, preserving dependency snapshot and historical reports. Review C3/C4 actual local source, core/internal ORM names and reserved campaign names. Do not claim nonexistent tables are accessible. Confirm no accidental shared changes. Final regression already passed: 483 backend (34.53s), 30 frontend, both npm audits zero. No rerun needed unless code/dependencies change. Stage only 22 intended files. Do not blindly npm audit fix. Review exact staged paths and secrets before approval. Follow GIT_COLLABORATION_PROTOCOL for publication; both developer branches must start at identical approved SHA. Send each handoff and prompt plus repository URL and SHA. Require acknowledgement before work.

## Local regression (PowerShell from repo root)
```powershell
$py = "$PWD\backend\.venv\Scripts\python.exe"
Push-Location backend
$env:ENVIRONMENT = 'development'
$env:DATABASE_URL = 'sqlite:///:memory:'
$env:LLM_PROVIDER = 'mock'
$env:LLM_API_KEY = ''
$env:TESTING = '1'
Remove-Item Env:JWT_SECRET -ErrorAction SilentlyContinue
Remove-Item Env:USE_POSTGRES -ErrorAction SilentlyContinue
& $py -m pytest tests -q --tb=short -o faulthandler_timeout=60
Write-Host "Backend exit: $LASTEXITCODE"
Pop-Location
Push-Location frontend
npm ci
npm test
npm run lint
npm run build
npm audit
npm audit --omit=dev
Pop-Location
```
Use isolated test environment; ensure no real credentials/DB access through .env. Capture each exit code immediately. If hang, interrupt after traceback; no disabling Windows security. Expected current counts 483/30, not guarantees. Python 3.14.4 reference snapshot is not a portable lock; validate Python 3.12 Docker separately. Do not add JWT_SECRET to test shell (caused 3 failures). No production mock.

## Integration and release
For each CP1–CP5, collect reports, inspect diffs, approve shared changes, merge reviewed PRs to integration and retest merged SHA. CP2 real C4, CP3 live views, CP4 review/export/benchmark/ops, CP5 production-like PG/Gemini/browser/Docker/CI. Conditional prediction needs data sufficiency and evaluation; RAG needs separate written approval. Main stays frozen until explicit release decision. Use staging DB with backup, forward migrations and rollback plan; verify Render environment, secret strength, origin, health/readiness, exact deployed SHA, live Gemini evidence, two-user isolation and browser export. Never expose keys or run destructive tests on production. RC only after all release gates pass.

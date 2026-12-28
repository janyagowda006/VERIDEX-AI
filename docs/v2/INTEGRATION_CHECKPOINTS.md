# VERIDEX V2 — Integration checkpoints

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

| Gate | Required work | Acceptance evidence |
|---|---|---|
| CP0 | TL00–12 preparation, C3/C4, docs, common commit | 483 backend + 30 frontend baseline, new contracts 36, clean intended staged diff, table classification review, dependency snapshot, approved scope, identical branch start SHA; outstanding production risks recorded |
| CP1 | J1, A1, A4.1–2, A6 | SQL adversarial tests with fixture C4, missing context denied, JWT/RBAC/demo seed negative tests, forward migration plan and auth UI smoke; no release claim |
| CP2 | J2/J3, A4.3/A2/A3 | Real C4 resolver, cross-workspace access denied for all routes/tools, ingestion limits/atomicity, claim verification and bounded regeneration, Gemini request schema tests; actual Gemini smoke required before release |
| CP3 | J4/J5/J8, A5/A7 | independent robustness, anomalies and intent ranking ground truth; live views, workspace switch, review identity and self-review denial |
| CP4 | J9, A8/A9; J6/J7 only if gated | benchmark truth, exports/audit, reassess, rate limits, readiness, error redaction, security advisory disposition |
| CP5 | J10/A10/TL | full regression, PostgreSQL migration and isolation, real Gemini, browser E2E, Docker 3.12, CI/security/performance, release criteria and approved RC |

Each gate: record exact branch/commit, scope, changed files, commands, exit codes, counts, logs, failures and residual risks. TL reviews both track diffs before merging to integration; retest merged commit. Failed gate: stop, fix on owning branch, revert integration merge with reviewed revert if necessary; never reset shared history. CP0 local tests are complete but final corrected docs installation/staging/publication pending. CP1 fixture proof does not establish tenant isolation. No gate bypass by reporting mock success as live success.

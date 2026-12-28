# VERIDEX V2 — Baseline technical audit

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

## Evidence and identity
Source: VERIDEX-Source-adeffd8.zip (git archive anchor), original 17-document archive, and user terminal transcripts dated 2 Dec 2026. Old c8396af audit is historical, not current evidence. Local v2/preparation HEAD equals the V1 anchor; main was fast-forwarded before branching. Two new Python files and docs are untracked; only frontend/package.json and package-lock.json are modified; no staging reported. No remote publication verified.

| Check | Observed result |
|---|---|
| V1 backend | 447 passed, 2 warnings, 29.07s |
| C3/C4 tests | 36 passed, 0.08s |
| Foundation regression | 483 passed, 2 warnings, 34.53s, exit 0 |
| Frontend final post-remediation run | 30 passed; build passed; lint 0 errors / 16 warnings |
| Dependencies | Windows Python 3.14.4, pip check passed; snapshot saved separately |
| Python 3.13 | SQLAlchemy 2.1.9 compiled extension blocked by Windows policy; deferred |
| JWT failures | Earlier 3 failures resolved by removing JWT_SECRET from shell; 11/11 targeted passed |
| Docker | CLI installed; engine unavailable in earlier check |
| npm | Vite 8.3.1 → 8.3.3; source-map-js 1.2.1 → 1.3.0; npm ci, full and production audits passed (0 reported vulnerabilities); 30 tests, lint 0 errors/16 warnings, build 404ms/58 modules |

## Current source reconciliation
| Area | Status and next action |
|---|---|
| Auth | Production JWT startup check and development-only mock headers exist. Preserve; strengthen weak-secret policy and stop production demo seeding (deps.py). |
| Endpoint RBAC | SQL/schema already role-gated; decompose/campaign/verify lack auth dependency in archive. Review conditional header logic and report ownership. A1/A5. |
| Workspace | No workspace/dataset models in V1. C3/C4 now tested but not wired. A2/J1. |
| SQL | Route calls execute_read_only_sql without C4, ignores max_rows. Reinspect AST, function policy, timeout, read-only role and schema qualification. J1. |
| Evidence/Gemini | provider.py builds function declarations without full parameters and schema-only system instruction; verify J2/J3 findings against source before edits. |
| Robustness/analytics | Old audit flags circular scaling, hardcoded campaign registry, benchmark mismatch, missing anomaly/predictive/retrieval; treat as targeted revalidation tasks, not reproduced failures. |
| CORS/connectivity | CORS middleware, schema aliases, login/API base configuration present in release. Runtime browser/CORS not established. A6. |
| UI | Latest lint output exposes prototype evidence, fake hash/time/duration and random IDs in WorkspaceView. Inspect other views, remove live fallbacks. A7. |
| DB | core/db.py uses test SQLite path and production engine pool_pre_ping; no explicit connect timeout. Only 001 migration in archive; compare ORM and migrations, forward repair only. Runtime create_all in seed path. |
| Ops | Dockerfile already uses dynamic PORT and /ready. Preserve /health liveness and /ready readiness distinction. Production DB fail-fast and deployment proof pending. |
| Warnings | Pydantic lowercase any annotation warning; Starlette httpx deprecation. Investigate without blanket upgrades. |

## Contract classification check
ORM tables: customers, products, orders, order_items; internal users, investigations, investigation_turns, investigation_reviews, investigation_audit_logs, audit_logs. The implemented C4 also reserves campaigns and campaign_exposures as core names, but they are not native ORM tables; campaign_impact.py explicitly describes synthetic campaign definitions. Never authorize nonexistent tables. investigation_audit_logs is rejected by the investigation prefix. Local contract and ORM classification reviewed at TL08B; runtime enforcement remains J1/A2. C4 denylist is not exhaustive (e.g. information_schema); resolver and SQL policy must use trusted positive allowlists and reject system schemas. No claim of runtime isolation.

## Outstanding evidence
Production PostgreSQL fresh/upgrade migration, real Gemini, actual browser E2E/CORS, Docker Python 3.12, live Render commit identity and release acceptance remain unverified. Historical 30-point audit is preserved in the original archive; do not treat its stale line numbers or counts as current. CP0 is a development handoff, not release approval.

## Final CP0 evidence and assigned findings
513 passing tests across separate backend/frontend runs; not coverage or production proof. F01 missing SQL authorization (J1); F02 schema metadata exposure (A2 owns schema_introspection; J1 consumes C4); F03 SELECT INTO protection unverified (J1); F04 explicit LIMIT/fetchall resource risk (J1/J10); F05 ingestion naming collisions and replace semantics (A2/A3/A4); F06 actual timeout enforcement unverified (J1/A4); F07 raw DB errors (J1/A3/A9); F08 prototype evidence, fake hashes/times/durations and random IDs (A7/J2); F09 lint warnings (A7/A9); F10 invalid lowercase any annotation (TL assigns after locating source); F11 TestClient deprecation (A10/TL). These are static findings or observed warnings, not reproduced exploits. npm advisories GHSA-68fv-2mgg-jv7q, GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw, GHSA-587h-7wmj-h5pm, GHSA-9jrq-w75r-8gcw, GHSA-rq7h-c2jc-7f22, GHSA-vfpm-58rq-9qcg no longer reported after targeted updates.

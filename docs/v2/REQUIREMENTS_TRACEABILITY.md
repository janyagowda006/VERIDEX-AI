# VERIDEX V2 — Requirements Traceability Matrix

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


| Req ID | Baseline Finding(s) | Owner | Phase | Target Files / Modules | Verification Method | Checkpoint |
| :--- | :--- | :---: | :---: | :--- | :--- | :---: |
| `REQ-AUTH-01` | #1 | Amoolya | A1 | `backend/app/core/config.py` (via TL), `backend/app/main.py` (via TL), `backend/app/api/deps.py` | Unit + Integration test (`ENVIRONMENT=production`, no token -> `401`, mock headers ignored) | **CP1** |
| `REQ-AUTH-02` | #2 | Amoolya | A1 | `backend/app/core/config.py`, `backend/app/core/auth.py` | Unit test verifying startup/signing fails on missing/weak secret in production | **CP1** |
| `REQ-AUTH-03` | #3 | Amoolya | A1 | `backend/app/api/deps.py`, `backend/scripts/bootstrap_admin.py` | Unit test verifying `seed_default_users_if_needed` does not seed `password123` in production | **CP1** |
| `REQ-AUTH-04` | #4 | Amoolya | A1 | `backend/app/api/routes.py` | Integration test: unauthenticated calls to `/api/tools/decompose`, `/api/tools/campaign-impact`, `/api/verify` -> `401` | **CP1** |
| `REQ-AUTH-05` | #5, #10 | Amoolya | A5 | `backend/app/api/routes.py`, `backend/app/schemas/investigation.py`, `backend/app/services/investigation_service.py` | Integration test: ANALYST review -> `403`; spoofed `reviewer_id` ignored; self-review -> `403` | **CP1 / CP4** |
| `REQ-AUTH-06` | #5, #6 | Amoolya | A2 | `backend/app/api/routes.py`, `backend/app/services/investigation_service.py` | Integration test: ANALYST A fetching ANALYST B's `/report` -> `403`; metrics scoped | **CP1** |
| `REQ-TEN-01` | #6 | Amoolya | A2 | `backend/app/models/workspace.py`, `backend/app/models/dataset.py`, `backend/app/models/investigation.py` | Alembic migration test + ORM persistence tests | **CP2** |
| `REQ-TEN-02` | #6 | Amoolya | A2 | `backend/app/api/routes.py`, `frontend/src/App.jsx` | Cross-workspace isolation integration test | **CP2** |
| `REQ-DATA-01` | #6, #7 | Amoolya + Janya | A2 / J1 | `backend/app/services/schema_introspection.py`, `backend/app/tools/sql_tool.py` | Test: Workspace A SQL query referencing Workspace B `uploaded_*` table -> rejected | **CP2** |
| `REQ-DATA-02` | #28, #29 | Amoolya | A3 | `backend/app/services/data_ingestion.py`, `backend/app/api/routes.py`, `frontend/src/components/views/DataSourcesView.jsx` | Multi-sheet `.xlsx` upload test + dataset list/delete API & UI tests | **CP2** |
| `REQ-DATA-03` | #28 | Amoolya | A3 | `backend/app/services/data_ingestion.py`, `backend/app/schemas/data_upload.py`, `DataSourcesView.jsx` | Contract test validating `row_count`, `column_count`, CSV encoding edge cases | **CP2** |
| `REQ-SQL-01` | #7 | Janya | J1 | `backend/app/tools/sql_tool.py` | Adversarial SQL tests (`SELECT * FROM users`, `audit_logs`, `sqlite_master`, `pg_catalog`) -> `UNSAFE_SQL` | **CP1** |
| `REQ-SQL-02` | #8 | Janya | J1 | `backend/app/tools/sql_tool.py` | Adversarial SQL tests (`SELECT INTO`, `MERGE`, `PRAGMA`, `pg_sleep`, CTE DML) -> `UNSAFE_SQL` | **CP1** |
| `REQ-SQL-03` | #9 | Janya | J1 | `backend/app/tools/sql_tool.py` | Timeout test using SQLite progress handler / Postgres `SET LOCAL statement_timeout` -> `TIMEOUT` | **CP1** |
| `REQ-AI-01` | #14, #15 | Janya | J3 | `backend/app/ai/provider.py`, `backend/app/ai/orchestrator.py`, `backend/app/ai/prompts.py` | Unit test inspecting mocked `google.genai` request payload for full `parameters` schema & `SYSTEM_PROMPT_V3` | **CP2** |
| `REQ-AI-02` | #16 | Janya | J3 | `backend/app/ai/provider.py`, `backend/app/ai/orchestrator.py` | Unit tests for empty LLM response and max-turn exhaustion returning non-success / explicit incomplete status | **CP2** |
| `REQ-EVID-01` | #12 | Janya | J2 | `backend/app/ai/orchestrator.py` | Unit tests: fabricated `ev_inf_*` removed; wrong number with valid tag marked `is_supported=False` | **CP2** |
| `REQ-EVID-02` | #13 | Janya | J2 | `backend/app/ai/orchestrator.py`, `backend/app/schemas/ai.py` | Unit test: failing `verify_answer` triggers regeneration prompt and attaches verification report | **CP2** |
| `REQ-ROB-01` | #17 | Janya | J4 | `backend/app/services/robustness.py`, `backend/app/ai/orchestrator.py` | Unit tests verifying non-circular scenarios (cancelled orders, outlier removal, weight shift) can produce both `STABLE` and `SENSITIVE` | **CP3** |
| `REQ-DESC-01` | #22 | Janya | J5 | `backend/app/services/driver_decomposition.py`, `backend/app/tools/registry.py` | Unit tests on both core schema and dynamic uploaded dataset tables | **CP3** |
| `REQ-ANOM-01` | #18 | Janya | J5 | `backend/app/services/anomaly_detection.py`, `backend/app/tools/registry.py` | Unit tests injecting synthetic spikes/drops and verifying Z-score/IQR `DERIVED_FACT` output | **CP3** |
| `REQ-REC-01` | #22 | Janya | J8 | `backend/app/services/decision_engine.py`, `backend/app/services/campaign_impact.py` | Unit tests for ascending/decline questions ("worst region") and recommendation evidence linking | **CP3** |
| `REQ-EVAL-01` | #21 | Janya | J9 | `backend/app/ai/eval/benchmark_dataset.json`, `evaluator.py`, `cli_eval.py` | Benchmark suite run asserting schema alignment and distinct metric/decision checks | **CP4** |
| `REQ-PRED-01` | #19 | Janya | J6 | `backend/app/services/predictive_analytics.py` (owner-approved) | Deterministic holdout validation & calibration unit tests | **CP4** |
| `REQ-DOC-01` | #20 | Janya | J7 | `backend/app/services/document_retrieval.py` (owner-approved) | Chunk provenance & grounded citation tests | **CP4** |
| `REQ-FE-01` | #23, #29 | Amoolya | A6 | `frontend/src/api/client.js`, `frontend/public/_redirects`, `routes.py` | `npm run build` + cross-origin API smoke test against backend | **CP1** |
| `REQ-FE-02` | #26, #29 | Amoolya | A6 | `frontend/src/App.jsx`, `frontend/src/components/LoginModal.jsx`, `LandingPage.jsx` | Browser login, JWT persistence, `/api/auth/me` hydration, and logout test | **CP1 / CP2** |
| `REQ-FE-03` | #11, #26, #29 | Amoolya | A7 | `HistoryView.jsx`, `DecisionsView.jsx`, `RobustnessView.jsx`, `InvestigationDetailView.jsx`, `OverviewView.jsx`, `DataSourcesView.jsx` | E2E Playwright tests verifying zero mock fallback and real DB updates | **CP3 / CP4** |
| `REQ-FE-04` | #29 | Amoolya | A7 | `WorkspaceView.jsx`, `InvestigationDetailView.jsx`, `App.jsx` | `oxlint` 0 errors/0 warnings check + XSS payload render test | **CP3** |
| `REQ-FE-05` | #29 | Amoolya | A8 | `WorkspaceView.jsx`, `InvestigationDetailView.jsx`, `DecisionsView.jsx`, `RobustnessCard.jsx` | Browser E2E test for JSON/Markdown export & live reassessment | **CP4** |
| `REQ-DB-01` | #24, #25 | Amoolya | A4 | `backend/alembic/versions/001_initial_schema.py`, `002_*.py`, `backend/app/models/*`, `deps.py` | `alembic upgrade head` & `alembic check` on fresh PostgreSQL and SQLite DBs | **CP1 / CP2** |
| `REQ-OPS-01` | #23, #28 | Gagandeep (TL) + Amoolya | TL / A9 | `backend/app/main.py`, `backend/app/core/db.py`, `backend/Dockerfile`, `routes.py` | CORS preflight curl, `/health` DB probe test, Render `$PORT` container boot test | **CP0 / CP1** |
| `REQ-OPS-02` | #28 | Amoolya | A9 | `backend/app/main.py` (via TL), `backend/app/core/logging.py`, `backend/app/api/routes.py` | Rate-limit 429 test + error response sanitization test | **CP4** |
| `REQ-CI-01` | #27, #30 | Amoolya + Gagandeep | A10 / TL | `.github/workflows/ci.yml`, `backend/tests/conftest.py`, `frontend/e2e/` | Automated CI workflow pass on PR | **CP4 / CP5** |

## Reconciliation rules
Finding numbers refer to the historical 30-point audit, not current verified findings; use BASELINE_AUDIT for current status. Every row is pending implementation/verification unless explicitly marked in TEAM_PROGRESS_TRACKER. TEN-02 approved. PRED-01 conditional; DOC-01 gated; DOC-02 and TS-01 deferred. DB-01 targets new forward revisions, never edits to 001. OPS-01 existing CORS/PORT/aliases preserved; live validation at CP5. AUTH-05 final integration CP4, preliminary authorization CP1. DATA-01 live resolver gate CP2, test-only fixture CP1. Add test IDs, commit SHA and evidence path to tracker on completion.

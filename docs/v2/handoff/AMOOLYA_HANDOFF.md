# VERIDEX V2 — Amoolya Engineering Handoff Package (Track A: Product & Platform Engineering)

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


**Developer:** Amoolya\
**Role:** Product & Platform Engineering (Track A)\
**Branch:** `v2/platform` (branched from `v2/integration` after CP0 approval)\
**Technical Lead / Integration Owner:** Gagandeep\
**Peer Track:** Janya (`v2/intelligence` — Core Intelligence Engineering)

---

## 1. Project Context & Objective
VERIDEX is an **Evidence-First AI Decision Intelligence** platform governed by:
$$\textbf{“AI for reasoning, code for correctness.”}$$
Your mission in V2 is to eliminate all authentication/RBAC bypasses, deliver workspace-scoped multi-tenant dataset & investigation isolation, synchronize Alembic database migrations, harden CSV/Excel ingestion, make human review accountability real, connect 100% of the React frontend views to live backend APIs, and establish operational reliability & browser E2E CI gates.

### Repository Identity (Verified Baseline)
- **Repo:** `https://github.com/janyagowda006/VERIDEX-AI`
- **Production URLs:** Frontend `https://veridex-frontend-geye.onrender.com/` | Backend `https://veridex-backend-wfll.onrender.com`
- **Frontend Stack Reality:** React 19 + Vite 8 + ES2024 JavaScript/JSX + `oxlint` (no `.ts`/`.tsx` files exist in `frontend/src/`).

---

## 2. Your Exact Module Ownership

### Exclusive / Primary Ownership
- `backend/app/core/auth.py` (TL-reviewed at CP1)
- `backend/app/api/deps.py` (TL-reviewed at CP1)
- `backend/app/models/**` (`user.py`, `audit_log.py`, `business_data.py`, `investigation.py`, new `workspace.py`, `dataset.py`)
- `backend/alembic/**` (`env.py`, `versions/*.py`)
- `backend/app/services/data_ingestion.py`, `schema_introspection.py`, `investigation_service.py`, `report_exporter.py`, `audit_logger.py`
- `frontend/src/**` (all components, views, `api/client.js`, `App.jsx`, CSS, `frontend/public/_redirects`)
- `frontend/e2e/**` (new Playwright browser E2E tests in A10)
- Platform test suites: `backend/tests/test_auth_rbac.py`, `test_audit_logging.py`, `test_data_upload.py`, `test_data_validation.py`, `test_db.py`, `test_health.py`, `test_investigation_*.py`, `test_report_exporter.py`, `test_phase10_hardening.py`, `test_workflow_hardening.py`

### Explicit Exclusions (DO NOT MODIFY Directly)
- **NEVER modify** `backend/app/ai/**`, `backend/app/tools/**`, `driver_decomposition.py`, `campaign_impact.py`, `claim_checker.py`, `decision_engine.py`, `robustness.py`, `evidence_assembler.py`, `evidence_calculations.py`.
- **NEVER modify TL-locked files** without TL PR: `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/db.py`, `backend/tests/conftest.py`, `backend/requirements.txt`, `frontend/package.json`.
- **Shared Coordination Files:** `backend/app/api/routes.py` (auth, workspace, dataset, investigation, review, export routes only; do not alter `/tools/*` logic) and `backend/app/schemas/` (`auth.py`, `audit.py`, `data_upload.py`, `investigation.py` via Contract sign-off).

---

## 3. Shared Contracts & Dependencies on Janya
Read `docs/v2/SHARED_API_CONTRACTS.md` carefully. Key cross-track interfaces:
- **Contract C4 (`AuthorizedDataContext`):** Your `schema_introspection.py` / `deps.py` produces `allowed_tables` for the active workspace so Janya's `sql_tool.py` (`J1`/`J3`) blocks cross-workspace and system table queries.
- **Contract C12 / C13 (`RobustnessCheck`, `DecisionAnalysis`):** Your `RobustnessView.jsx`, `DecisionsView.jsx`, and `WorkspaceView.jsx` consume Janya's `baseline_scenario`, `alternate_scenarios`, and `rankings` (`candidate_id`, `rank`, `score`, `details`).
- **Contract C14 (`InvestigationReviewCreate`):** `POST /api/investigations/{id}/review` must derive `reviewer_id` strictly from `current_user.user_id`.
- **Test Doubles Allowed During Early Development:** Frontend unit/E2E fixtures in `test-only fixture directories, excluded from runtime builds,` or `frontend/e2e/fixtures/` may simulate `C12`/`C13` before CP3 merge, **never** inside live view runtime paths.

---

## 4. Phase-by-Phase Roadmap & Atomic Tasks

### Phase A1 — Authentication, Authorization & RBAC (P0 — Gate: CP1)
- **`A1.1` Kill Production Auth Bypass:** In `backend/app/api/deps.py:100-115`, read `settings.ENVIRONMENT` (provided by TL in `FND-02`/`FND-03`). When `ENVIRONMENT == "production"`, **ignore** `X-Veridex-Mock-User-Id` and `X-Veridex-Mock-Role`, never fall back to `ADMIN`, and raise HTTP `401` whenever a valid Bearer JWT is absent.
- **`A1.2` Strengthen Existing JWT Validation:** Preserve existing canonical settings and startup validation; verify no production fallback. Fail startup if `ENVIRONMENT == "production"` and `JWT_SECRET` is weak/default (`< 32` chars).
- **`A1.3` Gate Demo Credentials:** In `deps.py:45-74`, allow `seed_default_users_if_needed()` (`password123`) ONLY when `ENVIRONMENT == "development"` or an isolated non-production test environment; production must deny seeding even if TESTING is set. Add `backend/scripts/bootstrap_admin.py` for secure non-hardcoded production admin creation.
- **`A1.4` Close Unauthenticated & Missing RBAC Routes:** In `routes.py`: add `Depends(require_roles("ANALYST", "ADMIN"))` to `/tools/decompose`, `/api/tools/decompose`, `/tools/campaign-impact`, `/api/tools/campaign-impact`, `/verify`, `/api/verify`; add `ANALYST` ownership check (`owner_id == current_user.user_id`) to `GET /api/investigations/{id}/report`; scope `GET /api/investigations/metrics/summary` for `ANALYST` to own investigations.

### Phase A4 — Database Architecture, Persistence & Migrations (P0 — Gate: CP1/CP2)
*(Execute `A4.1`–`A4.2` in Wave 1 before `A2`!)*
- **`A4.1` Repair Schema Drift via Forward Migration:** Compare the existing 001 revision with ORM models; create a new forward revision if drift is confirmed, adding the missing `investigation_audit_logs` table (never editing an applied revision) and aligning `Investigation.review_status` `nullable=False`.
- **`A4.2` Remove Runtime DDL:** Remove `Base.metadata.create_all(bind=bind)` from `deps.py:52` (keep table creation strictly in Alembic migrations + test `conftest.py`).
- **`A4.3` V2 Migration:** Create the next unused forward migration revision adding `workspaces`, `dataset_registry`, and `workspace_id` foreign keys on `investigations` (nullable/backfilled cleanly for existing rows).

### Phase A2 — Workspace Ownership & Dataset Access Control (P0 — Gate: CP2)
- **`A2.1` Workspace & Dataset Models:** Create `backend/app/models/workspace.py` and `dataset.py`. Auto-create/resolve a user's default personal workspace on login/first request. *(Multi-workspace switching `REQ-TEN-02` is approved).*
- **`A2.2` Authorized Data Context (`C4`):** Update `schema_introspection.py` (`get_database_schema(db, workspace_id=...)`) to return only existing tables in the server-resolved C4 allowlist; core tables require explicit authorization and core_tables_enabled=True; uploaded tables require trusted registry membership, not a prefix alone. Expose helper `get_authorized_data_context(db, current_user, workspace_id)` returning `AuthorizedDataContext` (`C4`) for `/api/ask` and `/api/tools/sql-query`.

### Phase A3 — Real-World Data Ingestion & Dataset Management (P1 — Gate: CP2)
- **`A3.1` Multi-Sheet & Schema Alignment:** Update `data_ingestion.py` to ingest all non-empty sheets in `.xlsx` (legacy `.xls` only after dependency approval) workbooks, support UTF-8 with explicit validated encoding fallback, neutralize spreadsheet formulas on export without corrupting numeric source values, and return `column_count` alongside `row_count` (Contract C5).
- **`A3.2` Dataset CRUD Endpoints:** Register `DatasetRegistry` rows on upload and add `GET /api/data-sources` (workspace-scoped list) and `DELETE /api/data-sources/{dataset_id}` (ownership-checked drop + registry delete).

### Phase A5 — Human Approval & Decision Accountability (P0 — Gate: CP3; preliminary RBAC in A1/CP1)
- **`A5.1` Anti-Spoofing Review Endpoint:** In `routes.py:511-562` and `schemas/investigation.py:83-136`: enforce `Depends(require_roles("REVIEWER", "ADMIN"))` unconditionally (remove `if has_auth_headers` guard!), derive `reviewer_user_id` **exclusively** from `current_user.user_id` (ignore body `reviewer_id`), and strictly reject `inv_rec.owner_id == current_user.user_id` with `403`.

### Phase A6 — Frontend Connectivity & Auth UX (P0 — Gate: CP1)
- **`A6.1` API Base URL & SPA Routing:** Verify and harden existing `frontend/src/api/client.js` to prepend `import.meta.env.VITE_API_BASE_URL || ''` via a centralized `apiFetch()` wrapper. Verify or add `frontend/public/_redirects` if absent (`/* /index.html 200`) for Render Static Site SPA refreshes.
- **`A6.2` Login Modal & Session Hydration:** Harden existing login component and session flow, including `frontend/src/components/LoginModal.jsx` if present, by calling `POST /api/auth/login`, persisting JWT in `localStorage` (`veridex_auth_token`), calling `GET /api/auth/me` on mount, and wiring Sign-In / Sign-Out controls in `App.jsx` & `LandingPage.jsx`. Align `@veridex.ai` emails.
- **`A6.3` Remove Boot Mock Mode:** In `App.jsx:149-152`, stop calling `handleRunInvestigation(..., true, true)` (`useMock=true`) on mount; initialize cleanly from authenticated session or landing page, and remove the misleading live-mode fake role switcher (`handleSwitchRole`) that mutates UI role without switching JWT.

### Phase A7 — Live Frontend Views (P0/P1 — Gate: CP3)
- **`A7.1` `HistoryView.jsx`:** Remove `PROTOTYPE_HISTORY`; fetch real investigations via `listInvestigations()` with loading/empty/error states and pagination.
- **`A7.2` `DecisionsView.jsx`:** Remove hardcoded `C`/`W` arrays and fake `"by Gagandeep · Sep 30, 14:31"` text; bind `data.analysis.rankings` (`candidate_id`, `rank`, `score`); wire Approve/Reject/Flag buttons to `submitReview()` (or embed `HumanReviewPanel`), disabling self-review for investigation owners.
- **`A7.3` `RobustnessView.jsx`:** Remove hardcoded `N_CANDIDATES`/`SCENARIOS`; dynamically render `data.analysis.robustness.baseline_scenario` and `alternate_scenarios` (Contract C12).
- **`A7.4` `InvestigationDetailView.jsx` & `OverviewView.jsx`:** Render `data.tool_calls` dynamically in `InvestigationDetailView` timeline; fix `OverviewView.jsx:36-38` so submitting a question or clicking a chip actually invokes `onRunInvestigation(question)` in `WorkspaceView`.
- **`A7.5` `DataSourcesView.jsx` & `SettingsView.jsx`:** Wire `DataSourcesView` to `GET /api/data-sources`, `DELETE /api/data-sources/{id}`, and `getSqlSchema()` (fixing `row_count`/`columns.length`); wire `SettingsView` to real user session / logout / API status.
- **`A7.6` Security & Lint Cleanliness:** Remove `dangerouslySetInnerHTML` on SQL in `WorkspaceView.jsx:639` and `InvestigationDetailView.jsx` (render escaped React text or safe tokenizer); remove unused legacy imports in `App.jsx:4-10`; resolve `oxlint` warnings to 0 errors / 0 warnings.

### Phase A8 — Reporting, Exports & Reassessment UX (P1 — Gate: CP4)
- **`A8.1` Export & Reassess Wiring:** Connect `Export JSON` and `Export Markdown` buttons directly to `exportInvestigationReport(id, 'json'|'markdown')` (downloading real server audit reports) and surface live reassessment controls cleanly.

### Phase A9 — Operational Reliability & Platform Hardening (P1 — Gate: CP4)
- **`A9.1` Observability & Rate Limits:** Coordinate with Gagandeep on middleware (`main.py` via TL PR) to add `X-Request-ID` tracing, structured JSON logging, in-memory/Redis rate limiting on `/api/auth/login` and `/api/ask`, `/health` DB probe (`503` on failure), and sanitized 500 error responses.

### Phase A10 — Browser E2E & CI Quality Gates (P1 — Gate: CP5)
- **`A10.1` E2E & CI:** Add Playwright E2E tests (`frontend/e2e/`) verifying login -> upload -> ask -> evidence provenance -> robustness -> reviewer approval -> history -> audit trail -> export. Coordinate with Gagandeep to wire GitHub Actions CI.

---

## 5. Testing Standards
- **Backend:** Run with the PowerShell baseline procedure in the Technical Lead Integration Guide. Note: on Windows Python 3.14, Starlette `TestClient` previously hung but passed the latest full regression; write new ASGI endpoint tests with `httpx.AsyncClient(transport=httpx.ASGITransport(app=app))` (ADR-008).
- **Frontend:** Run `cmd.exe /c "cd frontend && npm run lint"` and `cmd.exe /c "cd frontend && npm run build"` after every UI task.

---

## 6. Phase Completion Report Format
At the end of every phase (`A1`–`A10`), report:
1. Phase & Task IDs completed
2. Files modified (with line ranges)
3. Shared contracts touched/verified
4. Exact test/lint/build commands run and verbatim output
5. Blockers, open risks, and readiness for checkpoint PR (`v2/platform -> v2/integration`)

## Controlling reconciliation notes (override historical task wording)
V1 anchor adeffd8; CP0 candidate has 483 backend tests (36 new C3/C4) and final 30 frontend tests. Start only after TL supplies approved CP0 SHA and assigned branch. Existing source locations/line numbers in old task descriptions are navigation hints; inspect current implementation first. Do not duplicate existing JWT startup, CORS, schema alias, login or Docker PORT features. C3/C4 implemented exactly in authorization.py; no changes without TL. Missing/empty C4 denies all. Core flag false; exact membership required. Reserved campaign names are not actual native tables. All route/schema/config/manifest changes are TL-owned; submit minimal patch request. No production mock or synthetic fallback. No editing applied migrations. Use new forward revisions and quarantine unknown legacy ownership. Use local regression procedure in TL guide; prior Windows hang not reproduced. Preserve /health liveness and /ready readiness. Multi-workspace approved; prediction conditional on adequate data and TL evidence review; RAG separate approval; OCR/connectors/TS deferred. Stop after each phase and report exact evidence; do not push/merge/deploy without approval.

Execution order: A1 → A4.1–2 → A6 → A4.3 → A2 → A3 → A5 → A7 → A8 → A9 → A10. Follow checkpoint gates; no phase starts automatically.

## Additional CP0 acceptance tasks
A2 owns schema_introspection and trusted membership/registry resolution; exclude all internal metadata and unauthorized foreign-key references. A3: bounded uploads, collision-resistant valid identifiers, no replace of existing tables, atomic registry/table lifecycle and sanitized errors. A4: forward-only migrations and quarantine unknown ownership; coordinate read-only DB role and timeout with J1. A7: remove prototype evidence, fake hash/time/duration, random IDs and unsupported verified labels. A9: resolve lint and error disclosure. A10: coordinate TestClient deprecation with TL. See BASELINE_AUDIT F01–F11.

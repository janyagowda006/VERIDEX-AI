# VERIDEX V2 — Product Requirements Register

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


**Document Version:** 2.0.0\
**Scope:** Requirements register for VERIDEX V2 parallel engineering release, preserving *"AI for reasoning, code for correctness"*.\
**Classification:**\
- **P0:** Mandatory release-blocking requirement.\
- **P1:** Required functional product improvement for V2 release.\
- **P2:** Optional enhancement (implement only if schedule permits after P0/P1).\
- **Deferred:** Explicitly outside V2 release scope.

> Scope approved: TEN-02 included; PRED-01 conditional on adequate data and documented TL go/no-go; DOC-01 requires separate approval; DOC-02 and TS-01 deferred; microservices/rewrite excluded.

---

## 1. Security, Authentication & Authorization

| Req ID | Domain | Priority | Owner | Requirement Statement | Approval Needed |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `REQ-AUTH-01` | Authentication | **P0** | Amoolya | Eliminate production authentication bypass: `ENVIRONMENT` must be explicitly configured in `Settings` and `app.state.ENVIRONMENT`; in `production`, missing/invalid JWTs MUST return HTTP `401` and `X-Veridex-Mock-*` headers MUST be completely ignored. | No |
| `REQ-AUTH-02` | Authentication | **P0** | Amoolya | Eliminate hard-coded JWT fallback secret in `auth.py`. Load `JWT_SECRET` from environment; fail startup in production if `JWT_SECRET` is missing, default, or `< 32` bytes. | No |
| `REQ-AUTH-03` | Authentication | **P0** | Amoolya | Gate default user seeding (`password123`) behind `ENVIRONMENT=development`; disable automatic insecure demo password seeding in production and provide secure CLI/bootstrap admin provisioning. | No |
| `REQ-AUTH-04` | Authorization | **P0** | Amoolya | Require authentication + explicit RBAC (`require_roles`) on ALL analytical tool endpoints (`/api/tools/decompose`, `/api/tools/campaign-impact`, `/api/verify` and legacy aliases). | No |
| `REQ-AUTH-05` | Authorization | **P0** | Amoolya | Enforce strict `REVIEWER` / `ADMIN` RBAC on `POST /api/investigations/{id}/review` regardless of header presence, and derive `reviewer_id` exclusively from authenticated `current_user.user_id` (preventing reviewer identity spoofing). | No |
| `REQ-AUTH-06` | Authorization | **P0** | Amoolya | Enforce object-level ownership (`owner_id == current_user.user_id` for `ANALYST`) on `GET /api/investigations/{id}/report` and scope `GET /api/investigations/metrics/summary` by role/ownership. | No |

## 2. Workspace Isolation & Dataset Management

| Req ID | Domain | Priority | Owner | Requirement Statement | Approval Needed |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `REQ-TEN-01` | Workspace Isolation | **P0** | Amoolya | Introduce `Workspace` and `DatasetRegistry` models (`workspace_id`, `owner_id`, `table_name`, `format`, `row_count`, `columns_json`, `created_at`). Every investigation and uploaded dataset MUST belong to a workspace/owner. | No |
| `REQ-TEN-02` | Workspace Isolation | **P1** | Amoolya | Support multi-workspace switching and workspace membership roles (owner/member) in API and UI; scope `listInvestigations` and dataset visibility to authorized workspace(s). | No — approved |
| `REQ-DATA-01` | Dataset Mgmt | **P0** | Amoolya | Enforce dataset access control: `schema_introspection` and SQL queries only expose core business tables (if permitted) and `uploaded_*` tables owned by or shared within the user's active workspace. | No |
| `REQ-DATA-02` | Dataset Mgmt | **P1** | Amoolya | Support multi-sheet Excel ingestion (each non-empty sheet registered as a dataset table), persistent dataset listing (`GET /api/data-sources`), schema refresh, and safe dataset deletion (`DELETE /api/data-sources/{dataset_id}`). | No |
| `REQ-DATA-03` | Dataset Mgmt | **P1** | Amoolya | Standardize upload response contract (`row_count`, `column_count`, `dataset_id`, `table_name`, `columns`) and harden file parsing (CSV encoding fallback, formula injection sanitization, strict extension/MIME/size checks). | No |

## 3. SQL Security & Core Intelligence Engine

| Req ID | Domain | Priority | Owner | Requirement Statement | Approval Needed |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `REQ-SQL-01` | SQL Security | **P0** | Janya | Upgrade `validate_sql_safety` in `sql_tool.py` to walk all `exp.Table` nodes and enforce an explicit **table allowlist** (authorized workspace datasets + approved business tables), rejecting `users`, `investigations*`, `audit_logs`, `alembic_version`, `pg_*`, `sqlite_*`, and `information_schema`. | No |
| `REQ-SQL-02` | SQL Security | **P0** | Janya | Block `SELECT ... INTO`, `MERGE`, `ATTACH`, `PRAGMA`, CTE-embedded DML, dangerous PostgreSQL functions (`pg_sleep`, `pg_read_file`, `lo_*`, `dblink`), and remove raw-string SQL wrapping fallback when AST rewrite fails. | No |
| `REQ-SQL-03` | SQL Security | **P0** | Janya | Enforce real database statement timeouts: `SET LOCAL statement_timeout = 3000` (PostgreSQL) and `conn.set_progress_handler` (SQLite) before query execution. | No |
| `REQ-AI-01` | Gemini Orchestration | **P0** | Janya | Pass `tool_def["parameters"]` JSON schemas into `types.FunctionDeclaration` in `GeminiProvider` and wire `SYSTEM_PROMPT_V3` + active workspace schema into `system_instruction`. | No |
| `REQ-AI-02` | Gemini Orchestration | **P0** | Janya | Fix agent termination logic: empty Gemini responses must not synthesize fake success; max-turn exhaustion without a synthesized answer must set `success=False` or explicit `LIMIT_REACHED` state. | No |
| `REQ-EVID-01` | Evidence & Claims | **P0** | Janya | Stop fabricating `ev_inf_*` evidence items with `is_supported=True` in fallback claim builder; enforce `verify_answer()` on all final responses, overriding `cl.is_supported = False` when numerical verification fails even if bracket tags exist. | No |
| `REQ-EVID-02` | Evidence & Claims | **P0** | Janya | Wire automatic single-pass regeneration (`prepare_regeneration_prompt`) when `verify_answer()` returns `FAIL`, and attach structured `VerificationResponse` summary to `AskResponse.metadata`. | No |
| `REQ-ROB-01` | Robustness Analysis | **P0** | Janya | Replace tautological uniform `+/-10%` scaling in `_evaluate_orchestrated_robustness` with genuine deterministic domain robustness checks: (a) order-status inclusion sensitivity (Completed vs All), (b) leave-one-out / top-entity outlier removal, (c) discount sensitivity, and (d) multi-criteria weight perturbation. | No |
| `REQ-DESC-01` | Business Analytics | **P1** | Janya | Generalize `driver_decomposition` and descriptive analytics to inspect active workspace tables/metrics (not solely hardcoded `orders`/`customers` when analyzing uploaded CSV/Excel datasets) and add deterministic period-over-period / variance tools. | No |
| `REQ-ANOM-01` | Anomaly Detection | **P1** | Janya | Implement deterministic statistical anomaly detection service/tool (Z-score / IQR / MAD on time-series or grouped metrics) producing `FACT` and `DERIVED_FACT` evidence items. | No |
| `REQ-REC-01` | Recommendations | **P1** | Janya | Fix `DecisionEngine.analyze_decision()` question-intent alignment (e.g., "lowest"/"worst"/"decline" questions must not blindly recommend the highest raw number with `metric > 0`) and remove `CAMPAIGN_REGISTRY` synthetic hardcoding from default operational paths. | No |
| `REQ-EVAL-01` | Scientific Eval | **P1** | Janya | Repair `benchmark_dataset.json` to match real schema values (`Hardware`, `North/South/East/West`, `Online/Retail/Partner`) and upgrade `ResponseEvaluator` to verify SQL tables, computed numerical ground truth, claim verification pass rate, and distinct decision vs robustness agreement. | No |
| `REQ-PRED-01` | Predictive Analytics | **P2** | Janya | Deterministic churn risk scoring & cohort retention estimation (logistic/RFM/survival heuristic with calibration metrics and non-causal disclaimers). | **Yes** |
| `REQ-DOC-01` | Document Retrieval | **P2** | Janya | Structured text/PDF/Markdown document upload, deterministic chunking, keyword/BM25 or vector retrieval yielding `FACT` document-excerpt evidence with page/chunk provenance. | **Yes** |
| `REQ-DOC-02` | Document Retrieval | **Deferred** | — | Multi-modal OCR, image table extraction, and external cloud connector sync (SharePoint/Google Drive). | **Yes** |

## 4. Product, Frontend, Persistence & Operations

| Req ID | Domain | Priority | Owner | Requirement Statement | Approval Needed |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `REQ-FE-01` | Frontend Connectivity | **P0** | Amoolya | Configure `VITE_API_BASE_URL` in `frontend/src/api/client.js` with standardized `apiFetch()`, fix `/api/tools/sql-schema` mismatch, and add Render SPA `_redirects` routing. | No |
| `REQ-FE-02` | Frontend Auth UX | **P0** | Amoolya | Build real Login / Sign-Out UI (`LoginModal.jsx`) calling `POST /api/auth/login`, storing JWT safely, verifying session via `GET /api/auth/me` on mount, and disabling `useMock=true` auto-run on boot. | No |
| `REQ-FE-03` | Frontend Live Views | **P0** | Amoolya | Replace all hardcoded prototype datasets in `HistoryView.jsx`, `DecisionsView.jsx`, `RobustnessView.jsx`, `InvestigationDetailView.jsx`, `OverviewView.jsx`, and `DataSourcesView.jsx` with live API state, loading/empty/error states, and real `submitReview()` wiring. | No |
| `REQ-FE-04` | Frontend Security & Hygiene | **P1** | Amoolya | Eliminate XSS risk (`dangerouslySetInnerHTML` on dynamic SQL in `WorkspaceView.jsx`), fix candidate field mapping (`candidate_id` vs `candidate`), remove unused legacy imports in `App.jsx`, and resolve `oxlint` cascading-render warnings. | No |
| `REQ-FE-05` | Reporting & Exports | **P1** | Amoolya | Wire `Export JSON` and `Export Markdown` buttons directly to `GET /api/investigations/{id}/export` across `WorkspaceView`, `InvestigationDetailView`, and `DecisionsView`, and add interactive reassessment controls. | No |
| `REQ-DB-01` | Database & Migrations | **P0** | Amoolya | Reconcile Alembic schema drift (`001_initial_schema.py` missing `investigation_audit_logs`, `review_status` nullability), add V2 migration (`002_v2_workspaces_datasets.py`), and remove `Base.metadata.create_all()` from runtime auth dependencies. | No |
| `REQ-OPS-01` | Operations & Security | **P0** | Gagandeep / Amoolya | Add explicit origin-restricted `CORSMiddleware` in `backend/app/main.py`, DB readiness probe in `/health`, fail-fast PostgreSQL enforcement in production, and dynamic `$PORT` binding in `backend/Dockerfile`. | No |
| `REQ-OPS-02` | Observability & Limits | **P1** | Amoolya | Add request-ID correlation middleware, structured JSON logging, rate limiting on `/api/auth/login` and `/api/ask`, and sanitized 500 error responses (no stack/DB leak). | No |
| `REQ-CI-01` | CI/CD & E2E Testing | **P1** | Amoolya / Gagandeep | Add GitHub Actions CI running `pytest` (migrating/supporting `httpx.AsyncClient(ASGITransport)` so Python 3.14 Windows never hangs), `npm run lint`, `npm run build`, and Playwright browser E2E tests. | No |
| `REQ-PERF-01` | Performance | **P2** | Janya / Amoolya | Add query pagination/caching for schema introspection and async/background execution guard for multi-turn Gemini investigations exceeding 15s. | No |
| `REQ-TS-01` | Frontend Typing | **Deferred** | — | Full TypeScript migration of `frontend/src/` (`.js`/`.jsx` -> `.ts`/`.tsx`). Keep existing JS/JSX + JSDoc contracts for V2 to minimize churn. | No |

## Scope interpretation and implementation guardrails
P0/P1 remain required; do not reimplement existing features blindly. PRED-01 needs data sufficiency, outcome definition, leakage-safe temporal/entity split, baseline and calibration evidence before implementation; otherwise record SKIPPED_CONDITIONAL. DOC-01 needs separate written approval, platform ownership and security design. DOC-02/TS-01 deferred, not release blockers. No microservices or rewrite. Core business access requires explicit server permission; shared physical core tables cannot represent private tenant data without row-level isolation. Production mock provider is prohibited.

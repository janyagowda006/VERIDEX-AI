# VERIDEX V2 — Shared Architecture & API Contracts (TASK P5)

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


**Contract Authority:** Gagandeep (Technical Lead)\
**Contract Versioning:** Semantic Contract Version (`v2.0` baseline; additive fields = `v2.x`, breaking = `v3.0` requiring TL + both-track sign-off).\
**General Rules:**\
- **Dates/Times:** ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`).\
- **Error Format (C16):** FastAPI standard `{"detail": <string|list>, "error_code": <optional_str>, "request_id": <optional_str>}`.\
- **No Sensitive Leakage:** Stack traces, `hashed_password`, JWT secrets, `LLM_API_KEY`, and raw DB connection strings MUST NEVER appear in any API response.

---

## Contract Index (18 Required Contracts)

| ID | Contract Name | Owner | Consumer | Status |
| :---: | :--- | :---: | :---: | :---: |
| **C1** | Authenticated User Context | Amoolya | Janya, Frontend | Existing (`UserRead`), Hardening Required |
| **C2** | Role & Permission Context | Amoolya | Janya, Frontend | Existing (`UserRole`, `require_roles`), Hardening Required |
| **C3** | Workspace Context | Amoolya | Janya, Frontend | **New V2 Contract (Implemented at CP0; multi-workspace approved)** |
| **C4** | Dataset Authorization Context | Amoolya | Janya (`sql_tool`, `registry`) | **New V2 Contract (Mandatory for J1)** |
| **C5** | Dataset Metadata | Amoolya | Janya, Frontend | Existing (`DataSourceUploadResponse`) + `DatasetSummary` V2 |
| **C6** | Analytical Tool Requests & Responses | Janya | Amoolya (Routes, UI) | Existing (`Decomposition*`, `CampaignImpact*`, `Verification*`) + J5–J7 |
| **C7** | SQL Execution Results | Janya | Amoolya (UI), Orchestrator | Existing (`SQLQueryRequest`, `SQLQueryResult`, `SchemaContext`) |
| **C8** | Evidence Records | Janya | Amoolya (UI, Exporter) | Existing (`EvidenceItem`, `EvidenceType`, `EvidenceSource`, `DerivedFactCalculation`) |
| **C9** | Claim Records & Verification States | Janya | Amoolya (UI, Exporter) | Existing (`ClaimEvidence`, `VerificationResponse`) + V2 `verification_summary` |
| **C10** | Investigation Requests & Results | Janya + Amoolya | Frontend, Persistence | Existing (`AskRequest`, `AskResponse`, `ToolCallRecord`) |
| **C11** | Investigation Lifecycle | Amoolya | Janya, Frontend | Existing (`InvestigationStatus`, `InvestigationSummary`, `InvestigationDetailResponse`) |
| **C12** | Robustness Scenarios & Results | Janya | Amoolya (UI, Reassess) | Existing (`RobustnessCheck`, `RobustnessScenario`, `InvestigationReassess*`) |
| **C13** | Business Recommendations | Janya | Amoolya (UI, Reviews) | Existing (`Recommendation`, `DecisionAnalysis`, `DecisionCriterion`) |
| **C14** | Review & Approval Requests | Amoolya | Frontend | Existing (`InvestigationReviewCreate/Response`) — **Remove `reviewer_id` trust** |
| **C15** | Report & Export Requests | Amoolya | Frontend | Existing (`GET /api/investigations/{id}/export?format=json|markdown`) |
| **C16** | Error Response Formats | TL + Amoolya | Janya, Frontend | Standardized `ErrorResponse` |
| **C17** | Pagination & Filtering | Amoolya | Frontend | Existing (`limit`, `offset`, `search`, `status`, `robustness_status`) |
| **C18** | Persistence Boundaries | Amoolya | Janya | ORM & Transaction Boundary Rules |

---

## Detailed Contract Specifications

### C1 — Authenticated User Context
- **Purpose:** Identifies verified caller across API routes and UI state.
- **Owning / Consuming:** Owner: Amoolya | Consumers: Backend routes, Frontend `App.jsx`.
- **Schemas (`backend/app/schemas/auth.py`):**
  - Input (`LoginRequest`): `{ "email": str, "password": str }`
  - Output (`Token`): `{ "access_token": str, "token_type": "bearer", "user": UserRead }`
  - Output (`UserRead`): `{ "user_id": str, "email": str, "full_name": str, "role": "ANALYST|REVIEWER|AUDITOR|ADMIN", "is_active": bool, "created_at": datetime }`
- **Validation & Security Invariants:** `ENVIRONMENT=production` requires valid HS256 JWT signed with `settings.JWT_SECRET`; `X-Veridex-Mock-*` headers rejected/ignored in production; inactive users receive `401`.
- **Test Fixture:** Seeded dev user tokens via `POST /api/auth/login` (`analyst@veridex.ai`, `reviewer@veridex.ai`, `auditor@veridex.ai`, `admin@veridex.ai`).
- **Acceptance Criteria:** `GET /api/auth/me` returns `UserRead` with valid token and `401` without token.

### C2 — Role & Permission Context
- **Purpose:** Enforces RBAC boundaries across endpoints and UI controls.
- **Roles:** `ANALYST` (ask, upload, view own investigations/reports), `REVIEWER` (view reviewable investigations, submit review, export), `AUDITOR` (view all investigations, export, read `/api/v1/audit/logs`), `ADMIN` (full access).
- **Security Invariant:** `require_roles(...)` evaluated on server; frontend role hiding is UX-only.
- **Acceptance Criteria:** Every non-public endpoint enforces `require_roles` or `get_current_user` + ownership filter.

### C3 — Workspace Context (implemented CP0)
`backend/app/schemas/authorization.py`: frozen Pydantic model, extra forbidden, whitespace stripped. `workspace_id: str` (1–128), `name: str` (1–255), `owner_id: str` (1–128), `role: WorkspaceRole` (`OWNER`, `MEMBER`, `ADMIN`). Amoolya resolves from authenticated membership; never trust client role or owner. Multi-workspace approved.

### C4 — Dataset Authorization Context (implemented CP0)
Same module: `workspace_id: str`, `user_id: str` (1–128), `allowed_tables: tuple[str, ...] = ()`, `core_tables_enabled: bool = False` (strict boolean). Frozen, extra forbidden. Sorted unique lowercase identifiers matching `[a-z_][a-z0-9_]{0,62}`; known internal names and investigation/pg_/sqlite_ prefixes rejected. Core names customers/products/orders/order_items/campaigns/campaign_exposures require explicit flag AND exact membership. Last two are reserved, not existing ORM tables. `allows_table(name)` exact membership. JSON array representation. Missing context or empty list denies access. No client construction, no permissive stub, no model_construct/model_copy(update=...) for untrusted inputs. Amoolya derives trusted physical names from registry and membership; Janya consumes C4 in all analytical paths and schema discovery. Reject system schemas and unapproved functions independently; denylist is not exhaustive. CP1 uses test-only fixtures; CP2 real resolver and cross-tenant tests. Shared core data must be explicitly designated common or isolated at row level. No authorization guarantee from schema alone.

### C5 — Dataset Metadata
- **Purpose:** Represents uploaded CSV/Excel datasets consistently across backend and `DataSourcesView.jsx`.
- **Input:** `POST /api/data-sources/upload` (`multipart/form-data`, `file`, optional `workspace_id`).
- **Output (`DataSourceUploadResponse` in `schemas/data_upload.py`):**
  - Existing required: `dataset_id`, `filename`, `format`, `table_name`, `columns: List[str]`, `row_count: int`, `status: str`, `message: Optional[str]`
  - **V2 Additive Compatibility:** Add `column_count: int` (computed `len(columns)`), `workspace_id: Optional[str]`, `sheets_loaded: Optional[List[DatasetSummary]]` so `DataSourcesView.jsx` no longer reads missing `rows_inserted` / undefined `column_count`.
- **New V2 Endpoints (Amoolya):** `GET /api/data-sources` (`List[DatasetSummary]`) and `DELETE /api/data-sources/{dataset_id}`.

### C6 — Analytical Tool Requests & Responses
- **Purpose:** Exposes deterministic Python analytical tools both via `ToolRegistry` and REST endpoints.
- **Existing Schemas:**
  - `POST /api/tools/decompose` (`/tools/decompose` deprecated alias): `DecompositionRequest` -> `DecompositionResponse`.
  - `POST /api/tools/campaign-impact` (`/tools/campaign-impact` deprecated alias): `CampaignImpactRequest` -> `CampaignImpactResponse`.
  - `POST /api/verify` (`/verify` deprecated alias): `VerificationRequest` -> `VerificationResponse`.
- **V2 Additions (Janya, after TL schema review):**
  - `POST /api/tools/anomaly-detect` (J5): `AnomalyDetectionRequest` -> `AnomalyDetectionResponse` (returns `FACT`/`DERIVED_FACT` items).
  - `POST /api/tools/churn-estimate` (J6, if approved): `ChurnEstimateRequest` -> `ChurnEstimateResponse`.
  - `POST /api/documents/search` (J7, if approved): `DocumentSearchRequest` -> `DocumentSearchResponse`.
- **Security Invariant:** All tool endpoints MUST require `Depends(require_roles("ANALYST", "ADMIN"))` and respect `C4` workspace table isolation.

### C7 — SQL Execution Results & Schema Introspection
- **Purpose:** Safe read-only SQL execution and DB schema discovery.
- **Schemas (`schemas/sql_tool.py`):** `SQLQueryRequest` (`sql`, `max_rows` 1..1000) -> `SQLQueryResult` (`success`, `sql`, `data`, `columns`, `row_count`, `metadata: QueryMetadata`, `error_type`, `error_message`); `SchemaContext` (`tables: List[TableSchema]`).
- **Route Alignment:** Backend serves BOTH `GET /api/tools/schema` and `GET /api/tools/sql-schema` returning `SchemaContext`.
- **Error Types:** `"UNSAFE_SQL"`, `"SYNTAX_ERROR"`, `"TIMEOUT"`, `"UNKNOWN_IDENTIFIER"`, `"EXECUTION_ERROR"`, `"UNAUTHORIZED_TABLE"`.

### C8 — Evidence Records
- **Purpose:** Immutable provenance units classified strictly as `FACT`, `DERIVED_FACT`, or `INFERENCE`.
- **Schema (`schemas/evidence.py`):** `EvidenceItem` (`evidence_id`, `evidence_type: EvidenceType`, `description`, `source: Optional[EvidenceSource]`, `calculation: Optional[DerivedFactCalculation]`, `limitations: List[str]`).
- **Invariant:** `FACT` MUST include `EvidenceSource` (`query_hash`, `sql`, `timestamp`, `columns`, `relevant_rows`, `execution_metadata`); `DERIVED_FACT` MUST include `DerivedFactCalculation` (`formula_name`, `formula`, `inputs`, `output`, `input_evidence_ids`). Frontend displays these without executing HTML injection (`dangerouslySetInnerHTML` removed).

### C9 — Claim Records & Verification States
- **Purpose:** Links every answer claim to supporting evidence IDs and deterministic numerical verification.
- **Schemas (`schemas/evidence.py`, `schemas/verification.py`):** `ClaimEvidence` (`claim_id`, `claim_text`, `evidence_ids`, `evidence_type`, `is_supported`) + `VerificationResponse` (`status: PASS|FAIL`, `verified`, `unverified`, `total_claims`, `verified_count`, `unverified_count`, `summary`, `disclaimer`).
- **V2 Additive Field on `AskResponse` (`schemas/ai.py`):** `metadata["verification_summary"]` (proposed canonical structured summary; TL approves exact schema before implementation) so UI can badge whether numerical claims passed deterministic checking.
- **Invariant:** Any claim whose numbers fail `verify_answer()` MUST have `is_supported = False`.

### C10 — Investigation Requests & Results
- **Purpose:** Primary AI investigation endpoint `POST /api/ask`.
- **Schemas (`schemas/ai.py`):**
  - `AskRequest`: `question: str`, `max_turns: Optional[int] = 3` (1..5), `investigation_id: Optional[str] = None`, **V2 additive:** `workspace_id: Optional[str] = None`.
  - `AskResponse`: `success: bool`, `question`, `answer`, `investigation_id`, `claims`, `evidence`, `analysis`, `tool_calls: List[ToolCallRecord]`, `metadata`, `error`.
- **Invariant:** `success=True` ONLY when the investigator synthesized a valid answer (or explicit grounded insufficient-evidence explanation), NEVER on unhandled error or silent empty LLM output.

### C11 — Investigation Lifecycle
- **Purpose:** Tracks persistent investigation state and multi-turn history.
- **Statuses (`schemas/investigation.py`):** `IN_PROGRESS`, `RUNNING`, `COMPLETED`, `FAILED`, `REQUIRES_REVIEW`, `LIMIT_REACHED`.
- **Review Statuses:** `PENDING`, `APPROVED`, `REJECTED`, `FLAGGED`.
- **Endpoints:** `GET /api/investigations` (`List[InvestigationSummary]`), `GET /api/investigations/{id}` (`InvestigationDetailResponse`), `GET /api/investigations/metrics/summary` (`InvestigationMetricsSummary`).
- **V2 Compatibility Fix:** `InvestigationSummary` includes `workspace_id: Optional[str]`; `InvestigationDetailResponse` ensures `response` / `result_json` reconstruction preserves `tool_calls`, `evidence`, `claims`, and `analysis` identically across page reloads.

### C12 — Robustness Scenarios & Results
- **Purpose:** Deterministic sensitivity testing of recommendations and findings.
- **Schemas (`schemas/decision.py`, `schemas/investigation.py`):** `RobustnessCheck` (`check_id`, `status: STABLE|SENSITIVE|INSUFFICIENT_EVIDENCE`, `baseline_scenario: RobustnessScenario`, `alternate_scenarios: List[RobustnessScenario]`, `explanation`, `supporting_evidence_ids`) & `POST /api/investigations/{id}/reassess` (`InvestigationReassessRequest` -> `InvestigationReassessResponse`).
- **Invariant:** `alternate_scenarios` MUST reflect non-circular checks (e.g., `include_cancelled_returned`, `exclude_top_outlier`, `discount_sensitivity`, `weight_perturbation`), and `RobustnessView.jsx` reads `baseline_scenario` and `alternate_scenarios` dynamically rather than hardcoded North/East/South mocks.

### C13 — Business Recommendations
- **Purpose:** Structured decision output grounded in criteria and evidence IDs.
- **Schema (`schemas/decision.py`):** `DecisionAnalysis` (`analysis_id`, `summary`, `criteria_evaluated: List[DecisionCriterion]`, `rankings: List[Dict[str, Any]]`, `recommendation: Optional[Recommendation]`, `robustness: Optional[RobustnessCheck]`).
- **Compatibility Fix:** Standardize `rankings` item keys to always include `candidate_id`, `rank`, `score` (0.0–1.0 or primary metric), and `details` so `DecisionsView.jsx` and `WorkspaceView.jsx` never fall back to `"Candidate 1"`.

### C14 — Review & Approval Requests
- **Purpose:** Human-in-the-loop accountability for `APPROVED` / `REJECTED` / `FLAGGED` decisions.
- **Endpoint:** `POST /api/investigations/{id}/review` -> `InvestigationDetailResponse`.
- **Schema (`InvestigationReviewCreate`):** `review_status` (`APPROVED|REJECTED|FLAGGED`), `review_notes: Optional[str]` (<= 2000 chars).
- **Breaking Security Fix (TL Approved):** Backend ignores any client-supplied `reviewer_id` and sets `reviewer_id = current_user.user_id`. Client may omit `reviewer_id` (keep optional deprecated field for test compatibility during transition, never trusted for identity). Requires `REVIEWER` or `ADMIN`; `owner_id == current_user.user_id` strictly returns `403`.

### C15 — Report & Export Requests
- **Purpose:** Downloadable audit-ready reports.
- **Endpoints:** `GET /api/investigations/{id}/report` (`InvestigationDetailResponse`, ownership-checked for `ANALYST`), `GET /api/investigations/{id}/export?format=json|markdown` (roles: `REVIEWER`, `AUDITOR`, `ADMIN` — or owner `ANALYST` if TL approves).
- **Invariant:** Every export writes an `EXPORT_REPORT` record to `audit_logs`.

### C16 — Error Response Formats
- **Purpose:** Consistent, sanitized error payloads across all routes and `frontend/src/api/client.js`.
- **Status Codes:** `400` validation/domain error, `401` unauthenticated/expired JWT, `403` RBAC/ownership/self-review violation, `404` resource missing, `422` Pydantic schema failure, `429` rate limit, `500` unexpected internal error (sanitized), `503` DB unavailable.

### C17 — Pagination & Filtering
- **Endpoints:** `GET /api/investigations` (`limit` 1..100 default 20, `offset` >=0, `search`, `status`, `robustness_status`, optional `workspace_id`), `GET /api/v1/audit/logs` (`limit` 1..200 default 50, `offset` >=0, `user_id`, `action_type`, `resource_id`, `status`).

### C18 — Persistence Boundaries
- **Purpose:** Clean separation between Janya's stateless analytical/AI functions and Amoolya's ORM persistence layer.
- **Boundary Rule:** Janya's `run_investigation_loop`, `sql_tool`, `robustness`, `decision_engine`, and analytical tools **MUST NOT write** to `investigations`, `investigation_turns`, `investigation_reviews`, `audit_logs`, or `users`. All persistence commits/rollbacks happen in `InvestigationService`, `AuditLogger`, and `data_ingestion.py` (Amoolya).

## Freeze and change control
Only C3/C4 additions are implemented and tested in CP0. C1/C2 and other existing schemas are source interfaces; all proposed additions C5–C18 require exact schema/route diff and TL approval before consumers depend on them. No speculative endpoints represented as available. C14 reviewer identity server-derived; C15 all roles require workspace/object checks. C16 sanitize errors. C17 pagination must not leak counts. C18 intelligence read-only; persistence owned by platform. Workspace selector is an untrusted ID, not permission. A2 must invalidate cached results and active requests on workspace switch. Schema introspection primary owner Amoolya; Janya defines filtering requirements and tests; TL resolves shared wiring.

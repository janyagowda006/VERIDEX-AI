# VERIDEX V2 — Parallel Development Roadmap (TASK P3)

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


---

## 1. Phase Review & Structural Reordering Notes

After inspecting the actual repository against the proposed J1–J10 and A1–A10 phases:
1. **Track A Adjustment:** `A4` (Alembic schema drift & migrations) must begin in **Wave 1 alongside `A1`** rather than waiting until after `A3`, because `A2` (Workspaces & DatasetRegistry) requires clean Alembic migrations without runtime `Base.metadata.create_all()`.
2. **Track A Adjustment:** `A6` (API base URL + login modal) is split so API base URL & `/api/tools/sql-schema` (`A6.1`) ship at `CP0/Wave 1` to unblock all live frontend testing, while full view wiring runs in `A7`/`A8`.
3. **Track J Adjustment:** `J2` (Evidence provenance & claim verification) and `J1` (SQL security) can execute immediately in Wave 1 without waiting for `A2` workspace models by accepting an explicit `allowed_tables` parameter (Contract C4).
4. **Scope Gating:** `J6` (Predictive churn) and `J7` (Document retrieval) are placed in Wave 4 (after `CP3`) and marked **Owner-Approval Gated** (`REQ-PRED-01`, `REQ-DOC-01`) so they never delay P0/P1 core product stability.

---

## 2. Track J — Janya (Core Intelligence Engineering)

| Phase | Task IDs | Summary & Key Deliverables | Priority | Est. Effort | Depends On | Checkpoint |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: |
| **J1: SQL Security & Isolation** | `J1.1`–`J1.3` | Enforce AST `exp.Table` allowlist (`allowed_tables` per Contract C4), block `Into`/`Merge`/`Pragma`/dangerous Postgres functions, remove raw wrap fallback, enforce 3s timeout (`SET LOCAL statement_timeout` & SQLite progress handler). | **P0** | 1.5d | CP0 | **CP1** |
| **J2: Evidence & Claim Verification** | `J2.1`–`J2.3` | Remove synthetic `ev_inf_*` fabrication; force `cl.is_supported=False` when `verify_answer()` fails; wire single-pass `prepare_regeneration_prompt()` retry; surface verification summary in `AskResponse`. | **P0** | 1.5d | CP1 | **CP2** |
| **J3: Gemini & Orchestration** | `J3.1`–`J3.3` | Pass `tool_def["parameters"]` schemas in `GeminiProvider`; inject `SYSTEM_PROMPT_V3`; fix empty response & max-turn `success=False`/`LIMIT_REACHED` termination; wire `C4` `allowed_tables` into `ToolRegistry`. | **P0** | 2.0d | J1, J2; test-only C4 until real A2 resolver at CP2 | **CP2** |
| **J4: Business Robustness Redesign** | `J4.1`–`J4.3` | Inspect and, if present, replace uniform `+/-10%` circular check in `_evaluate_orchestrated_robustness` with real scenarios (order status inclusion, leave-one-out outlier, discount sensitivity, criteria weight shift); keep `reassess_investigation` aligned. | **P0** | 2.0d | CP2 | **CP3** |
| **J5: Descriptive & Anomaly Analytics** | `J5.1`–`J5.2` | Generalize `driver_decomposition` for dynamic workspace datasets; implement deterministic `anomaly_detection` service & tool (Z-score/IQR/MAD with `FACT`/`DERIVED_FACT`). | **P1** | 2.5d | CP2 | **CP3** |
| **J6: Predictive Analytics (Gated)** | `J6.1`–`J6.2` | *Requires Gagandeep approval (`REQ-PRED-01`):* Deterministic customer churn risk & retention estimator with calibration bounds & non-causal disclaimer. | **P2** | 2.5d | CP3 + Owner Approval | **CP4** |
| **J7: Document Retrieval (Gated)** | `J7.1`–`J7.2` | *Requires Gagandeep approval (`REQ-DOC-01`):* Deterministic text/PDF chunking & BM25/keyword retrieval producing `FACT` excerpt evidence with citation offsets. | **P2** | 2.5d | CP3 + Owner Approval | **CP4** |
| **J8: Recommendation Intelligence** | `J8.1`–`J8.2` | Fix `DecisionEngine` question-intent alignment (minimize/decline vs maximize); standardize `rankings` keys (`candidate_id`, `rank`, `score`); remove hard-coded `CAMPAIGN_REGISTRY` assumptions from live paths. | **P1** | 1.5d | J4, J5 | **CP3** |
| **J9: Ground-Truth Benchmarking** | `J9.1`–`J9.2` | Fix `benchmark_dataset.json` schema values; upgrade `ResponseEvaluator` to score SQL tables, numerical ground truth, claim verification pass rate, and separate decision vs robustness agreement. | **P1** | 1.5d | CP3 | **CP4** |
| **J10: Intelligence Perf & Adversarial** | `J10.1`–`J10.2` | Adversarial prompt-injection/SQL-exfiltration suite, multi-turn latency profiling, edge-case robustness stress tests. | **P1** | 1.5d | CP4 | **CP5** |

---

## 3. Track A — Amoolya (Product & Platform Engineering)

| Phase | Task IDs | Summary & Key Deliverables | Priority | Est. Effort | Depends On | Checkpoint |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: |
| **A1: Auth, JWT & RBAC Hardening** | `A1.1`–`A1.4` | Fix `ENVIRONMENT` bypass in `deps.py`; eliminate hard-coded JWT fallback in `auth.py`; gate `password123` seeding to dev + add bootstrap CLI; lock down `/tools/decompose`, `/tools/campaign-impact`, `/verify`, `/review`, `/report`, `/metrics/summary`. | **P0** | 2.0d | CP0 (TL `config.py`) | **CP1** |
| **A4: DB Persistence & Migrations** | `A4.1`–`A4.3` | *(Started early in Wave 1)* Verify drift and repair via new forward migration (`investigation_audit_logs`, `review_status`); add next unused forward workspace/dataset revision; remove runtime `create_all()` from `deps.py`. | **P0** | 1.5d | CP0 | **CP1 / CP2** |
| **A2: Workspace & Dataset Access Control** | `A2.1`–`A2.3` | Implement `Workspace` & `DatasetRegistry` models, default workspace auto-assignment, `owner_id`/`workspace_id` isolation on investigations and `schema_introspection` (`AuthorizedDataContext` C4). | **P0** | 2.0d | A1, A4 | **CP2** |
| **A3: Real-World Ingestion & Datasets** | `A3.1`–`A3.3` | Multi-sheet Excel ingestion, persistent `GET /api/data-sources` & `DELETE /api/data-sources/{id}`, fix `row_count`/`column_count` mismatch, formula/encoding hardening. | **P1** | 2.0d | A2 | **CP2** |
| **A5: Human Approval Accountability** | `A5.1`–`A5.2` | Derive `reviewer_id` exclusively from `current_user.user_id`; enforce `REVIEWER`/`ADMIN` + anti-self-review; wire real approval/rejection/flagging state cleanly in API & `HumanReviewPanel`. | **P0** | 1.0d | A1 | **CP3 (preliminary RBAC CP1)** |
| **A6: Frontend API & Auth Integration** | `A6.1`–`A6.3` | Verify/harden existing `VITE_API_BASE_URL`, API client, SPA redirects, login and `/api/auth/me` session hydration; align `@veridex.ai` emails; remove `useMock=true` auto-run on boot. | **P0** | 2.0d | CP0, A1 | **CP1** |
| **A7: Live Frontend Views Wiring** | `A7.1`–`A7.6` | Replace hardcoded mock data in `HistoryView`, `DecisionsView`, `RobustnessView`, `InvestigationDetailView`, `OverviewView`, `DataSourcesView`, `SettingsView`; remove `dangerouslySetInnerHTML` XSS; fix `oxlint` warnings. | **P0** | 3.5d | A6, CP2, J4, J8 | **CP3** |
| **A8: Reporting, Exports & UX** | `A8.1`–`A8.2` | Wire live `exportInvestigationReport` (JSON/Markdown) across Detail/Decisions/Workspace views; wire interactive reassessment controls and loading/empty/error states. | **P1** | 1.5d | A7 | **CP4** |
| **A9: Operational Reliability & Security** | `A9.1`–`A9.3` | Request-ID middleware, structured JSON logs, login/ask rate limiting, `/ready` DB probe verification; preserve `/health` liveness, sanitized 500 error responses. | **P1** | 1.5d | CP3 | **CP4** |
| **A10: Browser E2E & CI Gates** | `A10.1`–`A10.2` | Playwright E2E suite covering login, upload, ask, evidence, robustness, approval, history, audit trail, export; configure GitHub Actions CI + async `httpx` integration tests. | **P1** | 2.0d | CP4 | **CP5** |

---

## 4. Technical Lead Responsibilities — Gagandeep (`TL0`–`TL5`)

| Phase | Tasks | Description | Gate |
| :--- | :--- | :--- | :---: |
| **TL0 (Pre-Parallel Prep)** | `FND-01`..`FND-05` | Finalize tested CP0 contracts/docs/dependency fixes and publish approved common SHA; preserve existing CORS, settings, schema aliases and Docker PORT; assign DB fail-fast to A4/A9. | **CP0** |
| **TL1–TL4 (Checkpoints)** | `CP1`–`CP4` | Review shared-file PRs (`routes.py`, `schemas/`, `conftest.py`), validate Alembic migrations, verify cross-track contracts, resolve merge conflicts between `v2/intelligence` and `v2/platform`. | **CP1–CP4** |
| **TL5 (Release Gate)** | `CP5` | Approve J6/J7 scope if included, run final security/E2E checklist, configure Render env vars (`ENVIRONMENT=production`, `JWT_SECRET`, `DATABASE_URL`, `LLM_API_KEY`, `FRONTEND_ORIGIN`, `VITE_API_BASE_URL`), approve merge to `main`. | **CP5** |

## Controlling execution order (supersedes old wave wording)
CP1: J1; A1 → A4.1–2 → A6. CP2: J2 → J3; A4.3 → A2 → A3. CP3: J4 → J5 → J8; A5 → A7. CP4: J9; A8 → A9; J6 only after data gate, J7 only after separate approval. CP5: J10/A10. Stop after every phase for TL approval. Existing auth/CORS/schema aliases/Docker PORT are preserved and verified, not rebuilt. A1 preliminary review RBAC; A5 final review. CP1 test-only C4; CP2 real resolver. TL00–12 tracker supersedes older TL0–5 and FND numbering.

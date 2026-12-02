# VERIDEX V2 — Janya Engineering Handoff Package (Track J: Core Intelligence Engineering)

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


**Developer:** Janya\
**Role:** Core Intelligence Engineering (Track J)\
**Branch:** `v2/intelligence` (branched from `v2/integration` after CP0 approval)\
**Technical Lead / Integration Owner:** Gagandeep\
**Peer Track:** Amoolya (`v2/platform` — Product & Platform Engineering)

---

## 1. Project Context & Objective
VERIDEX is an **Evidence-First AI Decision Intelligence** platform governed by:
$$\textbf{“AI for reasoning, code for correctness.”}$$
Your mission in V2 is to harden SQL safety and data isolation, eliminate hallucinated or fabricated evidence/claim states, fix Gemini tool schema & prompt injection, replace circular robustness calculations with genuine domain sensitivity checks, build descriptive/anomaly analytics, fix decision intent alignment, and establish scientific ground-truth benchmarking.

### Repository Identity (Verified Baseline)
- **Repo:** `https://github.com/janyagowda006/VERIDEX-AI`
- **Stack:** Python 3.14, FastAPI, SQLAlchemy 2.0, PostgreSQL 16 (SQLite in-memory for unit tests), SQLGlot 23, Pandas, `google-genai` 0.8.0.

---

## 2. Your Exact Module Ownership

### Exclusive Ownership (You Own & Edit Directly)
- `backend/app/ai/orchestrator.py`
- `backend/app/ai/prompts.py`
- `backend/app/ai/provider.py`
- `backend/app/ai/eval/` (`benchmark_dataset.json`, `evaluator.py`, `schemas.py`, `cli_eval.py`)
- `backend/app/tools/sql_tool.py`, `backend/app/tools/registry.py`
- `backend/app/services/evidence_assembler.py`, `evidence_calculations.py`, `claim_checker.py`
- `backend/app/services/driver_decomposition.py`, `campaign_impact.py`, `decision_engine.py`, `robustness.py`, `metrics.py`
- New services in Track J: `backend/app/services/anomaly_detection.py` (J5), and *if owner-approved*: `predictive_analytics.py` (J6), `document_retrieval.py` (J7)
- Intelligence test suites: `backend/tests/test_ai_*.py`, `test_sql_tool.py`, `test_evidence.py`, `test_decision_engine.py`, `test_claim_checker.py`, `test_driver_decomposition.py`, `test_campaign_impact.py`, `test_tool_orchestration.py`

### Explicit Exclusions (DO NOT MODIFY Directly)
- **NEVER modify** `frontend/**`, `backend/app/core/auth.py`, `backend/app/api/deps.py`, `backend/app/models/**`, `backend/alembic/**`, `backend/app/services/data_ingestion.py`, `investigation_service.py`, `report_exporter.py`, `audit_logger.py`.
- **NEVER modify TL-locked files** without a PR approved by Gagandeep: `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/db.py`, `backend/tests/conftest.py`, `backend/requirements.txt`.
- **Shared Coordination Files:** `backend/app/schemas/` (you may propose additive fields on `ai.py`, `evidence.py`, `decision.py`, `sql_tool.py`, `verification.py` via TL contract review) and `backend/app/api/routes.py` (only `/api/tools/*` and `/api/verify` endpoints via TL-coordinated PR).
- **Persistence Boundary (Contract C18):** Your intelligence code must NEVER write to `investigations`, `investigation_turns`, `investigation_reviews`, `audit_logs`, or `users`.

---

## 3. Shared Contracts & Dependencies on Amoolya
Read `docs/v2/SHARED_API_CONTRACTS.md` in full before coding. Key cross-track interfaces:
- **Contract C4 (`AuthorizedDataContext`):** Amoolya (`schema_introspection.py` / `deps.py`) provides `allowed_tables: tuple[str, ...]` scoped to the caller's workspace. Your `sql_tool.py` (`J1`) accepts a server-resolved C4 context (missing or empty context denies all, including tests; core access requires explicit flag and exact membership).
- **Contract C6 / C7 / C8 / C9 / C10 / C12 / C13:** Your schemas (`SQLQueryResult`, `EvidenceItem`, `ClaimEvidence`, `VerificationResponse`, `AskResponse`, `RobustnessCheck`, `DecisionAnalysis`) are consumed directly by Amoolya's React views and `ReportExporter`. Any additive fields must be optional with defaults.
- **Test Doubles Allowed During Early Development:** In `J1`/`J3` unit tests before `CP2`, use a test fixture `allowed_tables={"customers", "products", "orders", "order_items"}`. Never hardcode `allowed_tables` bypasses in production paths.

---

## 4. Phase-by-Phase Roadmap & Atomic Tasks

### Phase J1 — SQL Security & Analytical Data Isolation (P0 — Gate: CP1)
- **`J1.1` AST Table Allowlist:** In `backend/app/tools/sql_tool.py` (`validate_sql_safety`), walk all `exp.Table` nodes in the parsed SQLGlot AST. Require every referenced table (excluding CTE aliases defined in the query's `exp.With`) to exist in `allowed_tables`. Explicitly reject `users`, `investigations`, `investigation_turns`, `investigation_reviews`, `investigation_audit_logs`, `audit_logs`, `alembic_version`, `workspaces`, `dataset_registry`, `pg_*`, `sqlite_*`, and `information_schema` with `UNSAFE_SQL`.
- **`J1.2` Write/Function Hardening:** Block `exp.Into`, `exp.Merge`, `exp.Pragma`, `exp.Attach` (if parsed), CTE-wrapped DML, and dangerous PostgreSQL functions (`pg_sleep`, `pg_read_file`, `pg_ls_dir`, `lo_import`, `lo_export`, `dblink`). Remove the raw-string wrap fallback (`sql_tool.py:101-103`) — if SQLGlot re-serialization fails, fail closed with `SYNTAX_ERROR`.
- **`J1.3` Real Statement Timeout:** Execute `SET LOCAL statement_timeout = 3000` on PostgreSQL before running the query, and register a time-bounded `set_progress_handler` on SQLite connections (restoring `None` in `finally`). Verify `error_type == "TIMEOUT"`.

### Phase J2 — Evidence Provenance & Claim Verification (P0 — Gate: CP2)
- **`J2.1` Remove Fabricated Evidence:** In `backend/app/ai/orchestrator.py:257-278`, remove the fallback block that synthesizes `EvidenceItem(ev_inf_*)` with `is_supported=True` simply because inference keywords appear. Unsupported claims must remain `is_supported=False`.
- **`J2.2` Verification Override:** In `orchestrator.py:518-534, 579-590`, run `verify_answer()` on every candidate answer; if `verify_res.unverified` matches a claim sentence, **force `cl.is_supported = False`** even if the LLM included `[ev_fact_1]` bracket tags! Do not swallow verification errors silently.
- **`J2.3` Regeneration & Surface Verification:** When `verify_res.status == "FAIL"`, invoke `prepare_regeneration_prompt(verify_res)` for at most **1 bounded regeneration turn**, re-run `verify_answer()`, and store structured verification metrics (`status`, `verified_count`, `unverified_count`) in `AskResponse.metadata["verification_summary"]` (exact structure requires TL approval under C9).

### Phase J3 — Gemini Integration & Agent Orchestration (P0 — Gate: CP2)
- **`J3.1` Pass Parameter Schemas to Gemini:** Fix `backend/app/ai/provider.py:76-86` so `types.FunctionDeclaration` receives `parameters_json_schema=tool_def.get("parameters")` (verify exact `google-genai 0.8.0` keyword: `parameters` or `parameters_json_schema` against the installed SDK).
- **`J3.2` Activate `SYSTEM_PROMPT_V3`:** Pass `SYSTEM_PROMPT_V3.format(schema_context_text=schema_text)` into Gemini `GenerateContentConfig.system_instruction` (currently `prompts.py` is imported in `orchestrator.py:22` and ignored!).
- **`J3.3` Termination & `C4` Wiring:** In `provider.py:128`, return explicit `error` (not `"No text content generated."`) when Gemini returns neither tool call nor text. In `orchestrator.py:568-621`, max-turn exhaustion without an answer must set `success=False` and `metadata["limit_reached"]=True`. Pass `allowed_tables` (Contract C4) into `ToolRegistry.execute_tool()`.

### Phase J4 — Business Robustness Engine Redesign (P0 — Gate: CP3)
- **`J4.1` Eliminate CircularPerturbation:** Inspect current `_evaluate_orchestrated_robustness`; if present, replace uniform `+/-10%` scaling in `orchestrator.py:126-163` (which always triggers `>= 5%` `SENSITIVE` without testing rankings or assumptions).
- **`J4.2` Genuine Deterministic Scenarios:** Implement domain-grounded scenarios in `robustness.py` / `orchestrator.py`:
  1. **Order-status sensitivity:** Compare `Completed` vs `All` (including `Cancelled`/`Returned`) when operating on order/revenue queries.
  2. **Leave-one-out / top-entity outlier check:** Recompute top driver/candidate or mean after excluding the single largest contributor (`evaluate_outlier_sensitivity`).
  3. **Discount / margin perturbation:** Evaluate net vs gross (0% discount) or multi-criteria weight perturbation when multiple metrics exist.
  4. **Ensure `reassess_investigation` (`InvestigationService`)** delegates cleanly to the redesigned non-circular logic (`Contract C12`).

### Phase J5 — Descriptive Analytics & Anomaly Detection (P1 — Gate: CP3)
- **`J5.1` Dynamic Dataset Analytics:** Generalize descriptive/variance tooling (`driver_decomposition.py` / new helper) so uploaded CSV/Excel workspace datasets with numeric + date/category columns can be decomposed without failing on missing `orders`/`customers` joins.
- **`J5.2` Anomaly Detection Service & Tool:** Implement `backend/app/services/anomaly_detection.py` using deterministic statistical methods (Modified Z-score / MAD & IQR on grouped/time-series data), register in `ToolRegistry`, and expose `POST /api/tools/anomaly-detect` (authenticated via Contract C2).

### Phase J6 — Predictive Analytics & Churn *(OWNER APPROVAL REQUIRED — P2 / Gate: CP4)*
- **DO NOT START without explicit written approval from Gagandeep on `REQ-PRED-01`.**
- If approved: deterministic RFM / logistic churn propensity scoring with holdout validation metrics, sample-size guards ($N \ge 30$), and mandatory non-causal limitations.

### Phase J7 — Document Retrieval & Grounding *(OWNER APPROVAL REQUIRED — P2 / Gate: CP4)*
- **DO NOT START without explicit written approval from Gagandeep on `REQ-DOC-01`.**
- If approved: deterministic text/PDF chunking + BM25/keyword retrieval returning `FACT` document evidence items with filename, chunk ID, and offset metadata.

### Phase J8 — Business Recommendation Intelligence (P1 — Gate: CP3)
- **`J8.1` Question-Intent Alignment:** Fix `DecisionEngine.analyze_decision()` (`decision_engine.py:612-642`) so decline/lowest/worst questions rank ascending and do not blindly label the highest value `"Prioritize ..."` with a trivial `> 0` criterion.
- **`J8.2` Standardized Rankings & Campaign Registry Guard:** Ensure every item in `rankings` includes `candidate_id`, `rank`, `score`, and `details` (Contract C13). Ensure `CAMPAIGN_REGISTRY` synthetic demo data in `campaign_impact.py` is clearly gated/disclaimed and never triggered for unrelated business datasets.

### Phase J9 — Ground-Truth Benchmarking & Scientific Evaluation (P1 — Gate: CP4)
- **`J9.1` Fix Benchmark Dataset:** Update `backend/app/ai/eval/benchmark_dataset.json` to match actual `generate_data.py` schema (`Hardware`, `Software`, `Cloud Services`, `Support`; `North`, `South`, `East`, `West`; `Online`, `Retail`, `Partner`) and add real expected SQL result assertions.
- **`J9.2` Upgrade Evaluator:** Update `ResponseEvaluator` in `evaluator.py` to evaluate `expected_tables`, numerical ground-truth accuracy, claim verification `PASS` rate, and separate `decision_agreement` from `robustness_agreement`.

### Phase J10 — Performance, Security & Adversarial Testing (P1 — Gate: CP5)
- **`J10.1` Adversarial Suite:** Add comprehensive tests for prompt injection via data values, SQL exfiltration attempts, numeric hallucination recovery, and latency bounds.

---

## 5. Security Requirements & Testing Standards
- **Test Runner:** Use the PowerShell baseline procedure in the Technical Lead Integration Guide. Avoid synchronous `TestClient(app)` in new tests on Windows Python 3.14; use `httpx.AsyncClient(transport=httpx.ASGITransport(app=app))` for ASGI tests (ADR-008).
- **Mandatory Reporting:** Record exact commands run, exact pass/fail/deselected counts, and never claim an untested path passes.

---

## 6. Phase Completion Report Format
At the end of every phase (`J1`–`J10`), report:
1. Phase & Task IDs completed
2. Files modified (with line ranges)
3. Shared contracts touched/verified
4. Exact test commands run and verbatim pass/fail output
5. Blockers, open risks, and readiness for checkpoint PR (`v2/intelligence -> v2/integration`)

## Controlling reconciliation notes (override historical task wording)
V1 anchor adeffd8; CP0 candidate has 483 backend tests (36 new C3/C4) and final 30 frontend tests. Start only after TL supplies approved CP0 SHA and assigned branch. Existing source locations/line numbers in old task descriptions are navigation hints; inspect current implementation first. Do not duplicate existing JWT startup, CORS, schema alias, login or Docker PORT features. C3/C4 implemented exactly in authorization.py; no changes without TL. Missing/empty C4 denies all. Core flag false; exact membership required. Reserved campaign names are not actual native tables. All route/schema/config/manifest changes are TL-owned; submit minimal patch request. No production mock or synthetic fallback. No editing applied migrations. Use new forward revisions and quarantine unknown legacy ownership. Use local regression procedure in TL guide; prior Windows hang not reproduced. Preserve /health liveness and /ready readiness. Multi-workspace approved; prediction conditional on adequate data and TL evidence review; RAG separate approval; OCR/connectors/TS deferred. Stop after each phase and report exact evidence; do not push/merge/deploy without approval.

Execution order: J1 → J2 → J3 → J4 → J5 → J8 → J9 → conditional J6/J7 → J10. Follow checkpoint gates; no phase starts automatically.

## Additional CP0 acceptance tasks
J1: enforce scoped AST resolution including CTE shadowing and qualified/system schemas, positive function policy, database read-only role, bounded explicit LIMIT and fetch size, actual timeout and sanitized errors. Test missing/empty C4 and cross-workspace denial; fixtures must explicitly construct C4. J2: coordinate real evidence metadata with A7. J10: verify resource bounds and adversarial tests. See BASELINE_AUDIT F01–F11.

# VERIDEX V2 — Release Acceptance Criteria

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.


VERIDEX V2 may be promoted to `main` and deployed to production ONLY when **every** mandatory criterion below is verified with actual observed execution evidence (never inferred or mocked).

---

## 1. Security & Access Control Gates (Zero Exceptions)
- [ ] **No Auth Bypass:** `ENVIRONMENT=production` enforced; unauthenticated requests to any protected endpoint return `401`; `X-Veridex-Mock-*` headers are completely ignored.
- [ ] **No Hard-Coded Secrets:** `JWT_SECRET` required via environment (`>= 32` chars); startup aborts if missing or set to dev defaults.
- [ ] **No Insecure Demo Seeding in Production:** `password123` demo users are never seeded when `ENVIRONMENT=production`.
- [ ] **100% Endpoint Auth Coverage:** Only `/`, `/health`, sanitized `/ready`, and `/api/auth/login` are public application endpoints; allow necessary CORS preflight and disable/restrict production API documentation. Public readiness must not disclose secrets or internal details. `/api/tools/*`, `/api/verify`, `/api/data-sources/*`, `/api/investigations/*`, `/api/ask`, `/api/v1/audit/logs` all require valid JWT + RBAC.
- [ ] **Anti-Spoofing & Self-Review:** `reviewer_id` derived strictly from JWT `current_user.user_id`; `owner_id == reviewer_id` returns `403`.
- [ ] **Workspace & SQL Isolation:** `sql_query` AST enforces table allowlist (`allowed_tables` per workspace), blocks internal tables (`users`, `investigations*`, `audit_logs`, `alembic_version`, system catalogs), blocks dangerous SQL functions, and enforces a 3-second statement timeout.

## 2. AI Truthfulness & Analytical Correctness Gates
- [ ] **Gemini Integration Real:** `GeminiProvider` passes full tool `parameters` JSON schemas and `SYSTEM_PROMPT_V3`; empty responses and max-turn exhaustion cannot masquerade as `success=True`.
- [ ] **Claim Verification Gated:** Every numerical claim is checked by `verify_answer()`. Failed claims cannot be marked `is_supported=True`; synthetic `ev_inf_*` fabrication is removed; regeneration triggers once on failure.
- [ ] **Non-Circular Robustness:** `RobustnessEngine` evaluates real scenarios (order statuses, leave-one-out outliers, discounts, criteria weights) and produces verifiable `STABLE`, `SENSITIVE`, or `INSUFFICIENT_EVIDENCE`.
- [ ] **Scientific Evaluation:** `benchmark_dataset.json` matches actual database schema values; `ResponseEvaluator` checks SQL tables, numerical ground truth, and distinct decision vs robustness agreement.

## 3. Data, Persistence & Migrations Gates
- [ ] **Alembic Clean State:** `alembic upgrade head` creates the complete schema (`users`, `workspaces`, `dataset_registry`, `customers`, `products`, `orders`, `order_items`, `investigations`, `investigation_turns`, `investigation_reviews`, `investigation_audit_logs`, `audit_logs`) with zero drift against SQLAlchemy models.
- [ ] **Fail-Fast Production DB:** `ENVIRONMENT=production` fails startup loudly if PostgreSQL is unreachable (no silent SQLite fallback).
- [ ] **Multi-Format Upload:** CSV and multi-sheet Excel uploads persist in `dataset_registry` scoped to workspace, survive browser reload, and can be listed and deleted.

## 4. Frontend & End-to-End Integration Gates
- [ ] **Zero Prototype Mock Views:** `HistoryView`, `DecisionsView`, `RobustnessView`, `InvestigationDetailView`, `OverviewView`, `DataSourcesView`, and `SettingsView` operate strictly on live backend data in live mode.
- [ ] **Real Login & RBAC UX:** Users authenticate via `LoginModal` (`POST /api/auth/login`), hydrate via `GET /api/auth/me`, and cannot perform cosmetic approvals in `DecisionsView`.
- [ ] **XSS & Lint Hygiene:** Zero `dangerouslySetInnerHTML` on untrusted/dynamic SQL; `npm run lint` passes with `0` errors; `npm run build` succeeds.
- [ ] **Render Cross-Origin Verified:** CORS allows `https://veridex-frontend-geye.onrender.com`; `VITE_API_BASE_URL` points to `https://veridex-backend-wfll.onrender.com`; SPA `_redirects` prevents refresh 404s.

## 5. Quality & CI Gates
- [ ] Full backend `pytest` suite passes 100% on CI (no skipped security tests).
- [ ] Playwright browser E2E suite passes end-to-end against PostgreSQL + FastAPI + built frontend.
- [ ] `pip-audit` and `npm audit` executed in networked CI with zero unresolved Critical/High vulnerabilities.

## Evidence rules and final gate
Current 483 backend / 30 frontend results are local mock/SQLite baseline only. Require full merged SHA tests, PostgreSQL fresh and upgrade migrations with backup/backfill, real Gemini bounded tool loop, browser cross-origin and two-user workspace isolation, Python 3.12 Docker boot, readiness failure, no production mock/default users, verified review/export audit, dependency scan disposition, CI and explicit TL release approval. No unresolved critical/high exploitable findings. Document any accepted non-exploitable advisory with evidence and owner. Conditional features excluded unless gate passed; no fake predictions or retrieval. No deployment or main merge before approval.

- [ ] **Tenant isolation:** Missing/empty C4 denies all; core flag and exact membership required; server-resolved membership and registry, positive AST allowlist and read-only DB permissions; test cross-workspace access for every route/tool/export.

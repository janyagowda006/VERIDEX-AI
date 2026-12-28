# VERIDEX V2 — Architecture decision records

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

| ADR | Decision | Verification / owner |
|---|---|---|
| 001 | Preserve FastAPI, PostgreSQL, React JS/JSX, custom single investigator/tool loop; no rewrite | TL, all phases |
| 002 | Production PostgreSQL only, bounded connect timeout, no silent SQLite fallback; migrations separate | TL/A4/A9, PG failure tests |
| 003 | JWT_SECRET canonical; JWT_ACCESS_TOKEN_EXPIRE_MINUTES canonical; production mock and demo seeding forbidden | A1, negative auth tests |
| 004 | Preserve existing CORS middleware and FRONTEND_ORIGIN setting; exact production origins, no wildcard credentials | TL/A6, browser preflight |
| 005 | SQL AST positive allowlist, approved functions, bounded rows/time, read-only DB role, fixed schema/search path | J1, adversarial PG tests |
| 006 | Workspace membership and dataset registry resolve C3/C4 server-side; immutable contracts, no default grants | A2/J1, cross-tenant tests |
| 007 | Code verifies claims; unsupported claims not approved; independent robustness recomputation | J2/J4/A5 |
| 008 | Windows Python 3.14.4 reference passed 483 tests; Python 3.13 blocked by policy; production 3.12 separate | TL, preserve snapshot, no security bypass |
| 009 | Forward-only migrations, explicit backup and backfill; unknown ownership quarantined | A4 |
| 010 | Real Gemini only in production; test doubles isolated; no fake UI data | J3/A7 |
| 011 | Multi-workspace included; predictive conditional on data; RAG separately approved; OCR/connectors/TS deferred | TL |

Changes require TL review, rationale, alternatives, compatibility and test evidence. No new config aliases, duplicate routes or wholesale framework migration. Existing /health and /ready remain distinct.

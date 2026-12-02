# VERIDEX V2 — Module ownership matrix

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

Paths relative to repository root. Existing files verified against archive; new files are proposals.
| Owner | Exclusive or primary modules |
|---|---|
| Janya | backend/app/ai/**; backend/app/tools/**; services/evidence_assembler.py, evidence_calculations.py, claim_checker.py, driver_decomposition.py, campaign_impact.py, decision_engine.py, robustness.py, metrics.py; new anomaly_detection.py and approved predictive/retrieval services; intelligence tests |
| Amoolya | backend/app/core/auth.py; backend/app/api/deps.py; backend/app/models/**; backend/alembic/**; services/data_ingestion.py, schema_introspection.py, investigation_service.py, report_exporter.py, audit_logger.py; frontend/src/**, frontend/public/**, frontend/e2e/**; platform tests |
| TL | backend/app/main.py, core/config.py, core/db.py, api/routes.py, schemas/** (including authorization.py), tests/conftest.py, requirements.txt, frontend/package.json and lockfile, Dockerfiles, CI, docs/v2/** |

Shared routes and schemas: propose minimal patch with endpoint/field, owner, consumer, compatibility and tests; TL applies or explicitly delegates exact hunks. No concurrent direct edits to shared files. Janya owns SQL policy; Amoolya owns schema discovery implementation and registry; both test the interface. Intelligence never writes platform persistence. New dependencies, migration revisions and cross-track changes need TL approval. Do not edit existing tests merely to pass; justify changed expectations for intentional security changes. No production mocks.

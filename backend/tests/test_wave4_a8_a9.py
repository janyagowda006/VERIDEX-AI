"""
VERIDEX-AI V2 — Track A Wave 4 (A8 Reporting/Exports & A9 Operational Reliability/Security) tests.
"""

import json
import logging
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.core.logging import (
    JsonLogFormatter,
    SlidingWindowRateLimiter,
    redact_sensitive,
    request_id_var,
    sanitize_request_id,
)
from app.main import create_app
from app.models import Base
from app.models.investigation import Investigation
from app.services.report_exporter import ReportExporter


@pytest.fixture
def mem_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


# =============================================================================
# A8 — FAITHFUL REPORTING & EXPORTS
# =============================================================================


def test_a8_report_exporter_preserves_verification_limitations_and_robustness(mem_db):
    inv = Investigation(
        investigation_id="inv_a8_full",
        question="Which region should we prioritize?",
        status="COMPLETED",
        review_status="PENDING",
        robustness_status=None,  # Must NOT default to STABLE!
        owner_id="usr_owner_a8",
        workspace_id="ws_a8",
        result_json=json.dumps({
            "claims": [
                {
                    "claim_id": "c1",
                    "claim_text": "North revenue is 4800.",
                    "evidence_type": "FACT",
                    "is_supported": True,
                    "evidence_ids": ["ev_fact_1"],
                },
                {
                    "claim_id": "c2",
                    "claim_text": "Invented revenue is 99999.",
                    "evidence_type": "FACT",
                    "is_supported": False,
                    "evidence_ids": [],
                },
            ],
            "evidence": [
                {
                    "evidence_id": "ev_fact_1",
                    "evidence_type": "FACT",
                    "description": "Completed net revenue by region.",
                    "source": {"sql": "SELECT region, 4800 AS rev", "query_hash": "hash123"},
                    "limitations": ["Cancelled orders excluded."],
                }
            ],
            "analysis": {
                "recommendation": {
                    "action_title": "Prioritize North",
                    "rationale": "Highest verified net revenue.",
                    "supporting_evidence_ids": ["ev_fact_1"],
                    "limitations": ["Concentration risk >= 50%."],
                },
                "robustness": {
                    "status": "SENSITIVE",
                    "explanation": "Top contributor accounts for 50% share.",
                    "alternate_scenarios": [
                        {"scenario_name": "exclude_largest_contributor", "is_recommendation_changed": True}
                    ],
                },
            },
        }),
    )
    mem_db.add(inv)
    mem_db.commit()

    payload = ReportExporter.export_as_json(mem_db, "inv_a8_full")
    assert payload["investigation"]["robustness_status"] == "INSUFFICIENT_EVIDENCE"
    assert payload["investigation"]["review_status"] == "PENDING"
    assert payload["investigation"]["owner_id"] == "usr_owner_a8"
    assert payload["investigation"]["workspace_id"] == "ws_a8"
    assert payload["export_warnings"] == []

    md = ReportExporter.export_as_markdown(mem_db, "inv_a8_full")
    assert "Review Status:** `PENDING`" in md
    assert "SUPPORTED" in md
    assert "UNSUPPORTED" in md
    assert "ev_fact_1" in md
    assert "Cancelled orders excluded." in md
    assert "Concentration risk >= 50%." in md
    assert "exclude_largest_contributor" in md
    assert "CHANGED" in md


def test_a8_report_exporter_flags_corrupt_json_instead_of_swallowing(mem_db):
    inv = Investigation(
        investigation_id="inv_a8_badjson",
        question="Corrupt payload check",
        status="COMPLETED",
        review_status="PENDING",
        result_json="{not valid json",
    )
    mem_db.add(inv)
    mem_db.commit()

    payload = ReportExporter.export_as_json(mem_db, "inv_a8_badjson")
    assert len(payload["export_warnings"]) == 1
    assert "could not be parsed" in payload["export_warnings"][0]

    md = ReportExporter.export_as_markdown(mem_db, "inv_a8_badjson")
    assert "Export Warnings:" in md


# =============================================================================
# A9 — OBSERVABILITY, REDACTION, RATE LIMITING, SANITIZED 500 & HEALTH
# =============================================================================


def test_a9_secret_redaction_and_json_log_formatter():
    raw = (
        "Authorization: Bearer abcdef1234567890 token "
        "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1MSJ9.abcdef123456 "
        "password=SuperSecret!1 api_key=AIzaSySecretKey123 "
        "postgresql+psycopg2://appuser:dbpass123@db.internal:5432/veridex"
    )
    cleaned = redact_sensitive(raw)
    assert "abcdef1234567890" not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "SuperSecret!1" not in cleaned
    assert "AIzaSySecretKey123" not in cleaned
    assert "dbpass123" not in cleaned
    assert "[REDACTED]" in cleaned

    tok = request_id_var.set("req-test-42")
    try:
        rec = logging.LogRecord("veridex.test", logging.INFO, __file__, 1, raw, (), None)
        line = JsonLogFormatter().format(rec)
        parsed = json.loads(line)
        assert parsed["request_id"] == "req-test-42"
        assert "SuperSecret!1" not in parsed["message"]
    finally:
        request_id_var.reset(tok)


def test_a9_request_id_propagation_and_sanitization():
    app = create_app(environment="test")
    client = TestClient(app)

    r1 = client.get("/health", headers={"X-Request-ID": "valid-req_123.abc"})
    assert r1.status_code == 200
    assert r1.headers.get("X-Request-ID") == "valid-req_123.abc"

    r2 = client.get("/health", headers={"X-Request-ID": "bad\r\ninjected<script>"})
    assert r2.status_code == 200
    assert r2.headers.get("X-Request-ID") != "bad\r\ninjected<script>"
    assert sanitize_request_id("bad header!") is None


def test_a9_rate_limiting_returns_429_with_retry_after():
    app = create_app(environment="test")
    app.state.login_rate_limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
    client = TestClient(app)

    # First 2 requests pass through to auth handler (422 invalid body is fine — not rate-limited)
    r1 = client.post("/api/auth/login", json={})
    r2 = client.post("/api/auth/login", json={})
    r3 = client.post("/api/auth/login", json={})
    assert r1.status_code != 429
    assert r2.status_code != 429
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers
    assert "X-Request-ID" in r3.headers


def test_a9_sanitized_unhandled_500_and_ready_db_failure():
    app = create_app(environment="test")

    @app.get("/_test_boom")
    def boom():
        raise RuntimeError("SECRET_DB_PASSWORD=topsecret SELECT * FROM users")

    def broken_db():
        class _BadSession:
            def execute(self, *_a, **_kw):
                raise RuntimeError("psycopg2://user:leak@prod-host/db")
        yield _BadSession()

    app.dependency_overrides[get_db] = broken_db
    client = TestClient(app, raise_server_exceptions=False)
    try:
        r_500 = client.get("/_test_boom")
        assert r_500.status_code == 500
        assert r_500.json()["detail"] == "Internal server error"
        assert "topsecret" not in r_500.text
        assert "SELECT * FROM users" not in r_500.text
        assert "request_id" in r_500.json()

        r_ready = client.get("/ready")
        assert r_ready.status_code == 503
        assert "leak" not in r_ready.text
        assert r_ready.json()["database"] == "disconnected"
    finally:
        app.dependency_overrides.pop(get_db, None)

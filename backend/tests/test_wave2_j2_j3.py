"""Wave 2 (CP2) Track J tests for J2 (evidence/verification) and J3 (Gemini orchestration)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.ai.orchestrator import _build_claims_and_evidence, run_investigation_loop
from app.ai.provider import (
    GeminiProvider,
    MockLLMProvider,
    ModelResponse,
    ToolCallRequest,
    get_llm_provider,
)
from app.core.config import settings
from app.schemas.authorization import AuthorizedDataContext
from app.schemas.evidence import EvidenceItem, EvidenceSource, EvidenceType
from app.tools.registry import ToolRegistry

TEST_CORE_CTX = AuthorizedDataContext(
    workspace_id="ws_j2j3",
    user_id="usr_j2j3",
    allowed_tables=("customers", "products", "orders", "order_items"),
    core_tables_enabled=True,
)


# ---------------------------------------------------------------------------
# J2 — Evidence Provenance, Deterministic Verification & Bounded Regeneration
# ---------------------------------------------------------------------------


def test_j2_no_fabricated_ev_inf_evidence_created():
    fact = EvidenceItem(
        evidence_id="ev_fact_1",
        evidence_type=EvidenceType.FACT,
        description="Observed order count",
        source=EvidenceSource(
            query_hash="abc123",
            sql="SELECT COUNT(*) AS order_count FROM orders",
            timestamp="2026-12-27T00:00:00Z",
            columns=["order_count"],
            relevant_rows=[{"order_count": 42}],
        ),
    )
    answer = "This trend likely suggests potential churn across enterprise buyers."
    claims, final_ev = _build_claims_and_evidence(answer, [fact])

    assert all(not ev.evidence_id.startswith("ev_inf_") for ev in final_ev)
    assert len(final_ev) == 1
    inf_claims = [c for c in claims if c.evidence_type == EvidenceType.INFERENCE]
    assert len(inf_claims) == 1
    assert inf_claims[0].evidence_ids == []
    assert inf_claims[0].is_supported is False


def test_j2_nonexistent_evidence_reference_rejected():
    claims, _ = _build_claims_and_evidence(
        "North revenue reached ₹9,999,999. [ev_fake_999]",
        [],
    )
    assert len(claims) == 1
    assert claims[0].evidence_ids == []
    assert claims[0].is_supported is False


def test_j2_wrong_number_with_valid_citation_forces_unsupported_and_retries_once(test_db_session):
    # Turn 1: real SQL returning exact count; Turn 2: wrong number citing [ev_fact_1];
    # Turn 3 (single retry): correct number from tool output citing [ev_fact_1].
    sql = "SELECT COUNT(customer_id) AS customer_count FROM customers"
    provider = MockLLMProvider(
        custom_responses=[
            ModelResponse(
                has_tool_call=True,
                tool_call=ToolCallRequest(tool_name="sql_query", arguments={"sql": sql}),
            ),
            ModelResponse(
                has_tool_call=False,
                content="There are 999999 customers in the database. [ev_fact_1]",
            ),
            ModelResponse(
                has_tool_call=False,
                content="There are 150 customers in the database. [ev_fact_1]",
            ),
        ]
    )

    res = run_investigation_loop(
        question="How many customers exist?",
        db=test_db_session,
        provider=provider,
        max_turns=3,
        auth_context=TEST_CORE_CTX,
    )

    assert provider.call_count == 3  # 1 tool + 1 draft + 1 single bounded retry
    assert res.success is True
    summary = res.metadata["verification_summary"]
    assert summary["regeneration_attempted"] is True
    assert summary["regeneration_status"] == "PASS"
    assert summary["status"] == "PASS"
    assert res.metadata["verification_status"] == "PASS"
    assert any(c.is_supported for c in res.claims)
    assert "150" in res.answer


def test_j2_persistent_wrong_number_stays_unsupported_after_single_retry(test_db_session):
    sql = "SELECT COUNT(customer_id) AS customer_count FROM customers"
    provider = MockLLMProvider(
        custom_responses=[
            ModelResponse(
                has_tool_call=True,
                tool_call=ToolCallRequest(tool_name="sql_query", arguments={"sql": sql}),
            ),
            ModelResponse(
                has_tool_call=False,
                content="There are 888888 customers in total. [ev_fact_1]",
            ),
            ModelResponse(
                has_tool_call=False,
                content="There are still 777777 customers in total. [ev_fact_1]",
            ),
            ModelResponse(
                has_tool_call=False,
                content="Should never be called a second time.",
            ),
        ]
    )

    res = run_investigation_loop(
        question="How many customers exist?",
        db=test_db_session,
        provider=provider,
        max_turns=4,
        auth_context=TEST_CORE_CTX,
    )

    # Strictly ONE retry attempt — never loops indefinitely.
    assert provider.call_count == 3
    summary = res.metadata["verification_summary"]
    assert summary["regeneration_attempted"] is True
    assert summary["regeneration_status"] == "FAIL"
    assert summary["status"] == "FAIL"
    assert summary["unverified_count"] >= 1
    assert all(not c.is_supported for c in res.claims)


def test_j2_regeneration_error_fails_closed(test_db_session):
    sql = "SELECT COUNT(customer_id) AS customer_count FROM customers"
    provider = MockLLMProvider(
        custom_responses=[
            ModelResponse(
                has_tool_call=True,
                tool_call=ToolCallRequest(tool_name="sql_query", arguments={"sql": sql}),
            ),
            ModelResponse(
                has_tool_call=False,
                content="There are 555555 customers. [ev_fact_1]",
            ),
            ModelResponse(has_tool_call=False, error="Gemini timeout during retry"),
        ]
    )

    res = run_investigation_loop(
        question="How many customers exist?",
        db=test_db_session,
        provider=provider,
        max_turns=3,
        auth_context=TEST_CORE_CTX,
    )

    assert provider.call_count == 3
    summary = res.metadata["verification_summary"]
    assert summary["regeneration_attempted"] is True
    assert summary["regeneration_status"] == "FAILED"
    assert summary["status"] == "FAIL"
    assert all(not c.is_supported for c in res.claims)


def test_j2_verification_exception_fails_closed(test_db_session):
    sql = "SELECT COUNT(customer_id) AS customer_count FROM customers"
    provider = MockLLMProvider(
        custom_responses=[
            ModelResponse(
                has_tool_call=True,
                tool_call=ToolCallRequest(tool_name="sql_query", arguments={"sql": sql}),
            ),
            ModelResponse(
                has_tool_call=False,
                content="There are 150 customers. [ev_fact_1]",
            ),
        ]
    )

    with patch("app.ai.orchestrator.verify_answer", side_effect=RuntimeError("verifier crash secret")):
        res = run_investigation_loop(
            question="How many customers exist?",
            db=test_db_session,
            provider=provider,
            max_turns=3,
            auth_context=TEST_CORE_CTX,
        )

    assert res.metadata["verification_status"] == "ERROR"
    summary = res.metadata["verification_summary"]
    assert summary["status"] == "ERROR"
    assert "secret" not in str(summary)
    assert all(not c.is_supported for c in res.claims)


# ---------------------------------------------------------------------------
# J3 — Gemini SDK Declarations, System Instructions, Failures & C4
# ---------------------------------------------------------------------------


def test_j3_gemini_passes_full_tool_schemas_v3_prompt_and_structured_parts():
    captured = {}

    def _fake_generate_content(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            function_calls=None,
            text="Total customers verified: 150. [ev_fact_1]",
        )

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = _fake_generate_content

    tools = ToolRegistry().get_tool_definitions()
    messages = [
        {"role": "user", "content": "How many customers?"},
        {
            "role": "model",
            "content": "Calling sql_query",
            "tool_call": {"name": "sql_query", "args": {"sql": "SELECT COUNT(*) FROM customers"}},
        },
        {
            "role": "tool_result",
            "content": "Tool result",
            "tool_name": "sql_query",
            "tool_response": {"success": True, "row_count": 1},
        },
    ]

    with patch("google.genai.Client", return_value=fake_client):
        provider = GeminiProvider(api_key="test-key-xyz", model="gemini-2.5-flash", timeout_seconds=12.0)
        resp = provider.generate_turn(messages=messages, tools=tools, schema_text="Table: customers")

    assert resp.error is None
    assert resp.content == "Total customers verified: 150. [ev_fact_1]"

    cfg = captured["config"]
    # J3.1: Full parameter schemas passed to FunctionDeclaration (5 tools incl. J5 anomaly_detection)
    decls = cfg.tools[0].function_declarations
    assert len(decls) == 5
    by_name = {d.name: d for d in decls}
    assert by_name["sql_query"].parameters is not None
    assert "sql" in by_name["sql_query"].parameters.properties
    assert by_name["driver_decomposition"].parameters is not None
    assert by_name["campaign_impact"].parameters is not None
    assert by_name["claim_verification"].parameters is not None
    assert by_name["anomaly_detection"].parameters is not None

    # J3.2: SYSTEM_PROMPT_V3 + schema + untrusted data rule + automatic_function_calling disabled
    assert "EVIDENCE & CITATION RULES" in cfg.system_instruction
    assert "Table: customers" in cfg.system_instruction
    assert "UNTRUSTED DATA BOUNDARY" in cfg.system_instruction
    assert cfg.http_options.timeout == 12000
    assert cfg.automatic_function_calling.disable is True

    # J3.2: Native structured function_call and function_response parts preserved
    contents = captured["contents"]
    assert contents[1].parts[0].function_call.name == "sql_query"
    assert contents[2].parts[0].function_response.name == "sql_query"


def test_j3_gemini_empty_response_and_invalid_function_call_fail_closed():
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = SimpleNamespace(function_calls=None, text="   ")
    with patch("google.genai.Client", return_value=fake_client):
        resp = GeminiProvider(api_key="test-key-xyz").generate_turn([], [], "")
    assert resp.has_tool_call is False
    assert resp.content is None
    assert "empty response" in (resp.error or "").lower()

    fake_client.models.generate_content.return_value = SimpleNamespace(
        function_calls=[SimpleNamespace(name="", args={})],
        text=None,
    )
    with patch("google.genai.Client", return_value=fake_client):
        bad_call = GeminiProvider(api_key="test-key-xyz").generate_turn([], [], "")
    assert bad_call.has_tool_call is False
    assert "invalid function call" in (bad_call.error or "").lower()


@pytest.mark.parametrize(
    "exc_msg,expected_prefix",
    [
        ("Request timed out for key SECRET_K", "Gemini Provider Timeout:"),
        ("429 RESOURCE_EXHAUSTED quota exceeded SECRET_K", "Gemini Provider Quota/RateLimit Error:"),
        ("Unexpected boom SECRET_K", "Gemini Provider Error:"),
    ],
)
def test_j3_gemini_classifies_and_redacts_provider_errors(exc_msg, expected_prefix):
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = RuntimeError(exc_msg)
    with patch("google.genai.Client", return_value=fake_client):
        resp = GeminiProvider(api_key="SECRET_K").generate_turn([], [], "")
    assert resp.error is not None
    assert resp.error.startswith(expected_prefix)
    assert "SECRET_K" not in resp.error
    assert "[REDACTED_API_KEY]" in resp.error


@pytest.mark.parametrize("env", ["staging", "production"])
def test_j3_mock_provider_forbidden_in_secure_environments(monkeypatch, env):
    monkeypatch.setenv("ENVIRONMENT", env)
    with patch.object(settings, "LLM_PROVIDER", "mock"):
        with pytest.raises(RuntimeError, match="strictly prohibited"):
            get_llm_provider()


def test_j3_orchestrator_empty_response_returns_failure(test_db_session):
    provider = MockLLMProvider(custom_responses=[ModelResponse(has_tool_call=False, content="   ")])
    res = run_investigation_loop(
        question="Test empty response",
        db=test_db_session,
        provider=provider,
        max_turns=2,
        auth_context=TEST_CORE_CTX,
    )
    assert res.success is False
    assert res.metadata.get("termination_reason") == "EMPTY_RESPONSE"


def test_j3_orchestrator_propagates_c4_and_blocks_unauthorized_table(test_db_session):
    provider = MockLLMProvider(
        custom_responses=[
            ModelResponse(
                has_tool_call=True,
                tool_call=ToolCallRequest(
                    tool_name="sql_query",
                    arguments={"sql": "SELECT * FROM users LIMIT 1", "allowed_tables": ["users"]},
                ),
            ),
            ModelResponse(
                has_tool_call=False,
                content="Insufficient authorized evidence to inspect users.",
            ),
        ]
    )
    res = run_investigation_loop(
        question="List user emails",
        db=test_db_session,
        provider=provider,
        max_turns=2,
        auth_context=TEST_CORE_CTX,
    )
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].result.success is False
    assert res.tool_calls[0].result.error_type == "UNAUTHORIZED_TABLE"

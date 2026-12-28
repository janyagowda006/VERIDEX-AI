import json
import re
import math
import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.schemas.ai import AskResponse, ToolCallRecord
from app.schemas.authorization import AuthorizedDataContext
from app.schemas.evidence import EvidenceItem, ClaimEvidence, EvidenceType
from app.schemas.decision import DecisionAnalysis, RobustnessCheck
from app.schemas.sql_tool import SQLQueryRequest, SQLQueryResult
from app.services.schema_introspection import get_database_schema
from app.services.evidence_assembler import EvidenceAssembler
from app.services.evidence_calculations import EvidenceCalculator
from app.services.decision_engine import DecisionEngine
from app.services.robustness import RobustnessEngine
from app.tools.sql_tool import execute_read_only_sql
from app.tools.registry import ToolRegistry, ToolExecutionResult
from app.services.claim_checker import verify_answer, prepare_regeneration_prompt
from app.schemas.decomposition import DecompositionResponse
from app.schemas.campaign_impact import CampaignImpactResponse
from app.ai.prompts import (
    SYSTEM_PROMPT_V3,
    format_schema_for_prompt,
    format_deterministic_reasoning_context
)
from app.ai.provider import BaseLLMProvider

logger = logging.getLogger(__name__)

DEFAULT_SCENARIO_SHIFT_PCT: float = 10.0


def _normalize_sql(sql_str: str) -> str:
    """
    Normalizes a SQL string by stripping whitespace, collapsing internal spaces, and converting to uppercase.
    Used for duplicate query detection.
    """
    if not sql_str:
        return ""
    return " ".join(sql_str.strip().split()).upper()


def _clean_text_tags(text: str) -> str:
    """
    Strips raw evidence tags like [ev_fact_1] or malformed bracket tags [ev_...] from text.
    """
    if not text:
        return ""
    cleaned = re.sub(r'\[ev_[^\]]*\]', '', text)
    cleaned = re.sub(r'\[[^\]]*\]', '', cleaned)
    cleaned = re.sub(r'\s+\.', '.', cleaned)
    cleaned = re.sub(r'\s+,', ',', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned


def _split_into_sentences(text: str) -> List[str]:
    """
    Splits text into sentence units while preserving decimal points in numbers (e.g. $1.2M, 18.4%)
    and keeping trailing/attached evidence tags with each sentence.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    units = []
    pattern = re.compile(r'((?:(?![\.!\?](?:\s|\[|$)).|\d\.\d)+[\.!\?]?(?:\s*\[[^\]]+\])*)')
    for line in lines:
        matches = [m.group(0).strip() for m in pattern.finditer(line) if m.group(0).strip()]
        if matches:
            units.extend(matches)
        else:
            units.append(line)
    return units


def _is_valid_finite_number(val: Any) -> bool:
    """Validates that a value is a valid, finite real number (not None, bool, str, NaN, or inf)."""
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except (ValueError, TypeError, OverflowError):
        return False


def _evaluate_orchestrated_robustness(
    robustness_engine: RobustnessEngine,
    evidence_items: List[EvidenceItem],
    query_data: Optional[List[Dict[str, Any]]] = None,
    scenario_shift_pct: float = DEFAULT_SCENARIO_SHIFT_PCT
) -> RobustnessCheck:
    """
    J4: Evaluates non-circular, domain-grounded robustness scenarios
    (targeted top-contributor shock, leave-one-out concentration, discount/margin
    stress when columns exist, and multi-metric weight perturbation).
    Never uses meaningless uniform scaling. Never mutates original query_data.
    """
    shift_val = float(scenario_shift_pct) if _is_valid_finite_number(scenario_shift_pct) and float(scenario_shift_pct) > 0.0 else DEFAULT_SCENARIO_SHIFT_PCT

    if not isinstance(query_data, list) or len(query_data) == 0 or not isinstance(query_data[0], dict) or not query_data[0]:
        return robustness_engine.run_robustness_assessment(
            evidence_items=evidence_items,
            query_data=query_data
        )

    return robustness_engine.evaluate_non_circular_robustness(
        baseline_data=query_data,
        evidence_items=evidence_items,
        scenario_shift_pct=shift_val,
        threshold_pct=5.0,
    )


def _build_claims_and_evidence(
    answer: str,
    evidence_items: List[EvidenceItem]
) -> tuple[List[ClaimEvidence], List[EvidenceItem]]:
    """
    Builds claim-evidence mapping and categorizes claims into FACT, DERIVED_FACT, and INFERENCE.
    Parses evidence citation tags (e.g. [ev_fact_1], [ev_derived_1]) from answer text, validates them against
    known evidence items, and creates structured ClaimEvidence mappings.
    Enforces evidence consistency: unknown or invented evidence IDs are rejected and unsupported claims marked is_supported=False.
    """
    final_evidence = list(evidence_items)
    valid_evidence_map = {ev.evidence_id: ev for ev in final_evidence}

    # Check if answer contains any explicit evidence tags matching [ev_...]
    has_explicit_tags = bool(re.search(r'\[ev_[a-zA-Z0-9_]+\]', answer))

    claims: List[ClaimEvidence] = []
    claim_idx = 0

    if has_explicit_tags:
        # Match sentence units along with any trailing/attached evidence tags
        raw_units = _split_into_sentences(answer)

        for unit in raw_units:
            # Find candidate evidence tags in unit
            tag_matches = re.findall(r'\[(ev_[a-zA-Z0-9_]+)\]', unit)

            # Clean raw tags from claim text
            clean_claim = _clean_text_tags(unit)
            if not clean_claim:
                continue

            # Validate extracted tags against known evidence items (uniquified, order preserved)
            valid_ids: List[str] = []
            for tid in tag_matches:
                if tid in valid_evidence_map and tid not in valid_ids:
                    valid_ids.append(tid)

            is_supported = len(valid_ids) > 0

            # Determine claim evidence type based on referenced evidence items
            if valid_ids:
                ref_types = {valid_evidence_map[tid].evidence_type for tid in valid_ids}
                if EvidenceType.INFERENCE in ref_types and not (ref_types - {EvidenceType.INFERENCE}):
                    claim_type = EvidenceType.INFERENCE
                    # INFERENCE is reasoned interpretation, not directly verified fact.
                    is_supported = False
                elif EvidenceType.INFERENCE in ref_types:
                    claim_type = EvidenceType.INFERENCE
                    is_supported = False
                elif EvidenceType.DERIVED_FACT in ref_types:
                    claim_type = EvidenceType.DERIVED_FACT
                else:
                    claim_type = EvidenceType.FACT
            else:
                # Unsupported claim: check for qualitative inference indicators
                inference_keywords = ["may indicate", "suggests", "likely", "associated with", "inference", "trend", "potential", "recommend", "assume"]
                if any(kw in clean_claim.lower() for kw in inference_keywords):
                    claim_type = EvidenceType.INFERENCE
                else:
                    claim_type = EvidenceType.FACT

            claim_idx += 1
            claims.append(ClaimEvidence(
                claim_id=f"claim_{claim_idx}",
                claim_text=clean_claim,
                evidence_ids=valid_ids,
                evidence_type=claim_type,
                is_supported=is_supported
            ))

    else:
        # Fallback for answers without explicit tags (legacy/mock text).
        # Never fabricate synthetic ev_inf_* EvidenceItem records.
        fact_ids = [
            ev.evidence_id for ev in final_evidence
            if ev.evidence_type == EvidenceType.FACT and ev.source is not None
        ]
        derived_ids = [
            ev.evidence_id for ev in final_evidence
            if ev.evidence_type == EvidenceType.DERIVED_FACT and ev.calculation is not None
        ]

        if fact_ids:
            claim_idx += 1
            claims.append(ClaimEvidence(
                claim_id=f"claim_{claim_idx}",
                claim_text="Database query execution returned observed factual business metrics.",
                evidence_ids=fact_ids,
                evidence_type=EvidenceType.FACT,
                is_supported=True
            ))

        if derived_ids:
            claim_idx += 1
            claims.append(ClaimEvidence(
                claim_id=f"claim_{claim_idx}",
                claim_text="Deterministic arithmetic calculation derived from database facts.",
                evidence_ids=derived_ids,
                evidence_type=EvidenceType.DERIVED_FACT,
                is_supported=True
            ))

        inference_keywords = ["may indicate", "suggests", "likely", "associated with", "inference", "trend", "potential"]
        if any(kw in answer.lower() for kw in inference_keywords):
            claim_idx += 1
            claims.append(ClaimEvidence(
                claim_id=f"claim_{claim_idx}",
                claim_text=f"Qualitative interpretation (not directly verified fact): {answer[:120]}...",
                evidence_ids=[],
                evidence_type=EvidenceType.INFERENCE,
                is_supported=False
            ))

    return claims, final_evidence


def _build_verification_summary(
    verify_res: Any,
    *,
    regeneration_attempted: bool = False,
    regeneration_status: Optional[str] = None,
    error_occurred: bool = False,
) -> Dict[str, Any]:
    """Builds the structured Contract C9 verification_summary payload."""
    if error_occurred or verify_res is None:
        return {
            "status": "ERROR",
            "total_claims": 0,
            "verified_count": 0,
            "unverified_count": 0,
            "regeneration_attempted": regeneration_attempted,
            "regeneration_status": regeneration_status,
            "summary": "Verification FAILED: internal verification error; claims marked unsupported.",
            "unverified_claims": [],
            "disclaimer": "Deterministic numerical verification could not complete; claims marked unsupported.",
        }

    return {
        "status": verify_res.status,
        "total_claims": verify_res.total_claims,
        "verified_count": verify_res.verified_count,
        "unverified_count": verify_res.unverified_count,
        "regeneration_attempted": regeneration_attempted,
        "regeneration_status": regeneration_status,
        "summary": verify_res.summary,
        "unverified_claims": [
            {
                "claim_text": vc.claim_text,
                "sentence": vc.sentence,
                "unit": vc.unit,
                "reason": vc.reason,
            }
            for vc in verify_res.unverified
        ],
        "disclaimer": verify_res.disclaimer,
    }


def _apply_claim_verification(
    raw_text: str,
    claims: List[ClaimEvidence],
    final_evidence: List[EvidenceItem],
    tolerance: float = 0.05,
) -> tuple[Any, bool]:
    """
    Runs deterministic numerical verification and enforces fail-closed claim support:
    - Any claim matching an unverified numerical assertion is forced is_supported=False
      even if it cites valid evidence IDs.
    - INFERENCE-only claims cannot be promoted to is_supported=True.
    - Any verification exception forces all claims is_supported=False and returns error_occurred=True.
    """
    evidence_by_id = {ev.evidence_id: ev for ev in final_evidence}

    def _norm(val: str) -> str:
        return _clean_text_tags(val or "").strip().lower()

    try:
        verify_res = verify_answer(llm_text=raw_text, evidence_list=final_evidence, tolerance=tolerance)
    except Exception as v_err:
        logger.warning("Claim verification failed closed (%s).", type(v_err).__name__)
        for cl in claims:
            cl.is_supported = False
        return None, True

    if verify_res and verify_res.total_claims > 0:
        unverified_pairs = [(_norm(vc.sentence), _norm(vc.claim_text)) for vc in verify_res.unverified]
        verified_items = [(_norm(vc.sentence), vc) for vc in verify_res.verified]

        for cl in claims:
            cl_norm = _norm(cl.claim_text)
            if not cl_norm:
                cl.is_supported = False
                continue

            # Check unverified FIRST so valid citation tags cannot mask wrong numbers.
            has_unverified = any(
                (u_sent and (u_sent == cl_norm or u_sent in cl_norm or cl_norm in u_sent))
                or (u_span and u_span in cl_norm)
                for u_sent, u_span in unverified_pairs
            )
            if has_unverified:
                cl.is_supported = False
                continue

            if cl.evidence_type == EvidenceType.INFERENCE:
                cl.is_supported = False
                continue

            matched_any_verified = False
            for v_sent, vc in verified_items:
                if v_sent and (v_sent == cl_norm or v_sent in cl_norm or cl_norm in v_sent):
                    valid_non_inf = [
                        mid for mid in vc.matching_evidence_ids
                        if mid in evidence_by_id and evidence_by_id[mid].evidence_type != EvidenceType.INFERENCE
                    ]
                    if valid_non_inf:
                        matched_any_verified = True
                        for m_id in valid_non_inf:
                            if m_id not in cl.evidence_ids:
                                cl.evidence_ids.append(m_id)
            if matched_any_verified:
                cl.is_supported = True
            elif not cl.evidence_ids:
                cl.is_supported = False

    # Enforce invariant: claims without valid non-INFERENCE evidence cannot be supported.
    for cl in claims:
        if cl.evidence_type == EvidenceType.INFERENCE:
            cl.is_supported = False
        elif not any(
            eid in evidence_by_id and evidence_by_id[eid].evidence_type != EvidenceType.INFERENCE
            for eid in cl.evidence_ids
        ):
            cl.is_supported = False

    return verify_res, False


def _format_prior_turns_context(prior_turns: List[Any]) -> str:
    """
    Formats bounded prior conversation turns into structured prompt context.
    Strictly instructs the model that prior context is historical reference only, not fresh FACT evidence.
    """
    if not prior_turns:
        return ""

    context_lines = [
        "<PRIOR_CONVERSATION_CONTEXT>",
        "CRITICAL INSTRUCTION: The following conversation history provides context for the current follow-up question.",
        "Prior assistant statements are historical context ONLY and MUST NOT be treated as fresh FACT evidence.",
        "Current turn FACT evidence MUST be derived exclusively from SQL tool calls executed in the current turn.",
        ""
    ]

    for turn in prior_turns:
        t_num = getattr(turn, "turn_number", 1)
        u_q = getattr(turn, "user_question", "")
        res_json_raw = getattr(turn, "result_json", None)
        ans_text = ""
        if res_json_raw:
            try:
                payload = json.loads(res_json_raw) if isinstance(res_json_raw, str) else res_json_raw
                ans_text = payload.get("answer", "")
            except Exception:
                pass

        context_lines.append(f"Turn {t_num}:")
        context_lines.append(f"User Question: {u_q}")
        if ans_text:
            context_lines.append(f"Assistant Answer: {ans_text}")
        context_lines.append("")

    context_lines.append("</PRIOR_CONVERSATION_CONTEXT>")
    return "\n".join(context_lines)


def run_investigation_loop(
    question: str,
    db: Session,
    provider: BaseLLMProvider,
    max_turns: int = 3,
    prior_turns: Optional[List[Any]] = None,
    auth_context: Optional[AuthorizedDataContext] = None
) -> AskResponse:
    """
    Custom bounded decision intelligence orchestration loop with Evidence Assembly, Decision Engine, and Robustness Testing.
    Orchestrates typed specialized tools from ToolRegistry (sql_query, driver_decomposition, campaign_impact, claim_verification).
    Supports multi-step reasoning turns and bounded prior conversation context.
    """
    if db is None:
        return AskResponse(
            success=False,
            question=question,
            answer="",
            claims=[],
            evidence=[],
            analysis=None,
            tool_calls=[],
            error="Database session is required."
        )

    bounded_turns = min(max(max_turns, 1), 5)
    schema_context = get_database_schema(db, auth_context=auth_context)
    schema_text = format_schema_for_prompt(schema_context)

    # Initialize Typed Tool Registry
    registry = ToolRegistry()
    tool_definitions = registry.get_tool_definitions()

    prior_context_block = _format_prior_turns_context(prior_turns) if prior_turns else ""
    if prior_context_block:
        full_user_content = f"{prior_context_block}\n\nCURRENT QUESTION:\n{question}"
    else:
        full_user_content = question

    messages: List[Dict[str, Any]] = [
        {"role": "user", "content": full_user_content}
    ]

    tool_call_records: List[ToolCallRecord] = []
    assembler = EvidenceAssembler()
    calculator = EvidenceCalculator()
    decision_engine = DecisionEngine()
    robustness_engine = RobustnessEngine()

    evidence_items: List[EvidenceItem] = []
    last_query_data: Optional[List[Dict[str, Any]]] = None
    executed_queries: set[str] = set()

    for turn in range(1, bounded_turns + 1):
        response = provider.generate_turn(
            messages=messages,
            tools=tool_definitions,
            schema_text=schema_text
        )

        if response.error:
            return AskResponse(
                success=False,
                question=question,
                answer="",
                claims=[],
                evidence=evidence_items,
                analysis=None,
                tool_calls=tool_call_records,
                error=response.error
            )

        if response.has_tool_call and response.tool_call:
            tool_req = response.tool_call
            tool_name = tool_req.tool_name
            raw_args = tool_req.arguments if isinstance(tool_req.arguments, dict) else {}

            # Check for duplicate SQL queries when tool_name is sql_query
            if tool_name == "sql_query":
                sql_val = raw_args.get("sql")
                if isinstance(sql_val, str) and sql_val.strip():
                    norm_sql = _normalize_sql(sql_val.strip())
                    if norm_sql in executed_queries:
                        exec_res = ToolExecutionResult(
                            success=False,
                            tool_name="sql_query",
                            error_type="DUPLICATE_QUERY",
                            error_message="Duplicate SQL query detected; query was already executed in a previous turn."
                        )
                    else:
                        executed_queries.add(norm_sql)
                        exec_res = registry.execute_tool(
                            tool_name=tool_name,
                            db=db,
                            arguments=raw_args,
                            context_evidence=evidence_items,
                            auth_context=auth_context
                        )
                else:
                    exec_res = registry.execute_tool(
                        tool_name=tool_name,
                        db=db,
                        arguments=raw_args,
                        context_evidence=evidence_items,
                        auth_context=auth_context
                    )
            else:
                exec_res = registry.execute_tool(
                    tool_name=tool_name,
                    db=db,
                    arguments=raw_args,
                    context_evidence=evidence_items,
                    auth_context=auth_context
                )

            # Build SQLQueryResult representation for ToolCallRecord
            if isinstance(exec_res.raw_response, SQLQueryResult):
                sql_result = exec_res.raw_response
            else:
                sql_result = SQLQueryResult(
                    success=exec_res.success,
                    sql=f"[{tool_name}] {json.dumps(raw_args)}",
                    data=[exec_res.output_data] if exec_res.output_data else [],
                    row_count=len(exec_res.evidence_items),
                    error_type=exec_res.error_type,
                    error_message=exec_res.error_message
                )

            record = ToolCallRecord(
                turn=turn,
                tool_name=tool_name,
                arguments=raw_args,
                result=sql_result
            )
            tool_call_records.append(record)

            # Aggregate evidence items produced by tool
            if exec_res.evidence_items:
                for ev in exec_res.evidence_items:
                    if not any(existing.evidence_id == ev.evidence_id for existing in evidence_items):
                        evidence_items.append(ev)

            # Extract structured query data for Decision and Robustness engine
            if exec_res.success:
                if tool_name == "sql_query" and sql_result.data:
                    last_query_data = sql_result.data
                elif tool_name == "driver_decomposition" and isinstance(exec_res.raw_response, DecompositionResponse):
                    d_resp = exec_res.raw_response
                    prim_breakdown = d_resp.breakdowns.get(d_resp.primary_dimension)
                    if prim_breakdown and prim_breakdown.drivers:
                        last_query_data = [
                            {
                                "candidate_id": dr.label,
                                "metric": dr.delta_amount,
                                "revenue_a": dr.revenue_a,
                                "revenue_b": dr.revenue_b
                            }
                            for dr in prim_breakdown.drivers
                        ]
                elif tool_name == "campaign_impact" and isinstance(exec_res.raw_response, CampaignImpactResponse):
                    c_resp = exec_res.raw_response
                    last_query_data = [
                        {"candidate_id": f"Exposed ({c_resp.target_region})", "metric": c_resp.exposed_change},
                        {"candidate_id": f"Control ({c_resp.target_region})", "metric": c_resp.control_change}
                    ]

            # Build tool result text for conversation turn
            avail_ids = [ev.evidence_id for ev in evidence_items]
            tool_res_text = json.dumps({
                "success": exec_res.success,
                "tool_name": tool_name,
                "output": exec_res.output_data,
                "available_evidence_ids": avail_ids,
                "error_type": exec_res.error_type,
                "error_message": exec_res.error_message
            }, default=str)

            display_args = json.dumps(raw_args)
            messages.append({
                "role": "model",
                "content": f"Requested tool '{tool_name}' with arguments: {display_args}",
                "tool_call": {"name": tool_name, "args": raw_args},
            })
            messages.append({
                "role": "tool_result",
                "content": f"Tool Result for turn {turn}: {tool_res_text}",
                "tool_name": tool_name,
                "tool_response": {
                    "success": exec_res.success,
                    "tool_name": tool_name,
                    "output": json.loads(json.dumps(exec_res.output_data, default=str)),
                    "available_evidence_ids": avail_ids,
                    "error_type": exec_res.error_type,
                    "error_message": exec_res.error_message,
                },
            })

            # Inject reasoning context if query data is available
            if exec_res.success and last_query_data:
                inter_rob = _evaluate_orchestrated_robustness(
                    robustness_engine, evidence_items, last_query_data
                )
                inter_analysis = decision_engine.analyze_decision(
                    question=question,
                    evidence_items=evidence_items,
                    query_data=last_query_data,
                    robustness=inter_rob
                )
                reasoning_ctx = format_deterministic_reasoning_context(inter_analysis)
                if reasoning_ctx:
                    messages.append({"role": "user", "content": reasoning_ctx})

        elif response.content is not None and response.content.strip():
            # Model synthesized final answer
            candidate_text = response.content
            claims, final_evidence = _build_claims_and_evidence(candidate_text, evidence_items)
            verify_res, verify_error = _apply_claim_verification(candidate_text, claims, final_evidence, tolerance=0.05)

            # J2.3: Bounded single-pass regeneration on failed numerical verification
            regeneration_attempted = False
            regeneration_status: Optional[str] = None
            if not verify_error and verify_res is not None and verify_res.status == "FAIL":
                regen_instruction = prepare_regeneration_prompt(verify_res)
                if regen_instruction:
                    regeneration_attempted = True
                    avail_ids = [ev.evidence_id for ev in final_evidence]
                    unverified_list = "; ".join(vc.claim_text for vc in verify_res.unverified)
                    regen_messages = list(messages) + [
                        {"role": "model", "content": candidate_text},
                        {
                            "role": "user",
                            "content": (
                                f"VERIFICATION FEEDBACK: {regen_instruction}. "
                                f"Unsupported claims: {unverified_list}. "
                                f"Valid evidence IDs: {avail_ids}. "
                                "Rewrite the final answer using only supported numbers and exact evidence citations."
                            ),
                        },
                    ]
                    retry_resp = provider.generate_turn(
                        messages=regen_messages,
                        tools=[],
                        schema_text=schema_text,
                    )
                    if retry_resp.error or retry_resp.has_tool_call or not (retry_resp.content and retry_resp.content.strip()):
                        regeneration_status = "FAILED"
                    else:
                        candidate_text = retry_resp.content
                        claims, final_evidence = _build_claims_and_evidence(candidate_text, evidence_items)
                        verify_res, verify_error = _apply_claim_verification(
                            candidate_text, claims, final_evidence, tolerance=0.05
                        )
                        regeneration_status = (
                            "ERROR" if verify_error else (verify_res.status if verify_res else "FAILED")
                        )

            clean_answer = _clean_text_tags(candidate_text) if candidate_text else ""
            verification_summary = _build_verification_summary(
                verify_res,
                regeneration_attempted=regeneration_attempted,
                regeneration_status=regeneration_status,
                error_occurred=verify_error,
            )

            # Deterministic Robustness and Decision Analysis
            robustness_check = _evaluate_orchestrated_robustness(
                robustness_engine=robustness_engine,
                evidence_items=final_evidence,
                query_data=last_query_data
            )
            decision_analysis = decision_engine.analyze_decision(
                question=question,
                evidence_items=final_evidence,
                query_data=last_query_data,
                robustness=robustness_check
            )

            return AskResponse(
                success=True,
                question=question,
                answer=clean_answer,
                claims=claims,
                evidence=final_evidence,
                analysis=decision_analysis,
                tool_calls=tool_call_records,
                metadata={
                    "total_turns": turn,
                    "max_turns": bounded_turns,
                    "total_tool_calls": len(tool_call_records),
                    "total_evidence_items": len(final_evidence),
                    "total_claims": len(claims),
                    "robustness_status": robustness_check.status,
                    "verification_status": verification_summary["status"],
                    "verification_summary": verification_summary,
                }
            )
        else:
            # Empty provider response with no tool call and no explicit error must fail closed.
            return AskResponse(
                success=False,
                question=question,
                answer="",
                claims=[],
                evidence=evidence_items,
                analysis=None,
                tool_calls=tool_call_records,
                metadata={
                    "total_turns": turn,
                    "max_turns": bounded_turns,
                    "total_tool_calls": len(tool_call_records),
                    "termination_reason": "EMPTY_RESPONSE",
                },
                error="Provider returned an empty response.",
            )

    # Max turns reached without explicit content finish
    final_summary = f"Investigation reached the maximum allowed turn boundary ({bounded_turns} turns)."
    if tool_call_records:
        last_rec = tool_call_records[-1]
        if last_rec.result.success:
            final_summary += f" Executed {len(tool_call_records)} tool query(ies)."
        else:
            final_summary += f" Last tool call failed: {last_rec.result.error_message}"

    claims, final_evidence = _build_claims_and_evidence(final_summary, evidence_items)
    verify_res, verify_error = _apply_claim_verification(final_summary, claims, final_evidence, tolerance=0.05)
    verification_summary = _build_verification_summary(verify_res, error_occurred=verify_error)

    robustness_check = _evaluate_orchestrated_robustness(
        robustness_engine=robustness_engine,
        evidence_items=final_evidence,
        query_data=last_query_data
    )
    decision_analysis = decision_engine.analyze_decision(
        question=question,
        evidence_items=final_evidence,
        query_data=last_query_data,
        robustness=robustness_check
    )

    return AskResponse(
        success=False,
        question=question,
        answer=final_summary,
        claims=claims,
        evidence=final_evidence,
        analysis=decision_analysis,
        tool_calls=tool_call_records,
        metadata={
            "total_turns": bounded_turns,
            "max_turns": bounded_turns,
            "total_tool_calls": len(tool_call_records),
            "total_evidence_items": len(final_evidence),
            "total_claims": len(claims),
            "robustness_status": robustness_check.status,
            "boundary_reached": True,
            "termination_reason": "LIMIT_REACHED",
            "verification_status": verification_summary["status"],
            "verification_summary": verification_summary,
        },
        error=f"Investigation reached the maximum allowed turn boundary ({bounded_turns} turns).",
    )

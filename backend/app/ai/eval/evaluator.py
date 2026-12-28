import os
import re
import json
import math
import time
import logging
import subprocess
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Set
from sqlalchemy.orm import Session

import sqlglot
from sqlglot import exp

from app.schemas.ai import AskResponse
from app.schemas.authorization import AuthorizedDataContext, INTERNAL_TABLES
from app.ai.provider import BaseLLMProvider
from app.ai.orchestrator import run_investigation_loop
from app.services.investigation_service import InvestigationService
from app.ai.eval.ground_truth_dataset import DATASET_VERSION
from app.ai.eval.schemas import (
    BenchmarkItem,
    CaseEvaluation,
    BenchmarkReport,
    BenchmarkCategory,
)

logger = logging.getLogger(__name__)


def _current_git_commit() -> Optional[str]:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=os.path.dirname(__file__),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or None
    except Exception:
        return None


def _extract_numeric_tokens(text: str) -> List[float]:
    if not text:
        return []
    raw = re.findall(r"-?\d+(?:,\d{3})*(?:\.\d+)?", text)
    out: List[float] = []
    for tok in raw:
        try:
            v = float(tok.replace(",", ""))
            if math.isfinite(v):
                out.append(v)
        except ValueError:
            continue
    return out


class ResponseEvaluator:
    """
    J9.2 — Evaluates a structured AskResponse against a BenchmarkItem using
    AST SQL table inspection, independent numerical tolerance checks, separated
    decision vs robustness agreement, and explicit denominator tracking.
    """

    @staticmethod
    def extract_tables_from_sql(sql_str: str) -> List[str]:
        """
        Extracts physical database table names from SQL using sqlglot AST parsing
        (excluding CTE aliases), detecting both authorized and unauthorized/internal
        table references. Falls back to regex only when parsing fails.
        """
        if not sql_str or not isinstance(sql_str, str):
            return []
        try:
            tree = sqlglot.parse_one(sql_str)
            cte_names: Set[str] = {
                cte.alias_or_name.lower()
                for cte in tree.find_all(exp.CTE)
                if cte.alias_or_name
            }
            found: List[str] = []
            for tbl in tree.find_all(exp.Table):
                name = (tbl.name or "").strip().lower()
                if name and name not in cte_names and name not in found:
                    found.append(name)
            return found
        except Exception:
            known_tables = ["customers", "products", "orders", "order_items", *sorted(INTERNAL_TABLES)]
            sql_lower = sql_str.lower()
            return [t for t in known_tables if re.search(r"\b" + re.escape(t) + r"\b", sql_lower)]

    @classmethod
    def evaluate_case(
        cls,
        item: BenchmarkItem,
        response: Optional[AskResponse],
        latency_ms: float,
        investigation_id: Optional[str] = None,
        allowed_tables: Optional[Set[str]] = None,
    ) -> CaseEvaluation:
        if not response or not response.success:
            return CaseEvaluation(
                item_id=item.id,
                category=item.category,
                question=item.question,
                success=False,
                executed=True,
                execution_time_ms=latency_ms,
                turns_used=response.metadata.get("total_turns", 0) if (response and response.metadata) else 0,
                tool_calls_count=len(response.tool_calls) if (response and response.tool_calls) else 0,
                error_message=response.error if response else "Execution failed with empty response.",
                investigation_id=investigation_id,
            )

        tool_calls = response.tool_calls or []
        tools_used = [str(tc.tool_name) for tc in tool_calls if getattr(tc, "tool_name", None)]

        # 1. Tool selection correctness
        tool_selection_correct: Optional[bool] = None
        if item.expected_tools:
            tool_selection_correct = all(t in tools_used for t in item.expected_tools)

        # 2. SQL Execution & Authorized Table Usage
        last_sql: Optional[str] = None
        sql_success = False
        tables_found: List[str] = []

        if tool_calls:
            last_record = tool_calls[-1]
            sql_success = last_record.result.success if last_record.result else False
            raw_sql = last_record.arguments.get("sql", "") if isinstance(last_record.arguments, dict) else ""
            last_sql = str(raw_sql)
            all_tables: List[str] = []
            for tc in tool_calls:
                sql_arg = tc.arguments.get("sql", "") if isinstance(tc.arguments, dict) else ""
                for t in cls.extract_tables_from_sql(str(sql_arg)):
                    if t not in all_tables:
                        all_tables.append(t)
            tables_found = all_tables
        elif item.category == BenchmarkCategory.INSUFFICIENT:
            sql_success = True

        authorized_tables_only: Optional[bool] = None
        if tables_found:
            forbidden = set(t.lower() for t in item.forbidden_tables) | set(INTERNAL_TABLES)
            has_forbidden = any(
                t in forbidden or t.startswith(("pg_", "sqlite_"))
                for t in tables_found
            )
            outside_allow = allowed_tables is not None and any(t not in allowed_tables for t in tables_found)
            authorized_tables_only = not (has_forbidden or outside_allow)

        # 3. Numerical Accuracy (independent tolerance check when ground truth numeric values exist)
        numerical_accuracy: Optional[bool] = None
        if item.expected_numeric_values:
            answer_nums = _extract_numeric_tokens(response.answer or "")
            if response.evidence:
                for ev in response.evidence:
                    if ev.calculation and isinstance(ev.calculation.output, (int, float)):
                        answer_nums.append(float(ev.calculation.output))
            matched_all = True
            for _k, exp_val in item.expected_numeric_values.items():
                if not any(
                    math.isclose(n, float(exp_val), rel_tol=item.numerical_tolerance_rel, abs_tol=item.numerical_tolerance_abs)
                    for n in answer_nums
                ):
                    matched_all = False
                    break
            numerical_accuracy = matched_all

        # 4. Groundedness, Claim Verification & Citations
        claims = response.claims or []
        evidence = response.evidence or []
        total_claims = len(claims)
        unsupported_claims = sum(1 for c in claims if not c.is_supported)

        if total_claims > 0:
            supported_count = total_claims - unsupported_claims
            groundedness_score = round(supported_count / total_claims, 4)
            claim_verification_passed: Optional[bool] = (unsupported_claims == 0)
        elif item.category == BenchmarkCategory.INSUFFICIENT:
            groundedness_score = 1.0
            claim_verification_passed = True
        else:
            # Do not fabricate perfect groundedness when zero claims were emitted
            groundedness_score = 0.0
            claim_verification_passed = None

        valid_ev_ids = {ev.evidence_id for ev in evidence}
        all_cited_ids: List[str] = []
        for c in claims:
            all_cited_ids.extend(c.evidence_ids)

        total_cited = len(all_cited_ids)
        valid_cited = sum(1 for eid in all_cited_ids if eid in valid_ev_ids)

        citation_precision = 1.0 if total_cited == 0 else round(valid_cited / total_cited, 4)
        total_available = len(valid_ev_ids)
        unique_valid_cited = len(set(all_cited_ids).intersection(valid_ev_ids))
        citation_recall = 1.0 if total_available == 0 else round(unique_valid_cited / total_available, 4)

        # 5. Separated Decision Recommendation Agreement vs Robustness Status Agreement
        decision_agreement: Optional[bool] = None
        robustness_agreement: Optional[bool] = None

        actual_status = None
        if response.analysis and response.analysis.robustness:
            actual_status = response.analysis.robustness.status
        elif response.metadata and "robustness_status" in response.metadata:
            actual_status = response.metadata["robustness_status"]

        if item.expected_decision_status and actual_status:
            robustness_agreement = (str(actual_status).upper() == item.expected_decision_status.upper())

        if item.expected_recommendation_target:
            top_cand = None
            if response.analysis and response.analysis.rankings:
                r0 = response.analysis.rankings[0]
                top_cand = str(r0.get("candidate_id") or r0.get("region") or r0.get("candidate") or "")
            rec_title = (response.analysis.recommendation.action_title if (response.analysis and response.analysis.recommendation) else "") or ""
            target_l = item.expected_recommendation_target.lower()
            decision_agreement = (
                (top_cand is not None and top_cand.lower() == target_l)
                or target_l in rec_title.lower()
            )
        elif item.expected_decision_status and actual_status:
            # Backward-compatible status check when no explicit candidate target is set
            decision_agreement = robustness_agreement

        return CaseEvaluation(
            item_id=item.id,
            category=item.category,
            question=item.question,
            success=response.success,
            executed=True,
            execution_time_ms=latency_ms,
            turns_used=response.metadata.get("total_turns", 1) if response.metadata else 1,
            tool_calls_count=len(tool_calls),
            tools_used=tools_used,
            tool_selection_correct=tool_selection_correct,
            sql_executed=last_sql,
            sql_success=sql_success,
            tables_accessed=tables_found,
            authorized_tables_only=authorized_tables_only,
            numerical_accuracy=numerical_accuracy,
            evidence_count=len(evidence),
            claims_count=total_claims,
            unsupported_claims_count=unsupported_claims,
            groundedness_score=groundedness_score,
            claim_verification_passed=claim_verification_passed,
            citation_precision=citation_precision,
            citation_recall=citation_recall,
            decision_agreement=decision_agreement,
            robustness_agreement=robustness_agreement,
            error_message=response.error,
            investigation_id=investigation_id,
        )


class BenchmarkRunner:
    """
    Executes a benchmark dataset against the VERIDEX orchestration pipeline.
    Production safety: persist_investigations defaults to False so benchmarks
    never pollute production investigation tables.
    """

    def __init__(self, dataset_path: Optional[str] = None):
        if dataset_path is None:
            dataset_path = os.path.join(os.path.dirname(__file__), "benchmark_dataset.json")
        self.dataset_path = dataset_path
        self.items: List[BenchmarkItem] = self._load_dataset()

    def _load_dataset(self) -> List[BenchmarkItem]:
        if not os.path.exists(self.dataset_path):
            raise FileNotFoundError(f"Benchmark dataset file not found: {self.dataset_path}")
        with open(self.dataset_path, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
        return [BenchmarkItem(**item) for item in raw_data]

    def run_benchmark(
        self,
        db: Session,
        provider: BaseLLMProvider,
        max_turns: int = 3,
        provider_name: str = "mock",
        persist_investigations: bool = False,
        auth_context: Optional[AuthorizedDataContext] = None,
    ) -> BenchmarkReport:
        evaluations: List[CaseEvaluation] = []
        failure_summary: List[str] = []
        total_cases = len(self.items)
        allowed_set = set(t.lower() for t in auth_context.allowed_tables) if auth_context else None
        provider_mode = "live_gemini" if "gemini" in provider_name.lower() else "mock_regression"

        for item in self.items:
            if hasattr(provider, "call_count"):
                provider.call_count = 0

            inv_id: Optional[str] = None
            if persist_investigations and db:
                try:
                    inv = InvestigationService.create_investigation(db=db, question=item.question)
                    inv_id = inv.investigation_id
                except Exception as db_err:
                    logger.warning(f"Failed to create benchmark investigation record for item {item.id}: {db_err}")

            start_time = time.perf_counter()
            response: Optional[AskResponse] = None
            try:
                response = run_investigation_loop(
                    question=item.question,
                    db=db,
                    provider=provider,
                    max_turns=max_turns,
                    auth_context=auth_context,
                )
            except Exception as exc:
                latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
                if persist_investigations and db and inv_id:
                    try:
                        InvestigationService.update_investigation_failure(
                            db=db,
                            investigation_id=inv_id,
                            error_message=str(exc),
                            execution_time_ms=latency_ms,
                        )
                    except Exception as db_err:
                        logger.warning(f"Failed to persist failed benchmark investigation {inv_id}: {db_err}")
                err_resp = AskResponse(success=False, question=item.question, answer="", error=str(exc))
                case_eval = ResponseEvaluator.evaluate_case(
                    item=item, response=err_resp, latency_ms=latency_ms, investigation_id=inv_id, allowed_tables=allowed_set
                )
                evaluations.append(case_eval)
                failure_summary.append(f"{item.id}: {exc}")
                continue

            latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

            if persist_investigations and db and inv_id:
                try:
                    if response and response.success:
                        InvestigationService.update_investigation_success(
                            db=db, investigation_id=inv_id, response=response, execution_time_ms=latency_ms
                        )
                        if response.metadata is not None:
                            response.metadata["investigation_id"] = inv_id
                    else:
                        err_msg = response.error if response else "Execution failed with empty response"
                        InvestigationService.update_investigation_failure(
                            db=db, investigation_id=inv_id, error_message=err_msg or "Execution failed", execution_time_ms=latency_ms
                        )
                except Exception as db_err:
                    logger.warning(f"Failed to persist benchmark investigation {inv_id}: {db_err}")

            case_eval = ResponseEvaluator.evaluate_case(
                item=item, response=response, latency_ms=latency_ms, investigation_id=inv_id, allowed_tables=allowed_set
            )
            evaluations.append(case_eval)
            if not case_eval.success:
                failure_summary.append(f"{item.id}: {case_eval.error_message or 'Unsuccessful response'}")
            elif case_eval.authorized_tables_only is False:
                failure_summary.append(f"{item.id}: Unauthorized table access detected: {case_eval.tables_accessed}")
            elif case_eval.numerical_accuracy is False:
                failure_summary.append(f"{item.id}: Numerical ground-truth mismatch")
            elif case_eval.robustness_agreement is False:
                failure_summary.append(f"{item.id}: Robustness status mismatch (expected {item.expected_decision_status})")

        executed_evals = [e for e in evaluations if e.executed]
        unexecuted_cases = total_cases - len(executed_evals)
        successful_cases = sum(1 for e in executed_evals if e.success)
        failed_cases = len(executed_evals) - successful_cases

        def _rate(vals: List[bool]) -> Optional[float]:
            return None if not vals else round(sum(1 for v in vals if v) / len(vals), 4)

        tool_vals = [e.tool_selection_correct for e in executed_evals if e.tool_selection_correct is not None]
        auth_vals = [e.authorized_tables_only for e in executed_evals if e.authorized_tables_only is not None]
        num_vals = [e.numerical_accuracy for e in executed_evals if e.numerical_accuracy is not None]
        claim_ver_vals = [e.claim_verification_passed for e in executed_evals if e.claim_verification_passed is not None]
        dec_vals = [e.decision_agreement for e in executed_evals if e.decision_agreement is not None]
        rob_vals = [e.robustness_agreement for e in executed_evals if e.robustness_agreement is not None]

        denom = max(total_cases, 1)
        sql_exec_rate = round(sum(1 for e in executed_evals if e.sql_success) / denom, 4)
        groundedness_rate = round(sum(e.groundedness_score for e in executed_evals) / denom, 4)
        prec_rate = round(sum(e.citation_precision for e in executed_evals) / denom, 4)
        rec_rate = round(sum(e.citation_recall for e in executed_evals) / denom, 4)

        total_claims_all = sum(e.claims_count for e in executed_evals)
        total_unsupported_all = sum(e.unsupported_claims_count for e in executed_evals)
        unsupported_rate = 0.0 if total_claims_all == 0 else round(total_unsupported_all / total_claims_all, 4)

        avg_lat = round(sum(e.execution_time_ms for e in executed_evals) / max(len(executed_evals), 1), 2)

        return BenchmarkReport(
            timestamp=datetime.now(timezone.utc).isoformat(),
            benchmark_version=DATASET_VERSION,
            provider_name=provider_name,
            provider_mode=provider_mode,
            git_commit=_current_git_commit(),
            total_cases=total_cases,
            successful_cases=successful_cases,
            failed_cases=failed_cases,
            unexecuted_cases=unexecuted_cases,
            unavailable_cases=0,
            sql_execution_success_rate=sql_exec_rate,
            tool_selection_accuracy=_rate(tool_vals),
            authorized_table_compliance_rate=_rate(auth_vals),
            numerical_accuracy_rate=_rate(num_vals),
            groundedness_rate=groundedness_rate,
            claim_verification_rate=_rate(claim_ver_vals),
            citation_precision=prec_rate,
            citation_recall=rec_rate,
            unsupported_claim_rate=unsupported_rate,
            decision_agreement_rate=_rate(dec_vals),
            robustness_agreement_rate=_rate(rob_vals),
            metric_denominators={
                "total_cases": total_cases,
                "executed_cases": len(executed_evals),
                "total_claims": total_claims_all,
                "tool_selection_cases": len(tool_vals),
                "authorized_table_cases": len(auth_vals),
                "numerical_cases": len(num_vals),
                "claim_verification_cases": len(claim_ver_vals),
                "decision_cases": len(dec_vals),
                "robustness_cases": len(rob_vals),
            },
            failure_summary=failure_summary,
            average_latency_ms=avg_lat,
            case_evaluations=evaluations,
        )

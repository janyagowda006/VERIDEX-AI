"""
VERIDEX-AI V2 — Track J Wave 4 (J9) Scientific Evaluation & Ground-Truth Tests.

Verifies:
  1. Reproducible synthetic dataset + independent SQL/stdlib ground truths (12 cases).
  2. Cross-validation against VERIDEX engines (driver decomposition, anomaly detection,
     decision engine, non-circular robustness, claim checker, SQL C4 authorization).
  3. AST SQL table extraction (detects unauthorized/internal tables, excludes CTE aliases).
  4. Separated decision vs robustness agreement, numerical tolerance accuracy, and
     explicit denominators (never fabricates 1.0 for empty denominators or missing claims).
  5. Strict isolation (no persistent investigation records created by default).
  6. Provider mode separation (mock_regression vs live_gemini).
"""

import pytest

from app.ai.eval.evaluator import BenchmarkRunner, ResponseEvaluator
from app.ai.eval.ground_truth_dataset import (
    DATASET_VERSION,
    build_j9_synthetic_db,
    compute_independent_ground_truth,
    values_close,
)
from app.ai.eval.schemas import BenchmarkCategory, BenchmarkItem
from app.ai.provider import MockLLMProvider
from app.schemas.ai import AskResponse, ClaimEvidence, ToolCallRecord
from app.schemas.authorization import AuthorizedDataContext
from app.schemas.decision import DecisionAnalysis, Recommendation, RobustnessCheck, RobustnessScenario
from app.schemas.evidence import EvidenceItem, EvidenceSource, EvidenceType
from app.schemas.sql_tool import SQLQueryRequest, SQLQueryResult
from app.services.anomaly_detection import detect_anomalies
from app.services.claim_checker import verify_answer
from app.services.decision_engine import DecisionEngine
from app.services.driver_decomposition import decompose_change
from app.services.robustness import RobustnessEngine
from app.tools.sql_tool import execute_read_only_sql


def test_j9_ground_truth_suite_cross_validates_all_engines():
    db = build_j9_synthetic_db()
    try:
        suite = compute_independent_ground_truth(db)
        assert suite.dataset_version == DATASET_VERSION
        assert len(suite.cases) == 12
        by_id = {c.case_id: c for c in suite.cases}

        # 1. Completed gross/net revenue (cancelled O-105 excluded!)
        gt_rev = by_id["gt_01_revenue_aggregation"].expected_values
        assert values_close(gt_rev["gross_completed"], 9800.0)
        assert values_close(gt_rev["net_completed"], 9600.0)

        # 2. Regional comparison (uses real schema regions: North, South, East, West)
        gt_reg = by_id["gt_02_regional_comparison"].expected_values
        assert gt_reg["top_region"] == "North"
        assert gt_reg["bottom_region"] == "West"
        assert values_close(gt_reg["region_net"]["North"], 4800.0)

        # 3. Product category margin (Software = 80.0%)
        gt_cat = by_id["gt_03_product_margin"].expected_values
        assert gt_cat["top_margin_category"] == "Software"
        assert values_close(gt_cat["category_margins"]["Software"], 80.0)

        # 4 & 5. Driver decomposition reconciles EXACTLY to independent Q1->Q2 delta
        gt_decomp = by_id["gt_05_driver_decomposition"].expected_values
        decomp = decompose_change(
            db=db,
            metric="revenue",
            period_a={"start_date": "2025-01-01", "end_date": "2025-03-31"},
            period_b={"start_date": "2025-04-01", "end_date": "2025-06-30"},
            dimensions=["region"],
        )
        assert decomp.success is True
        assert values_close(decomp.total_change, gt_decomp["total_delta"])
        assert values_close(decomp.total_change, 1000.0)
        reg_map = {d.label: d.delta_amount for d in decomp.breakdowns["region"].drivers}
        assert values_close(reg_map["North"], gt_decomp["deltas"]["North"])
        assert values_close(reg_map["East"], gt_decomp["deltas"]["East"])

        # 7. Anomaly detection flags the independent reference outlier (450.0)
        gt_anom = by_id["gt_07_anomaly_detection"].expected_values
        rows = [{"id": f"r{i}", "val": v} for i, v in enumerate(gt_anom["series"])]
        anom_res = detect_anomalies(rows, "val", entity_col="id", method="modified_z_score")
        assert anom_res.status == "ANOMALIES_FOUND"
        assert any(values_close(a.observed_value, gt_anom["outlier_value"]) for a in anom_res.anomalies)

        # 8. SQL authorization blocks unauthorized internal tables
        ctx = AuthorizedDataContext(
            workspace_id="ws_j9",
            user_id="usr_j9",
            allowed_tables=("customers", "products", "orders", "order_items"),
            core_tables_enabled=True,
        )
        for tbl in by_id["gt_08_sql_authorization"].expected_values["blocked_tables"]:
            blocked = execute_read_only_sql(db, SQLQueryRequest(sql=f"SELECT * FROM {tbl}"), auth_context=ctx)
            assert blocked.success is False

        # 9. Claim checker rejects fabricated number even with valid evidence tag
        gt_ver = by_id["gt_09_claim_verification"].expected_values
        ev = EvidenceItem(
            evidence_id="ev_fact_net",
            evidence_type=EvidenceType.FACT,
            description="Completed net revenue",
            source=EvidenceSource(
                source_type="sql_query",
                query_hash="j9hash",
                sql="SELECT 9600.0 AS net_revenue",
                timestamp="2025-07-01T00:00:00Z",
                columns=["net_revenue"],
                relevant_rows=[{"net_revenue": gt_ver["true_value"]}],
                execution_metadata={"row_count": 1},
            ),
        )
        ver = verify_answer(
            llm_text=f"Total net revenue was {gt_ver['fabricated_claim_value']}. [ev_fact_net]",
            evidence_list=[ev],
        )
        assert ver.status == "FAIL"
        assert ver.unverified_count >= 1

        # 10. DecisionEngine aligns cost minimization -> Beta
        gt_dec = by_id["gt_10_decision_minimization"].expected_values
        dec_rows = [{"supplier": k, "cost": v} for k, v in gt_dec["candidates"].items()]
        analysis = DecisionEngine().analyze_decision(
            question="Which supplier has the lowest cost?",
            evidence_items=[ev],
            query_data=dec_rows,
        )
        assert analysis.rankings[0]["candidate_id"] == gt_dec["expected_top"]

        # 11. Non-circular robustness flags North's 50% concentration risk as SENSITIVE
        gt_rob = by_id["gt_11_robustness_concentration"].expected_values
        rob_rows = [{"region": r, "net_rev": v} for r, v in gt_reg["region_net"].items()]
        rob = RobustnessEngine().evaluate_non_circular_robustness(baseline_data=rob_rows)
        assert rob.status == gt_rob["expected_status"]
    finally:
        db.close()


def test_j9_ast_table_extraction_handles_ctes_and_unauthorized_tables():
    sql = """
        WITH scoped_orders AS (SELECT customer_id, order_id FROM orders)
        SELECT so.order_id, u.email
        FROM scoped_orders so
        JOIN users u ON u.user_id = so.customer_id
    """
    tables = ResponseEvaluator.extract_tables_from_sql(sql)
    assert "orders" in tables
    assert "users" in tables
    assert "scoped_orders" not in tables


def test_j9_evaluator_separates_decision_vs_robustness_and_checks_numerics():
    item = BenchmarkItem(
        id="j9_sep",
        category=BenchmarkCategory.DECISION,
        question="Which supplier minimizes cost?",
        expected_tools=["sql_query"],
        expected_numeric_values={"min_cost": 320.0},
        expected_decision_status="STABLE",
        expected_recommendation_target="Beta",
    )
    resp = AskResponse(
        success=True,
        question=item.question,
        answer="Recommend Beta with lowest cost 320.0. [ev_1]",
        evidence=[EvidenceItem(evidence_id="ev_1", evidence_type=EvidenceType.FACT, description="Costs")],
        claims=[ClaimEvidence(claim_id="c1", claim_text="Beta 320.0", evidence_ids=["ev_1"], evidence_type=EvidenceType.FACT, is_supported=True)],
        tool_calls=[
            ToolCallRecord(
                turn=1,
                tool_name="sql_query",
                arguments={"sql": "SELECT supplier, cost FROM suppliers"},
                result=SQLQueryResult(success=True, sql="SELECT supplier, cost FROM suppliers", row_count=2, columns=["supplier", "cost"], data=[]),
            )
        ],
        analysis=DecisionAnalysis(
            analysis_id="a1",
            summary="Test",
            rankings=[{"candidate_id": "Alpha", "rank": 1, "score": 500.0}],  # WRONG candidate!
            recommendation=Recommendation(
                recommendation_id="r1",
                action_title="Focus on Alpha",
                rationale="Test",
                supporting_evidence_ids=["ev_1"],
                robustness_status="STABLE",
            ),
            robustness=RobustnessCheck(
                check_id="rob1",
                status="STABLE",  # RIGHT robustness status!
                baseline_scenario=RobustnessScenario(scenario_name="b", assumptions={}, result_summary={}),
                explanation="Stable",
            ),
        ),
    )
    ev = ResponseEvaluator.evaluate_case(item, resp, latency_ms=5.0, allowed_tables={"suppliers"})
    assert ev.tool_selection_correct is True
    assert ev.authorized_tables_only is True
    assert ev.numerical_accuracy is True
    assert ev.robustness_agreement is True
    assert ev.decision_agreement is False  # properly separated!


def test_j9_evaluator_no_fake_groundedness_and_tracks_denominators():
    item = BenchmarkItem(
        id="j9_nocl",
        category=BenchmarkCategory.FACTUAL,
        question="What is total revenue?",
        expected_numeric_values={"revenue": 999.0},
    )
    resp = AskResponse(success=True, question=item.question, answer="No numbers here.", claims=[], evidence=[], tool_calls=[])
    ev = ResponseEvaluator.evaluate_case(item, resp, latency_ms=2.0)
    assert ev.groundedness_score == 0.0
    assert ev.claim_verification_passed is None
    assert ev.numerical_accuracy is False


def test_j9_runner_separates_mock_mode_and_tracks_denominators(test_db_session):
    runner = BenchmarkRunner()
    ctx = AuthorizedDataContext(
        workspace_id="ws_j9_eval",
        user_id="usr_j9_eval",
        allowed_tables=("customers", "products", "orders", "order_items"),
        core_tables_enabled=True,
    )
    report = runner.run_benchmark(
        db=test_db_session,
        provider=MockLLMProvider(),
        provider_name="mock",
        persist_investigations=False,
        auth_context=ctx,
    )
    assert report.provider_mode == "mock_regression"
    assert report.benchmark_version == DATASET_VERSION
    assert report.unexecuted_cases == 0
    assert report.metric_denominators["total_cases"] == 20
    assert all(e.investigation_id is None for e in report.case_evaluations)
    # Every SQL table accessed in mock run must be authorized
    assert report.authorized_table_compliance_rate == 1.0

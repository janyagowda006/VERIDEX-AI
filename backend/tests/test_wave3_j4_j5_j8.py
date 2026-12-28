"""
Comprehensive unit and integration tests for VERIDEX-AI V2 Track J — Wave 3:
  - J4: Non-circular robustness evaluation
  - J5: Descriptive business analytics & deterministic anomaly detection
  - J8: Recommendation intelligence, objective intent alignment, and C13 rankings
"""

import copy
import math
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.schemas.anomaly import ANOMALY_DISCLAIMER
from app.schemas.authorization import AuthorizedDataContext
from app.schemas.evidence import EvidenceItem, EvidenceSource, EvidenceType
from app.services.anomaly_detection import (
    describe_dataset_columns,
    detect_anomalies,
    detect_table_anomalies,
)
from app.services.decision_engine import DecisionEngine, detect_question_intent
from app.services.robustness import (
    ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
    ROBUSTNESS_STATUS_SENSITIVE,
    ROBUSTNESS_STATUS_STABLE,
    RobustnessEngine,
)
from app.tools.registry import ToolRegistry


def _make_fact_evidence(ev_id: str = "ev_fact_1") -> EvidenceItem:
    return EvidenceItem(
        evidence_id=ev_id,
        evidence_type=EvidenceType.FACT,
        description="Verified analytical query output.",
        source=EvidenceSource(
            source_type="sql_query",
            query_hash="abc123",
            sql="SELECT region, revenue FROM sales",
            timestamp="2026-01-01T00:00:00Z",
            columns=["region", "revenue"],
            relevant_rows=[],
            execution_metadata={"row_count": 3},
        ),
    )


def _sqlite_session_with_sales():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE sales_data (entity TEXT, region TEXT, amount REAL)"))
        rows = [
            ("e1", "North", 100.0),
            ("e2", "North", 102.0),
            ("e3", "North", 99.0),
            ("e4", "North", 101.0),
            ("e5", "North", 100.5),
            ("e6", "North", 450.0),  # clear anomaly
        ]
        for ent, reg, amt in rows:
            conn.execute(
                text("INSERT INTO sales_data (entity, region, amount) VALUES (:e, :r, :a)"),
                {"e": ent, "r": reg, "a": amt},
            )
    Session = sessionmaker(bind=engine)
    return Session()


# =============================================================================
# J4 — NON-CIRCULAR ROBUSTNESS
# =============================================================================


class TestJ4NonCircularRobustness:
    def test_stable_non_uniform_scenario_and_no_mutation(self):
        engine = RobustnessEngine()
        data = [
            {"region": "North", "revenue": 400.0},
            {"region": "South", "revenue": 250.0},
            {"region": "East", "revenue": 210.0},
            {"region": "West", "revenue": 190.0},
        ]
        snapshot = copy.deepcopy(data)
        res = engine.evaluate_non_circular_robustness(
            baseline_data=data,
            evidence_items=[_make_fact_evidence()],
            scenario_shift_pct=10.0,
        )
        assert data == snapshot  # original input unmutated
        assert res.status == ROBUSTNESS_STATUS_STABLE
        names = [s.scenario_name for s in res.alternate_scenarios]
        assert "targeted_leader_shock_10pct" in names
        assert "exclude_largest_contributor" in names
        # Confirm legacy uniform proportional scaling names are NOT used
        assert not any("minus_10_percent" in n or "plus_10_percent" in n for n in names)

    def test_sensitive_targeted_shock_ranking_reversal(self):
        engine = RobustnessEngine()
        data = [
            {"region": "North", "revenue": 102.0},
            {"region": "South", "revenue": 100.0},
            {"region": "East", "revenue": 80.0},
        ]
        res = engine.evaluate_non_circular_robustness(
            baseline_data=data,
            scenario_shift_pct=10.0,
        )
        assert res.status == ROBUSTNESS_STATUS_SENSITIVE
        shock = next(s for s in res.alternate_scenarios if s.scenario_name.startswith("targeted_leader_shock_"))
        assert shock.is_recommendation_changed is True
        assert shock.result_summary["baseline_top"] == "North"
        assert shock.result_summary["scenario_top"] == "South"
        assert shock.result_summary["ranking_reversed"] is True

    def test_leave_one_out_concentration_risk(self):
        engine = RobustnessEngine()
        data = [
            {"region": "North", "revenue": 700.0},
            {"region": "South", "revenue": 160.0},
            {"region": "East", "revenue": 140.0},
        ]
        res = engine.evaluate_non_circular_robustness(baseline_data=data)
        assert res.status == ROBUSTNESS_STATUS_SENSITIVE
        excl = next(s for s in res.alternate_scenarios if s.scenario_name == "exclude_largest_contributor")
        assert excl.result_summary["concentration_risk"] is True
        assert excl.result_summary["leader_share_percent"] == 70.0
        assert excl.result_summary["remaining_top"] == "South"

    def test_discount_and_margin_stress_and_weight_perturbation(self):
        engine = RobustnessEngine()
        data = [
            {"region": "North", "revenue": 100.0, "discount": 0.05, "profit_margin": 0.20, "growth": 5.0},
            {"region": "South", "revenue": 95.0, "discount": 0.02, "profit_margin": 0.30, "growth": 40.0},
            {"region": "East", "revenue": 60.0, "discount": 0.0, "profit_margin": 0.25, "growth": 10.0},
        ]
        res = engine.evaluate_non_circular_robustness(baseline_data=data)
        names = [s.scenario_name for s in res.alternate_scenarios]
        assert "discount_stress_plus_5pp" in names
        assert "margin_stress_minus_5pp" in names
        assert "criterion_weight_perturbation" in names
        assert res.status == ROBUSTNESS_STATUS_SENSITIVE

    def test_alternate_order_status_exclusion_scenario(self):
        engine = RobustnessEngine()
        baseline = [
            {"region": "North", "revenue": 500.0},
            {"region": "South", "revenue": 420.0},
        ]
        completed_only = [
            {"region": "North", "revenue": 350.0},
            {"region": "South", "revenue": 410.0},
        ]
        res = engine.evaluate_non_circular_robustness(
            baseline_data=baseline,
            alternate_data=completed_only,
            alternate_label="exclude_cancelled_orders",
        )
        assert res.status == ROBUSTNESS_STATUS_SENSITIVE
        alt = next(s for s in res.alternate_scenarios if s.scenario_name == "exclude_cancelled_orders")
        assert alt.result_summary["ranking_reversed"] is True
        assert alt.result_summary["top_candidate"] == "South"

    def test_exact_tie_marked_sensitive(self):
        engine = RobustnessEngine()
        data = [
            {"region": "North", "revenue": 200.0},
            {"region": "South", "revenue": 200.0},
            {"region": "East", "revenue": 150.0},
        ]
        res = engine.evaluate_non_circular_robustness(baseline_data=data)
        assert res.status == ROBUSTNESS_STATUS_SENSITIVE
        assert res.baseline_scenario.result_summary["has_exact_tie_for_first"] is True

    def test_single_candidate_returns_insufficient_evidence(self):
        engine = RobustnessEngine()
        res = engine.evaluate_non_circular_robustness(
            baseline_data=[{"region": "North", "revenue": 200.0}]
        )
        assert res.status == ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE
        assert res.alternate_scenarios == []

    def test_empty_and_non_numeric_return_insufficient_evidence(self):
        engine = RobustnessEngine()
        assert engine.evaluate_non_circular_robustness([]).status == ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE
        assert engine.evaluate_non_circular_robustness(
            [{"region": "North", "label": "abc"}, {"region": "South", "label": "def"}]
        ).status == ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE

    def test_duplicate_candidate_keys_no_index_error(self):
        engine = RobustnessEngine()
        data = [
            {"region": "North", "revenue": 300.0},
            {"region": "North", "revenue": 250.0},
        ]
        res = engine.evaluate_non_circular_robustness(baseline_data=data)
        assert res.status in {ROBUSTNESS_STATUS_STABLE, ROBUSTNESS_STATUS_SENSITIVE}
        excl = next(s for s in res.alternate_scenarios if s.scenario_name == "exclude_largest_contributor")
        assert excl.result_summary["remaining_top"] == "North"
        assert excl.result_summary["remaining_total"] == 250.0


# =============================================================================
# J5 — DESCRIPTIVE ANALYTICS & DETERMINISTIC ANOMALY DETECTION
# =============================================================================


class TestJ5AnomalyDetection:
    @pytest.mark.parametrize("method", ["auto", "iqr", "mad", "modified_z_score", "z_score"])
    def test_detects_known_anomaly_all_methods(self, method):
        rows = [
            {"id": f"r{i}", "cost": v}
            for i, v in enumerate([10.0, 10.5, 9.8, 10.2, 10.1, 9.9, 10.3, 10.0, 10.1, 9.95, 10.05, 50.0])
        ]
        res = detect_anomalies(rows, "cost", dataset_name="ops", entity_col="id", method=method)
        assert res.status == "ANOMALIES_FOUND"
        assert res.disclaimer == ANOMALY_DISCLAIMER
        assert any(a.entity_or_period == "r11" and a.observed_value == 50.0 for a in res.anomalies)
        assert len(res.evidence) >= 1
        assert all(ev.evidence_type in {EvidenceType.FACT, EvidenceType.DERIVED_FACT} for ev in res.evidence)

    def test_normal_observations_return_no_anomalies(self):
        rows = [{"id": f"r{i}", "val": v} for i, v in enumerate([10.0, 10.1, 9.9, 10.2, 9.8, 10.0, 10.1])]
        res = detect_anomalies(rows, "val", entity_col="id", method="iqr")
        assert res.status == "NO_ANOMALIES"
        assert res.anomalies == []

    def test_grouped_anomaly_detection(self):
        rows = (
            [{"grp": "A", "id": f"a{i}", "val": v} for i, v in enumerate([10, 11, 10, 9, 10, 80])]
            + [{"grp": "B", "id": f"b{i}", "val": v} for i, v in enumerate([100, 101, 99, 100, 102, 100])]
        )
        res = detect_anomalies(rows, "val", entity_col="id", group_by="grp", method="modified_z_score")
        assert res.status == "ANOMALIES_FOUND"
        assert len(res.anomalies) == 1
        assert res.anomalies[0].group == "A"
        assert res.anomalies[0].entity_or_period == "a5"

    def test_constant_series_zero_dispersion_insufficient_evidence(self):
        rows = [{"id": f"r{i}", "val": 42.0} for i in range(6)]
        res = detect_anomalies(rows, "val", entity_col="id", method="mad")
        assert res.status == "INSUFFICIENT_EVIDENCE"
        assert any("zero" in lim.lower() or "constant" in lim.lower() for lim in res.limitations)

    def test_missing_invalid_and_small_samples_handled(self):
        rows = [
            {"id": "1", "val": 10.0},
            {"id": "2", "val": None},
            {"id": "3", "val": "bad"},
            {"id": "4", "val": float("nan")},
            {"id": "5", "val": 12.0},
        ]
        res = detect_anomalies(rows, "val", entity_col="id", min_samples=5)
        assert res.status == "INSUFFICIENT_EVIDENCE"
        assert res.missing_or_invalid_count == 3
        assert res.valid_observations == 2

    def test_describe_arbitrary_non_retail_dataset(self):
        rows = [
            {"ticket_id": "T1", "team": "Support", "resolution_hrs": 2.5},
            {"ticket_id": "T2", "team": "Support", "resolution_hrs": 3.0},
            {"ticket_id": "T3", "team": "Billing", "resolution_hrs": None},
            {"ticket_id": "T4", "team": "Billing", "resolution_hrs": 4.5},
        ]
        profile = describe_dataset_columns(rows)
        assert profile["ticket_id"]["type"] == "categorical"
        assert profile["team"]["distinct"] == 2
        assert profile["resolution_hrs"]["type"] == "numeric"
        assert profile["resolution_hrs"]["missing_count"] == 1
        assert math.isclose(profile["resolution_hrs"]["median"], 3.0, rel_tol=1e-9)

    def test_tool_registry_enforces_c4_authorization(self):
        db = _sqlite_session_with_sales()
        registry = ToolRegistry()
        # No auth_context -> denied (fail-closed)
        denied = registry.execute_tool(
            "anomaly_detection",
            db,
            {"table_name": "sales_data", "metric_col": "amount", "entity_col": "entity"},
            auth_context=None,
        )
        assert denied.success is False
        assert denied.error_type == "AUTHORIZATION_DENIED"

        # Authorized context -> succeeds and detects anomaly
        ctx = AuthorizedDataContext(
            user_id="u1",
            workspace_id="w1",
            allowed_tables=("sales_data",),
            core_tables_enabled=False,
        )
        ok = registry.execute_tool(
            "anomaly_detection",
            db,
            {"table_name": "sales_data", "metric_col": "amount", "entity_col": "entity"},
            auth_context=ctx,
        )
        assert ok.success is True
        assert ok.output_data["status"] == "ANOMALIES_FOUND"
        assert any(a["entity_or_period"] == "e6" for a in ok.output_data["anomalies"])

    def test_table_anomaly_rejects_sql_injection_identifier(self):
        db = _sqlite_session_with_sales()
        ctx = AuthorizedDataContext(
            user_id="u1",
            workspace_id="w1",
            allowed_tables=("sales_data",),
            core_tables_enabled=False,
        )
        with pytest.raises(ValueError, match="Invalid SQL identifier"):
            detect_table_anomalies(
                db,
                "sales_data; DROP TABLE sales_data",
                "amount",
                auth_context=ctx,
            )


# =============================================================================
# J8 — RECOMMENDATION INTELLIGENCE & CONTRACT C13
# =============================================================================


class TestJ8RecommendationIntelligence:
    def test_question_intent_detection(self):
        assert detect_question_intent("Which supplier has the lowest cost?") == "minimize"
        assert detect_question_intent("How can we minimize churn risk?") == "minimize"
        assert detect_question_intent("Which region generated the highest revenue?") == "maximize"
        # Diagnostic phrase should NOT accidentally flip to minimize
        assert detect_question_intent("Why did revenue drop in Q3?") == "maximize"

    def test_minimize_objective_ranks_ascending_and_c13_keys(self):
        engine = DecisionEngine()
        rows = [
            {"supplier": "Alpha", "cost": 500.0},
            {"supplier": "Beta", "cost": 320.0},
            {"supplier": "Gamma", "cost": 410.0},
        ]
        ev = [_make_fact_evidence()]
        analysis = engine.analyze_decision(
            question="Which supplier minimizes cost?",
            evidence_items=ev,
            query_data=rows,
        )
        assert [r["candidate_id"] for r in analysis.rankings] == ["Beta", "Gamma", "Alpha"]
        for r in analysis.rankings:
            assert {"candidate_id", "rank", "score", "details"}.issubset(r.keys())
            assert r["details"]["objective"] == "minimize"
        assert analysis.criteria_evaluated[0].operator == "<"
        assert "Beta" in analysis.recommendation.action_title
        assert analysis.recommendation.supporting_evidence_ids == ["ev_fact_1"]

    def test_missing_and_invalid_metrics_disclosed_and_ties_flagged(self):
        engine = DecisionEngine()
        rows = [
            {"region": "North", "revenue": 100.0},
            {"region": "South", "revenue": 100.0},
            {"region": "East", "revenue": None},
            {"region": "West", "revenue": float("nan")},
        ]
        analysis = engine.analyze_decision(
            question="Which region has the highest revenue?",
            evidence_items=[_make_fact_evidence()],
            query_data=rows,
        )
        assert len(analysis.rankings) == 2
        assert analysis.rankings[0]["details"]["tied"] is True
        assert any("Excluded 2" in lim for lim in analysis.recommendation.limitations)
        assert any("Exact tie" in lim for lim in analysis.recommendation.limitations)

    def test_empty_candidates_insufficient_evidence(self):
        engine = DecisionEngine()
        analysis = engine.analyze_decision(
            question="Which product is best?",
            evidence_items=[],
            query_data=[],
        )
        assert analysis.rankings == []
        assert analysis.recommendation.robustness_status == "INSUFFICIENT_EVIDENCE"

    def test_multi_criteria_weight_sensitivity_reversal(self):
        engine = DecisionEngine()
        candidates = [
            {"candidate_id": "OptionA", "revenue": 100.0, "cost": 80.0},
            {"candidate_id": "OptionB", "revenue": 60.0, "cost": 20.0},
        ]
        criteria = [
            {"name": "Revenue", "metric": "revenue", "direction": "maximize"},
            {"name": "Cost", "metric": "cost", "direction": "minimize"},
        ]
        rev_heavy = engine.analyze_decision(
            question="Best option?",
            evidence_items=[_make_fact_evidence()],
            query_data=candidates,
            criteria=criteria,
            weights={"Revenue": 0.8, "Cost": 0.2},
        )
        cost_heavy = engine.analyze_decision(
            question="Best option?",
            evidence_items=[_make_fact_evidence()],
            query_data=candidates,
            criteria=criteria,
            weights={"Revenue": 0.2, "Cost": 0.8},
        )
        assert rev_heavy.rankings[0]["candidate_id"] == "OptionA"
        assert cost_heavy.rankings[0]["candidate_id"] == "OptionB"

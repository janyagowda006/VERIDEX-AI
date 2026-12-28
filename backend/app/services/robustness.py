import math
from typing import List, Dict, Any, Optional, Tuple
from app.schemas.evidence import EvidenceItem, EvidenceType
from app.schemas.decision import RobustnessScenario, RobustnessCheck

# Explicit default threshold constants
DEFAULT_MARGIN_SENSITIVITY_THRESHOLD_PCT: float = 5.0
DEFAULT_SCENARIO_THRESHOLD_PCT: float = 5.0
DEFAULT_OUTLIER_THRESHOLD_PCT: float = 10.0

ROBUSTNESS_STATUS_STABLE = "STABLE"
ROBUSTNESS_STATUS_SENSITIVE = "SENSITIVE"
ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


def _is_valid_threshold(val: Any) -> bool:
    """Validates that a threshold is a finite, non-negative real number."""
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        f_val = float(val)
        return math.isfinite(f_val) and f_val >= 0.0
    except (ValueError, TypeError, OverflowError):
        return False


def _is_valid_finite_number(val: Any) -> bool:
    """Validates that a value is a valid, finite real number (not None, bool, str, NaN, or inf)."""
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except (ValueError, TypeError, OverflowError):
        return False


def _safe_float(val: Any) -> Optional[float]:
    """Safely converts a value to float if valid and finite, else returns None."""
    if _is_valid_finite_number(val):
        return float(val)
    return None


class RobustnessEngine:
    """
    Deterministic Robustness Testing Engine for VERIDEX.
    Tests baseline findings against explicit alternative scenarios and evaluates outlier sensitivity.
    Returns deterministic status: STABLE, SENSITIVE, or INSUFFICIENT_EVIDENCE.
    Zero arbitrary confidence percentages. Pure Python calculations with strict finite numeric guards.
    """

    def __init__(self):
        self._counter = 0

    def generate_id(self, prefix: str = "rob") -> str:
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def run_robustness_assessment(
        self,
        evidence_items: List[EvidenceItem],
        query_data: Optional[List[Dict[str, Any]]] = None,
        alternate_data: Optional[List[Dict[str, Any]]] = None,
        scenario_description: str = "Order status filtering sensitivity check",
        alternate_scenarios: Optional[List[Dict[str, Any]]] = None,
        sensitivity_threshold_pct: float = DEFAULT_MARGIN_SENSITIVITY_THRESHOLD_PCT
    ) -> RobustnessCheck:
        """
        Runs a deterministic sensitivity check comparing baseline query findings against
        an alternate scenario or explicit multi-scenario definitions.
        Preserves backward compatibility with Phase 6 call signatures.
        """
        check_id = self.generate_id("rob")
        fact_ids = [ev.evidence_id for ev in evidence_items if ev.evidence_type == EvidenceType.FACT]

        # Validate threshold
        if not _is_valid_threshold(sensitivity_threshold_pct):
            baseline = RobustnessScenario(
                scenario_name="baseline_scenario",
                assumptions={"sensitivity_threshold_pct": str(sensitivity_threshold_pct)},
                result_summary={"error": "Invalid threshold value"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation=f"Invalid sensitivity_threshold_pct '{sensitivity_threshold_pct}': threshold must be a finite, non-negative number.",
                supporting_evidence_ids=fact_ids
            )

        if not isinstance(query_data, list) or len(query_data) == 0 or not isinstance(query_data[0], dict) or not query_data[0]:
            baseline = RobustnessScenario(
                scenario_name="baseline_scenario",
                assumptions={"order_status": "Completed"},
                result_summary={"row_count": len(query_data) if isinstance(query_data, list) else 0},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="Insufficient database query evidence returned to run robustness assessment.",
                supporting_evidence_ids=fact_ids
            )

        # Multi-scenario path if explicitly supplied
        if alternate_scenarios is not None and len(alternate_scenarios) > 0:
            return self.evaluate_multi_scenario_robustness(
                baseline_data=query_data,
                scenarios=alternate_scenarios,
                evidence_items=evidence_items,
                threshold_pct=sensitivity_threshold_pct,
                scenario_description=scenario_description
            )

        # Build baseline summary
        first_row = query_data[0]
        key_col = next((c for c in ["candidate_id", "candidate", "name", "id", "region", "product_name", "customer_name", "category"] if c in first_row), list(first_row.keys())[0])
        baseline_top = first_row.get(key_col)

        baseline_scenario = RobustnessScenario(
            scenario_name="baseline_completed_orders",
            assumptions={"order_status": "Completed", "primary_key": key_col},
            result_summary={"top_candidate": baseline_top, "total_rows": len(query_data)},
            is_recommendation_changed=False
        )

        alt_scenarios_list: List[RobustnessScenario] = []

        if alternate_data is not None and len(alternate_data) > 0:
            if not isinstance(alternate_data, list) or not isinstance(alternate_data[0], dict):
                return RobustnessCheck(
                    check_id=check_id,
                    status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                    baseline_scenario=baseline_scenario,
                    alternate_scenarios=[],
                    explanation="Invalid alternate data format: expected list of dictionaries.",
                    supporting_evidence_ids=fact_ids
                )
            alt_top = alternate_data[0].get(key_col)
            is_changed = (alt_top != baseline_top)

            alt_scenario = RobustnessScenario(
                scenario_name="alternate_all_order_statuses",
                assumptions={"order_status": "All (Completed + Returned + Cancelled)", "primary_key": key_col},
                result_summary={"top_candidate": alt_top, "total_rows": len(alternate_data)},
                is_recommendation_changed=is_changed
            )
            alt_scenarios_list.append(alt_scenario)

            status = ROBUSTNESS_STATUS_SENSITIVE if is_changed else ROBUSTNESS_STATUS_STABLE
            change_desc = "changed top business segment" if is_changed else "remained consistent"
            explanation = f"Robustness check assessed '{scenario_description}': baseline top '{baseline_top}' {change_desc} under alternate scenario ('{alt_top}'). Status: {status}."
        else:
            # Synthetic sensitivity test against second-place gap if alternate data not provided directly
            if len(query_data) >= 2:
                second_row = query_data[1]
                if not isinstance(second_row, dict):
                    return RobustnessCheck(
                        check_id=check_id,
                        status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                        baseline_scenario=baseline_scenario,
                        alternate_scenarios=[],
                        explanation="Invalid query data: expected row dictionary.",
                        supporting_evidence_ids=fact_ids
                    )
                candidate_cols = [c for c in first_row.keys() if c != key_col]
                m_col = None
                for c in candidate_cols:
                    if _is_valid_finite_number(first_row.get(c)) or _is_valid_finite_number(second_row.get(c)):
                        m_col = c
                        break
                if not m_col and candidate_cols:
                    m_col = candidate_cols[0]

                if m_col:
                    v1_raw = first_row.get(m_col)
                    v2_raw = second_row.get(m_col)

                    if not _is_valid_finite_number(v1_raw) or not _is_valid_finite_number(v2_raw):
                        return RobustnessCheck(
                            check_id=check_id,
                            status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                            baseline_scenario=baseline_scenario,
                            alternate_scenarios=[],
                            explanation="Invalid non-numeric or non-finite metric values in query data.",
                            supporting_evidence_ids=fact_ids
                        )

                    v1 = float(v1_raw)
                    v2 = float(v2_raw)
                    if v1 == 0.0:
                        return RobustnessCheck(
                            check_id=check_id,
                            status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                            baseline_scenario=baseline_scenario,
                            alternate_scenarios=[],
                            explanation="Baseline top candidate metric is zero; lead margin percentage is undefined.",
                            supporting_evidence_ids=fact_ids
                        )

                    gap_pct = round(((v1 - v2) / abs(v1)) * 100, 2)
                    is_sensitive = (gap_pct < sensitivity_threshold_pct)
                    status = ROBUSTNESS_STATUS_SENSITIVE if is_sensitive else ROBUSTNESS_STATUS_STABLE

                    alt_scenario = RobustnessScenario(
                        scenario_name="alternate_margin_sensitivity",
                        assumptions={"lead_margin_threshold": f"{sensitivity_threshold_pct}%"},
                        result_summary={"lead_margin_percent": gap_pct, "second_candidate": second_row.get(key_col)},
                        is_recommendation_changed=is_sensitive
                    )
                    alt_scenarios_list.append(alt_scenario)

                    explanation = f"Robustness check evaluated lead margin gap ({gap_pct}%). Top candidate '{baseline_top}' lead is {'narrow (<' + str(sensitivity_threshold_pct) + '%), making finding SENSITIVE' if is_sensitive else 'strong (>=' + str(sensitivity_threshold_pct) + '%), making finding STABLE'}."
                else:
                    status = ROBUSTNESS_STATUS_STABLE
                    explanation = f"Baseline query findings for '{baseline_top}' verified. Status: STABLE."
            else:
                status = ROBUSTNESS_STATUS_STABLE
                explanation = f"Single-record finding for '{baseline_top}' verified. Status: STABLE."

        return RobustnessCheck(
            check_id=check_id,
            status=status,
            baseline_scenario=baseline_scenario,
            alternate_scenarios=alt_scenarios_list,
            explanation=explanation,
            supporting_evidence_ids=fact_ids
        )

    def evaluate_multi_scenario_robustness(
        self,
        baseline_data: List[Dict[str, Any]],
        scenarios: List[Dict[str, Any]],
        evidence_items: Optional[List[EvidenceItem]] = None,
        key_col: Optional[str] = None,
        metric_col: Optional[str] = None,
        threshold_pct: float = DEFAULT_SCENARIO_THRESHOLD_PCT,
        scenario_description: str = "Multi-scenario sensitivity evaluation"
    ) -> RobustnessCheck:
        """
        Deterministically evaluates multiple explicitly supplied alternate scenarios against baseline data.
        Supported scenario representations:
        - Explicit dataset: {"name": str, "data": List[Dict[str, Any]]}
        - Metric adjustments: {"name": str, "adjustments": Dict[str, float]} (e.g. {"revenue": -10.0})
        - Pre-evaluated summary: {"name": str, "result_summary": Dict[str, Any], "is_recommendation_changed": bool}

        Deterministic Threshold Rule:
        A scenario triggers SENSITIVE classification if:
        1. The top candidate changes (alt_top != baseline_top), OR
        2. Where the scenario metric is comparable, the percentage metric shift exceeds threshold_pct:
           abs((alt_metric - baseline_metric) / baseline_metric) * 100 >= threshold_pct.
        If non-numeric, NaN, infinite, or invalid inputs are encountered, status is INSUFFICIENT_EVIDENCE.
        """
        check_id = self.generate_id("rob")
        fact_ids = [ev.evidence_id for ev in (evidence_items or []) if ev.evidence_type == EvidenceType.FACT]

        # 1. Validate threshold
        if not _is_valid_threshold(threshold_pct):
            baseline = RobustnessScenario(
                scenario_name="baseline_scenario",
                assumptions={"threshold_pct": str(threshold_pct)},
                result_summary={"error": "Invalid threshold value"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation=f"Invalid threshold_pct '{threshold_pct}': threshold must be a finite, non-negative number.",
                supporting_evidence_ids=fact_ids
            )

        # 2. Validate baseline data
        if not isinstance(baseline_data, list) or len(baseline_data) == 0:
            baseline = RobustnessScenario(
                scenario_name="baseline_scenario",
                assumptions={"row_count": len(baseline_data) if isinstance(baseline_data, list) else 0},
                result_summary={"error": "Empty or invalid baseline data"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="Insufficient database query evidence returned to run multi-scenario robustness assessment.",
                supporting_evidence_ids=fact_ids
            )

        for r in baseline_data:
            if not isinstance(r, dict):
                baseline = RobustnessScenario(
                    scenario_name="baseline_scenario",
                    assumptions={"error": "invalid_row_type"},
                    result_summary={"error": f"Invalid row type: {type(r).__name__}"},
                    is_recommendation_changed=False
                )
                return RobustnessCheck(
                    check_id=check_id,
                    status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                    baseline_scenario=baseline,
                    alternate_scenarios=[],
                    explanation=f"Baseline data rows must be dictionaries, got {type(r).__name__}.",
                    supporting_evidence_ids=fact_ids
                )

        first_row = baseline_data[0]
        if not first_row:
            baseline = RobustnessScenario(
                scenario_name="baseline_scenario",
                assumptions={"error": "empty_first_row"},
                result_summary={"error": "Empty first record in baseline data"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="Baseline data contains empty records.",
                supporting_evidence_ids=fact_ids
            )

        # 3. Validate scenarios list
        if not isinstance(scenarios, list) or len(scenarios) == 0:
            baseline = RobustnessScenario(
                scenario_name="baseline_scenario",
                assumptions={"row_count": len(baseline_data)},
                result_summary={"total_records": len(baseline_data)},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="No alternate scenarios supplied for multi-scenario evaluation.",
                supporting_evidence_ids=fact_ids
            )

        eff_key = key_col or next((c for c in ["candidate_id", "candidate", "name", "id", "region", "product_name", "customer_name", "category"] if c in first_row), list(first_row.keys())[0])

        if metric_col:
            eff_metric = metric_col
        else:
            # Check non-key columns across baseline rows and scenario data
            candidate_metrics = [c for c in first_row.keys() if c != eff_key]
            eff_metric = None
            for c in candidate_metrics:
                is_num_in_baseline = any(isinstance(r.get(c), (int, float)) for r in baseline_data if isinstance(r, dict))
                is_num_in_scenario = any(
                    isinstance(r.get(c), (int, float))
                    for sc in scenarios if isinstance(sc, dict) and "data" in sc and isinstance(sc.get("data"), list)
                    for r in sc["data"] if isinstance(r, dict)
                )
                has_adj_in_scenario = any(
                    isinstance(sc, dict) and "adjustments" in sc and isinstance(sc.get("adjustments"), dict) and c in sc["adjustments"]
                    for sc in scenarios
                )
                if is_num_in_baseline or is_num_in_scenario or has_adj_in_scenario:
                    eff_metric = c
                    break

            if not eff_metric and candidate_metrics:
                eff_metric = candidate_metrics[0]

        # Validate that baseline metric values are valid finite numbers if metric column is present
        if eff_metric:
            for r in baseline_data:
                val = r.get(eff_metric)
                if not _is_valid_finite_number(val):
                    baseline = RobustnessScenario(
                        scenario_name="baseline_scenario",
                        assumptions={"primary_key": eff_key, "metric": eff_metric},
                        result_summary={"error": f"Invalid non-numeric or non-finite metric value: {val}"},
                        is_recommendation_changed=False
                    )
                    return RobustnessCheck(
                        check_id=check_id,
                        status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                        baseline_scenario=baseline,
                        alternate_scenarios=[],
                        explanation=f"Invalid non-numeric or non-finite metric value '{val}' detected in baseline data.",
                        supporting_evidence_ids=fact_ids
                    )

            sorted_baseline = sorted(baseline_data, key=lambda r: float(r[eff_metric]), reverse=True)
            baseline_top = sorted_baseline[0].get(eff_key)
            baseline_val = float(sorted_baseline[0][eff_metric])
        else:
            sorted_baseline = list(baseline_data)
            baseline_top = sorted_baseline[0].get(eff_key)
            baseline_val = None

        baseline_scenario = RobustnessScenario(
            scenario_name="baseline_scenario",
            assumptions={"primary_key": eff_key, "metric": eff_metric, "threshold_pct": threshold_pct, "total_records": len(baseline_data)},
            result_summary={"top_candidate": baseline_top, "metric_value": baseline_val},
            is_recommendation_changed=False
        )

        alt_scenarios_list: List[RobustnessScenario] = []

        for idx, sc in enumerate(scenarios, start=1):
            if not isinstance(sc, dict):
                return RobustnessCheck(
                    check_id=check_id,
                    status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                    baseline_scenario=baseline_scenario,
                    alternate_scenarios=[],
                    explanation=f"Scenario entries must be dictionaries, got {type(sc).__name__}.",
                    supporting_evidence_ids=fact_ids
                )
            sc_name = sc.get("scenario_name") or sc.get("name") or f"scenario_{idx}"
            sc_assumptions = dict(sc.get("assumptions") or {})
            sc_assumptions["threshold_pct"] = threshold_pct

            # Case A: Explicit alternate data rows
            if "data" in sc:
                sc_data = sc["data"]
                if not isinstance(sc_data, list) or len(sc_data) == 0:
                    return RobustnessCheck(
                        check_id=check_id,
                        status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                        baseline_scenario=baseline_scenario,
                        alternate_scenarios=[],
                        explanation=f"Scenario '{sc_name}' contains empty or invalid data rows.",
                        supporting_evidence_ids=fact_ids
                    )

                for row in sc_data:
                    if not isinstance(row, dict):
                        return RobustnessCheck(
                            check_id=check_id,
                            status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                            baseline_scenario=baseline_scenario,
                            alternate_scenarios=[],
                            explanation=f"Scenario '{sc_name}' contains invalid non-dict row: {row}.",
                            supporting_evidence_ids=fact_ids
                        )
                if eff_metric:
                    for row in sc_data:
                        v = row.get(eff_metric)
                        if not _is_valid_finite_number(v):
                            return RobustnessCheck(
                                check_id=check_id,
                                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                                baseline_scenario=baseline_scenario,
                                alternate_scenarios=[],
                                explanation=f"Invalid non-numeric or non-finite metric value '{v}' in scenario '{sc_name}'.",
                                supporting_evidence_ids=fact_ids
                            )
                    sorted_alt = sorted(sc_data, key=lambda r: float(r[eff_metric]), reverse=True)
                    alt_top = sorted_alt[0].get(eff_key) if sorted_alt else None
                    alt_val = float(sorted_alt[0][eff_metric]) if sorted_alt else None
                else:
                    sorted_alt = list(sc_data)
                    alt_top = sorted_alt[0].get(eff_key) if sorted_alt else None
                    alt_val = None

            # Case B: Adjustments applied to baseline data
            elif "adjustments" in sc:
                adjs = sc["adjustments"]
                if not isinstance(adjs, dict):
                    return RobustnessCheck(
                        check_id=check_id,
                        status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                        baseline_scenario=baseline_scenario,
                        alternate_scenarios=[],
                        explanation=f"Scenario '{sc_name}' adjustments must be a dictionary.",
                        supporting_evidence_ids=fact_ids
                    )

                for k, adj_v in adjs.items():
                    if not _is_valid_finite_number(adj_v):
                        return RobustnessCheck(
                            check_id=check_id,
                            status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                            baseline_scenario=baseline_scenario,
                            alternate_scenarios=[],
                            explanation=f"Invalid non-numeric or non-finite adjustment '{adj_v}' for '{k}' in scenario '{sc_name}'.",
                            supporting_evidence_ids=fact_ids
                        )

                sc_assumptions.update(adjs)
                adjusted_rows = []
                for row in baseline_data:
                    new_row = dict(row)
                    if eff_metric and eff_metric in adjs:
                        pct = float(adjs[eff_metric])
                        curr_v = float(new_row[eff_metric])
                        new_row[eff_metric] = round(curr_v * (1.0 + pct / 100.0), 4)
                    entity_val = str(new_row.get(eff_key))
                    if entity_val in adjs and eff_metric:
                        pct = float(adjs[entity_val])
                        curr_v = float(new_row[eff_metric])
                        new_row[eff_metric] = round(curr_v * (1.0 + pct / 100.0), 4)
                    adjusted_rows.append(new_row)

                if eff_metric:
                    sorted_alt = sorted(adjusted_rows, key=lambda r: float(r[eff_metric]), reverse=True)
                    alt_top = sorted_alt[0].get(eff_key) if sorted_alt else None
                    alt_val = float(sorted_alt[0][eff_metric]) if sorted_alt else None
                else:
                    sorted_alt = adjusted_rows
                    alt_top = sorted_alt[0].get(eff_key) if sorted_alt else None
                    alt_val = None

            # Case C: Pre-evaluated summary
            else:
                res_sum = sc.get("result_summary", {})
                if not isinstance(res_sum, dict):
                    return RobustnessCheck(
                        check_id=check_id,
                        status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                        baseline_scenario=baseline_scenario,
                        alternate_scenarios=[],
                        explanation=f"Scenario '{sc_name}' result_summary must be a dictionary.",
                        supporting_evidence_ids=fact_ids
                    )
                alt_top = res_sum.get("top_candidate")
                raw_mv = res_sum.get("metric_value")
                if raw_mv is not None and not _is_valid_finite_number(raw_mv):
                    return RobustnessCheck(
                        check_id=check_id,
                        status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                        baseline_scenario=baseline_scenario,
                        alternate_scenarios=[],
                        explanation=f"Invalid non-numeric or non-finite metric_value '{raw_mv}' in scenario '{sc_name}'.",
                        supporting_evidence_ids=fact_ids
                    )
                alt_val = _safe_float(raw_mv)

            # Deterministic Threshold & Ranking Rule Evaluation
            candidate_changed = bool(alt_top is not None and baseline_top is not None and alt_top != baseline_top)

            if baseline_val is not None and alt_val is not None and baseline_val != 0.0:
                metric_shift_pct = round(((alt_val - baseline_val) / abs(baseline_val)) * 100, 2)
                metric_exceeded_threshold = bool(abs(metric_shift_pct) >= threshold_pct)
            else:
                metric_shift_pct = None
                metric_exceeded_threshold = False

            # Sensitivity determination: recommendation change OR metric exceeded threshold
            is_scenario_sensitive = candidate_changed or metric_exceeded_threshold
            if "is_recommendation_changed" in sc and not ("data" in sc or "adjustments" in sc):
                is_scenario_sensitive = bool(sc["is_recommendation_changed"])

            summary = {
                "top_candidate": alt_top,
                "metric_value": alt_val,
                "metric_shift_percent": metric_shift_pct,
                "threshold_pct": threshold_pct,
                "candidate_changed": candidate_changed,
                "metric_exceeded_threshold": metric_exceeded_threshold
            }

            alt_scenario = RobustnessScenario(
                scenario_name=sc_name,
                assumptions=sc_assumptions,
                result_summary=summary,
                is_recommendation_changed=is_scenario_sensitive
            )
            alt_scenarios_list.append(alt_scenario)

        changed_scenarios = [s.scenario_name for s in alt_scenarios_list if s.is_recommendation_changed]
        is_sensitive = len(changed_scenarios) > 0
        status = ROBUSTNESS_STATUS_SENSITIVE if is_sensitive else ROBUSTNESS_STATUS_STABLE

        if is_sensitive:
            explanation = (
                f"{scenario_description} (threshold={threshold_pct}%): finding changed or exceeded threshold under "
                f"{len(changed_scenarios)} of {len(alt_scenarios_list)} alternate scenario(s) "
                f"({', '.join(changed_scenarios)}). Status: SENSITIVE."
            )
        else:
            explanation = (
                f"{scenario_description} (threshold={threshold_pct}%): baseline top candidate '{baseline_top}' "
                f"remained consistent and metric shifts stayed within {threshold_pct}% across all "
                f"{len(alt_scenarios_list)} alternate scenario(s). Status: STABLE."
            )

        return RobustnessCheck(
            check_id=check_id,
            status=status,
            baseline_scenario=baseline_scenario,
            alternate_scenarios=alt_scenarios_list,
            explanation=explanation,
            supporting_evidence_ids=fact_ids
        )

    def evaluate_outlier_sensitivity(
        self,
        values: List[Any],
        metric_type: str = "mean",
        threshold_pct: float = DEFAULT_OUTLIER_THRESHOLD_PCT,
        labels: Optional[List[str]] = None,
        evidence_items: Optional[List[EvidenceItem]] = None,
        metric_name: str = "metric"
    ) -> RobustnessCheck:
        """
        Deterministically evaluates whether individual observations materially influence a summary metric
        using leave-one-out (jackknife) sensitivity analysis.
        Threshold rule: an observation is an influential outlier if its omission alters the baseline metric by >= threshold_pct.

        Classification:
        - SENSITIVE: >= 1 observation alters the metric by >= threshold_pct.
        - STABLE: no observation alters the metric by >= threshold_pct.
        - INSUFFICIENT_EVIDENCE: empty input, < 2 observations, non-finite values (NaN/inf), invalid types,
          or baseline metric == 0 (since percentage change is undefined).
        """
        check_id = self.generate_id("rob")
        fact_ids = [ev.evidence_id for ev in (evidence_items or []) if ev.evidence_type == EvidenceType.FACT]

        # 1. Validate threshold
        if not _is_valid_threshold(threshold_pct):
            baseline = RobustnessScenario(
                scenario_name="baseline_all_observations",
                assumptions={"threshold_pct": str(threshold_pct)},
                result_summary={"error": "Invalid threshold value"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation=f"Invalid threshold_pct '{threshold_pct}': threshold must be a finite, non-negative number.",
                supporting_evidence_ids=fact_ids
            )

        # 2. Empty input handling
        if values is None or len(values) == 0:
            baseline = RobustnessScenario(
                scenario_name="baseline_all_observations",
                assumptions={"count": 0, "metric_type": metric_type},
                result_summary={"error": "Empty observation list"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="Insufficient data: input observation list is empty.",
                supporting_evidence_ids=fact_ids
            )

        # 3. Explicit non-numeric and non-finite (NaN / inf) validation
        invalid_items = [v for v in values if not _is_valid_finite_number(v)]
        if invalid_items:
            baseline = RobustnessScenario(
                scenario_name="baseline_all_observations",
                assumptions={"count": len(values), "invalid_sample": [str(x) for x in invalid_items[:5]]},
                result_summary={"error": "Non-numeric or non-finite entries detected"},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation=f"Invalid non-numeric or non-finite observations detected in input: {invalid_items[:5]}. Outlier sensitivity cannot be calculated.",
                supporting_evidence_ids=fact_ids
            )

        # 4. Single-value input handling
        if len(values) < 2:
            baseline = RobustnessScenario(
                scenario_name="baseline_all_observations",
                assumptions={"count": len(values), "metric_type": metric_type},
                result_summary={"value": float(values[0])},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="Insufficient data: at least 2 observations are required to perform leave-one-out outlier sensitivity analysis.",
                supporting_evidence_ids=fact_ids
            )

        num_vals = [float(v) for v in values]
        n = len(num_vals)

        def _calc_metric(nums: List[float], m_type: str) -> float:
            if m_type == "sum":
                return sum(nums)
            elif m_type == "median":
                s = sorted(nums)
                mid = len(s) // 2
                return s[mid] if len(s) % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0
            else:  # default "mean"
                return sum(nums) / len(nums)

        baseline_metric = _calc_metric(num_vals, metric_type)

        # 5. Outlier Zero-Baseline Handling: percentage change is undefined when baseline is zero
        if baseline_metric == 0.0:
            baseline = RobustnessScenario(
                scenario_name="baseline_all_observations",
                assumptions={"total_observations": n, "metric_type": metric_type, "threshold_pct": threshold_pct},
                result_summary={"baseline_metric": 0.0, "total_count": n},
                is_recommendation_changed=False
            )
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=baseline,
                alternate_scenarios=[],
                explanation="Baseline metric is zero; percentage-based outlier sensitivity is undefined.",
                supporting_evidence_ids=fact_ids
            )

        baseline_scenario = RobustnessScenario(
            scenario_name="baseline_all_observations",
            assumptions={"total_observations": n, "metric_type": metric_type, "threshold_pct": threshold_pct},
            result_summary={"baseline_metric": round(baseline_metric, 4), "total_count": n},
            is_recommendation_changed=False
        )

        alt_scenarios_list: List[RobustnessScenario] = []
        influential_count = 0

        for i in range(n):
            sub_vals = num_vals[:i] + num_vals[i + 1:]
            sub_metric = _calc_metric(sub_vals, metric_type)

            shift_pct = round(((sub_metric - baseline_metric) / abs(baseline_metric)) * 100, 2)
            is_material = bool(abs(shift_pct) >= threshold_pct)
            if is_material:
                influential_count += 1

            obs_label = labels[i] if (labels and i < len(labels)) else f"observation_{i + 1}"

            alt_scenario = RobustnessScenario(
                scenario_name=f"exclude_{obs_label}",
                assumptions={"excluded_index": i, "excluded_value": num_vals[i], "identifier": obs_label},
                result_summary={
                    "metric_without_observation": round(sub_metric, 4),
                    "shift_percent": shift_pct,
                    "is_material_outlier": is_material
                },
                is_recommendation_changed=is_material
            )
            alt_scenarios_list.append(alt_scenario)

        status = ROBUSTNESS_STATUS_SENSITIVE if influential_count > 0 else ROBUSTNESS_STATUS_STABLE

        if status == ROBUSTNESS_STATUS_SENSITIVE:
            explanation = (
                f"Outlier sensitivity check (threshold={threshold_pct}%): detected {influential_count} influential "
                f"observation(s) out of {n} whose removal alters baseline {metric_type} ({round(baseline_metric, 4)}) "
                f"by >= {threshold_pct}%. Status: SENSITIVE."
            )
        else:
            explanation = (
                f"Outlier sensitivity check (threshold={threshold_pct}%): no single observation alters baseline "
                f"{metric_type} ({round(baseline_metric, 4)}) by >= {threshold_pct}%. Status: STABLE."
            )

        return RobustnessCheck(
            check_id=check_id,
            status=status,
            baseline_scenario=baseline_scenario,
            alternate_scenarios=alt_scenarios_list,
            explanation=explanation,
            supporting_evidence_ids=fact_ids
        )

    def evaluate_non_circular_robustness(
        self,
        baseline_data: List[Dict[str, Any]],
        evidence_items: Optional[List[EvidenceItem]] = None,
        *,
        alternate_data: Optional[List[Dict[str, Any]]] = None,
        alternate_label: str = "order_status_exclusion",
        key_col: Optional[str] = None,
        metric_col: Optional[str] = None,
        scenario_shift_pct: float = 10.0,
        threshold_pct: float = DEFAULT_SCENARIO_THRESHOLD_PCT,
        objective: str = "maximize",
    ) -> RobustnessCheck:
        """
        J4: Non-circular, domain-grounded robustness evaluation.

        Evaluates genuinely independent sensitivity scenarios rather than uniform
        proportional scaling:
          1. Alternative dataset comparison (e.g., excluding cancelled/pending orders)
             when `alternate_data` is supplied.
          2. Targeted top-contributor shock (non-uniform: perturbs ONLY the leader).
          3. Leave-one-out / largest-contributor exclusion with concentration risk
             check (>= 50% share).
          4. Discount assumption stress (+5pp) when a discount column is present.
          5. Margin assumption stress (-5pp) when a margin column is present.
          6. Multi-metric criterion-weight perturbation (equal vs 70/30 vs 30/70)
             when at least 2 numeric columns exist.

        Never mutates `baseline_data` or `alternate_data`.
        Returns INSUFFICIENT_EVIDENCE when fewer than 2 valid candidates exist
        and no `alternate_data` comparison is supplied.
        """
        check_id = self.generate_id("rob_nc")
        ev_list = evidence_items or []
        fact_ids = [ev.evidence_id for ev in ev_list if ev.evidence_type == EvidenceType.FACT]

        eff_shift = float(scenario_shift_pct) if _is_valid_finite_number(scenario_shift_pct) and float(scenario_shift_pct) > 0.0 else 10.0
        eff_threshold = float(threshold_pct) if _is_valid_threshold(threshold_pct) else DEFAULT_SCENARIO_THRESHOLD_PCT
        ascending = str(objective).strip().lower() in {"minimize", "min", "lowest", "least"}

        if not isinstance(baseline_data, list) or len(baseline_data) == 0 or not isinstance(baseline_data[0], dict):
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=RobustnessScenario(
                    scenario_name="baseline_empty",
                    assumptions={"row_count": 0},
                    result_summary={"error": "No baseline records available."},
                    is_recommendation_changed=False,
                ),
                alternate_scenarios=[],
                explanation="Insufficient data: baseline dataset is empty.",
                supporting_evidence_ids=fact_ids,
            )

        rows = [dict(r) for r in baseline_data if isinstance(r, dict)]
        first_row = rows[0]

        eff_key = key_col or next(
            (c for c in ["candidate_id", "candidate", "name", "id", "region", "category", "product_name", "customer_name", "segment"] if c in first_row),
            next((c for c, v in first_row.items() if not _is_valid_finite_number(v)), list(first_row.keys())[0]),
        )

        numeric_cols = [
            c for c in first_row.keys()
            if c != eff_key and any(_is_valid_finite_number(r.get(c)) for r in rows)
        ]

        if not numeric_cols:
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=RobustnessScenario(
                    scenario_name="baseline_non_numeric",
                    assumptions={"row_count": len(rows), "key_col": eff_key},
                    result_summary={"error": "No finite numeric metric column found."},
                    is_recommendation_changed=False,
                ),
                alternate_scenarios=[],
                explanation="Insufficient data: no valid numeric metrics available for non-circular robustness analysis.",
                supporting_evidence_ids=fact_ids,
            )

        eff_metric = metric_col if (metric_col and metric_col in numeric_cols) else numeric_cols[0]

        valid_entries: List[Dict[str, Any]] = []
        for idx, row in enumerate(rows):
            val = _safe_float(row.get(eff_metric))
            if val is None:
                continue
            cand_id = str(row.get(eff_key, f"candidate_{idx + 1}"))
            valid_entries.append({"id": cand_id, "value": val, "row": row})

        has_alt_data = isinstance(alternate_data, list) and len(alternate_data) > 0 and isinstance(alternate_data[0], dict)
        if len(valid_entries) < 2 and not has_alt_data:
            return RobustnessCheck(
                check_id=check_id,
                status=ROBUSTNESS_STATUS_INSUFFICIENT_EVIDENCE,
                baseline_scenario=RobustnessScenario(
                    scenario_name="baseline_single_candidate",
                    assumptions={"row_count": len(valid_entries), "metric_col": eff_metric, "key_col": eff_key},
                    result_summary={
                        "top_candidate": valid_entries[0]["id"] if valid_entries else None,
                        "top_value": valid_entries[0]["value"] if valid_entries else None,
                    },
                    is_recommendation_changed=False,
                ),
                alternate_scenarios=[],
                explanation=(
                    "Insufficient evidence: fewer than 2 valid candidates and no alternative dataset "
                    "were provided to perform meaningful non-circular robustness testing."
                ),
                supporting_evidence_ids=fact_ids,
            )

        def _rank_entries(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            return sorted(
                entries,
                key=lambda e: (e["value"] if ascending else -e["value"], e["id"]),
            )

        baseline_ranked = _rank_entries(valid_entries)
        baseline_leader = baseline_ranked[0]
        baseline_leader_id = baseline_leader["id"]
        baseline_leader_val = baseline_leader["value"]
        baseline_total = sum(e["value"] for e in baseline_ranked)
        baseline_has_tie = (
            len(baseline_ranked) >= 2
            and math.isclose(baseline_ranked[0]["value"], baseline_ranked[1]["value"], rel_tol=1e-9, abs_tol=1e-9)
        )

        baseline_scenario = RobustnessScenario(
            scenario_name="baseline_observed_data",
            assumptions={
                "key_col": eff_key,
                "metric_col": eff_metric,
                "objective": "minimize" if ascending else "maximize",
                "candidate_count": len(baseline_ranked),
                "scenario_shift_pct": eff_shift,
                "threshold_pct": eff_threshold,
            },
            result_summary={
                "top_candidate": baseline_leader_id,
                "top_value": round(baseline_leader_val, 4),
                "total_metric": round(baseline_total, 4),
                "ranking": [e["id"] for e in baseline_ranked],
                "has_exact_tie_for_first": baseline_has_tie,
            },
            is_recommendation_changed=False,
        )

        scenarios: List[RobustnessScenario] = []
        changed_reasons: List[str] = []

        if baseline_has_tie:
            changed_reasons.append(
                f"exact tie at top rank between '{baseline_ranked[0]['id']}' and '{baseline_ranked[1]['id']}'"
            )

        # Scenario 1: Alternative dataset comparison (e.g., order-status inclusion/exclusion)
        if has_alt_data:
            alt_rows = [dict(r) for r in alternate_data if isinstance(r, dict)]
            alt_entries: List[Dict[str, Any]] = []
            for idx, row in enumerate(alt_rows):
                val = _safe_float(row.get(eff_metric))
                if val is None:
                    continue
                cand_id = str(row.get(eff_key, f"candidate_{idx + 1}"))
                alt_entries.append({"id": cand_id, "value": val, "row": row})
            if alt_entries:
                alt_ranked = _rank_entries(alt_entries)
                alt_leader = alt_ranked[0]
                alt_total = sum(e["value"] for e in alt_ranked)
                leader_changed = alt_leader["id"] != baseline_leader_id
                total_shift_pct = (
                    round(((alt_total - baseline_total) / abs(baseline_total)) * 100.0, 2)
                    if baseline_total != 0.0 else 0.0
                )
                material = leader_changed or abs(total_shift_pct) >= eff_threshold
                if leader_changed:
                    changed_reasons.append(
                        f"{alternate_label} changed top candidate from '{baseline_leader_id}' to '{alt_leader['id']}'"
                    )
                elif material:
                    changed_reasons.append(
                        f"{alternate_label} shifted total {eff_metric} by {total_shift_pct:+.2f}%"
                    )
                scenarios.append(
                    RobustnessScenario(
                        scenario_name=alternate_label,
                        assumptions={"comparison": alternate_label, "alternate_row_count": len(alt_entries)},
                        result_summary={
                            "top_candidate": alt_leader["id"],
                            "top_value": round(alt_leader["value"], 4),
                            "total_metric": round(alt_total, 4),
                            "total_shift_percent": total_shift_pct,
                            "ranking": [e["id"] for e in alt_ranked],
                            "ranking_reversed": leader_changed,
                        },
                        is_recommendation_changed=material,
                    )
                )

        # Scenarios 2-6 require >= 2 candidates
        if len(baseline_ranked) >= 2:
            # Scenario 2: Targeted top-contributor shock (non-uniform!)
            shock_factor = (1.0 + eff_shift / 100.0) if ascending else (1.0 - eff_shift / 100.0)
            shocked_entries = [
                {
                    "id": e["id"],
                    "value": e["value"] * shock_factor if e["id"] == baseline_leader_id else e["value"],
                    "row": e["row"],
                }
                for e in baseline_ranked
            ]
            shocked_ranked = _rank_entries(shocked_entries)
            shocked_leader = shocked_ranked[0]
            shock_reversed = shocked_leader["id"] != baseline_leader_id
            if shock_reversed:
                changed_reasons.append(
                    f"targeted {eff_shift:.1f}% shock to '{baseline_leader_id}' reversed ranking to '{shocked_leader['id']}'"
                )
            scenarios.append(
                RobustnessScenario(
                    scenario_name=f"targeted_leader_shock_{eff_shift:g}pct",
                    assumptions={
                        "target_candidate": baseline_leader_id,
                        "shock_direction": "increase" if ascending else "decrease",
                        "shock_pct": eff_shift,
                        "non_target_candidates_unchanged": True,
                    },
                    result_summary={
                        "baseline_top": baseline_leader_id,
                        "scenario_top": shocked_leader["id"],
                        "ranking": [e["id"] for e in shocked_ranked],
                        "shocked_leader_value": round(baseline_leader_val * shock_factor, 4),
                        "ranking_reversed": shock_reversed,
                    },
                    is_recommendation_changed=shock_reversed,
                )
            )

            # Scenario 3: Leave-one-out / largest-contributor exclusion (by position to handle duplicate keys)
            remaining = baseline_ranked[1:]
            remaining_total = sum(e["value"] for e in remaining)
            sum_abs = sum(abs(e["value"]) for e in baseline_ranked)
            leader_share_pct = round((abs(baseline_leader_val) / sum_abs) * 100.0, 2) if sum_abs > 0.0 else 0.0
            concentration_risk = leader_share_pct >= 50.0
            if concentration_risk:
                changed_reasons.append(
                    f"concentration risk: '{baseline_leader_id}' represents {leader_share_pct:.2f}% of total {eff_metric}"
                )
            scenarios.append(
                RobustnessScenario(
                    scenario_name="exclude_largest_contributor",
                    assumptions={"excluded_candidate": baseline_leader_id, "concentration_threshold_pct": 50.0},
                    result_summary={
                        "excluded_value": round(baseline_leader_val, 4),
                        "remaining_total": round(remaining_total, 4),
                        "remaining_top": remaining[0]["id"],
                        "leader_share_percent": leader_share_pct,
                        "concentration_risk": concentration_risk,
                    },
                    is_recommendation_changed=concentration_risk,
                )
            )

            # Scenario 4: Discount assumption stress (+5pp) if discount column exists
            discount_col = next((c for c in numeric_cols if "discount" in c.lower()), None)
            if discount_col:
                disc_vals = [_safe_float(e["row"].get(discount_col)) for e in baseline_ranked]
                valid_disc = [d for d in disc_vals if d is not None and d >= 0.0]
                if valid_disc:
                    is_pct_scale = max(valid_disc) > 1.0
                    adj_entries: List[Dict[str, Any]] = []
                    for e in baseline_ranked:
                        d_raw = _safe_float(e["row"].get(discount_col)) or 0.0
                        d_frac = min(max(d_raw / 100.0 if is_pct_scale else d_raw, 0.0), 0.98)
                        d_stressed = min(d_frac + 0.05, 0.99)
                        factor = (1.0 - d_stressed) / (1.0 - d_frac)
                        adj_entries.append({"id": e["id"], "value": e["value"] * factor, "row": e["row"]})
                    adj_ranked = _rank_entries(adj_entries)
                    adj_total = sum(e["value"] for e in adj_ranked)
                    adj_shift = (
                        round(((adj_total - baseline_total) / abs(baseline_total)) * 100.0, 2)
                        if baseline_total != 0.0 else 0.0
                    )
                    adj_reversed = adj_ranked[0]["id"] != baseline_leader_id
                    disc_changed = adj_reversed or abs(adj_shift) >= eff_threshold
                    if disc_changed:
                        changed_reasons.append(
                            f"+5pp discount stress shifted total {eff_metric} by {adj_shift:+.2f}%"
                            + (f" and changed leader to '{adj_ranked[0]['id']}'" if adj_reversed else "")
                        )
                    scenarios.append(
                        RobustnessScenario(
                            scenario_name="discount_stress_plus_5pp",
                            assumptions={"discount_column": discount_col, "stress_delta_pp": 5.0, "scale": "percent" if is_pct_scale else "fraction"},
                            result_summary={
                                "scenario_top": adj_ranked[0]["id"],
                                "total_shift_percent": adj_shift,
                                "ranking_reversed": adj_reversed,
                                "ranking": [e["id"] for e in adj_ranked],
                            },
                            is_recommendation_changed=disc_changed,
                        )
                    )

            # Scenario 5: Margin assumption stress (-5pp) if margin column exists
            margin_col = next((c for c in numeric_cols if "margin" in c.lower()), None)
            if margin_col and margin_col != eff_metric:
                valid_margins = [_safe_float(e["row"].get(margin_col)) for e in baseline_ranked]
                if all(m is not None for m in valid_margins):
                    is_pct_scale = max(float(m) for m in valid_margins if m is not None) > 1.0
                    m_entries: List[Dict[str, Any]] = []
                    for e in baseline_ranked:
                        m_raw = _safe_float(e["row"].get(margin_col)) or 0.0
                        m_frac = m_raw / 100.0 if is_pct_scale else m_raw
                        m_stressed = max(m_frac - 0.05, 0.0)
                        m_entries.append({"id": e["id"], "value": e["value"] * m_stressed, "row": e["row"]})
                    m_ranked = _rank_entries(m_entries)
                    m_reversed = m_ranked[0]["id"] != baseline_leader_id
                    if m_reversed:
                        changed_reasons.append(
                            f"-5pp margin stress changed margin-weighted leader to '{m_ranked[0]['id']}'"
                        )
                    scenarios.append(
                        RobustnessScenario(
                            scenario_name="margin_stress_minus_5pp",
                            assumptions={"margin_column": margin_col, "stress_delta_pp": -5.0},
                            result_summary={
                                "scenario_top": m_ranked[0]["id"],
                                "ranking_reversed": m_reversed,
                                "ranking": [e["id"] for e in m_ranked],
                            },
                            is_recommendation_changed=m_reversed,
                        )
                    )

            # Scenario 6: Criterion-weight perturbation when >= 2 numeric columns exist
            alt_metric_cols = [c for c in numeric_cols if c != eff_metric and c not in {discount_col}]
            if alt_metric_cols:
                m2 = alt_metric_cols[0]
                m1_vals = [_safe_float(e["row"].get(eff_metric)) for e in baseline_ranked]
                m2_vals = [_safe_float(e["row"].get(m2)) for e in baseline_ranked]
                if all(v is not None for v in m1_vals) and all(v is not None for v in m2_vals):
                    f1 = [float(v) for v in m1_vals if v is not None]
                    f2 = [float(v) for v in m2_vals if v is not None]
                    min1, max1 = min(f1), max(f1)
                    min2, max2 = min(f2), max(f2)

                    def _norm(val: float, lo: float, hi: float) -> float:
                        if hi == lo:
                            return 1.0
                        return (hi - val) / (hi - lo) if ascending else (val - lo) / (hi - lo)

                    def _composite_leader(w1: float, w2: float) -> Tuple[str, List[str]]:
                        scored = []
                        for e, v1, v2 in zip(baseline_ranked, f1, f2):
                            sc = w1 * _norm(v1, min1, max1) + w2 * _norm(v2, min2, max2)
                            scored.append((sc, e["id"]))
                        scored.sort(key=lambda t: (-t[0], t[1]))
                        return scored[0][1], [t[1] for t in scored]

                    eq_top, eq_rank = _composite_leader(0.5, 0.5)
                    w70_top, _ = _composite_leader(0.7, 0.3)
                    w30_top, w30_rank = _composite_leader(0.3, 0.7)
                    weight_reversed = len({eq_top, w70_top, w30_top}) > 1
                    if weight_reversed:
                        changed_reasons.append(
                            f"criterion-weight perturbation between '{eff_metric}' and '{m2}' reversed top candidate ({eq_top} / {w70_top} / {w30_top})"
                        )
                    scenarios.append(
                        RobustnessScenario(
                            scenario_name="criterion_weight_perturbation",
                            assumptions={"metrics": [eff_metric, m2], "weight_sets": [[0.5, 0.5], [0.7, 0.3], [0.3, 0.7]]},
                            result_summary={
                                "equal_weight_top": eq_top,
                                "primary_heavy_top": w70_top,
                                "secondary_heavy_top": w30_top,
                                "equal_weight_ranking": eq_rank,
                                "secondary_heavy_ranking": w30_rank,
                                "ranking_reversed": weight_reversed,
                            },
                            is_recommendation_changed=weight_reversed,
                        )
                    )

        is_sensitive = baseline_has_tie or any(s.is_recommendation_changed for s in scenarios)
        status = ROBUSTNESS_STATUS_SENSITIVE if is_sensitive else ROBUSTNESS_STATUS_STABLE
        if is_sensitive:
            explanation = (
                f"Non-circular robustness evaluation ({len(scenarios)} scenario(s)): SENSITIVE. "
                f"Triggers: {'; '.join(changed_reasons)}."
            )
        else:
            explanation = (
                f"Non-circular robustness evaluation ({len(scenarios)} scenario(s)): STABLE. "
                f"Top candidate '{baseline_leader_id}' held across all tested independent scenarios."
            )

        return RobustnessCheck(
            check_id=check_id,
            status=status,
            baseline_scenario=baseline_scenario,
            alternate_scenarios=scenarios,
            explanation=explanation,
            supporting_evidence_ids=fact_ids,
        )

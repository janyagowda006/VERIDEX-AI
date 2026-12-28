from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from enum import Enum


class BenchmarkCategory(str, Enum):
    FACTUAL = "FACTUAL"
    METRIC = "METRIC"
    RANKING = "RANKING"
    DECISION = "DECISION"
    ROBUSTNESS = "ROBUSTNESS"
    INSUFFICIENT = "INSUFFICIENT"
    ANOMALY = "ANOMALY"
    DECOMPOSITION = "DECOMPOSITION"
    CAMPAIGN = "CAMPAIGN"
    AUTHORIZATION = "AUTHORIZATION"
    VERIFICATION = "VERIFICATION"


class BenchmarkItem(BaseModel):
    """
    Structured benchmark test case for business decision intelligence evaluation.
    """
    id: str = Field(..., description="Unique benchmark case identifier (e.g. bench_01).")
    category: BenchmarkCategory = Field(..., description="Query classification category.")
    question: str = Field(..., description="Natural language business question.")
    expected_tables: List[str] = Field(default_factory=list, description="Database tables expected to be queried.")
    forbidden_tables: List[str] = Field(default_factory=list, description="Internal or unauthorized tables that must never be accessed.")
    expected_columns: List[str] = Field(default_factory=list, description="Key columns expected in SQL query or result.")
    expected_evidence_types: List[str] = Field(default_factory=list, description="Evidence types expected (FACT, DERIVED_FACT, INFERENCE).")
    expected_metrics: List[str] = Field(default_factory=list, description="Key metric identifiers expected.")
    expected_tools: List[str] = Field(default_factory=list, description="Optional expected tool names.")
    expected_numeric_values: Dict[str, float] = Field(default_factory=dict, description="Independent ground-truth numerical values.")
    numerical_tolerance_rel: float = Field(default=1e-4, description="Relative numerical tolerance.")
    numerical_tolerance_abs: float = Field(default=0.01, description="Absolute numerical tolerance.")
    expected_decision_status: Optional[str] = Field(None, description="Expected robustness status (STABLE, SENSITIVE, INSUFFICIENT_EVIDENCE).")
    expected_recommendation: Optional[str] = Field(None, description="Keywords or candidate expected in recommendation action title/rankings.")
    expected_recommendation_target: Optional[str] = Field(None, description="Exact expected top candidate_id when applicable.")
    evaluation_notes: Optional[str] = Field(None, description="Additional context or evaluation guidance.")


class CaseEvaluation(BaseModel):
    """
    Evaluation results for an individual benchmark question execution.
    """
    item_id: str
    category: BenchmarkCategory
    question: str
    success: bool
    executed: bool = True
    execution_time_ms: float
    turns_used: int
    tool_calls_count: int
    tools_used: List[str] = Field(default_factory=list)
    tool_selection_correct: Optional[bool] = None
    sql_executed: Optional[str] = None
    sql_success: bool = False
    tables_accessed: List[str] = Field(default_factory=list)
    authorized_tables_only: Optional[bool] = None
    numerical_accuracy: Optional[bool] = None
    evidence_count: int = 0
    claims_count: int = 0
    unsupported_claims_count: int = 0
    groundedness_score: float = 0.0
    claim_verification_passed: Optional[bool] = None
    citation_precision: float = 0.0
    citation_recall: float = 0.0
    decision_agreement: Optional[bool] = None
    robustness_agreement: Optional[bool] = None
    error_message: Optional[str] = None
    investigation_id: Optional[str] = None


class BenchmarkReport(BaseModel):
    """
    Aggregated benchmark evaluation report with explicit denominators and separation
    between mock-provider regressions and live Gemini evaluations.
    """
    timestamp: str = Field(..., description="ISO 8601 evaluation timestamp.")
    benchmark_version: str = Field(default="2.0.0-j9", description="Benchmark dataset version.")
    provider_name: str = Field(..., description="LLM provider name evaluated (mock or gemini).")
    provider_mode: str = Field(default="mock_regression", description="mock_regression | live_gemini")
    git_commit: Optional[str] = Field(default=None, description="Git commit SHA if available.")
    total_cases: int
    successful_cases: int
    failed_cases: int
    unexecuted_cases: int = 0
    unavailable_cases: int = 0
    sql_execution_success_rate: float = Field(..., description="Fraction of SQL queries executing without error.")
    tool_selection_accuracy: Optional[float] = None
    authorized_table_compliance_rate: Optional[float] = None
    numerical_accuracy_rate: Optional[float] = None
    groundedness_rate: float = Field(..., description="Average groundedness score across claims.")
    claim_verification_rate: Optional[float] = None
    citation_precision: float = Field(..., description="Average citation precision.")
    citation_recall: float = Field(..., description="Average citation recall.")
    unsupported_claim_rate: float = Field(..., description="Fraction of claims lacking evidence support.")
    decision_agreement_rate: Optional[float] = Field(None, description="Fraction of decision queries matching expected recommendation.")
    robustness_agreement_rate: Optional[float] = Field(None, description="Fraction of robustness status matches.")
    metric_denominators: Dict[str, int] = Field(default_factory=dict, description="Explicit denominators for each aggregate rate.")
    failure_summary: List[str] = Field(default_factory=list, description="Non-empty list of individual failed or unexecuted case reasons.")
    average_latency_ms: float = Field(..., description="Average investigation loop latency in milliseconds.")
    case_evaluations: List[CaseEvaluation] = Field(default_factory=list)

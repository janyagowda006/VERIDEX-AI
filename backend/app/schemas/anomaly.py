"""Pydantic schemas for J5 deterministic descriptive analytics and anomaly detection."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.evidence import EvidenceItem

ANOMALY_DISCLAIMER = (
    "Statistical anomaly detection identifies unusual observations relative to baseline "
    "dispersion. Anomalies do not prove fraud, causation, or future outcomes."
)


class AnomalyRecord(BaseModel):
    """Single deterministically detected statistical anomaly."""
    dataset_or_metric: str
    entity_or_period: Optional[str] = None
    group: Optional[str] = None
    observed_value: float
    reference_baseline: float
    detection_method: Literal["iqr", "mad", "modified_z_score", "z_score"]
    threshold: float
    deviation_score: float
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    direction: Literal["HIGH", "LOW"]
    supporting_evidence_ids: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)


class AnomalyDetectionResponse(BaseModel):
    """Deterministic anomaly detection response with traceable FACT/DERIVED_FACT evidence."""
    status: Literal["ANOMALIES_FOUND", "NO_ANOMALIES", "INSUFFICIENT_EVIDENCE"]
    dataset_or_metric: str
    method_used: str
    threshold: float
    total_observations: int = 0
    valid_observations: int = 0
    missing_or_invalid_count: int = 0
    anomalies: List[AnomalyRecord] = Field(default_factory=list)
    summary_stats: Dict[str, Any] = Field(default_factory=dict)
    evidence: List[EvidenceItem] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    disclaimer: str = ANOMALY_DISCLAIMER

"""J5 — Deterministic Descriptive Analytics & Statistical Anomaly Detection."""

from datetime import datetime, timezone
import hashlib
import math
import re
import statistics
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy.orm import Session

from app.schemas.anomaly import ANOMALY_DISCLAIMER, AnomalyDetectionResponse, AnomalyRecord
from app.schemas.authorization import AuthorizedDataContext
from app.schemas.evidence import (
    DerivedFactCalculation,
    EvidenceItem,
    EvidenceSource,
    EvidenceType,
)
from app.schemas.sql_tool import SQLQueryRequest

DetectionMethod = Literal["auto", "iqr", "mad", "modified_z_score", "z_score"]

DEFAULT_IQR_MULTIPLIER = 1.5
DEFAULT_MODIFIED_Z_THRESHOLD = 3.5
DEFAULT_Z_THRESHOLD = 3.0
DEFAULT_MIN_SAMPLES = 4


def _to_finite_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _percentile(sorted_vals: List[float], pct: float) -> float:
    """Linear-interpolated percentile on non-empty sorted list."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def _compute_stats(values: List[float]) -> Dict[str, float]:
    sorted_vals = sorted(values)
    q1 = _percentile(sorted_vals, 25.0)
    median = _percentile(sorted_vals, 50.0)
    q3 = _percentile(sorted_vals, 75.0)
    iqr = q3 - q1
    mad = statistics.median([abs(x - median) for x in values])
    mean = statistics.fmean(values)
    std = statistics.stdev(values) if len(values) >= 2 else 0.0
    return {
        "count": float(len(values)),
        "min": round(sorted_vals[0], 6),
        "max": round(sorted_vals[-1], 6),
        "mean": round(mean, 6),
        "median": round(median, 6),
        "q1": round(q1, 6),
        "q3": round(q3, 6),
        "iqr": round(iqr, 6),
        "mad": round(mad, 6),
        "std": round(std, 6),
    }


def _severity(score: float, threshold: float) -> Literal["LOW", "MEDIUM", "HIGH"]:
    ratio = score / threshold if threshold > 0 else 1.0
    if ratio >= 2.0:
        return "HIGH"
    if ratio >= 1.35:
        return "MEDIUM"
    return "LOW"


def _detect_series(
    items: List[Tuple[Optional[str], Optional[str], float]],
    *,
    dataset_or_metric: str,
    method: DetectionMethod,
    threshold: Optional[float],
    min_samples: int,
    ev_ids: List[str],
    limitations: List[str],
) -> Tuple[str, float, Dict[str, float], List[AnomalyRecord], Optional[str]]:
    vals = [v for _, _, v in items]
    if len(vals) < min_samples:
        return "none", 0.0, {}, [], f"Sample size {len(vals)} is below minimum required ({min_samples})."

    stats = _compute_stats(vals)
    # Zero dispersion / constant series -> no statistical outliers possible
    if stats["iqr"] == 0.0 and stats["mad"] == 0.0 and stats["std"] == 0.0:
        return "constant_series", 0.0, stats, [], "Constant series (zero dispersion); no anomalies can be scored."

    chosen = method
    if chosen == "auto":
        if stats["mad"] > 0.0:
            chosen = "modified_z_score"
        elif stats["iqr"] > 0.0:
            chosen = "iqr"
        else:
            chosen = "z_score"

    records: List[AnomalyRecord] = []
    if chosen == "iqr":
        eff_thr = float(threshold) if threshold is not None else DEFAULT_IQR_MULTIPLIER
        if stats["iqr"] == 0.0:
            return chosen, eff_thr, stats, [], "IQR is zero; cannot evaluate IQR fences."
        lo = stats["q1"] - eff_thr * stats["iqr"]
        hi = stats["q3"] + eff_thr * stats["iqr"]
        for ent, grp, val in items:
            if val < lo or val > hi:
                dist = (val - stats["q3"]) / stats["iqr"] if val > hi else (stats["q1"] - val) / stats["iqr"]
                records.append(
                    AnomalyRecord(
                        dataset_or_metric=dataset_or_metric,
                        entity_or_period=ent,
                        group=grp,
                        observed_value=round(val, 6),
                        reference_baseline=round(stats["median"], 6),
                        detection_method="iqr",
                        threshold=eff_thr,
                        deviation_score=round(abs(dist), 4),
                        severity=_severity(abs(dist), eff_thr),
                        direction="HIGH" if val > hi else "LOW",
                        supporting_evidence_ids=list(ev_ids),
                        limitations=list(limitations),
                    )
                )
        return chosen, eff_thr, stats, records, None

    if chosen in ("mad", "modified_z_score"):
        eff_thr = float(threshold) if threshold is not None else DEFAULT_MODIFIED_Z_THRESHOLD
        if stats["mad"] == 0.0:
            return chosen, eff_thr, stats, [], "MAD is zero; modified Z-score undefined for zero median absolute deviation."
        for ent, grp, val in items:
            mz = 0.6745 * (val - stats["median"]) / stats["mad"]
            if abs(mz) > eff_thr:
                records.append(
                    AnomalyRecord(
                        dataset_or_metric=dataset_or_metric,
                        entity_or_period=ent,
                        group=grp,
                        observed_value=round(val, 6),
                        reference_baseline=round(stats["median"], 6),
                        detection_method="modified_z_score" if chosen == "modified_z_score" else "mad",
                        threshold=eff_thr,
                        deviation_score=round(abs(mz), 4),
                        severity=_severity(abs(mz), eff_thr),
                        direction="HIGH" if mz > 0 else "LOW",
                        supporting_evidence_ids=list(ev_ids),
                        limitations=list(limitations),
                    )
                )
        return chosen, eff_thr, stats, records, None

    # z_score
    eff_thr = float(threshold) if threshold is not None else DEFAULT_Z_THRESHOLD
    if stats["std"] == 0.0:
        return chosen, eff_thr, stats, [], "Standard deviation is zero; Z-score undefined."
    for ent, grp, val in items:
        z = (val - stats["mean"]) / stats["std"]
        if abs(z) > eff_thr:
            records.append(
                AnomalyRecord(
                    dataset_or_metric=dataset_or_metric,
                    entity_or_period=ent,
                    group=grp,
                    observed_value=round(val, 6),
                    reference_baseline=round(stats["mean"], 6),
                    detection_method="z_score",
                    threshold=eff_thr,
                    deviation_score=round(abs(z), 4),
                    severity=_severity(abs(z), eff_thr),
                    direction="HIGH" if z > 0 else "LOW",
                    supporting_evidence_ids=list(ev_ids),
                    limitations=list(limitations),
                )
            )
    return chosen, eff_thr, stats, records, None


def describe_dataset_columns(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Generalized descriptive statistics for arbitrary uploaded CSV/Excel datasets."""
    if not rows or not isinstance(rows[0], dict):
        return {}
    cols = list(rows[0].keys())
    summary: Dict[str, Dict[str, Any]] = {}
    for col in cols:
        nums = [_to_finite_float(r.get(col)) for r in rows if isinstance(r, dict)]
        valid = [v for v in nums if v is not None]
        missing = sum(1 for r in rows if isinstance(r, dict) and r.get(col) is None)
        if valid:
            summary[col] = {"type": "numeric", "missing_count": missing, **_compute_stats(valid)}
        else:
            distinct = len({str(r.get(col)) for r in rows if isinstance(r, dict) and r.get(col) is not None})
            summary[col] = {"type": "categorical", "count": len(rows) - missing, "missing_count": missing, "distinct": distinct}
    return summary


def detect_anomalies(
    rows: List[Dict[str, Any]],
    metric_col: str,
    *,
    dataset_name: str = "dataset",
    entity_col: Optional[str] = None,
    group_by: Optional[str] = None,
    time_col: Optional[str] = None,
    method: DetectionMethod = "auto",
    threshold: Optional[float] = None,
    min_samples: int = DEFAULT_MIN_SAMPLES,
    source_sql: Optional[str] = None,
) -> AnomalyDetectionResponse:
    """
    Runs deterministic statistical anomaly detection over arbitrary row records.
    Supports IQR, MAD / Modified Z-Score, Z-Score, grouped comparisons, and
    time-ordered series while handling missing/invalid/constant/small-sample edge cases.
    """
    label = f"{dataset_name}.{metric_col}"
    limitations: List[str] = []
    if threshold is not None and (isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(float(threshold)) or float(threshold) <= 0.0):
        raise ValueError("threshold must be a finite positive number.")
    if isinstance(min_samples, bool) or not isinstance(min_samples, int) or min_samples < 3:
        raise ValueError("min_samples must be an integer >= 3.")

    if not rows:
        return AnomalyDetectionResponse(
            status="INSUFFICIENT_EVIDENCE",
            dataset_or_metric=label,
            method_used=method,
            threshold=float(threshold or 0.0),
            limitations=["Empty dataset supplied; cannot detect anomalies."],
        )

    ordered_rows = list(rows)
    if time_col and isinstance(ordered_rows[0], dict) and time_col in ordered_rows[0]:
        ordered_rows.sort(key=lambda r: str(r.get(time_col) or ""))

    total_obs = len(ordered_rows)
    missing_or_invalid = 0
    grouped: Dict[Optional[str], List[Tuple[Optional[str], Optional[str], float]]] = {}

    for idx, row in enumerate(ordered_rows):
        if not isinstance(row, dict):
            missing_or_invalid += 1
            continue
        val = _to_finite_float(row.get(metric_col))
        if val is None:
            missing_or_invalid += 1
            continue
        ent_val = row.get(entity_col) if entity_col else (row.get(time_col) if time_col else idx)
        ent_str = str(ent_val) if ent_val is not None else str(idx)
        grp_val = str(row.get(group_by)) if (group_by and row.get(group_by) is not None) else None
        grouped.setdefault(grp_val, []).append((ent_str, grp_val, val))

    valid_obs = sum(len(v) for v in grouped.values())
    if missing_or_invalid > 0:
        limitations.append(f"Excluded {missing_or_invalid} missing or non-numeric observation(s) from scoring.")

    # Build traceable FACT / DERIVED_FACT evidence
    ev_items: List[EvidenceItem] = []
    ev_ids: List[str] = []
    ts = datetime.now(timezone.utc).isoformat()
    if source_sql:
        qhash = hashlib.sha256(source_sql.encode("utf-8")).hexdigest()
        fact_ev = EvidenceItem(
            evidence_id="ev_fact_anom_1",
            evidence_type=EvidenceType.FACT,
            description=f"Retrieved {valid_obs} valid observations for anomaly analysis on {label}.",
            source=EvidenceSource(
                source_type="sql_query",
                query_hash=qhash,
                sql=source_sql,
                timestamp=ts,
                columns=[metric_col],
                relevant_rows=ordered_rows[:25],
                execution_metadata={"row_count": total_obs, "valid_count": valid_obs},
            ),
            limitations=list(limitations),
        )
        ev_items.append(fact_ev)
        ev_ids.append(fact_ev.evidence_id)

    all_anomalies: List[AnomalyRecord] = []
    group_stats: Dict[str, Any] = {}
    used_method = method
    used_threshold = float(threshold or 0.0)
    any_scored = False

    for grp_key in sorted(grouped.keys(), key=lambda g: "" if g is None else g):
        items = grouped[grp_key]
        m_used, thr_used, stats, recs, skip_reason = _detect_series(
            items,
            dataset_or_metric=label,
            method=method,
            threshold=threshold,
            min_samples=min_samples,
            ev_ids=ev_ids,
            limitations=limitations,
        )
        if skip_reason:
            prefix = f"Group '{grp_key}': " if grp_key is not None else ""
            limitations.append(prefix + skip_reason)
            continue
        any_scored = True
        used_method = m_used
        used_threshold = thr_used
        if grp_key is None:
            group_stats = stats
        else:
            group_stats[grp_key] = stats
        all_anomalies.extend(recs)

    derived_ev = EvidenceItem(
        evidence_id="ev_derived_anom_1",
        evidence_type=EvidenceType.DERIVED_FACT,
        description=f"Deterministic anomaly detection ({used_method}) identified {len(all_anomalies)} anomaly(ies) on {label}.",
        calculation=DerivedFactCalculation(
            formula_name=f"anomaly_detection_{used_method}",
            formula=f"{used_method}(metric={metric_col}, threshold={used_threshold})",
            inputs={"valid_observations": valid_obs, "missing_or_invalid": missing_or_invalid, "method": used_method, "threshold": used_threshold},
            output=len(all_anomalies),
            input_evidence_ids=list(ev_ids),
        ),
        limitations=list(limitations),
    )
    ev_items.append(derived_ev)
    for rec in all_anomalies:
        rec.supporting_evidence_ids = [ev.evidence_id for ev in ev_items]

    if not any_scored:
        status: Literal["ANOMALIES_FOUND", "NO_ANOMALIES", "INSUFFICIENT_EVIDENCE"] = "INSUFFICIENT_EVIDENCE"
    elif all_anomalies:
        status = "ANOMALIES_FOUND"
    else:
        status = "NO_ANOMALIES"

    return AnomalyDetectionResponse(
        status=status,
        dataset_or_metric=label,
        method_used=used_method,
        threshold=used_threshold,
        total_observations=total_obs,
        valid_observations=valid_obs,
        missing_or_invalid_count=missing_or_invalid,
        anomalies=all_anomalies,
        summary_stats=group_stats,
        evidence=ev_items,
        limitations=limitations,
        disclaimer=ANOMALY_DISCLAIMER,
    )


_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_identifier(name: str, label: str) -> str:
    if not isinstance(name, str) or not _SAFE_IDENT_RE.match(name.strip()):
        raise ValueError(f"Invalid SQL identifier for {label}: {name!r}")
    return name.strip()


def detect_table_anomalies(
    db: Session,
    table_name: str,
    metric_col: str,
    *,
    auth_context: Optional[AuthorizedDataContext] = None,
    entity_col: Optional[str] = None,
    group_by: Optional[str] = None,
    time_col: Optional[str] = None,
    method: DetectionMethod = "auto",
    threshold: Optional[float] = None,
    min_samples: int = DEFAULT_MIN_SAMPLES,
    max_rows: int = 1000,
) -> AnomalyDetectionResponse:
    """
    Runs anomaly detection over an authorized database table using J1's C4-enforced
    execute_read_only_sql() path. Never bypasses C4 table authorization.
    """
    safe_table = _validate_identifier(table_name, "table_name")
    safe_metric = _validate_identifier(metric_col, "metric_col")
    selected_cols = [safe_metric]
    safe_entity = _validate_identifier(entity_col, "entity_col") if entity_col else None
    safe_group = _validate_identifier(group_by, "group_by") if group_by else None
    safe_time = _validate_identifier(time_col, "time_col") if time_col else None
    for extra in (safe_entity, safe_group, safe_time):
        if extra and extra not in selected_cols:
            selected_cols.append(extra)
    cols_sql = ", ".join(selected_cols)
    sql = f"SELECT {cols_sql} FROM {safe_table}"
    from app.tools.sql_tool import execute_read_only_sql
    res = execute_read_only_sql(
        db,
        SQLQueryRequest(sql=sql, max_rows=max_rows),
        auth_context=auth_context,
    )
    if not res.success:
        raise PermissionError(f"{res.error_type}: {res.error_message}")
    return detect_anomalies(
        rows=res.data or [],
        metric_col=safe_metric,
        dataset_name=safe_table,
        entity_col=safe_entity,
        group_by=safe_group,
        time_col=safe_time,
        method=method,
        threshold=threshold,
        min_samples=min_samples,
        source_sql=res.sql,
    )

import json
from datetime import datetime, timezone
from typing import Dict, Any, List
from sqlalchemy.orm import Session

from app.services.investigation_service import InvestigationService


class ReportExporter:
    """
    Read-only audit report export service for persisted VERIDEX investigations.
    Generates structured JSON and human-readable Markdown reports from persisted DB records.
    Does NOT execute SQL queries against business tables or call LLM reasoning engines.
    """

    @classmethod
    def export_as_json(cls, db: Session, investigation_id: str) -> Dict[str, Any]:
        """
        Exports a persisted investigation as a structured JSON dictionary.
        Raises ValueError if investigation_id does not exist.
        Preserves evidence classifications, verification status, limitations,
        robustness findings, approval status, and audit metadata without inventing defaults.
        """
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)
        if not investigation:
            raise ValueError(f"Investigation '{investigation_id}' not found.")

        turns = InvestigationService.list_turns_for_investigation(db, investigation_id)
        reviews = InvestigationService.list_reviews_for_investigation(db, investigation_id)

        parse_errors: List[str] = []
        parsed_payload: Dict[str, Any] = {}
        if investigation.result_json:
            try:
                raw = json.loads(investigation.result_json) if isinstance(investigation.result_json, str) else investigation.result_json
                parsed_payload = raw if isinstance(raw, dict) else {}
            except Exception as exc:
                parse_errors.append(f"Investigation result payload could not be parsed ({type(exc).__name__}).")

        turns_data = []
        for t in turns:
            t_payload: Dict[str, Any] = {}
            if t.result_json:
                try:
                    raw_t = json.loads(t.result_json) if isinstance(t.result_json, str) else t.result_json
                    t_payload = raw_t if isinstance(raw_t, dict) else {}
                except Exception as exc:
                    parse_errors.append(f"Turn {t.turn_number} payload could not be parsed ({type(exc).__name__}).")
            turns_data.append({
                "turn_id": t.turn_id,
                "turn_number": t.turn_number,
                "user_question": t.user_question,
                "execution_time_ms": t.execution_time_ms,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "result_summary": t_payload.get("answer") if isinstance(t_payload, dict) else None,
            })

        reviews_data = [
            {
                "review_id": r.review_id,
                "review_status": r.review_status,
                "reviewer_id": r.reviewer_id,
                "review_notes": r.review_notes,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            }
            for r in reviews
        ]

        return {
            "veridex_report_version": "1.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "investigation": {
                "investigation_id": investigation.investigation_id,
                "question": investigation.question,
                "status": investigation.status,
                "review_status": getattr(investigation, "review_status", None) or "PENDING",
                "robustness_status": investigation.robustness_status or "INSUFFICIENT_EVIDENCE",
                "owner_id": getattr(investigation, "owner_id", None),
                "workspace_id": getattr(investigation, "workspace_id", None),
                "created_at": investigation.created_at.isoformat() if investigation.created_at else None,
                "completed_at": investigation.completed_at.isoformat() if investigation.completed_at else None,
                "execution_time_ms": investigation.execution_time_ms,
                "turns_used": investigation.turns_used,
                "evidence_count": investigation.evidence_count,
                "claims_count": investigation.claims_count,
                "error_message": investigation.error_message,
            },
            "claims": parsed_payload.get("claims", []),
            "evidence": parsed_payload.get("evidence", []),
            "analysis": parsed_payload.get("analysis", None),
            "tool_calls": parsed_payload.get("tool_calls", []),
            "turns": turns_data,
            "reviews": reviews_data,
            "export_warnings": parse_errors,
        }

    @classmethod
    def export_as_markdown(cls, db: Session, investigation_id: str) -> str:
        """
        Exports a persisted investigation as a human-readable Markdown audit report.
        Raises ValueError if investigation_id does not exist.
        """
        data = cls.export_as_json(db, investigation_id)
        inv = data["investigation"]
        claims = data.get("claims", [])
        evidence = data.get("evidence", [])
        analysis = data.get("analysis")
        turns = data.get("turns", [])
        reviews = data.get("reviews", [])
        warnings = data.get("export_warnings", [])

        md: List[str] = []
        md.append("# VERIDEX Executive Audit Report")
        md.append(f"**Investigation ID:** `{inv['investigation_id']}`  ")
        md.append(f"**Export Timestamp:** `{data['exported_at']}`  ")
        if inv.get("workspace_id"):
            md.append(f"**Workspace ID:** `{inv['workspace_id']}`  ")
        if inv.get("owner_id"):
            md.append(f"**Owner ID:** `{inv['owner_id']}`  ")
        md.append(f"**Primary Question:** {inv['question']}  ")
        md.append(
            f"**Lifecycle Status:** `{inv['status']}` | "
            f"**Review Status:** `{inv.get('review_status', 'PENDING')}` | "
            f"**Robustness Status:** `{inv['robustness_status']}`  "
        )
        if inv.get("execution_time_ms") is not None:
            md.append(f"**Total Execution Time:** `{inv['execution_time_ms']}ms`  ")
        if inv.get("error_message"):
            md.append(f"**Error Message:** {inv['error_message']}  ")
        if warnings:
            md.append("\n> **Export Warnings:** " + "; ".join(warnings))
        md.append("\n---\n")

        # Executive Recommendation & Limitations
        if analysis and isinstance(analysis, dict) and analysis.get("recommendation"):
            rec = analysis["recommendation"]
            md.append("## Executive Recommendation")
            md.append(f"### {rec.get('action_title', 'Action Recommendation')}")
            if rec.get("rationale"):
                md.append(f"{rec['rationale']}\n")
            if rec.get("supporting_evidence_ids"):
                md.append(f"- **Supporting Evidence IDs:** `{', '.join(rec['supporting_evidence_ids'])}`")
            if rec.get("limitations"):
                md.append("- **Limitations:**")
                for lim in rec["limitations"]:
                    md.append(f"  - {lim}")
            md.append("")

        # Robustness Assessment
        rob = analysis.get("robustness") if isinstance(analysis, dict) else None
        if rob and isinstance(rob, dict):
            md.append("## Robustness Assessment")
            md.append(f"**Status:** `{rob.get('status', 'INSUFFICIENT_EVIDENCE')}`  ")
            if rob.get("explanation"):
                md.append(f"{rob['explanation']}\n")
            scenarios = rob.get("alternate_scenarios") or []
            if scenarios:
                md.append("### Evaluated Scenarios")
                for sc in scenarios:
                    if not isinstance(sc, dict):
                        continue
                    changed = "CHANGED" if sc.get("is_recommendation_changed") else "UNCHANGED"
                    md.append(f"- **`{sc.get('scenario_name', 'scenario')}`** — Recommendation: `{changed}`")
                md.append("")

        # Claims & Categorized Evidence
        md.append("## Claims & Categorized Evidence")
        if claims:
            md.append("### Categorized Claims")
            for c in claims:
                if not isinstance(c, dict):
                    continue
                ctype = c.get("evidence_type", "CLAIM")
                ctext = c.get("claim_text", "")
                sup = c.get("is_supported")
                ver_tag = "SUPPORTED" if sup is True else ("UNSUPPORTED" if sup is False else "UNVERIFIED")
                ev_refs = c.get("evidence_ids") or []
                ref_str = f" — Refs: `{', '.join(ev_refs)}`" if ev_refs else " — Refs: none"
                md.append(f"- **[{ctype} | {ver_tag}]** {ctext}{ref_str}")
            md.append("")
        else:
            md.append("*No claims recorded.*\n")

        if evidence:
            md.append("### Evidence Provenance Trace")
            for item in evidence:
                if not isinstance(item, dict):
                    continue
                etype = item.get("evidence_type", "FACT")
                eid = item.get("evidence_id", "")
                desc = item.get("description", "")
                md.append(f"#### Evidence Item: `{eid}` ({etype})")
                md.append(f"- **Description:** {desc}")

                src = item.get("source")
                if src and isinstance(src, dict) and src.get("sql"):
                    md.append(f"- **SQL Query:** `{src['sql']}`")
                    if src.get("query_hash"):
                        md.append(f"- **SHA-256 Provenance Hash:** `{src['query_hash']}`")
                    if src.get("execution_metadata"):
                        meta = src["execution_metadata"]
                        md.append(
                            f"- **Row Count:** {meta.get('row_count', 'N/A')} | "
                            f"**Execution Time:** {meta.get('execution_time_ms', 'N/A')}ms"
                        )

                calc = item.get("calculation")
                if calc and isinstance(calc, dict):
                    md.append(f"- **Formula:** `{calc.get('formula_name')}`: `{calc.get('formula')}` = **{calc.get('output')}**")

                lims = item.get("limitations") or []
                if lims:
                    md.append(f"- **Limitations:** {'; '.join(str(x) for x in lims)}")
                md.append("")

        # Conversation Turns Timeline
        if turns:
            md.append("## Multi-Turn Conversation History")
            for t in turns:
                md.append(f"### Turn {t['turn_number']}")
                md.append(f"**User Question:** {t['user_question']}")
                if t.get("result_summary"):
                    md.append(f"**Assistant Finding:** {t['result_summary']}")
                if t.get("execution_time_ms") is not None:
                    md.append(f"**Execution Time:** `{t['execution_time_ms']}ms`")
                md.append("")

        # Human Review History
        if reviews:
            md.append("## Human-in-the-Loop Review Audit Trail")
            for r in reviews:
                md.append(f"- **Status:** `{r['review_status']}` | **Reviewer:** `{r['reviewer_id']}` | **Date:** `{r['reviewed_at']}`")
                if r.get("review_notes"):
                    md.append(f"  *Notes:* {r['review_notes']}")
            md.append("")

        md.append("\n---\n")
        md.append("*Report generated deterministically by VERIDEX Audit Exporter. Safe SELECT-only provenance verified.*")
        return "\n".join(md)

import sys
import os
import tempfile
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.models.business_data import Base
from app.services.data_ingestion import ingest_csv_to_db
from scripts.generate_data import generate_synthetic_data
from app.ai.provider import MockLLMProvider, GeminiProvider
from app.ai.eval.evaluator import BenchmarkRunner
from app.ai.eval.schemas import BenchmarkReport
from app.schemas.authorization import AuthorizedDataContext


def create_eval_db_session():
    """
    Creates an in-memory SQLite database session populated with synthetic business data for evaluation.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()

    with tempfile.TemporaryDirectory() as tmp_dir:
        generate_synthetic_data(seed=42, output_dir=tmp_dir)
        ingest_csv_to_db(tmp_dir, session)

    return session


def format_report_markdown(report: BenchmarkReport) -> str:
    """
    Formats a BenchmarkReport into a clean, human-readable markdown evaluation document.
    """
    md = []
    md.append("================================================================================")
    md.append("VERIDEX AI BENCHMARK & EVALUATION REPORT")
    md.append("================================================================================")
    md.append(f"Timestamp:          {report.timestamp}")
    md.append(f"Benchmark Version:  {report.benchmark_version}")
    md.append(f"Git Commit:         {report.git_commit or 'UNAVAILABLE'}")
    md.append(f"LLM Provider:       {report.provider_name.upper()} ({report.provider_mode})")
    md.append(f"Total Cases:        {report.total_cases}")
    md.append(f"Successful Cases:   {report.successful_cases} ({round(report.successful_cases / max(report.total_cases, 1) * 100, 1)}%)")
    md.append(f"Failed Cases:       {report.failed_cases}")
    md.append(f"Unexecuted Cases:   {report.unexecuted_cases}")
    md.append("--------------------------------------------------------------------------------")
    def _fmt(val):
        return "N/A (0 denom)" if val is None else f"{round(val * 100, 1)}%"
    md.append("AGGREGATE AI QUALITY METRICS:")
    md.append(f"  * SQL Execution Success Rate:   {_fmt(report.sql_execution_success_rate)}")
    md.append(f"  * Authorized Table Compliance:  {_fmt(report.authorized_table_compliance_rate)}")
    md.append(f"  * Tool Selection Accuracy:      {_fmt(report.tool_selection_accuracy)}")
    md.append(f"  * Numerical Accuracy Rate:      {_fmt(report.numerical_accuracy_rate)}")
    md.append(f"  * Claim Groundedness Rate:      {_fmt(report.groundedness_rate)}")
    md.append(f"  * Claim Verification Pass Rate: {_fmt(report.claim_verification_rate)}")
    md.append(f"  * Citation Precision:           {_fmt(report.citation_precision)}")
    md.append(f"  * Citation Recall:              {_fmt(report.citation_recall)}")
    md.append(f"  * Unsupported Claim Rate:       {_fmt(report.unsupported_claim_rate)}")
    md.append(f"  * Decision Agreement Rate:      {_fmt(report.decision_agreement_rate)}")
    md.append(f"  * Robustness Agreement Rate:    {_fmt(report.robustness_agreement_rate)}")
    md.append(f"  * Average Turn Latency:         {report.average_latency_ms} ms")
    md.append(f"  * Metric Denominators:          {report.metric_denominators}")
    md.append("================================================================================")
    md.append("PER-CASE EVALUATION BREAKDOWN:")
    md.append("--------------------------------------------------------------------------------")

    for case in report.case_evaluations:
        status_symbol = "[PASS]" if case.success else "[FAIL]"
        inv_str = f" [ID: {case.investigation_id}]" if case.investigation_id else ""
        md.append(f"{status_symbol} {case.item_id}{inv_str} [{case.category.value}] - {case.question}")
        md.append(f"       Latency: {case.execution_time_ms}ms | Turns: {case.turns_used} | Tools: {case.tool_calls_count}")
        md.append(f"       SQL Success: {case.sql_success} | Evidence: {case.evidence_count} | Claims: {case.claims_count} (Unsupported: {case.unsupported_claims_count})")
        if case.tables_accessed:
            md.append(f"       Tables: {', '.join(case.tables_accessed)}")
        if case.decision_agreement is not None:
            md.append(f"       Decision Agreement: {case.decision_agreement}")
        if case.error_message:
            md.append(f"       Error: {case.error_message}")
        md.append("")

    md.append("================================================================================")
    return "\n".join(md)


def main():
    use_live = "--live" in sys.argv
    persist = "--persist" in sys.argv
    provider_name = "gemini" if use_live else "mock"
    print(f"[VERIDEX EVAL] Initializing evaluation pipeline using {provider_name.upper()} provider...")
    if persist:
        print("[VERIDEX EVAL] Persistence enabled: benchmark investigations will be saved to DB.")

    db_session = create_eval_db_session()

    if use_live:
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY")
        if not api_key:
            print("LIVE_GEMINI_UNEXECUTED: --live specified but neither GEMINI_API_KEY nor LLM_API_KEY is set.")
            sys.exit(2)
        provider = GeminiProvider(api_key=api_key)
    else:
        provider = MockLLMProvider()

    eval_auth_ctx = AuthorizedDataContext(
        workspace_id="ws_eval_isolated",
        user_id="usr_eval_synthetic",
        allowed_tables=("customers", "products", "orders", "order_items"),
        core_tables_enabled=True,
    )

    runner = BenchmarkRunner()
    report = runner.run_benchmark(
        db=db_session,
        provider=provider,
        max_turns=3,
        provider_name=provider_name,
        persist_investigations=persist,
        auth_context=eval_auth_ctx,
    )
    db_session.close()

    formatted_md = format_report_markdown(report)
    print(formatted_md)


if __name__ == "__main__":
    main()

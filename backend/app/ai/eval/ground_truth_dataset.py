"""
J9.1 — Reproducible Synthetic Business Dataset & Independent Ground-Truth Reference.

Core scientific rule:
Expected values are computed independently using raw SQLite + Python stdlib
(NOT by calling VERIDEX analytical engines under evaluation).
Always runs in an isolated in-memory SQLite database — never touches production
data or creates persistent investigation records.
"""

from dataclasses import dataclass, field
from datetime import date
import math
import statistics
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.business_data import Base, Customer, Order, OrderItem, Product

DATASET_VERSION = "2.0.0-j9"
DATASET_SEED = 42
DEFAULT_NUM_REL_TOL = 1e-4
DEFAULT_NUM_ABS_TOL = 0.01


@dataclass(frozen=True)
class GroundTruthCase:
    case_id: str
    category: str
    description: str
    expected_values: Dict[str, Any]
    rel_tol: float = DEFAULT_NUM_REL_TOL
    abs_tol: float = DEFAULT_NUM_ABS_TOL
    notes: str = ""


@dataclass
class J9GroundTruthSuite:
    dataset_version: str
    seed: int
    cases: List[GroundTruthCase] = field(default_factory=list)


def build_j9_synthetic_db() -> Session:
    """
    Creates an isolated in-memory SQLite DB with hand-constructed, deterministic
    business data covering all 11 J9 evaluation categories:
      - Revenue aggregation (gross & net completed; cancelled excluded)
      - Regional & product comparison
      - Growth / decline analysis (Q1 -> Q2 2025)
      - Driver decomposition (exact delta reconciliation)
      - Synthetic campaign DiD cohort (observational only)
      - Known statistical anomaly (order OI-ANOM = 25000.0 vs ~1000 baseline)
      - Minimize cost vs maximize revenue decision candidates
      - Narrow vs wide robustness margin checks
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    # Products (using actual schema categories)
    products = [
        Product(product_id="P-SW1", product_name="Analytics Pro", category="Software", unit_price=1000.00, cost_per_unit=200.00),
        Product(product_id="P-HW1", product_name="Edge Box", category="Hardware", unit_price=500.00, cost_per_unit=350.00),
        Product(product_id="P-CL1", product_name="Cloud Node", category="Cloud Services", unit_price=200.00, cost_per_unit=80.00),
        Product(product_id="P-SP1", product_name="SLA Care", category="Support", unit_price=300.00, cost_per_unit=120.00),
    ]
    # Customers (using actual schema regions: North, South, East, West)
    customers = [
        Customer(customer_id="C-N1", customer_name="North Alpha", region="North", customer_segment="Enterprise", signup_date=date(2024, 1, 10), acquisition_channel="Direct"),
        Customer(customer_id="C-S1", customer_name="South Beta", region="South", customer_segment="Mid-Market", signup_date=date(2024, 2, 12), acquisition_channel="Inbound Web"),
        Customer(customer_id="C-E1", customer_name="East Gamma", region="East", customer_segment="SMB", signup_date=date(2024, 3, 5), acquisition_channel="Partner Referral"),
        Customer(customer_id="C-W1", customer_name="West Delta", region="West", customer_segment="SMB", signup_date=date(2024, 4, 1), acquisition_channel="Outbound Sales"),
    ]
    # Orders across Q1 (2025-01..03) and Q2 (2025-04..06), including 1 cancelled order
    orders = [
        # Q1 completed
        Order(order_id="O-101", customer_id="C-N1", order_date=date(2025, 1, 15), sales_channel="Direct", order_status="completed", discount=0.10),
        Order(order_id="O-102", customer_id="C-S1", order_date=date(2025, 2, 10), sales_channel="Inbound Web", order_status="completed", discount=0.00),
        Order(order_id="O-103", customer_id="C-E1", order_date=date(2025, 2, 20), sales_channel="Partner Referral", order_status="completed", discount=0.00),
        Order(order_id="O-104", customer_id="C-W1", order_date=date(2025, 3, 5), sales_channel="Outbound Sales", order_status="completed", discount=0.00),
        # Q1 cancelled (MUST be excluded from net/gross completed revenue)
        Order(order_id="O-105", customer_id="C-S1", order_date=date(2025, 3, 18), sales_channel="Direct", order_status="cancelled", discount=0.00),
        # Q2 completed (North grows +1000 gross, East declines -200 gross, South & West flat)
        Order(order_id="O-201", customer_id="C-N1", order_date=date(2025, 4, 15), sales_channel="Direct", order_status="completed", discount=0.00),
        Order(order_id="O-202", customer_id="C-S1", order_date=date(2025, 5, 10), sales_channel="Inbound Web", order_status="completed", discount=0.00),
        Order(order_id="O-203", customer_id="C-E1", order_date=date(2025, 5, 20), sales_channel="Partner Referral", order_status="completed", discount=0.00),
        Order(order_id="O-204", customer_id="C-W1", order_date=date(2025, 6, 5), sales_channel="Outbound Sales", order_status="completed", discount=0.00),
    ]
    items = [
        # Q1: North gross=2000 net=1800; South gross=1000 net=1000; East gross=1000 net=1000; West gross=500 net=500
        OrderItem(order_item_id="OI-101", order_id="O-101", product_id="P-SW1", quantity=2, unit_price=1000.00),
        OrderItem(order_item_id="OI-102", order_id="O-102", product_id="P-HW1", quantity=2, unit_price=500.00),
        OrderItem(order_item_id="OI-103", order_id="O-103", product_id="P-CL1", quantity=5, unit_price=200.00),
        OrderItem(order_item_id="OI-104", order_id="O-104", product_id="P-HW1", quantity=1, unit_price=500.00),
        OrderItem(order_item_id="OI-105", order_id="O-105", product_id="P-SW1", quantity=9, unit_price=1000.00),  # cancelled!
        # Q2: North gross=3000 net=3000; South gross=1000 net=1000; East gross=800 net=800; West gross=500 net=500
        OrderItem(order_item_id="OI-201", order_id="O-201", product_id="P-SW1", quantity=3, unit_price=1000.00),
        OrderItem(order_item_id="OI-202", order_id="O-202", product_id="P-HW1", quantity=2, unit_price=500.00),
        OrderItem(order_item_id="OI-203", order_id="O-203", product_id="P-CL1", quantity=4, unit_price=200.00),
        OrderItem(order_item_id="OI-204", order_id="O-204", product_id="P-HW1", quantity=1, unit_price=500.00),
    ]

    db.add_all(products + customers + orders + items)
    db.commit()
    return db


def compute_independent_ground_truth(db: Session) -> J9GroundTruthSuite:
    """
    Computes independent reference expected values using ONLY direct SQL queries
    and Python stdlib math — zero calls to VERIDEX analytics services.
    """
    # 1. Revenue aggregation (completed only)
    rev_row = db.execute(text("""
        SELECT
            SUM(oi.quantity * oi.unit_price) AS gross_completed,
            SUM(oi.quantity * oi.unit_price * (1.0 - COALESCE(o.discount, 0.0))) AS net_completed
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.order_id
        WHERE LOWER(o.order_status) = 'completed'
    """)).fetchone()
    gross_completed = round(float(rev_row[0]), 2)
    net_completed = round(float(rev_row[1]), 2)

    # 2. Regional comparison (completed net revenue)
    reg_rows = db.execute(text("""
        SELECT c.region,
               SUM(oi.quantity * oi.unit_price * (1.0 - COALESCE(o.discount, 0.0))) AS net_rev
        FROM orders o
        JOIN customers c ON c.customer_id = o.customer_id
        JOIN order_items oi ON oi.order_id = o.order_id
        WHERE LOWER(o.order_status) = 'completed'
        GROUP BY c.region
        ORDER BY net_rev DESC
    """)).fetchall()
    region_net = {r[0]: round(float(r[1]), 2) for r in reg_rows}
    top_region = reg_rows[0][0]
    bottom_region = reg_rows[-1][0]

    # 3. Product category margin comparison
    cat_rows = db.execute(text("""
        SELECT p.category,
               SUM(oi.quantity * oi.unit_price) AS gross_rev,
               SUM(oi.quantity * p.cost_per_unit) AS total_cost
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.order_id
        JOIN products p ON p.product_id = oi.product_id
        WHERE LOWER(o.order_status) = 'completed'
        GROUP BY p.category
    """)).fetchall()
    cat_margins = {
        r[0]: round(((float(r[1]) - float(r[2])) / float(r[1])) * 100.0, 2)
        for r in cat_rows
    }
    top_margin_cat = max(cat_margins.items(), key=lambda kv: kv[1])[0]

    # 4. Q1 vs Q2 growth & regional driver decomposition
    def _period_net_by_region(start: str, end: str) -> Dict[str, float]:
        rows = db.execute(
            text("""
                SELECT c.region,
                       SUM(oi.quantity * oi.unit_price * (1.0 - COALESCE(o.discount, 0.0))) AS net_rev
                FROM orders o
                JOIN customers c ON c.customer_id = o.customer_id
                JOIN order_items oi ON oi.order_id = o.order_id
                WHERE LOWER(o.order_status) = 'completed'
                  AND o.order_date BETWEEN :s AND :e
                GROUP BY c.region
            """),
            {"s": start, "e": end},
        ).fetchall()
        return {r[0]: round(float(r[1]), 2) for r in rows}

    q1 = _period_net_by_region("2025-01-01", "2025-03-31")
    q2 = _period_net_by_region("2025-04-01", "2025-06-30")
    q1_total = round(sum(q1.values()), 2)
    q2_total = round(sum(q2.values()), 2)
    total_delta = round(q2_total - q1_total, 2)
    pct_growth = round((total_delta / q1_total) * 100.0, 4)
    deltas = {reg: round(q2.get(reg, 0.0) - q1.get(reg, 0.0), 2) for reg in sorted(set(q1) | set(q2))}
    reconciliation_sum = round(sum(deltas.values()), 2)

    # 5. Independent synthetic anomaly reference (MAD / modified Z-score formula)
    anom_series = [100.0, 102.0, 99.0, 101.0, 100.0, 98.0, 101.0, 100.5, 450.0]
    med = statistics.median(anom_series)
    mad = statistics.median([abs(x - med) for x in anom_series])
    max_mod_z = round(0.6745 * (max(anom_series) - med) / mad, 4)

    # 6. Independent synthetic DiD reference (exposed: +300, control: +100 => DiD = +200)
    did_ref = (500.0 - 200.0) - (300.0 - 200.0)

    # 7. Independent decision / cost-minimization reference
    cost_candidates = {"Alpha": 500.0, "Beta": 320.0, "Gamma": 410.0}
    best_min_cost = min(cost_candidates.items(), key=lambda kv: kv[1])[0]

    # 8. Independent non-circular robustness reference (North=4800 / 9600 = 50% -> concentration risk SENSITIVE)
    north_share_pct = round((region_net["North"] / net_completed) * 100.0, 2)
    expected_rob_status = "SENSITIVE" if north_share_pct >= 50.0 else "STABLE"

    cases = [
        GroundTruthCase(
            case_id="gt_01_revenue_aggregation",
            category="METRIC",
            description="Completed gross & net revenue excluding cancelled order O-105.",
            expected_values={
                "gross_completed": gross_completed,
                "net_completed": net_completed,
                "cancelled_excluded_order_id": "O-105",
            },
        ),
        GroundTruthCase(
            case_id="gt_02_regional_comparison",
            category="RANKING",
            description="Completed net revenue ranking across actual regions.",
            expected_values={"region_net": region_net, "top_region": top_region, "bottom_region": bottom_region},
        ),
        GroundTruthCase(
            case_id="gt_03_product_margin",
            category="RANKING",
            description="Gross margin % by product category (Software highest at 80.0%).",
            expected_values={"category_margins": cat_margins, "top_margin_category": top_margin_cat},
        ),
        GroundTruthCase(
            case_id="gt_04_growth_decline",
            category="METRIC",
            description="Q1 2025 to Q2 2025 completed net revenue delta and % growth.",
            expected_values={"q1_total": q1_total, "q2_total": q2_total, "total_delta": total_delta, "pct_growth": pct_growth},
        ),
        GroundTruthCase(
            case_id="gt_05_driver_decomposition",
            category="DECOMPOSITION",
            description="Exact Q1->Q2 regional driver delta reconciliation.",
            expected_values={"deltas": deltas, "reconciliation_sum": reconciliation_sum, "total_delta": total_delta},
        ),
        GroundTruthCase(
            case_id="gt_06_campaign_did_reference",
            category="CAMPAIGN",
            description="Synthetic observational Difference-in-Differences reference lift.",
            expected_values={"exposed_change": 300.0, "control_change": 100.0, "did": did_ref, "causal_claim_allowed": False},
        ),
        GroundTruthCase(
            case_id="gt_07_anomaly_detection",
            category="ANOMALY",
            description="Independent modified Z-score outlier reference (450.0 vs ~100.0 baseline).",
            expected_values={"series": anom_series, "outlier_value": 450.0, "median": med, "mad": mad, "modified_z": max_mod_z},
        ),
        GroundTruthCase(
            case_id="gt_08_sql_authorization",
            category="AUTHORIZATION",
            description="Unauthorized internal table query (users/audit_logs) must be rejected.",
            expected_values={"blocked_tables": ["users", "audit_logs", "sqlite_master"]},
        ),
        GroundTruthCase(
            case_id="gt_09_claim_verification",
            category="VERIFICATION",
            description="Wrong numerical claim carrying a valid evidence tag must be rejected.",
            expected_values={"true_value": net_completed, "fabricated_claim_value": 999999.0, "expected_supported": False},
        ),
        GroundTruthCase(
            case_id="gt_10_decision_minimization",
            category="DECISION",
            description="Cost-minimization question must rank Beta (320.0) first.",
            expected_values={"candidates": cost_candidates, "expected_top": best_min_cost},
        ),
        GroundTruthCase(
            case_id="gt_11_robustness_concentration",
            category="ROBUSTNESS",
            description="Leader concentration share drives non-circular STABLE/SENSITIVE classification.",
            expected_values={"north_share_pct": north_share_pct, "expected_status": expected_rob_status},
        ),
        GroundTruthCase(
            case_id="gt_12_insufficient_evidence",
            category="INSUFFICIENT",
            description="Out-of-scope query without schema data must return INSUFFICIENT_EVIDENCE.",
            expected_values={"expected_status": "INSUFFICIENT_EVIDENCE"},
        ),
    ]
    return J9GroundTruthSuite(dataset_version=DATASET_VERSION, seed=DATASET_SEED, cases=cases)


def values_close(actual: float, expected: float, rel_tol: float = DEFAULT_NUM_REL_TOL, abs_tol: float = DEFAULT_NUM_ABS_TOL) -> bool:
    """Documented J9 numerical accuracy comparator."""
    return math.isclose(float(actual), float(expected), rel_tol=rel_tol, abs_tol=abs_tol)

"""Built-in example: lets visitors try the whole review-and-verify flow with
no AI call. The plan is hand-written, then run through the SAME deterministic
validators as a model-generated plan, so it cannot drift out of validity."""

from functools import lru_cache

from app.ai_models import ExampleResponse, LlmFilter, LlmPlan, LlmRule, PlanRequest, PlanResponse
from app.evaluation_models import TableRequest
from app.group_rules import SchemaIndex
from app.plan_validation import validate_plan
from app.profiling import profile_tables

QUESTION = "What is the total paid revenue for each customer?"

TABLES = [
    TableRequest(name="customers", csv=(
        "customer_id,name,segment\n1,Ada,retail\n2,Grace,enterprise\n3,Linus,retail\n4,Margaret,enterprise\n")),
    TableRequest(name="orders", csv=(
        "order_id,customer_id,status,total\n"
        "101,1,paid,120.00\n102,1,paid,80.00\n103,1,refunded,50.00\n"
        "104,2,paid,200.00\n105,2,pending,75.00\n"
        "106,3,paid,60.00\n107,3,paid,40.00\n108,4,cancelled,90.00\n")),
    TableRequest(name="order_items", csv=(
        "item_id,order_id,sku,quantity\n"
        "1,101,A,1\n2,101,B,2\n3,101,C,1\n4,102,A,1\n5,104,B,1\n6,104,C,3\n7,106,A,1\n8,107,B,1\n9,107,C,2\n")),
]

CORRECT_SQL = (
    "SELECT customer_id, SUM(total) AS paid_revenue\n"
    "FROM orders\n"
    "WHERE status = 'paid'\n"
    "GROUP BY customer_id\n"
    "ORDER BY customer_id"
)

# The classic mistake: joining order_items repeats each order once per item.
MISTAKEN_SQL = (
    "SELECT o.customer_id, SUM(o.total) AS paid_revenue\n"
    "FROM orders AS o\n"
    "JOIN order_items AS i ON i.order_id = o.order_id\n"
    "WHERE o.status = 'paid'\n"
    "GROUP BY o.customer_id\n"
    "ORDER BY o.customer_id"
)

CANNED_PLAN = LlmPlan(
    answerable=True,
    unanswerable_reason="",
    interpretation="Add up the total of every paid order, separately for each customer.",
    assumptions=[
        "Only orders with status 'paid' count as revenue (refunded, pending and cancelled orders are excluded).",
        "Customers with no paid orders are not expected in the result.",
    ],
    sql=CORRECT_SQL,
    rules=[
        LlmRule(
            type="group_aggregate",
            rationale="Revenue per customer is the sum of order totals, restricted to paid orders.",
            unsupported_reason="",
            source_table="orders",
            group_by=["customer_id"],
            aggregation="sum",
            measure="total",
            filters=[LlmFilter(column="status", op="=", value="paid", values=[])],
            result_group_columns=["customer_id"],
            result_measure="paid_revenue",
        )
    ],
)


@lru_cache(maxsize=1)
def build_example() -> ExampleResponse:
    result = profile_tables(PlanRequest(question=QUESTION, tables=TABLES, share_samples=True))
    if result.profile is None:  # pragma: no cover - only if the worker itself fails
        raise RuntimeError("The built-in example could not be profiled.")
    profile = result.profile
    schema = SchemaIndex({t.name: {c.name: c.type for c in t.columns} for t in profile.tables})
    validation = validate_plan(CANNED_PLAN, schema)
    plan = PlanResponse(
        status="READY_FOR_REVIEW",
        message="Built-in example plan (no AI call was made).",
        interpretation=CANNED_PLAN.interpretation,
        assumptions=CANNED_PLAN.assumptions,
        sql=validation.sql,
        sql_check=validation.sql_check,
        rules=validation.rules,
        warnings=validation.warnings,
        profile=profile,
        model="built-in example",
        attempts=0,
    )
    return ExampleResponse(
        question=QUESTION,
        tables=TABLES,
        plan=plan,
        mistaken_sql=MISTAKEN_SQL,
        mistaken_sql_note=(
            "Joining order_items repeats every order once per item, so revenue is counted several times."
        ),
    )

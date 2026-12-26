"""Contracts for the AI planning and approved-plan execution endpoints."""

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from app.evaluation_models import EvaluationError, EvaluationResponse, EvaluationStatus, TableRequest
from app.group_rules import GroupAggregateRule, MultiTableAggregateRule

MAX_SQL_CHARS = 4000
MAX_RULES = 4


# ---- schema profile (deterministic; this is all the LLM ever sees of the data)

class ColumnProfile(BaseModel):
    name: str
    type: str
    null_count: int
    distinct_count: int
    is_unique: bool
    min: str | None = None
    max: str | None = None
    values: list[str] = Field(default_factory=list)  # only low-cardinality text, only if sharing is on


class TableProfile(BaseModel):
    name: str
    row_count: int
    columns: list[ColumnProfile]


class SchemaProfile(BaseModel):
    tables: list[TableProfile]
    samples_included: bool = False


# ---- what we ask the LLM for. Strict-mode friendly: only strings, enums,
# lists and objects; "" means "none". Validated again here regardless of provider.

class LlmFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str
    table: str = ""
    op: Literal["=", "!=", "<", "<=", ">", ">=", "in", "is_null", "is_not_null"]
    value: str
    values: list[str]


class LlmJoin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    join_type: Literal["inner", "left", "right", "full"]
    cardinality: Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many", ""] = ""


class LlmRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["group_aggregate", "multi_table_aggregate", "unsupported"]
    rationale: str
    unsupported_reason: str
    source_table: str
    group_by: list[str]
    aggregation: Literal["sum", "count", "count_distinct", "none"]
    measure: str
    filters: list[LlmFilter]
    result_group_columns: list[str]
    result_measure: str
    source_tables: list[str] = Field(default_factory=list)
    joins: list[LlmJoin] = Field(default_factory=list)
    expected_cardinality: Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many", ""] = ""


class LlmPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answerable: bool
    unanswerable_reason: str
    interpretation: str
    assumptions: list[str]
    sql: str
    rules: list[LlmRule]


def parse_llm_plan(text: str) -> LlmPlan:
    """Parse the provider's structured response without mixing plan fields.

    The provider response is required to be one JSON object. Pydantic maps the
    top-level ``sql`` and ``rules`` keys to their dedicated fields; SQL content
    is not recovered from prose or inferred from rule text. Semantic SQL checks
    happen later in the deterministic validation layer.
    """
    return LlmPlan.model_validate_json(text)


# ---- plan endpoint

class PlanRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    tables: list[TableRequest] = Field(min_length=1, max_length=20)
    # Opt-in: sample values are sent to the LLM provider only when the user asks.
    share_samples: bool = False


class SqlCheck(BaseModel):
    valid: bool
    error: str | None = None
    output_columns: list[str] = Field(default_factory=list)


class ProposedRule(BaseModel):
    id: str
    type: str                               # "group_aggregate" or "unsupported"
    supported: bool
    valid: bool                             # the rule may be approved; problems on a valid rule concern the SQL
    rendered_text: str                      # built from parameters, not model prose
    rationale: str = ""
    problems: list[str] = Field(default_factory=list)
    unsupported_reason: str | None = None
    params: GroupAggregateRule | MultiTableAggregateRule | None = None


PlanStatus = Literal["READY_FOR_REVIEW", "NEEDS_ATTENTION", "UNANSWERABLE", "UNAVAILABLE", "ERROR"]


class PlanChange(BaseModel):
    """One difference between the first readable draft and the plan returned."""

    area: Literal["interpretation", "assumption", "sql", "rule"]
    kind: Literal["added", "removed", "changed"]
    label: str = ""
    before: str | None = None
    after: str | None = None


class RepairRecord(BaseModel):
    rounds: int
    reasons: list[str] = Field(default_factory=list)     # why the first draft was sent back
    changes: list[PlanChange] = Field(default_factory=list)
    compared: bool = True                                # False: there was no readable first draft


class PlanResponse(BaseModel):
    status: PlanStatus
    message: str = ""
    interpretation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    sql: str | None = None
    sql_check: SqlCheck | None = None
    rules: list[ProposedRule] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    profile: SchemaProfile | None = None
    model: str | None = None
    attempts: int = 0
    error: EvaluationError | None = None
    repair: RepairRecord | None = None       # only when the model was asked to correct itself


class ExampleResponse(BaseModel):
    question: str
    tables: list[TableRequest]
    plan: PlanResponse
    mistaken_sql: str          # a plausible but wrong query (join fan-out) for the demo
    mistaken_sql_note: str


class AiStatus(BaseModel):
    ai_enabled: bool
    provider: str | None = None
    model: str | None = None
    message: str = ""


# ---- execute endpoint

class ApprovedRule(BaseModel):
    """Permissive on purpose: an unknown ``type`` must yield INCONCLUSIVE, not 422."""
    model_config = ConfigDict(extra="allow")
    id: str = Field(min_length=1, max_length=64)
    type: str = Field(min_length=1, max_length=64)


class ExecuteRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=100_000)
    rules: list[ApprovedRule] = Field(default_factory=list, max_length=MAX_RULES)
    tables: list[TableRequest] = Field(min_length=1, max_length=20)


class RuleResult(BaseModel):
    rule_id: str
    rendered_text: str
    evaluation: EvaluationResponse


class TraceStep(BaseModel):
    """One thing the verification worker actually did. Counts and codes only:
    no table names, values or rows."""

    step: Literal["tables_loaded", "sql_validated", "query_executed", "rule_checked"]
    ok: bool                              # the step finished (a rule that FAILs was still checked)
    tables: int | None = None
    rows: int | None = None
    rule_id: str | None = None
    verdict: EvaluationStatus | None = None
    reason: str | None = None             # error code or evidence issue code


class VerificationResponse(BaseModel):
    status: EvaluationStatus
    title: str
    summary: str
    results: list[RuleResult] = Field(default_factory=list)
    error: EvaluationError | None = None
    trace: list[TraceStep] | None = None   # absent when the run never reported back (timeout, crash)

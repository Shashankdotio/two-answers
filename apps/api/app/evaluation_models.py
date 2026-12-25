from typing import Any, Literal

from pydantic import BaseModel, Field

from app.dataset_loader import MAX_CSV_BYTES


class BusinessRuleRequest(BaseModel):
    type: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2_000)
    source_table: str = Field(min_length=1, max_length=128)
    entity_key: str = Field(min_length=1, max_length=128)
    source_measure: str = Field(min_length=1, max_length=128)
    result_key: str = Field(min_length=1, max_length=128)
    result_measure: str = Field(min_length=1, max_length=128)


class TableRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    # Characters never outnumber bytes; the exact byte limit is enforced in
    # dataset_loader.parse_csv_table.
    csv: str = Field(min_length=1, max_length=MAX_CSV_BYTES)


class EvaluationRequest(BaseModel):
    query: str = Field(min_length=1, max_length=100_000)
    business_rule: BusinessRuleRequest
    tables: list[TableRequest] = Field(min_length=1, max_length=20)


AssertionStatus = Literal["PASS", "FAIL", "INCONCLUSIVE", "ERROR"]
EvaluationStatus = Literal["PASS", "FAIL", "INCONCLUSIVE", "ERROR"]


class AssertionEvidence(BaseModel):
    issue: str
    message: str
    entity: Any | None = None
    expected: Any | None = None
    actual: Any | None = None


class EvaluationAssertion(BaseModel):
    id: str
    name: str
    status: AssertionStatus
    expected: Any | None = None
    actual: Any | None = None
    evidence: list[AssertionEvidence] = Field(default_factory=list)
    truncated: bool = False
    total_affected: int = 0


class Counterexamples(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    truncated: bool = False
    total_affected: int = 0


class EvaluationError(BaseModel):
    code: str
    message: str
    field: str | None = None


class EvaluationResponse(BaseModel):
    status: EvaluationStatus
    title: str
    summary: str
    detail: str
    assertions: list[EvaluationAssertion] = Field(default_factory=list)
    counterexamples: Counterexamples = Field(default_factory=Counterexamples)
    error: EvaluationError | None = None

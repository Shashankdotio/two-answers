"""Contracts for POST /api/v1/data/profile: a deterministic, AI-free description
of uploaded tables. Separate from the planning profile on purpose.

No field carries a text value or a row from the data. The only values ever
returned are the minimum and maximum of numeric and date columns.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.evaluation_models import EvaluationError, TableRequest

DetectedType = Literal["integer", "decimal", "date", "timestamp", "boolean", "text"]


class DataProfileRequest(BaseModel):
    tables: list[TableRequest] = Field(min_length=1, max_length=20)


class ProfiledColumn(BaseModel):
    name: str
    detected_type: DetectedType
    engine_type: str                # how the verification engine stores it
    null_count: int
    distinct_count: int
    is_unique: bool                 # every row has a different, non-missing value
    min: str | None = None
    max: str | None = None
    range_withheld: bool = False    # the column name suggests a sensitive identifier


class KeyCandidate(BaseModel):
    column: str
    name_matches: bool              # "id" or "<table>_id"; otherwise unique values are the only evidence


class ProfiledTable(BaseModel):
    name: str
    row_count: int
    duplicate_row_count: int
    columns: list[ProfiledColumn]
    key_candidates: list[KeyCandidate]


class Relationship(BaseModel):
    """A suggested foreign key, ``child.column -> parent.column``. Never approved."""

    id: str
    child_table: str
    child_column: str
    parent_table: str
    parent_column: str
    inferred_from: str
    # validated: parent key unique and every child row finds exactly one parent (the verifier's own bar).
    # partial:   parent key unique, but some child rows are blank or unmatched.
    # unverified: no direction is claimed (parent key repeats, type mismatch, nothing to compare, or ambiguous).
    status: Literal["validated", "partial", "unverified"]
    cardinality: Literal["many_to_one", "one_to_one"] | None = None  # child -> parent, only when the data shows it
    matched_rows: int = 0
    unmatched_rows: int = 0
    missing_rows: int = 0           # child rows with no key value
    unreferenced_parents: int = 0   # parent keys no child row uses
    repeated_parent_keys: int = 0
    ambiguous: bool = False         # names allow another parent or the opposite direction


class DataWarning(BaseModel):
    code: Literal["empty_table", "missing_values", "duplicate_rows", "duplicate_key", "unmatched_keys",
                  "type_mismatch", "inconsistent_text",
                  "ambiguous_relationship"]
    severity: Literal["warning", "info"]
    table: str
    column: str | None = None
    count: int
    message: str


class DataProfileResponse(BaseModel):
    status: Literal["OK", "ERROR"]
    tables: list[ProfiledTable] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)
    warnings: list[DataWarning] = Field(default_factory=list)
    truncated: bool = False
    error: EvaluationError | None = None

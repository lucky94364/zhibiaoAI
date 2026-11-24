from typing import Any, Literal
from pydantic import Field, field_validator
from app.schemas.core import StrictModel, Scope
from app.ai.contracts import schema_validate


class Candidate(StrictModel):
    title: str
    category: Literal['eligibility','disqualification','scoring','submission','delivery','unknown']
    requirement_domain: Literal['supplier','commercial','unknown']
    handling_type: Literal['evidence','response','future_obligation','unknown']
    proof_forms: list[str]
    subject_role: str
    expected_material_types: list[str]
    conditions: list[dict[str, Any]]
    logic: Any
    source_refs: list[dict[str, Any]]
    phase: Literal['bid','delivery','unknown']
    ambiguities: list[str]


class Requirement(Candidate):
    requirement_id: str
    revision: int
    content_hash: str
    review_state: Literal['pending','confirmed','stale']


class RequirementList(StrictModel):
    items: list[Requirement]
    total: int
    extraction: dict | None = None


class ExtractionRequest(StrictModel):
    strategy: Literal["legacy", "semantic_v2"] = "legacy"
    file_ids: list[str] = Field(min_length=1)
    expected_input_revision: int = Field(ge=1)
    scope: Scope | None = None

    @field_validator('scope')
    @classmethod
    def no_null_scope(cls, value):
        if value is None:
            raise ValueError('scope不允许显式null，请省略')
        return value


class RequirementUpdate(StrictModel):
    expected_revision: int = Field(ge=1)
    candidate: dict

    @field_validator('candidate')
    @classmethod
    def valid_candidate(cls, value):
        return schema_validate('RequirementCandidate', value)


class ReviewRequest(StrictModel):
    target_kind: Literal['requirement','check']
    target_id: str = Field(min_length=1)
    target_revision: int | None = Field(ge=1)
    expected_input_revision: int = Field(ge=1)
    decision: Literal['confirm','request_changes']
    note: str


class ReviewRecord(StrictModel):
    review_id: str
    target_kind: Literal['requirement','check']
    target_id: str
    target_revision: int | None
    decision: Literal['confirm','request_changes']
    note: str
    actor_id: str
    created_at: str

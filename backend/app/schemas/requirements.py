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

class ChecklistSourceRef(StrictModel):
    block_id: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    file_id: str | None = None
    parse_job_id: str | None = None
    page_index: int | None = None
    printed_page_label: str | None = None
    source_method: str | None = None
    requirement_id: str | None = None


class ChecklistScoreCandidate(StrictModel):
    value: float
    text: str


class ChecklistScore(StrictModel):
    points: float | None = None
    text: str | None = None
    candidates: list[ChecklistScoreCandidate] = Field(default_factory=list)


class ChecklistVerificationResult(StrictModel):
    requirement_id: str
    check_state: str | None = None
    validity: str
    action_state: str
    review_state: str
    check_id: str | None = None


class ChecklistVerification(StrictModel):
    status: Literal['supported','partial','missing','contradicted','needs_review','not_verified','not_applicable']
    requirement_results: list[ChecklistVerificationResult]
    counts: dict[str, int]
    note: str


class ChecklistItem(StrictModel):
    item_key: str
    item_no: str
    stage: Literal['qualification','commercial']
    title: str
    review_content: str
    requirement_text: str
    evidence_required: list[str]
    score: ChecklistScore | None = None
    source_refs: list[ChecklistSourceRef]
    requirement_ids: list[str]
    status: Literal['needs_review','missing','not_applicable']
    questions: list[str]
    verification: ChecklistVerification | None = None


class ChecklistGroup(StrictModel):
    stage: Literal['qualification','commercial']
    title: str
    items: list[ChecklistItem]


class ChecklistExcluded(StrictModel):
    requirement_id: str
    title: str
    category: str
    reason: Literal['technical','procedural','unprojected','out_of_scope']


class ChecklistSummary(StrictModel):
    requirements_total: int
    included_requirements: int
    checklist_items: int
    missing_items: int
    source_refs: int
    technical_excluded: int
    procedural_excluded: int
    unprojected: int
    not_applicable_items: int
    verification_supported: int = 0
    verification_partial: int = 0
    verification_missing: int = 0
    verification_needs_review: int = 0
    verification_contradicted: int = 0
    verification_not_verified: int = 0


class ChecklistScope(StrictModel):
    stages: list[Literal['qualification','commercial']]
    technical_included: bool
    note: str


class ChecklistProjection(StrictModel):
    project_id: str
    profile_version: str
    scope: ChecklistScope
    status: Literal['projected','no_requirements']
    items: list[ChecklistItem]
    groups: list[ChecklistGroup]
    excluded: list[ChecklistExcluded]
    summary: ChecklistSummary

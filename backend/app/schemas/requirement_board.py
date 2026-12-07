"""Public contracts for the two-class requirement board and snapshot export."""
from typing import Literal

from pydantic import Field

from app.schemas.core import StrictModel
from app.schemas.requirements import ChecklistSourceRef, ChecklistVerification, ReviewRecord


class MaterialBoardItem(StrictModel):
    item_key: str
    item_no: str
    catalog_code: str
    stage: Literal['qualification', 'commercial']
    title: str
    standard_content: str
    project_content: str
    requirement_text: str
    evidence_required: list[str]
    source_refs: list[ChecklistSourceRef]
    requirement_ids: list[str]
    review_state: Literal['pending', 'confirmed', 'stale']
    status: Literal['matched']
    questions: list[str]
    verification: ChecklistVerification | None = None


class AttentionBoardItem(StrictModel):
    item_key: str
    item_no: str
    title: str
    content: str
    attention_kind: Literal['technical', 'procedural', 'commercial']
    category: str
    requirement_domain: str
    source_refs: list[ChecklistSourceRef]
    requirement_ids: list[str]
    review_state: Literal['pending', 'confirmed', 'stale']
    questions: list[str]


class RequirementBoardScope(StrictModel):
    material_catalog_version: str
    selection_mode: str
    note: str


class RequirementBoardSummary(StrictModel):
    requirements_total: int
    material_items: int
    material_requirements: int
    attention_items: int
    attention_requirements: int
    material_all_confirmed: int
    material_pending: int
    attention_all_confirmed: int
    attention_pending: int


class RequirementBoard(StrictModel):
    project_id: str
    profile_version: str
    catalog_version: str
    status: Literal['projected', 'no_requirements']
    scope: RequirementBoardScope
    material_items: list[MaterialBoardItem]
    attention_items: list[AttentionBoardItem]
    summary: RequirementBoardSummary


class RequirementBoardExportRequest(StrictModel):
    all_items: bool = False
    material_keys: list[str] = Field(default_factory=list)
    attention_keys: list[str] = Field(default_factory=list)


class BatchReviewRequest(StrictModel):
    requirement_ids: list[str] = Field(min_length=1, max_length=200)
    expected_input_revision: int = Field(ge=1)
    decision: Literal['confirm', 'request_changes']
    note: str = ''


class BatchReviewResponse(StrictModel):
    items: list[ReviewRecord]
    total: int

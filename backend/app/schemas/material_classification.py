"""Read-only classification of current materials by checklist item.

This is an inventory/coverage aid, not a verification decision.  A linked node
only says "this material looks relevant to that checklist item"; it never means
the item is satisfied, and a missing node can be an extraction gap rather than
proven absence.
"""
from typing import Literal
from pydantic import Field
from app.schemas.core import StrictModel

CoverageState = Literal['linked', 'missing', 'not_applicable']


class ClassifiedMaterialNode(StrictModel):
    """A current top-level material or package represented in the inventory."""

    material_id: str
    title: str
    material_type: str
    relation_kind: str
    member_count: int = Field(ge=1)
    file_count: int = Field(ge=0)
    fact_count: int = Field(ge=0)


class ChecklistItemCoverage(StrictModel):
    checklist_item_key: str
    item_no: str
    stage: Literal['qualification', 'commercial']
    title: str
    status: str
    evidence_required: list[str]
    coverage_state: CoverageState
    materials: list[ClassifiedMaterialNode]
    note: str


class MaterialBucket(StrictModel):
    """Materials that do not belong to a required checklist item."""

    bucket_key: str
    title: str
    note: str
    materials: list[ClassifiedMaterialNode]


class ClassificationSummary(StrictModel):
    items: int
    linked_items: int
    missing_items: int
    not_applicable_items: int
    current_materials: int
    represented_nodes: int
    linked_nodes: int
    other_nodes: int
    unclassified_nodes: int


class MaterialClassificationPreview(StrictModel):
    project_id: str
    schema_version: Literal['material_classification_v1'] = 'material_classification_v1'
    items: list[ChecklistItemCoverage]
    other_buckets: list[MaterialBucket]
    unclassified_material_ids: list[str]
    summary: ClassificationSummary

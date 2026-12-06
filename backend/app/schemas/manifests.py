"""Read-only evidence-manifest prototype schema.

The manifest is a *plan* that sits above current materials.  It never replaces
material/file rows and never changes verification state.  Every leaf is a
current material ID; file IDs and page facts are resolved for display only.
"""
from typing import Literal
from pydantic import Field
from app.schemas.core import StrictModel

ManifestRole = Literal[
    'contract', 'invoice', 'acceptance', 'announcement',
    'certificate', 'query', 'supporting', 'other',
]


class ManifestQuantity(StrictModel):
    """Quantity/scoring policy, not an eligibility gate by itself."""

    min: int = Field(ge=0)
    max: int = Field(ge=1)
    score_each: float | None = None
    score_max: float | None = None


class ManifestEvidence(StrictModel):
    """A logical material/document node under one requirement instance.

    ``material_ids`` may contain several page-level atomics for a multi-page
    contract.  A later version can add ``group_id``; the prototype deliberately
    sticks to current material IDs so it does not create a second grouping
    source of truth.
    """

    role: ManifestRole
    required: bool = True
    material_ids: list[str] = Field(min_length=1)
    note: str | None = None


class ManifestInstance(StrictModel):
    """One countable project/claim under a checklist item (e.g. 业绩项目一)."""

    instance_key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    materials: list[ManifestEvidence] = Field(min_length=1)


class EvidenceManifest(StrictModel):
    """Versioned JSON plan for one checklist item."""

    schema_version: Literal['evidence_manifest_v1'] = 'evidence_manifest_v1'
    checklist_item_key: str = Field(min_length=1)
    requirement_ids: list[str] = Field(default_factory=list)
    purpose: Literal['qualification', 'commercial']
    quantity: ManifestQuantity
    instances: list[ManifestInstance] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ManifestIssue(StrictModel):
    code: str
    severity: Literal['error', 'warning']
    message: str
    path: str | None = None


class ResolvedManifestMaterial(StrictModel):
    role: str
    required: bool
    material_ids: list[str]
    titles: list[str]
    material_types: list[str]
    file_ids: list[str]
    fact_count: int
    extraction_state: str


class ResolvedManifestInstance(StrictModel):
    instance_key: str
    title: str
    materials: list[ResolvedManifestMaterial]
    missing_required_roles: list[str]
    leaf_material_ids: list[str]
    # Scoring is shown separately from evidence existence.  A contract alone
    # proves the project happened; a missing acceptance only loses the full
    # per-project score, it is not a missing proof/eligibility failure.
    score_state: Literal['full', 'partial', 'none']
    score_points: float | None
    score_note: str


class ManifestSummary(StrictModel):
    instances: int
    materials: int
    files: int
    facts: int
    missing_required_roles: int
    score_points: float | None = None
    score_max: float | None = None


class EvidenceManifestPreview(StrictModel):
    project_id: str
    schema_version: str
    checklist_item_key: str
    valid: bool
    issues: list[ManifestIssue]
    manifest: EvidenceManifest
    instances: list[ResolvedManifestInstance]
    summary: ManifestSummary
    unreferenced_current_material_ids: list[str]

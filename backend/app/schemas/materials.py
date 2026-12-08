from typing import Any, Literal
from pydantic import Field
from app.schemas.core import StrictModel, Scope
from app.schemas.requirements import ExtractionRequest

MaterialType = Literal['business_license','qualification_certificate','personnel_certificate','financial_report',
    'performance_contract','product_document','bank_credit_proof','tax_payment_proof','social_security_proof',
    'credit_query','performance_acceptance','invoice','commitment','commercial_response','performance_package',
    'award_notice','id_card','unknown']


class MaterialPackage(StrictModel):
    """A package/document boundary hint for one WF02 call.

    The boundary may come from a human selection or from the upload folder
    (``group_by_folder``).  It is only a prompt hint: it never creates a group,
    and the model must still return page/asset citations and may split the
    folder into several material candidates when the contents are different.
    The reviewer confirms any final relationship through the existing group
    endpoint.
    """

    title: str = Field(min_length=1)
    relation_hint: Literal['same_document','evidence_set','duplicate_views'] = 'same_document'
    instructions: str | None = None


class MaterialExtractionRequest(ExtractionRequest):
    # Explicit package wins over folder inference.  Older clients omit the
    # field and keep the previous per-file/all-input behavior.
    package: MaterialPackage | None = None
    group_by_folder: bool = False


class FolderRetryRequest(StrictModel):
    """Retry exactly one failed folder from a finished batch.

    The client never sends file IDs here: the server resolves them from the
    parent job's failure record and checks the project input revision before
    creating a new, folder-scoped extraction job.
    """

    expected_input_revision: int = Field(ge=1)


class Material(StrictModel):
    material_id: str
    file_ids: list[str]
    extraction_job_id: str | None
    supersedes_material_id: str | None = None
    material_type: MaterialType
    title: str
    labels: list[MaterialType]
    entity_name: str | None
    person_name: str | None
    product_model: str | None
    facts: list[dict[str, Any]]
    source_block_ids: list[str]
    visual_asset_ids: list[str]
    questions: list[str]
    extraction_state: Literal['usable','partial','needs_review','failed']
    artifact_state: Literal['current','superseded']
    content_hash: str
    relation_kind: Literal['atomic','same_document','evidence_set','duplicate_views']
    group_members: list[dict[str,str]]
    canonical_member_id: str | None
    provenance: dict[str,Any]


class MaterialList(StrictModel):
    items: list[Material]
    total: int


class ClassificationRequest(StrictModel):
    expected_input_revision: int = Field(ge=1)
    material_type: MaterialType
    labels: list[MaterialType]
    reason: str = Field(min_length=1)


class Correction(StrictModel):
    fact_id: str = Field(min_length=1)
    source_block_id: str = Field(min_length=1)
    transcription_text: str = Field(min_length=1)
    normalized_value: Any
    unit: str | None


class CorrectionRequest(StrictModel):
    expected_input_revision: int = Field(ge=1)
    reason: str = Field(min_length=1)
    corrections: list[Correction] = Field(min_length=1)


class FieldConfirmation(StrictModel):
    fact_id: str = Field(min_length=1)
    source_block_id: str = Field(min_length=1)
    transcription_text: str | None = None
    normalized_value: Any = None


class ConfirmationRequest(StrictModel):
    """Human visual confirmation of selected fields.

    This is deliberately separate from corrections: confirmation does not
    rewrite a value unless transcription_text is supplied.  It appends a new
    human-verified source block and a new material artifact so the AI origin
    remains visible and old WF03 bindings cannot silently survive.
    """

    expected_input_revision: int = Field(ge=1)
    reason: str = Field(min_length=1)
    confirmations: list[FieldConfirmation] = Field(min_length=1)
    accept_questions: bool = False


class GroupRequest(StrictModel):
    expected_input_revision: int = Field(ge=1)
    title: str = Field(min_length=1)
    material_type: MaterialType
    member_material_ids: list[str] = Field(min_length=2)
    relation_kind: Literal['same_document','evidence_set','duplicate_views']
    canonical_member_id: str | None = None
    member_roles: dict[str, str] | None = None
    supersedes_material_id: str | None = None
    reason: str = Field(min_length=1)

from fastapi import APIRouter
from app.schemas.manifests import EvidenceManifestPreview
from app.schemas.material_classification import MaterialClassificationPreview
from app.services.evidence_manifest import EvidenceManifestService
from app.services.material_classification import MaterialClassificationService


def router(database, settings):
    api = APIRouter()
    manifest_service = EvidenceManifestService(database, settings)
    classification_service = MaterialClassificationService(database, settings)

    @api.get('/projects/{project_id}/evidence-manifest/c02',
             response_model=EvidenceManifestPreview,
             operation_id='preview_c02_evidence_manifest')
    def preview_c02_manifest(project_id: str):
        """Read-only prototype: current materials -> c02 manifest preview.

        It creates no manifest row, does not invalidate input and does not run
        WF03.  This is an API/JSON prototype for hierarchy and counts, not the
        final per-requirement manifest contract.
        """
        return manifest_service.validate(project_id, manifest_service.build_c02(project_id))

    @api.get('/projects/{project_id}/material-classification',
             response_model=MaterialClassificationPreview,
             operation_id='preview_material_classification')
    def preview_material_classification(project_id: str):
        """Read-only: group current materials by checklist item, including gaps.

        Linked materials are candidates, not a verification pass; missing
        entries may be extraction gaps rather than confirmed absence.
        """
        return classification_service.build(project_id)

    return api

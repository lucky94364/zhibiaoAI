from fastapi import APIRouter
from app.schemas.manifests import EvidenceManifestPreview
from app.services.evidence_manifest import EvidenceManifestService


def router(database, settings):
    api = APIRouter()
    service = EvidenceManifestService(database, settings)

    @api.get('/projects/{project_id}/evidence-manifest/c02',
             response_model=EvidenceManifestPreview,
             operation_id='preview_c02_evidence_manifest')
    def preview_c02_manifest(project_id: str):
        """Read-only prototype: current materials -> c02 manifest preview.

        It creates no manifest row, does not invalidate input and does not run
        WF03.  This is an API/JSON prototype for hierarchy and counts, not the
        final per-requirement manifest contract.
        """
        return service.validate(project_id, service.build_c02(project_id))

    return api

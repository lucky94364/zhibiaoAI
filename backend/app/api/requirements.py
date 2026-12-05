from fastapi import APIRouter
from app.api.core import Key, Actor
from app.schemas.core import JobAccepted
from app.schemas.requirements import ExtractionRequest, RequirementUpdate, Requirement, RequirementList, ReviewRequest, ReviewRecord, ChecklistProjection
from app.services.requirements import RequirementService
from app.services.checklist import ChecklistService


def router(database, settings):
    api = APIRouter()
    service = RequirementService(database, settings)

    @api.post('/projects/{project_id}/requirement-extractions', response_model=JobAccepted, status_code=202, operation_id='extract_requirements')
    def extract_requirements(project_id: str, body: ExtractionRequest, key: Key, actor: Actor = settings.demo_actor_id):
        return service.request(project_id,body,key,actor)

    @api.get('/projects/{project_id}/requirements', response_model=RequirementList, operation_id='list_requirements')
    def list_requirements(project_id: str, include_history: bool = False):
        return service.list(project_id,include_history)

    @api.get('/projects/{project_id}/checklist', response_model=ChecklistProjection, operation_id='project_checklist')
    def project_checklist(project_id: str):
        # Read-only projection over the current published requirements.  It
        # creates no checklist table/version and cannot mutate requirement or
        # verification state.  Technical review is excluded by the agreed scope.
        return ChecklistService(database,settings).project(project_id)

    @api.put('/requirements/{requirement_id}', response_model=Requirement, operation_id='revise_requirement')
    def revise_requirement(requirement_id: str, body: RequirementUpdate, key: Key, actor: Actor = settings.demo_actor_id):
        return service.revise(requirement_id,body,key,actor)

    @api.post('/projects/{project_id}/reviews', response_model=ReviewRecord, operation_id='review_target')
    def review_target(project_id: str, body: ReviewRequest, key: Key, actor: Actor = settings.demo_actor_id):
        if body.target_kind=='check':
            from app.services.verifications import VerificationService
            return VerificationService(database,settings).review(project_id,body,key,actor)
        return service.review(project_id,body,key,actor)

    return api

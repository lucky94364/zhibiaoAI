from fastapi import APIRouter
from app.api.core import Key, Actor
from app.schemas.core import JobAccepted
from app.schemas.verifications import VerifyRequest, CheckMatrix
from app.services.verifications import VerificationService


def router(database,settings):
    api=APIRouter();service=VerificationService(database,settings)

    @api.post('/projects/{project_id}/verifications',response_model=JobAccepted,status_code=202,operation_id='start_verification')
    def start_verification(project_id:str,body:VerifyRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.request(project_id,body,key,actor)

    @api.get('/projects/{project_id}/checks',response_model=CheckMatrix,operation_id='get_check_matrix')
    def get_check_matrix(project_id:str):return service.matrix(project_id)

    return api

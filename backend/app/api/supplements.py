from fastapi import APIRouter
from app.api.core import Key,Actor
from app.schemas.supplements import SupplementRequest
from app.services.supplements import SupplementService


def router(database,settings):
    api=APIRouter();service=SupplementService(database,settings)

    @api.post('/projects/{project_id}/supplements',status_code=202,operation_id='start_supplement')
    def start_supplement(project_id:str,body:SupplementRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.request(project_id,body,key,actor)

    @api.get('/supplements/{operation_id}',operation_id='get_supplement')
    def get_supplement(operation_id:str):return service.get(operation_id)

    return api

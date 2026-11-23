from fastapi import APIRouter
from app.api.core import Key, Actor
from app.schemas.core import JobAccepted
from app.schemas.requirements import ExtractionRequest
from app.schemas.materials import Material, MaterialList, ClassificationRequest, CorrectionRequest, GroupRequest
from app.services.materials import MaterialService


def router(database,settings):
    api=APIRouter();service=MaterialService(database,settings)

    @api.post('/projects/{project_id}/material-extractions',response_model=JobAccepted,status_code=202,operation_id='extract_materials')
    def extract_materials(project_id:str,body:ExtractionRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.request(project_id,body,key,actor)

    @api.get('/projects/{project_id}/materials',response_model=MaterialList,operation_id='list_materials')
    def list_materials(project_id:str,include_history:bool=False):
        return service.list(project_id,include_history)

    @api.post('/materials/{material_id}/classification',response_model=Material,operation_id='classify_material')
    def classify_material(material_id:str,body:ClassificationRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.amend(material_id,body,key,actor,'classification')

    @api.post('/materials/{material_id}/corrections',response_model=Material,operation_id='correct_material')
    def correct_material(material_id:str,body:CorrectionRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.amend(material_id,body,key,actor,'correction')

    @api.post('/projects/{project_id}/material-groups',response_model=Material,operation_id='group_materials')
    def group_materials(project_id:str,body:GroupRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.group(project_id,body,key,actor)

    return api

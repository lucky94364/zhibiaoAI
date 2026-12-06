from fastapi import APIRouter
from app.api.core import Key, Actor
from app.schemas.core import JobAccepted
from app.schemas.materials import Material, MaterialList, MaterialExtractionRequest, ClassificationRequest, CorrectionRequest, ConfirmationRequest, GroupRequest
from app.services.materials import MaterialService
from app.services.material_profile import build_page_profile
from app.services.projects import get_project


def router(database,settings):
    api=APIRouter();service=MaterialService(database,settings)

    @api.post('/projects/{project_id}/material-extractions',response_model=JobAccepted,status_code=202,operation_id='extract_materials')
    def extract_materials(project_id:str,body:MaterialExtractionRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.request(project_id,body,key,actor)

    @api.get('/projects/{project_id}/material-profile',operation_id='material_page_profile')
    def material_page_profile(project_id:str,file_ids:str|None=None):
        """Read-only page/continuity/watermark hints; never creates or changes evidence."""
        with database.engine.connect() as connection:
            get_project(connection,project_id)
        return build_page_profile(database,settings,project_id,[x for x in (file_ids or '').split(',') if x] or None)

    @api.get('/projects/{project_id}/materials',response_model=MaterialList,operation_id='list_materials')
    def list_materials(project_id:str,include_history:bool=False):
        return service.list(project_id,include_history)

    @api.post('/materials/{material_id}/classification',response_model=Material,operation_id='classify_material')
    def classify_material(material_id:str,body:ClassificationRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.amend(material_id,body,key,actor,'classification')

    @api.post('/materials/{material_id}/corrections',response_model=Material,operation_id='correct_material')
    def correct_material(material_id:str,body:CorrectionRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.amend(material_id,body,key,actor,'correction')

    @api.post('/materials/{material_id}/confirmations',response_model=Material,operation_id='confirm_material_fields')
    def confirm_material_fields(material_id:str,body:ConfirmationRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.amend(material_id,body,key,actor,'confirmation')

    @api.post('/projects/{project_id}/material-groups',response_model=Material,operation_id='group_materials')
    def group_materials(project_id:str,body:GroupRequest,key:Key,actor:Actor=settings.demo_actor_id):
        return service.group(project_id,body,key,actor)

    return api

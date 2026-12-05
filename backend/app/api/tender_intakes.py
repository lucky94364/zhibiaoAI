from typing import Annotated
from fastapi import APIRouter, UploadFile, File
from pydantic import BaseModel, Field

class ResumeRequest(BaseModel):
    expected_input_revision: int | None = Field(default=None, ge=1)
from app.api.core import Key, Actor
from app.services.tender_intakes import TenderIntakeService


def router(database,settings):
    api=APIRouter();service=TenderIntakeService(database,settings)

    @api.post('/tender-intakes',status_code=202,operation_id='start_tender_intake')
    def start(key:Key,file:Annotated[UploadFile,File()],layout_file:Annotated[UploadFile|None,File()]=None,actor:Actor=settings.demo_actor_id):
        return service.start(file,key,actor,layout_file)

    @api.get('/projects/{project_id}/tender-intake',operation_id='get_tender_intake')
    def get(project_id:str):
        return service.get(project_id)

    @api.post('/projects/{project_id}/tender-intake/resume',status_code=202,operation_id='resume_tender_intake')
    def resume(project_id:str,key:Key,body:ResumeRequest=ResumeRequest(),actor:Actor=settings.demo_actor_id):
        return service.resume(project_id,key,actor,body.expected_input_revision)
    return api

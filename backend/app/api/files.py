from typing import Annotated, Literal
from fastapi import APIRouter, File, Form, UploadFile, Path
from fastapi.responses import FileResponse
from app.api.core import Key, Actor
from app.schemas.files import FileRecord, FileDetail, FileRecordList
from app.services.files import FileService, file_view
from app.services.common import DomainError


def router(database, settings):
    api = APIRouter()
    service = FileService(database, settings)

    @api.post('/projects/{project_id}/files', status_code=201, response_model=FileRecord, operation_id='upload_file')
    def upload_file(project_id: str, key: Key, file: Annotated[UploadFile, File()], source_kind: Annotated[Literal['tender', 'material'], Form()], relative_path: Annotated[str, Form()] = '', actor: Actor = settings.demo_actor_id):
        return service.upload(project_id, file, source_kind, relative_path, key, actor)

    @api.get('/projects/{project_id}/files', response_model=FileRecordList, operation_id='list_files')
    def list_files(project_id: str):
        return service.list(project_id)

    @api.get('/files/{file_id}', response_model=FileDetail, operation_id='get_file')
    def get_file(file_id: str):
        row = service.get_row(file_id)
        return {'file': file_view(row), 'blocks': [], 'issues': [row['error_json']['message']] if row['error_json'] else ['尚未解析，来源与预览未就绪']}

    @api.get('/files/{file_id}/content', operation_id='download_file')
    def download_file(file_id: str):
        row = service.get_row(file_id)
        path = service.storage.download(row['storage_key'], row['sha256'])
        return FileResponse(path, filename=row['original_name'], media_type='application/octet-stream', headers={'X-Content-Type-Options': 'nosniff'})

    @api.get('/files/{file_id}/pages/{page_index}', operation_id='get_page_image')
    def get_page_image(file_id: str, page_index: Annotated[int, Path(ge=1)]):
        service.get_row(file_id)
        raise DomainError('INPUT_NOT_READY', '尚未解析，页面预览未就绪', 409)

    return api

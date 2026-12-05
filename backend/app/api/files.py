from typing import Annotated, Literal
from fastapi import APIRouter, File, Form, UploadFile, Path, Query
from fastapi.responses import FileResponse
from app.api.core import Key, Actor
from app.schemas.files import FileRecord, FileDetail, FileRecordList, ParseRequest
from app.schemas.core import JobAccepted
from app.services.parsing import ParseService
from app.services.files import FileService, file_view
from app.services.common import DomainError


def router(database, settings):
    api = APIRouter()
    service = FileService(database, settings)
    parser = ParseService(database, settings)

    @api.post('/projects/{project_id}/files', status_code=201, response_model=FileRecord, operation_id='upload_file')
    def upload_file(project_id: str, key: Key, file: Annotated[UploadFile, File()], source_kind: Annotated[Literal['tender', 'material'], Form()], relative_path: Annotated[str, Form()] = '', layout_file: Annotated[UploadFile | None, File()] = None, actor: Actor = settings.demo_actor_id):
        return service.upload(project_id, file, source_kind, relative_path, key, actor, layout_file)

    @api.get('/projects/{project_id}/files', response_model=FileRecordList, operation_id='list_files')
    def list_files(project_id: str):
        return service.list(project_id)

    @api.get('/files/{file_id}', response_model=FileDetail, operation_id='get_file')
    def get_file(file_id: str, parse_job_id: str | None = None):
        return parser.detail(file_id, parse_job_id)

    @api.post('/files/{file_id}/parse', status_code=202, response_model=JobAccepted, operation_id='parse_file')
    def parse_file(file_id: str, body: ParseRequest, key: Key, actor: Actor = settings.demo_actor_id):
        return parser.request(file_id, body.model_dump(), key, actor)

    @api.get('/files/{file_id}/content', operation_id='download_file')
    def download_file(file_id: str):
        row = service.get_row(file_id)
        path = service.storage.download(row['storage_key'], row['sha256'])
        return FileResponse(path, filename=row['original_name'], media_type='application/octet-stream', headers={'X-Content-Type-Options': 'nosniff'})

    @api.get('/files/{file_id}/markdown', operation_id='get_file_markdown')
    def get_file_markdown(file_id: str, page: Annotated[int | None, Query(ge=1)] = None, parse_job_id: str | None = None):
        path = parser.markdown(file_id, page, parse_job_id)
        suffix = f'-page-{page}' if page else ''
        return FileResponse(path, filename=file_id + suffix + '.md', media_type='text/markdown; charset=utf-8', content_disposition_type='inline', headers={'X-Content-Type-Options': 'nosniff'})

    @api.get('/files/{file_id}/layout-pdf', operation_id='get_file_layout_pdf')
    def get_file_layout_pdf(file_id: str, parse_job_id: str | None = None):
        path = parser.layout_pdf(file_id, parse_job_id)
        return FileResponse(path, filename=file_id + '-layout.pdf', media_type='application/pdf', content_disposition_type='inline', headers={'X-Content-Type-Options': 'nosniff'})

    @api.get('/files/{file_id}/pages/{page_index}', operation_id='get_page_image')
    def get_page_image(file_id: str, page_index: Annotated[int, Path(ge=1)], parse_job_id: str | None = None):
        return FileResponse(parser.page(file_id, page_index, parse_job_id), media_type='image/png')

    return api

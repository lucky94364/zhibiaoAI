from typing import Literal
from app.schemas.core import StrictModel

class FileRecord(StrictModel):
    file_id: str
    project_id: str
    logical_file_id: str
    version_no: int
    replaces_file_id: str | None
    source_kind: Literal['tender', 'material']
    original_name: str
    relative_path: str
    sha256: str
    active_state: Literal['pending', 'active', 'superseded', 'disabled']
    parse_state: Literal['pending', 'processing', 'succeeded', 'partial', 'failed']
    current_parse_job_id: str | None = None
    latest_material_job_id: str | None = None
    supplement_operation_id: str | None = None
    page_count: int | None
    error: dict | None
    layout_available: bool = False
    layout_original_name: str | None = None
    layout_sha256: str | None = None

class FileDetail(StrictModel):
    file: FileRecord
    blocks: list[dict]
    issues: list[str]
    visual_assets: list[dict] = []
    page_manifest: list[dict] = []
    artifacts: dict = {}

class FileRecordList(StrictModel):
    items: list[FileRecord]
    total: int

class ParseRequest(StrictModel):
    force: bool = False

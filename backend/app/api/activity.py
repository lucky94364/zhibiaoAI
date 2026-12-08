"""Read-only S10 recovery index; no task input, frozen text or model output.

The browser may forget every local state and reconstruct recent root/child tasks
and supplement operations from this project-scoped persisted index. Existing
job/operation detail endpoints remain authoritative for progress and results.
"""
from fastapi import APIRouter
from sqlalchemy import select, or_
from app.models import jobs, supplement_operations, source_blocks, files
from app.services.projects import get_project
from app.services.supplements import SupplementService
from app.services.common import DomainError
from app.services.files import file_view
from app.services.parsing import block_view


def _failed_folder_summary(output):
    """Expose only the selectors a retry card needs, never raw model output."""
    failed = (output or {}).get('failed_folders') or []
    return [{'folder': item.get('folder'), 'label': item.get('label'),
             'file_count': item.get('file_count'), 'code': item.get('code'),
             'message': item.get('message')} for item in failed if isinstance(item, dict)]


def router(database, settings):
    api = APIRouter()

    @api.get('/projects/{project_id}/activity', operation_id='get_project_activity')
    def get_activity(project_id: str):
        """Return latest 200 tasks plus all in-flight tasks, and 200 operations.

        Never enqueue or retry on read. Excludes snapshots/request bodies and
        raw model output so page polling cannot expose credentials or large text.
        """
        with database.engine.connect() as c:
            get_project(c, project_id)
            recent = select(jobs.c.id).where(jobs.c.project_id == project_id).order_by(jobs.c.created_at.desc(), jobs.c.id.desc()).limit(200)
            rows = c.execute(select(jobs).where(jobs.c.project_id == project_id, or_(jobs.c.id.in_(recent), jobs.c.state.in_(['queued', 'running']))).order_by(jobs.c.created_at.desc(), jobs.c.id.desc())).mappings().all()
            summaries = [{k: r[k] for k in ('project_id', 'kind', 'state', 'attempt', 'parent_job_id', 'created_at')} | {'job_id': r['id'], 'progress': r['progress_json'], 'error': r['error_json'], 'failed_folders': _failed_folder_summary(r['output_json']), 'owner_operation_id': (r['input_json'].get('stage') or r['input_json'].get('supplement_parent') or {}).get('operation_id') or (r['input_json'].get('operation_id') if r['kind']=='supplement' else None)} for r in rows]
            recent_operations = select(supplement_operations.c.id).where(supplement_operations.c.project_id == project_id).order_by(supplement_operations.c.details_json['created_at'].as_string().desc(), supplement_operations.c.id.desc()).limit(200)
            ids = c.execute(select(supplement_operations.c.id).where(supplement_operations.c.project_id == project_id, or_(supplement_operations.c.id.in_(recent_operations), supplement_operations.c.state.in_(['pending', 'processing', 'committed', 'rechecking']))).order_by(supplement_operations.c.details_json['created_at'].as_string().desc(), supplement_operations.c.id.desc())).scalars().all()
        service = SupplementService(database, settings)
        return {'jobs': summaries, 'operations': [service.get(oid) for oid in ids], 'history_limit': 200}

    @api.get('/projects/{project_id}/sources/{block_id}', operation_id='get_project_source')
    def get_source(project_id: str, block_id: str):
        """Resolve an immutable block to its real historical file/parse/page.

        Never substitute a current parse for an old citation. Missing coordinates
        remain missing; clients must show the page and quote without fake boxes.
        """
        with database.engine.connect() as c:
            get_project(c, project_id)
            block = c.execute(select(source_blocks).where(source_blocks.c.id == block_id, source_blocks.c.project_id == project_id)).mappings().first()
            if not block: raise DomainError('RESOURCE_NOT_FOUND', '原文块不存在或不属于本项目', 404)
            file = c.execute(select(files).where(files.c.id == block['file_id'], files.c.project_id == project_id)).mappings().one()
            return {'file': file_view(file), 'block': block_view(block)}

    return api

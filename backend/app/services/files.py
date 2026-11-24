import re
from pathlib import PurePosixPath
from sqlalchemy import insert, select
from app.models import files
from app.services.projects import get_project
from app.services.idempotency import perform_once
from app.services.common import DomainError, digest, new_id
from app.storage.local import LocalStorage


def safe_path(value, filename=False):
    if not value or len(value) > 1024 or any(ord(c) < 32 for c in value) or '\\' in value or ':' in value or '%' in value or value.startswith('/'):
        raise DomainError('FILE_PATH_INVALID', '文件名或相对目录不安全', 422)
    if any(part in ('', '.', '..') for part in value.split('/')) or (filename and '/' in value):
        raise DomainError('FILE_PATH_INVALID', '文件名或相对目录不安全', 422)
    return str(PurePosixPath(value))


def file_view(row):
    fields = ('project_id', 'logical_file_id', 'version_no', 'replaces_file_id', 'source_kind', 'original_name', 'relative_path', 'sha256', 'active_state', 'parse_state')
    return {**{key: row[key] for key in fields}, 'file_id': row['id'], 'page_count': row.get('page_count'), 'error': row['error_json'], 'current_parse_job_id': row.get('current_parse_job_id'), 'latest_material_job_id': row.get('latest_material_job_id'), 'supplement_operation_id': row.get('supplement_operation_id')}


class FileService:
    def __init__(self, database, settings):
        self.db = database
        self.storage = LocalStorage(settings.storage_dir)
        self.limit = settings.max_upload_mb * 1024 * 1024

    def get_row(self, file_id):
        with self.db.engine.connect() as connection:
            row = connection.execute(select(files).where(files.c.id == file_id)).mappings().first()
            if row is None:
                raise DomainError('RESOURCE_NOT_FOUND', '文件不存在', 404)
            return dict(row)

    def list(self, project_id):
        with self.db.engine.connect() as connection:
            get_project(connection, project_id)
            items = [file_view(row) for row in connection.execute(select(files).where(files.c.project_id == project_id).order_by(files.c.id)).mappings()]
            return {'items': items, 'total': len(items)}

    def upload(self, project_id, upload, source_kind, relative_path, key, actor):
        name = safe_path(upload.filename or '', filename=True)
        relative_path = safe_path(relative_path) if relative_path else ''
        with self.db.engine.connect() as connection:
            get_project(connection, project_id)
        staged = None
        try:
            staged, sha = self.storage.stage(upload.file, self.limit)
            suffix = PurePosixPath(name).suffix.lower()
            # Deep format validation belongs to S04; extension admission isn't parsing success.
            error = None if suffix in ('.pdf', '.png', '.jpg', '.jpeg', '.doc', '.docx') else {'code': 'FILE_UNSUPPORTED', 'message': '不支持的格式；原件保留供追溯'}
            payload = {'name': name, 'relative_path': relative_path, 'source_kind': source_kind, 'sha256': sha, 'actor': actor}
            object_key = 'objects/' + digest({'project_id': project_id, 'request_key': key, 'payload': payload})
            with self.db.transaction() as connection:
                def register(conn):
                    self.storage.publish(staged, object_key, sha)
                    row = dict(id=new_id('DOC'), project_id=project_id, logical_file_id=new_id('LFILE'), version_no=1,
                        replaces_file_id=None, source_kind=source_kind, original_name=name, relative_path=relative_path,
                        sha256=sha, storage_key=object_key, active_state='pending', parse_state='failed' if error else 'pending',
                        current_parse_job_id=None, error_json=error)
                    conn.execute(insert(files).values(**row))
                    return file_view(row)
                result = perform_once(connection, project_id, 'upload', key, payload, register)
            if result['error']:
                raise DomainError(result['error']['code'], result['error']['message'], 422, {'file_id': result['file_id']})
            return result
        except OSError:
            raise DomainError('STORAGE_UNAVAILABLE', '原件保存失败，请用原幂等键重试', 503)
        finally:
            if staged:
                staged.unlink(missing_ok=True)

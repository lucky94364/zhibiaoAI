from datetime import datetime, timedelta, timezone
from sqlalchemy import select, insert, update, or_
from app.models import jobs, snapshots, files, projects, supplement_operations, materials
from app.schemas.core import JobKind
from pydantic import TypeAdapter
from app.services.projects import get_project
from app.services.common import DomainError, digest, now, new_id, require_replay


def job_view(row):
    return dict(job_id=row['id'], project_id=row['project_id'], kind=row['kind'], state=row['state'],
                snapshot_id=row['snapshot_id'], progress=row['progress_json'], output=row['output_json'],
                error=row['error_json'], attempt=row['attempt'], parent_job_id=row['parent_job_id'])


def find_job(connection, job_id):
    row = connection.execute(select(jobs).where(jobs.c.id == job_id)).mappings().first()
    if row is None:
        raise DomainError('RESOURCE_NOT_FOUND', '任务不存在', 404)
    return row


class JobStore:
    def __init__(self, database):
        self.db = database

    def enqueue(self, project_id, kind, payload, request_key, snapshot_id=None):
        TypeAdapter(JobKind).validate_python(kind)
        with self.db.transaction() as connection:
            get_project(connection, project_id, lock=True)
            return self._enqueue(connection, project_id, kind, payload, request_key, snapshot_id)

    def _enqueue(self, connection, project_id, kind, payload, key, snapshot_id=None, parent=None, attempt=1, actor=None):
        request_hash = digest({'kind': kind, 'input': payload, 'snapshot_id': snapshot_id, 'parent': parent, 'actor': actor})
        previous = connection.execute(select(jobs).where(jobs.c.project_id == project_id, jobs.c.request_key == key)).mappings().first()
        if previous:
            # Always return the original acceptance, even after the job has finished.
            return require_replay({'hash': previous['request_hash'], 'response': {'job_id': previous['id'], 'state': 'queued', 'snapshot_id': previous['snapshot_id']}}, request_hash)
        if snapshot_id:
            snapshot = connection.execute(select(snapshots).where(snapshots.c.id == snapshot_id, snapshots.c.project_id == project_id)).first()
            if snapshot is None:
                raise DomainError('RESOURCE_NOT_FOUND', '当前项目的快照不存在', 404)
        job_id = new_id('JOB')
        connection.execute(insert(jobs).values(id=job_id, project_id=project_id, kind=kind, snapshot_id=snapshot_id,
            request_key=key, request_hash=request_hash, state='queued', progress_json={}, input_json=payload,
            output_json=None, attempt=attempt, parent_job_id=parent, heartbeat_at=None, error_json=None,
            provider_run_ids_json=[], created_at=now(), started_at=None, ended_at=None, claim_token=None))
        return {'job_id': job_id, 'state': 'queued', 'snapshot_id': snapshot_id}

    def get(self, job_id):
        with self.db.engine.connect() as connection:
            return job_view(find_job(connection, job_id))

    def retry(self, job_id, key, actor):
        with self.db.transaction() as connection:
            parent = find_job(connection, job_id)
            get_project(connection, parent['project_id'], lock=True)
            if parent['kind']!='supplement' and (parent['input_json'].get('stage') or parent['input_json'].get('supplement_parent')):raise DomainError('INPUT_NOT_READY','补材子任务只能随所属补材操作重试，不能独立发布')
            if parent['state'] not in ('failed', 'interrupted'):
                raise DomainError('INPUT_NOT_READY', '仅失败或中断任务可以重试')
            if parent['kind']=='extract_materials' and (parent['output_json'] or {}).get('failed_folders'):
                # Replaying the whole batch would reuse the already-committed
                # publication key or overwrite successful siblings.  The UI
                # must retry one folder at a time through the dedicated route.
                raise DomainError('INPUT_NOT_READY', '该任务有失败文件夹，请按文件夹单独重试')
            request_key = 'retry:' + key
            previous = connection.execute(select(jobs).where(jobs.c.project_id == parent['project_id'], jobs.c.request_key == request_key)).mappings().first()
            child = connection.execute(select(jobs.c.id).where(jobs.c.parent_job_id == job_id,jobs.c.kind==parent['kind'])).first()
            if child and previous is None:
                raise DomainError('VERSION_CONFLICT', '该任务已有重试，请查询重试任务')
            # Preserve input/checkpoints; handlers must perform side effects with their own guarded transaction.
            payload = dict(parent['input_json'])
            if parent['kind'] == 'extract_materials':
                # A first extraction that failed before publishing is a retryable
                # attempt, not a committed effect. Reusing its publication key
                # would replay the stored failure (including a corrected model/
                # coverage run); use a fresh key only when the project has no
                # current material to protect. A failed re-extract over an
                # existing current set keeps the original key and replays, so it
                # cannot append duplicate staged history.
                current_exists = connection.execute(select(materials.c.id).where(materials.c.project_id==parent['project_id'],materials.c.artifact_state=='current').limit(1)).first()
                if previous is None and not current_exists and not (parent['output_json'] or {}).get('published_current'):
                    payload['publication_key'] = new_id('MEX')
            accepted = self._enqueue(connection, parent['project_id'], parent['kind'], payload, request_key,
                                 parent['snapshot_id'], parent=job_id, attempt=parent['attempt'] + 1, actor=actor)
            if parent['kind']=='supplement' and previous is None:
                op=connection.execute(select(supplement_operations).where(supplement_operations.c.id==parent['input_json']['operation_id'])).mappings().one()
                changed=connection.execute(update(supplement_operations).where(supplement_operations.c.id==op['id'],supplement_operations.c.job_id==job_id).values(job_id=accepted['job_id'],state='recheck_failed' if op['details_json'].get('committed_revision') is not None else 'pending',error_json=None))
                if changed.rowcount!=1:raise DomainError('VERSION_CONFLICT','补材操作已有较新任务')
            if parent['kind'] == 'parse' and previous is None and 'file_id' in payload and 'sha256' in payload:
                changed = connection.execute(update(files).where(files.c.id == payload['file_id'], files.c.project_id == parent['project_id'], files.c.current_parse_job_id == job_id).values(current_parse_job_id=accepted['job_id'], parse_state='processing'))
                if changed.rowcount != 1:
                    raise DomainError('VERSION_CONFLICT', '文件已有较新解析任务，禁止旧任务重试覆盖')
            if parent['kind'] == 'extract_requirements' and previous is None:
                changed = connection.execute(update(projects).where(projects.c.id==parent['project_id'],projects.c.latest_requirement_job_id==job_id).values(latest_requirement_job_id=accepted['job_id']))
                if changed.rowcount != 1:
                    raise DomainError('VERSION_CONFLICT','已有较新要求提取任务，禁止旧任务重试覆盖')
            if parent['kind']=='verify' and previous is None:
                changed=connection.execute(update(projects).where(projects.c.id==parent['project_id'],projects.c.latest_verification_job_id==job_id).values(latest_verification_job_id=accepted['job_id']))
                if changed.rowcount!=1:raise DomainError('VERSION_CONFLICT','已有较新核验任务，禁止旧任务重试覆盖')
            if parent['kind'] == 'extract_materials' and previous is None:
                for fid in payload['snapshot']['pins']:
                    changed = connection.execute(update(files).where(files.c.id==fid,files.c.project_id==parent['project_id'],files.c.latest_material_job_id==job_id).values(latest_material_job_id=accepted['job_id']))
                    if changed.rowcount != 1:
                        raise DomainError('VERSION_CONFLICT','材料已有较新提取请求，禁止旧任务重试覆盖')
            return accepted

    def claim(self):
        with self.db.transaction() as connection:
            # S02 supports one serial worker. CAS below also fences competing claimers.
            if connection.execute(select(jobs.c.id).where(jobs.c.state == 'running').limit(1)).first():
                return None
            row = connection.execute(select(jobs).where(jobs.c.state == 'queued').order_by(jobs.c.created_at, jobs.c.id).limit(1)).mappings().first()
            if row is None:
                return None
            token = new_id('CLAIM')
            changes = dict(state='running', started_at=now(), heartbeat_at=now(), claim_token=token)
            result = connection.execute(update(jobs).where(jobs.c.id == row['id'], jobs.c.state == 'queued').values(**changes))
            return {**row, **changes} if result.rowcount == 1 else None

    def progress(self, job_id, token, progress=None):
        with self.db.transaction() as connection:
            values = {'heartbeat_at': now()}
            if progress is not None:
                values['progress_json'] = progress
            result = connection.execute(update(jobs).where(jobs.c.id == job_id, jobs.c.state == 'running', jobs.c.claim_token == token).values(**values))
            if result.rowcount != 1:
                raise DomainError('VERSION_CONFLICT', '任务领取权已失效')

    def finish(self, job_id, token, output=None, error=None, interrupted=False):
        with self.db.transaction() as connection:
            result = connection.execute(update(jobs).where(jobs.c.id == job_id, jobs.c.state == 'running', jobs.c.claim_token == token).values(
                state='interrupted' if interrupted else ('failed' if error else 'succeeded'),
                output_json=jobs.c.output_json if output is None and (error or interrupted) else output,
                error_json=error, ended_at=now(), heartbeat_at=now(), claim_token=None))
            if result.rowcount != 1:
                raise DomainError('VERSION_CONFLICT', '任务领取权已失效，禁止旧任务提交')
            if error or interrupted:
                job = find_job(connection, job_id)
                if job['kind']=='supplement':
                    op=connection.execute(select(supplement_operations).where(supplement_operations.c.id==job['input_json']['operation_id'],supplement_operations.c.job_id==job_id)).mappings().first()
                    if op and op['state']!='completed':connection.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state='recheck_failed' if op['details_json'].get('committed_revision') is not None else 'failed',error_json=error or {'code':'WORKER_INTERRUPTED','message':'补材任务中断，可明确重试'}))
                if job['kind'] == 'parse' and 'file_id' in job['input_json']:
                    connection.execute(update(files).where(files.c.id == job['input_json']['file_id'], files.c.project_id == job['project_id'], files.c.current_parse_job_id == job_id, files.c.parse_state == 'processing').values(parse_state='failed', error_json=error or {'code': 'WORKER_INTERRUPTED', 'message': '解析任务中断'}))

    def recover(self, stale_seconds=300):
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=stale_seconds)).isoformat(timespec='microseconds')
        with self.db.transaction() as connection:
            expired = list(connection.execute(select(jobs).where(jobs.c.state == 'running', or_(jobs.c.heartbeat_at < cutoff, jobs.c.heartbeat_at.is_(None)))).mappings())
            for root in expired:
                if root['kind']=='supplement':
                    op=connection.execute(select(supplement_operations).where(supplement_operations.c.id==root['input_json']['operation_id'],supplement_operations.c.job_id==root['id'])).mappings().first()
                    if op and op['state']!='completed':connection.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state='recheck_failed' if op['details_json'].get('committed_revision') is not None else 'failed',error_json={'code':'WORKER_INTERRUPTED','message':'补材心跳过期，可重试，不重复切换'}))
            result = connection.execute(update(jobs).where(jobs.c.state == 'running', or_(jobs.c.heartbeat_at < cutoff, jobs.c.heartbeat_at.is_(None))).values(
                state='interrupted', ended_at=now(), claim_token=None,
                error_json={'code': 'WORKER_INTERRUPTED', 'message': '任务心跳过期；需明确重试，未自动重复副作用'}))
            for job in expired:
                if job['kind'] == 'parse' and 'file_id' in job['input_json']:
                    connection.execute(update(files).where(files.c.id == job['input_json']['file_id'], files.c.project_id == job['project_id'], files.c.current_parse_job_id == job['id'], files.c.parse_state == 'processing').values(parse_state='failed', error_json={'code': 'WORKER_INTERRUPTED', 'message': '解析心跳过期，需明确重试'}))
            return result.rowcount

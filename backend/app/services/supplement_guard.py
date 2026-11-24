"""Shared child fencing; staged work can never publish after its owner expires."""
from sqlalchemy import select
from app.models import supplement_operations, projects, jobs, files
from app.services.common import DomainError


def assert_stage(c,job,file_ids):
    stage=job['input_json'].get('stage')
    if not stage:return
    op=c.execute(select(supplement_operations).where(supplement_operations.c.id==stage['operation_id'],supplement_operations.c.project_id==job['project_id'])).mappings().one()
    parent=c.execute(select(jobs).where(jobs.c.id==stage['parent_job_id'],jobs.c.state=='running',jobs.c.claim_token==stage['parent_claim_token'])).mappings().first()
    revision=c.execute(select(projects.c.input_revision).where(projects.c.id==job['project_id'])).scalar()
    if not parent or op['job_id']!=parent['id'] or op['state'] not in ('pending','processing') or revision!=op['base_input_revision']:
        raise DomainError('VERSION_CONFLICT','补材暂存任务的操作、版本或父任务领取权已变化')
    for fid in file_ids:
        f=c.execute(select(files).where(files.c.id==fid,files.c.project_id==job['project_id'])).mappings().first()
        if not f or f['supplement_operation_id']!=op['id'] or f['active_state']!='pending':raise DomainError('VERSION_CONFLICT','暂存文件不再属于该操作')


def assert_recheck(c,job):
    """A recheck is owned by the current post-commit parent, not a free worker."""
    stage=job['input_json'].get('supplement_parent')
    if not stage:return
    op=c.execute(select(supplement_operations).where(supplement_operations.c.id==stage['operation_id'])).mappings().one()
    parent=c.execute(select(jobs).where(jobs.c.id==stage['parent_job_id'],jobs.c.state=='running',jobs.c.claim_token==stage['parent_claim_token'])).mappings().first()
    if not parent or op['job_id']!=parent['id'] or op['state'] not in ('committed','rechecking'):
        raise DomainError('VERSION_CONFLICT','补材重检的父任务领取权或操作状态已失效')

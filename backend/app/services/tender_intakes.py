"""Durable upload → parse → extract orchestration, with no browser write polling.

A small project ledger uses existing JSON operation storage, so no historical
rows/tables are rewritten. Each stage has a fixed idempotency key. The serial
worker alone advances successful parsing; GET only reconstructs persisted state.
Failures require an explicit resume, and replay never duplicates model work.
"""
from copy import deepcopy
from pathlib import PurePosixPath
from sqlalchemy import select, update
from app.models import projects, jobs
from app.schemas.core import ProjectCreate
from app.schemas.requirements import ExtractionRequest
from app.services.projects import ProjectService, get_project
from app.services.files import FileService, safe_path
from app.services.parsing import ParseService
from app.services.requirements import RequirementService
from app.services.idempotency import perform_once
from app.services.common import now, DomainError
from app.tasks.store import JobStore


class TenderIntakeService:
    def __init__(self, database, settings):
        self.db,self.settings=database,settings
        self.project=ProjectService(database);self.store=JobStore(database)

    def start(self, upload, key, actor, layout_upload=None):
        """Persist an honest draft and original, then queue parsing exactly once.

        Retrying any interrupted HTTP step replays its stage's original key. No
        fake company, owner or deadline is inserted. Original upload is retained
        even when format/parse/extraction later fails.
        """
        name=safe_path(upload.filename or '',filename=True)
        p=self.project.create(ProjectCreate(name=PurePosixPath(name).stem), 'intake-project:'+key,actor)
        pid=p['project_id']
        f=FileService(self.db,self.settings).upload(pid,upload,'tender','', 'intake-file:'+key,actor,layout_upload)
        accepted=ParseService(self.db,self.settings).request(f['file_id'],{},'intake-parse:'+key,actor)
        with self.db.transaction() as c:
            p=get_project(c,pid);ledger=deepcopy(p['operation_records_json'])
            record_key='tender-intake:'+f['file_id']
            if record_key not in ledger:
                ledger[record_key]={'file_id':f['file_id'],'parse_job_id':accepted['job_id'],'extraction_job_id':None,'actor':actor,'expected_input_revision':p['input_revision'],'created_at':now(),'strategy':'semantic_v2'}
                c.execute(update(projects).where(projects.c.id==pid).values(operation_records_json=ledger))
        return self.get(pid)

    def _record(self, c, pid):
        p=get_project(c,pid)
        records=[v for k,v in p['operation_records_json'].items() if k.startswith('tender-intake:')]
        return p,records[-1] if records else None

    def get(self,pid):
        """Read persisted stage state, progress and output availability only."""
        with self.db.engine.connect() as c:
            p,r=self._record(c,pid)
            if not r:return {'project_id':pid,'intake':None}
            stage='extracting' if r['extraction_job_id'] else 'parsing'
            job=c.execute(select(jobs).where(jobs.c.id==r['extraction_job_id'])).mappings().first() if r['extraction_job_id'] else c.execute(select(jobs).where(jobs.c.id==r['parse_job_id'])).mappings().one()
            if stage=='parsing' and job['state']=='succeeded':stage='waiting_extraction'
            if r['extraction_job_id'] and job['state']=='succeeded':stage='completed' if (job['output_json'] or {}).get('published_current') and p['current_requirement_job_id']==job['id'] and p['input_revision']==job['output_json'].get('published_input_revision') else 'stale'
            return {'project_id':pid,'intake':{**r,'actor':None,'stage':stage,'job_id':job['id'],'job_state':job['state'],
                'performance':{k:(job['output_json'] or {}).get('performance',{}).get(k) for k in ('extraction_wall_seconds','reconciliation_seconds')},'progress':job['progress_json'],'error':job['error_json'],'started_at':job['started_at'],'created_at':r['created_at'],'ended_at':job['ended_at']}}

    def advance(self):
        """Worker-only recovery scan. Never advance failed parsing implicitly.

        A crash after enqueue but before linking reuses the same stage key. The
        requirement request also coalesces live identical intents. A project edit
        makes the mismatch visible; the scheduler does not rebase stale input.
        """
        with self.db.engine.connect() as c:
            pending=[]
            for p in c.execute(select(projects)).mappings():
                for k,r in p['operation_records_json'].items():
                    if k.startswith('tender-intake:') and not r['extraction_job_id'] and not r.get('advance_error'):
                        parsed=c.execute(select(jobs).where(jobs.c.id==r['parse_job_id'])).mappings().one()
                        if parsed['state']=='succeeded':pending.append((p['id'],deepcopy(r),r['expected_input_revision']))
        for pid,r,revision in pending:
            try:
                accepted=RequirementService(self.db,self.settings).request(pid,ExtractionRequest(file_ids=[r['file_id']],expected_input_revision=revision,strategy='semantic_v2'),'intake-extract:'+r['file_id'],r['actor'])
                patch={'extraction_job_id':accepted['job_id']}
            except DomainError as error:patch={'advance_error':{'code':error.code,'message':error.message}}
            self._patch(pid,r['file_id'],patch)

    def _patch(self,pid,fid,patch):
        with self.db.transaction() as c:
            p=get_project(c,pid);ledger=deepcopy(p['operation_records_json']);key='tender-intake:'+fid
            ledger[key].update(patch)
            c.execute(update(projects).where(projects.c.id==pid).values(operation_records_json=ledger))

    def resume(self,pid,key,actor,expected_input_revision=None):
        """Explicit retry retains validated checkpoints and original version pins."""
        state=self.get(pid);r=state['intake']
        if not r:raise DomainError('RESOURCE_NOT_FOUND','没有招标导入记录',404)
        # Advancing after an edit is a new, explicitly reviewed input basis.
        # Reads and stale confirmation dialogs may never silently choose it.
        if expected_input_revision is not None:
            with self.db.engine.connect() as c:current=get_project(c,pid)['input_revision']
            if current!=expected_input_revision:raise DomainError('VERSION_CONFLICT','输入再次变化，请刷新核对后恢复')
            if r['extraction_job_id'] and r['job_state'] in ('queued','running','succeeded'):
                job=self.store.get(r['extraction_job_id'])
                with self.db.engine.connect() as c:row=c.execute(select(jobs).where(jobs.c.id==job['job_id'])).mappings().one()
                if row['input_json']['snapshot']['input_revision']==expected_input_revision:return state
        retry_key='tender-resume:'+key
        with self.db.engine.connect() as c:
            prior=c.execute(select(jobs).where(jobs.c.project_id==pid,jobs.c.request_key=='retry:'+retry_key)).mappings().first()
        if prior:
            # Replay against the original parent, even after the intake pointer
            # advanced to its child. JobStore checks the same actor/key hash.
            accepted=self.store.retry(prior['parent_job_id'],retry_key,actor)
            kind=prior['kind']
        elif r.get('advance_error'):
            if expected_input_revision is None:raise DomainError('INPUT_NOT_READY','请核对当前输入版本后显式恢复',409)
            # Keep the exact revision the user confirmed. If inputs change after
            # the check above, request() must reject it rather than silently
            # adopting the newer revision during this recovery step.
            self._patch(pid,r['file_id'],{'advance_error':None,'expected_input_revision':expected_input_revision})
            self.advance()
            return self.get(pid)
        else:
            accepted=self.store.retry(r['job_id'],retry_key,actor)
            kind='extract_requirements' if r['extraction_job_id'] else 'parse'
        self._patch(pid,r['file_id'],{'extraction_job_id' if kind=='extract_requirements' else 'parse_job_id':accepted['job_id']})
        return self.get(pid)

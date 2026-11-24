"""S09 durable preparation, atomic membership switch and dependency-bound recheck.

Only pending files owned by this operation are parsed/extracted. Child jobs have
independent leases, versions and audit records under the serial parent. Preparing
never changes the active catalog or input revision. Commit and recheck enqueue
share one transaction; a post-commit failure keeps the switch and is recoverable.
"""
from copy import deepcopy
from sqlalchemy import select,insert,update,func
from app.models import projects,files,materials,jobs,requirements,supplement_operations
from app.services.common import DomainError,digest,new_id,now
from app.services.idempotency import perform_once
from app.services.projects import get_project
from app.services.parsing import ParseService
from app.services.materials import MaterialService,view as material_view
from app.services.verifications import VerificationService
from app.services import verification_dependencies as dependencies
from app.schemas.requirements import ExtractionRequest
from app.tasks.store import JobStore


def operation_view(row):
    return {'operation_id':row['id'],'operation':row['operation'],'state':row['state'],'job_id':row['job_id'],
        'target_file_id':row['target_file_id'],'new_file_ids':row['new_file_ids_json'],
        'affected_requirement_ids':row['affected_requirement_ids_json'],'error':row['error_json'],'details':deepcopy(row['details_json'])}


class SupplementService:
    def __init__(self,db,settings,material_service=None,verification_service=None):
        self.db,self.settings=db,settings;self.store=JobStore(db)
        self.parsing=ParseService(db,settings);self.materials=material_service or MaterialService(db,settings)
        self.verification=verification_service or VerificationService(db,settings)

    def config_hash(self):
        return digest({'pipeline':'s09.1','parser':self.parsing.config_hash(),'materials':self.materials.config_hash(),'verification':self.verification.config_hash()})

    def _base(self,c,p):
        """Fingerprint effective inputs only; pending uploads/staged artifacts omitted."""
        return digest({'revision':p['input_revision'],'context':p['context_json'],'scope':p['scope_json'],
            'requirement_job':p['current_requirement_job_id'],'verification_job':p['current_verification_job_id'],'latest_verification_job':p['latest_verification_job_id'],
            'files':[dict(f) for f in c.execute(select(files).where(files.c.project_id==p['id'],files.c.active_state=='active').order_by(files.c.id)).mappings()],
            'materials':[dict(m) for m in c.execute(select(materials).where(materials.c.project_id==p['id'],materials.c.artifact_state=='current').order_by(materials.c.id)).mappings()],
            'requirements':[dict(r) for r in c.execute(select(requirements).where(requirements.c.project_id==p['id'],requirements.c.extraction_job_id==p['current_requirement_job_id']).order_by(requirements.c.requirement_id,requirements.c.revision)).mappings()]})

    def request(self,pid,body,key,actor):
        """Reserve pending file references, never switch or certify their evidence.

        Replace is one logical file/new version; add can include several files.
        Existing active versions remain readable through every pre-commit failure.
        """
        with self.db.transaction() as c:
            def create(conn):
                p=get_project(conn,pid,lock=True)
                if p['input_revision']!=body.expected_input_revision:raise DomainError('VERSION_CONFLICT','补材基准输入版本已变化')
                target=conn.execute(select(files).where(files.c.id==body.target_file_id,files.c.project_id==pid)).mappings().first() if body.target_file_id else None
                if body.operation=='replace' and (not target or target['source_kind']!='material' or target['active_state']!='active'):
                    raise DomainError('INPUT_NOT_READY','只能替换本项目当前有效材料文件')
                for fid in body.new_file_ids:
                    f=conn.execute(select(files).where(files.c.id==fid,files.c.project_id==pid)).mappings().first()
                    if not f or f['source_kind']!='material' or f['active_state']!='pending' or f['supplement_operation_id']:
                        raise DomainError('INPUT_NOT_READY','补材只接受未被其他操作占用的pending材料文件')
                    if f['current_parse_job_id']:
                        parsing=conn.execute(select(jobs).where(jobs.c.id==f['current_parse_job_id'])).mappings().one()
                        if parsing['state'] in ('queued','running'):raise DomainError('INPUT_NOT_READY','文件已有解析任务，请先结束该任务')
                    if f['latest_material_job_id']:
                        task=conn.execute(select(jobs).where(jobs.c.id==f['latest_material_job_id'])).mappings().one()
                        if task['state'] in ('queued','running'):raise DomainError('INPUT_NOT_READY','文件已有材料提取任务，请先结束该任务')
                previous=conn.execute(select(jobs).where(jobs.c.id==p['current_verification_job_id'])).mappings().first()
                if previous and previous['input_json'].get('snapshot'):
                    scope=[r['requirement_id'] for r in previous['input_json']['snapshot']['requirements']]
                    before=deepcopy(previous['input_json']['snapshot'])
                else:
                    scope=list(dict.fromkeys(conn.execute(select(requirements.c.requirement_id).where(requirements.c.project_id==pid,requirements.c.extraction_job_id==p['current_requirement_job_id'])).scalars()))
                    before=None
                oid=new_id('SUP');details={'reason':body.reason,'actor':actor,'created_at':now(),'config_hash':self.config_hash(),
                    'base_signature':self._base(conn,p),'previous_verification_job_id':p['current_verification_job_id'],
                    'new_uploads':{fid:{k:conn.execute(select(files).where(files.c.id==fid)).mappings().one()[k] for k in ('sha256','storage_key')} for fid in body.new_file_ids},
                    'scope_requirement_ids':scope,'before_snapshot':before,'children':{},'readiness_policy':'complete_parse_and_wf02_coverage_known_types_allow_needs_review_v1'}
                conn.execute(insert(supplement_operations).values(id=oid,project_id=pid,operation=body.operation,target_file_id=body.target_file_id,
                    new_file_ids_json=body.new_file_ids,state='pending',job_id=None,base_input_revision=p['input_revision'],affected_requirement_ids_json=[],request_key=key,error_json=None,details_json=details))
                accepted=self.store._enqueue(conn,pid,'supplement',{'operation_id':oid,'config_hash':details['config_hash'],'actor':actor},'supplement:'+key)
                conn.execute(update(supplement_operations).where(supplement_operations.c.id==oid).values(job_id=accepted['job_id']))
                conn.execute(update(files).where(files.c.id.in_(body.new_file_ids)).values(supplement_operation_id=oid))
                value=operation_view(conn.execute(select(supplement_operations).where(supplement_operations.c.id==oid)).mappings().one());value['details'].pop('before_snapshot',None);return value
            return perform_once(c,pid,'supplement',key,{'body':body.model_dump(mode='json'),'actor':actor},create)

    def get(self,oid):
        with self.db.engine.connect() as c:
            row=c.execute(select(supplement_operations).where(supplement_operations.c.id==oid)).mappings().first()
            if not row:raise DomainError('RESOURCE_NOT_FOUND','补材操作不存在',404)
            value=operation_view(row)
            # Full old business text is private task state, not a public response.
            value['details'].pop('before_snapshot',None)
            return value

    def _guard(self,c,job,precommit=False):
        self.verification._lease(c,job)
        op=c.execute(select(supplement_operations).where(supplement_operations.c.id==job['input_json']['operation_id'],supplement_operations.c.project_id==job['project_id'])).mappings().one()
        if op['job_id']!=job['id']:raise DomainError('VERSION_CONFLICT','补材已有较新重试，禁止旧任务覆盖')
        if job['input_json']['config_hash']!=self.config_hash() or op['details_json']['config_hash']!=self.config_hash():raise DomainError('VERSION_CONFLICT','补材解析/模型/规则配置变化，请使用新操作')
        p=get_project(c,job['project_id'])
        if precommit:
            for fid,expected in op['details_json']['new_uploads'].items():
                f=c.execute(select(files).where(files.c.id==fid)).mappings().one()
                if f['supplement_operation_id']!=op['id'] or f['active_state']!='pending' or any(f[k]!=v for k,v in expected.items()):raise DomainError('VERSION_CONFLICT','暂存新文件版本/所属操作已变化')
        if precommit and (p['input_revision']!=op['base_input_revision'] or self._base(c,p)!=op['details_json']['base_signature']):raise DomainError('VERSION_CONFLICT','补材准备期间有效输入或任务范围已变化，未切换材料')
        if not precommit and op['details_json'].get('committed_revision') is not None and p['input_revision']!=op['details_json']['committed_revision']:raise DomainError('VERSION_CONFLICT','提交后输入又变化，不能用旧重检覆盖；请按当前输入核验')
        return op,p

    def _save_child(self,job,phase,jid):
        with self.db.transaction() as c:
            op,_=self._guard(c,job,precommit=phase!='recheck');details=deepcopy(op['details_json']);details['children'][phase]=jid
            c.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(details_json=details))

    def _parse_cached(self,f,parsed):
        """Cache only signed current parses with intact rendered image bytes.

        Source bytes alone do not identify OCR/render output. Missing images or
        changed OCR/transform configuration must rerun the new file's parse;
        unchanged active files are never sent to this cache/parse loop.
        """
        if not parsed or parsed['state']!='succeeded' or f['parse_state']!='succeeded' or parsed['input_json'].get('parser_config_hash')!=self.parsing.config_hash() or parsed['input_json'].get('sha256')!=f['sha256'] or parsed['input_json'].get('options')!={}:return False
        import hashlib
        output=parsed['output_json'] or {}
        for asset in output.get('visual_assets',[]):
            try:
                path=self.parsing.files.storage.path(output['asset_objects'][asset['asset_id']])
                with path.open('rb') as stream:valid=hashlib.file_digest(stream,'sha256').hexdigest()==asset['sha256']
            except (OSError,KeyError):return False
            if not valid:return False
        return bool(output.get('visual_assets'))

    def _child(self,job,phase,create,handler,progress):
        """Run an explicitly owned child with its own durable lease/heartbeat.

        Successful pinned steps survive a parent restart. Failed/interrupted work
        is recreated only by an explicit parent retry; no unbounded model retry.
        A lost old parent's queued/running child is fenced before a new one starts.
        """
        with self.db.transaction() as c:
            op,_=self._guard(c,job,precommit=phase!='recheck');jid=op['details_json']['children'].get(phase)
            child=c.execute(select(jobs).where(jobs.c.id==jid)).mappings().first() if jid else None
            if child and child['state']=='succeeded':
                valid=True
                if phase.startswith('parse:'):
                    f=c.execute(select(files).where(files.c.id==phase.split(':',1)[1])).mappings().one()
                    valid=f['current_parse_job_id']==child['id'] and self._parse_cached(f,child)
                elif phase=='extract':
                    valid=child['input_json']['config_hash']==self.materials.config_hash()
                    for fid,pin in child['input_json']['snapshot']['pins'].items():
                        f=c.execute(select(files).where(files.c.id==fid)).mappings().one()
                        valid=valid and list(pin)==[f['sha256'],f['current_parse_job_id']]
                if valid:return deepcopy(child['output_json'])
                child=None
            if child and child['state'] in ('failed','interrupted','cancelled') and child['created_at']>=job['created_at']:
                raise DomainError('SUPPLEMENT_STEP_FAILED','本次子任务已失败，需明确重试补材操作',details={'child_job_id':jid,'phase':phase,'error':child['error_json']})
            if child and child['state'] in ('queued','running'):
                # A prior parent has lost its lease; this cancellation invalidates
                # that child's token before starting an explicitly new attempt.
                stage=child['input_json'].get('stage') or child['input_json'].get('supplement_parent')
                if stage and stage['parent_job_id']!=job['id']:
                    c.execute(update(jobs).where(jobs.c.id==jid).values(state='cancelled',claim_token=None,ended_at=now()))
                    child=None
        if not child or child['state'] not in ('queued','running'):
            accepted=create();jid=accepted['job_id'];self._save_child(job,phase,jid)
        with self.db.transaction() as c:
            self._guard(c,job,precommit=phase!='recheck')
            row=c.execute(select(jobs).where(jobs.c.id==jid)).mappings().one()
            if row['state']!='queued':raise DomainError('VERSION_CONFLICT','子任务不能重复领取')
            token=new_id('CLAIM');changes={'state':'running','claim_token':token,'started_at':now(),'heartbeat_at':now()}
            c.execute(update(jobs).where(jobs.c.id==jid,jobs.c.state=='queued').values(**changes));claimed={**dict(row),**changes}
        from app.tasks.worker import execute_claimed
        execute_claimed(self.store,claimed,{claimed['kind']:handler})
        child=self.store.get(jid);progress({'stage':phase,'child_job_id':jid,'child_state':child['state']})
        if child['state']!='succeeded':raise DomainError('SUPPLEMENT_STEP_FAILED','补材子任务未成功；旧材料或已提交集合保持',details={'phase':phase,'child_job_id':jid,'error':child['error']})
        return child['output']

    def _stage(self,job):
        return {'operation_id':job['input_json']['operation_id'],'parent_job_id':job['id'],'parent_claim_token':job['claim_token']}

    def _commit(self,job,extracted):
        """Switch once and enqueue full-scope/partial-target verification atomically.

        needs_review means processed-but-untrusted and is allowed only with full
        page/block reconciliation and known candidate types. It never becomes
        usable through this transaction. Groups depending on replaced members
        retire, and source-preserving copies from broad legacy pins stay review.
        """
        with self.db.transaction() as c:
            op,p=self._guard(c,job,precommit=True);details=deepcopy(op['details_json'])
            if not extracted.get('staging_ready') or not extracted['coverage']['complete'] or not extracted.get('staged_material_ids'):
                raise DomainError('INPUT_NOT_READY','暂存材料未达到完整处理门槛，未切换')
            mid_ids=extracted['staged_material_ids'];newrows=list(c.execute(select(materials).where(materials.c.id.in_(mid_ids),materials.c.project_id==p['id'])).mappings())
            if len(newrows)!=len(mid_ids) or any(m['artifact_state']!='superseded' or m['provenance_json'].get('supplement_operation_id')!=op['id'] for m in newrows):raise DomainError('VERSION_CONFLICT','暂存材料身份或所属操作不符')
            if set(op['new_file_ids_json'])!={fid for m in newrows for fid in m['file_ids_json']}:raise DomainError('INPUT_NOT_READY','有新文件尚未形成可归属目录，未切换')
            for fid in op['new_file_ids_json']:
                f=c.execute(select(files).where(files.c.id==fid)).mappings().one()
                if f['active_state']!='pending' or f['supplement_operation_id']!=op['id'] or f['parse_state']!='succeeded':raise DomainError('INPUT_NOT_READY','新文件解析或暂存状态不完整')
                parsed=c.execute(select(jobs).where(jobs.c.id==f['current_parse_job_id'])).mappings().one()
                import hashlib
                for asset in parsed['output_json'].get('visual_assets',[]):
                    try:
                        path=self.parsing.files.storage.path(parsed['output_json']['asset_objects'][asset['asset_id']])
                        with path.open('rb') as stream:valid=hashlib.file_digest(stream,'sha256').hexdigest()==asset['sha256']
                    except (OSError,KeyError):valid=False
                    if not valid:raise DomainError('INPUT_NOT_READY','新页面图像对象缺失或指纹不符，未切换')
                for m in newrows:
                    pin=m['provenance_json']['pins'].get(fid)
                    if pin and list(pin)!=[f['sha256'],f['current_parse_job_id']]:raise DomainError('VERSION_CONFLICT','暂存材料解析版本变化')
            target=op['target_file_id'];retired=[]
            old=list(c.execute(select(materials).where(materials.c.project_id==p['id'],materials.c.artifact_state=='current')).mappings())
            if target:
                previous=c.execute(select(files).where(files.c.id==target,files.c.active_state=='active')).mappings().one()
                version=c.execute(select(func.max(files.c.version_no)).where(files.c.logical_file_id==previous['logical_file_id'])).scalar()+1
                c.execute(update(files).where(files.c.id==op['new_file_ids_json'][0]).values(logical_file_id=previous['logical_file_id'],version_no=version,replaces_file_id=target))
                c.execute(update(files).where(files.c.id==target).values(active_state='superseded'))
                invalid=[m for m in old if target in m['file_ids_json'] or target in m['provenance_json'].get('pins',{})]
                retired=self.materials._retire(c,p['id'],[m['id'] for m in invalid])
                # Legacy WF02 batches pinned unrelated files too. Preserve only
                # atomic unchanged-source facts as NEW needs_review artifacts;
                # never silently narrow the old hash or restore a canonical group.
                rebound=[]
                for m in invalid:
                    if target in m['file_ids_json'] or m['relation_kind']!='atomic':continue
                    if any(c.execute(select(files.c.active_state).where(files.c.id==fid)).scalar()!='active' for fid in m['file_ids_json']):continue
                    item=material_view(m);newid=new_id('MAT');item.update(supersedes_material_id=m['id'],artifact_state='current',extraction_state='needs_review')
                    bindings=[]
                    for fact in item['facts']:
                        oldid=fact['fact_id'];fact['fact_id']=new_id('FCT');bindings.append({'old_fact_id':oldid,'new_fact_id':fact['fact_id']})
                    item['questions'].append('原提取批次其他文件已替换，保留未变原文事实供复核；未认证独立业务语义')
                    item['provenance'].update(origin_kind='source_dependency_rebind',source_material_id=m['id'],source_content_hash=m['content_hash'],
                        inherited_fact_bindings=bindings,supplement_operation_id=op['id'],pins={fid:pin for fid,pin in item['provenance']['pins'].items() if fid in item['file_ids']},
                        evidence_unit_ids=[newid],leaf_material_ids=[newid],created_at=now())
                    self.materials._insert(c,p['id'],item,newid);rebound.append(newid)
                details['source_rebound_material_ids']=rebound
            c.execute(update(files).where(files.c.id.in_(op['new_file_ids_json'])).values(active_state='active'))
            c.execute(update(materials).where(materials.c.id.in_(mid_ids)).values(artifact_state='current'))
            revision=p['input_revision']+1;c.execute(update(projects).where(projects.c.id==p['id']).values(input_revision=revision,updated_at=now()))
            p=get_project(c,p['id']);details.update(committed_revision=revision,committed_at=now(),staged_material_ids=mid_ids,retired_material_ids=retired,extraction_coverage=extracted['coverage'])
            state='committed';error=None
            if details['scope_requirement_ids']:
                try:
                    frozen=self.verification._capture(c,p,details['scope_requirement_ids'])
                    reasons=dependencies.impact(details.get('before_snapshot'),frozen,retired,self.verification.config_hash())
                    details['impact_reasons']=reasons
                    accepted=self.verification.enqueue(c,p,details['scope_requirement_ids'],'supplement-recheck:'+job['id'],details['actor'],
                        recheck=list(reasons),from_job_id=details['previous_verification_job_id'],operation_id=op['id'],supplement_parent=self._stage(job))
                    details['children']['recheck']=accepted['job_id']
                except DomainError as exc:
                    state='recheck_failed';error={'code':exc.code,'message':exc.message,'details':exc.details}
                    details['impact_reasons']={rid:['当前要求未确认或依赖未就绪，待重新核验'] for rid in details['scope_requirement_ids']}
            else:state='completed';details['impact_reasons']={}
            c.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state=state,details_json=details,
                affected_requirement_ids_json=list(details.get('impact_reasons',{})),error_json=error))
            return state

    def _new_recheck(self,job):
        with self.db.transaction() as c:
            op,p=self._guard(c,job);d=op['details_json'];previous=d['children'].get('recheck')
            if previous and p['latest_verification_job_id']!=previous:raise DomainError('VERSION_CONFLICT','已有较新核验任务，不能重放旧补材重检')
            accepted=self.verification.enqueue(c,p,d['scope_requirement_ids'],'supplement-recheck:'+job['id'],d['actor'],
                recheck=op['affected_requirement_ids_json'],from_job_id=d['previous_verification_job_id'],operation_id=op['id'],supplement_parent=self._stage(job))
            return accepted

    def handle(self,job,progress):
        """Own bounded children; pre/post-switch failures have distinct states.

        An explicit retry resumes successful pinned steps and never switches twice.
        Network/parse errors return a failed durable job, not an infinite pending
        operation. Generic retries must target this parent, not an owned child.
        """
        try:
            with self.db.transaction() as c:
                op,_=self._guard(c,job,precommit=False);committed=op['details_json'].get('committed_revision') is not None
                if op['state']=='completed':return {'operation_id':op['id'],'completed':True,'replayed':True}
                c.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state='rechecking' if committed else 'processing',error_json=None))
            if not committed:
                for fid in op['new_file_ids_json']:
                    with self.db.transaction() as c:
                        self._guard(c,job,precommit=True);f=c.execute(select(files).where(files.c.id==fid)).mappings().one()
                        parsed=c.execute(select(jobs).where(jobs.c.id==f['current_parse_job_id'])).mappings().first()
                        cached=self._parse_cached(f,parsed)
                    if not cached:self._child(job,'parse:'+fid,lambda fid=fid:self.parsing.request(fid,{},'supplement:'+job['id']+':'+fid,op['details_json']['actor'],stage=self._stage(job)),self.parsing.handle,progress)
                    else:progress({'stage':'parse_cached','file_id':fid,'parse_job_id':parsed['id']})
                def extraction():
                    return self.materials.request(job['project_id'],ExtractionRequest(file_ids=op['new_file_ids_json'],expected_input_revision=op['base_input_revision']),
                        'supplement:'+job['id'],op['details_json']['actor'],stage=self._stage(job))
                extracted=self._child(job,'extract',extraction,self.materials.handle,progress)
                self._commit(job,extracted)
            with self.db.transaction() as c:
                op,_=self._guard(c,job)
                if op['state']=='completed':return {'operation_id':op['id'],'completed':True}
                if op['error_json']:raise DomainError(op['error_json']['code'],op['error_json']['message'])
                c.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state='rechecking'))
            self._child(job,'recheck',lambda:self._new_recheck(job),self.verification.handle,progress)
            with self.db.transaction() as c:
                op,_=self._guard(c,job);c.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state='completed',error_json=None))
            return {'operation_id':op['id'],'completed':True,'committed_revision':op['details_json']['committed_revision']}
        except DomainError as error:
            with self.db.transaction() as c:
                # If ownership was lost, do not let the old parent write a failure
                # over a newer retry's state. Its worker still records the error.
                try:op,_=self._guard(c,job)
                except DomainError:op=None
                if op:
                    state='recheck_failed' if op['details_json'].get('committed_revision') is not None else 'failed'
                    c.execute(update(supplement_operations).where(supplement_operations.c.id==op['id']).values(state=state,error_json={'code':error.code,'message':error.message,'details':error.details}))
            return {'operation_id':job['input_json']['operation_id'],'_task_error':{'code':error.code,'message':error.message,'details':error.details}}

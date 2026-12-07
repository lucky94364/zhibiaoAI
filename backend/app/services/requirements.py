"""S06 durable requirement generations; no material or verification dependency."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import json
from time import perf_counter
from sqlalchemy import select, insert, update
from app.models import projects, requirements, files, jobs, review_records, source_blocks
from app.services.common import DomainError, digest, new_id, now
from app.services.projects import get_project
from app.services.idempotency import perform_once
from app.services.requirement_pipeline import batches, exact_duplicates, cohort_key, validate_reconciliation
from app.ai.input import EvidenceContext
from app.ai.port import Workflow
from app.ai import validators
from app.ai.contracts import SCHEMA, schema_validate
from app.tasks.store import JobStore

FIELDS = ('title','category','requirement_domain','handling_type','proof_forms','subject_role','expected_material_types','conditions','logic','source_refs','phase','ambiguities')
JSON_FIELDS = {'proof_forms','expected_material_types','conditions','logic','source_refs','ambiguities'}


def _provider_ids(calls):
    """Collect nested split calls without dropping rejected-attempt diagnostics."""
    for call in calls:
        if call.get('provider_run_id'):yield call['provider_run_id']
        for attempt in call.get('diagnostics',[]):
            if attempt.get('provider_run_id'):yield attempt['provider_run_id']
        yield from _provider_ids(call.get('subcalls',[]))
        for attempt in call.get('split_failure',{}).get('attempts',[]):
            if attempt.get('provider_run_id'):yield attempt['provider_run_id']


def candidate_view(row):
    return {key:deepcopy(row[key+'_json' if key in JSON_FIELDS else key]) for key in FIELDS}


def attach_reference_pages(conn, items):
    """Attach page labels to API/exhibition refs without changing stored JSON.

    Requirements store block_id + verbatim quote as the citation authority.
    Page index and the printed footer label belong to the parse artifact, so
    they are joined for display and checklist projection only.  Missing blocks
    remain page-less instead of being guessed.
    """
    refs = []
    for item in items:
        refs.extend(item.get('source_refs') or [])
        for condition in item.get('conditions') or []:
            refs.extend(condition.get('source_refs') or [])
    ids = {ref.get('block_id') for ref in refs if isinstance(ref, dict) and ref.get('block_id')}
    if not ids:
        return items
    blocks = {}
    # Keep each IN (...) below SQLite's host-parameter limit; a large tender can
    # have more source references than one statement may bind.
    ordered = sorted(ids)
    for start in range(0, len(ordered), 500):
        blocks.update({
            row['id']: row for row in conn.execute(
                select(source_blocks).where(source_blocks.c.id.in_(ordered[start:start + 500]))
            ).mappings()
        })
    for item in items:
        for collection in [item.get('source_refs') or []] + [
            condition.get('source_refs') or [] for condition in item.get('conditions') or []
        ]:
            for ref in collection:
                if not isinstance(ref, dict):
                    continue
                block = blocks.get(ref.get('block_id'))
                if not block:
                    continue
                ref['file_id'] = block['file_id']
                ref['parse_job_id'] = block['parse_job_id']
                ref['page_index'] = block['page_index']
                ref['printed_page_label'] = block['printed_page_label']
                ref.setdefault('source_method', block['method'])
    return items


def basis(project):
    return digest({'context':project['context_json'],'scope':project['scope_json']})


def review_view(row):
    return {('review_id' if key=='id' else key):row[key] for key in ('id','target_kind','target_id','target_revision','decision','note','actor_id','created_at')}


class RequirementService:
    def __init__(self, database, settings, workflow_factory=Workflow):
        self.db, self.settings, self.workflow_factory = database, settings, workflow_factory
        self.store = JobStore(database)

    def config_hash(self, strategy="legacy"):
        config = self.settings.model_dump(mode='json', include={'ai_provider','model_base_url','model_name','model_protocol','wf01_model_id','model_json_mode','model_max_tokens','model_enable_thinking','model_reasoning_effort','ai_format_retries','wf01_reference_protocol','wf01_reconcile_protocol','requirement_batch_blocks','requirement_batch_chars','requirement_merge_blocks','requirement_merge_chars','requirement_merge_candidates'})
        prompt = Path(__file__).parents[1]/'ai/prompts/wf01.txt'
        # Freeze the exact legacy fingerprint, including its historical contract.
        # Old failed tasks/checkpoints remain retryable under their own strategy.
        if strategy == 'legacy':
            legacy=json.loads((Path(__file__).parents[3]/'docs/current/contracts/domain.s10_legacy.schema.json').read_text())
            return digest({'config':config,'prompt':prompt.read_text(),'schema':legacy,'pipeline':'s06.1'})
        config.update(self.settings.model_dump(mode='json',include={k for k in type(self.settings).model_fields if k.startswith('requirement_semantic_')}))
        from app.services.requirement_planner import VERSION
        return digest({'config':config,'prompt':prompt.read_text(),'schema':SCHEMA,'pipeline':VERSION,'context_policy':'draft_optional_v1'})

    def request(self, project_id, body, key, actor):
        payload = {'request':body.model_dump(mode='json',exclude_unset=True),'actor':actor}
        with self.db.transaction() as conn:
            def create(connection):
                project = get_project(connection, project_id)
                if project['input_revision'] != body.expected_input_revision:
                    raise DomainError('VERSION_CONFLICT','项目输入版本已变化')
                context = EvidenceContext(self.db,self.settings,project_id,body.file_ids,'tender')
                scope = body.scope.model_dump(mode='json') if body.scope else deepcopy(project['scope_json'])
                snapshot = {'project_id':project_id,'input_revision':project['input_revision'],
                    'context':deepcopy(project['context_json']),'project_scope':deepcopy(project['scope_json']),
                    'scope':scope,'pins':deepcopy(context._pins),'blocks':list(context.blocks.values()),
                    'page_manifest':deepcopy(context._manifest),'basis_hash':basis(project)}
                # Page failures/native gaps remain visible even if all known blocks run.
                snapshot['parse_issues'] = []
                for fid in body.file_ids:
                    file = connection.execute(select(files).where(files.c.id==fid)).mappings().one()
                    parsed = connection.execute(select(jobs).where(jobs.c.id==file['current_parse_job_id'])).mappings().one()
                    if file['parse_state'] != 'succeeded':
                        snapshot['parse_issues'].append({'file_id':fid,'parse_state':file['parse_state'],'issues':parsed['output_json'].get('issues',[])})
                if body.strategy == 'semantic_v2':
                    from app.services.requirement_planner import plan
                    snapshot['plan'] = plan(context.blocks,self.settings)
                    snapshot['batches'] = snapshot['plan']['batches']
                else:
                    snapshot['batches'] = batches(context.blocks,self.settings.requirement_batch_blocks,self.settings.requirement_batch_chars)
                # New keys cannot accidentally retire a live equivalent intent.
                # The existing job/its original idempotent acceptance is returned.
                running=connection.execute(select(jobs).where(jobs.c.project_id==project_id,jobs.c.kind=='extract_requirements',jobs.c.state.in_(['queued','running']))).mappings().all()
                for prior in running:
                    if prior['input_json'].get('config_hash')==self.config_hash(body.strategy) and self._extraction_dependencies(prior['input_json']['snapshot'])==self._extraction_dependencies(snapshot):
                        return {'job_id':prior['id'],'state':prior['state'],'snapshot_id':prior['snapshot_id']}
                if running:
                    raise DomainError('INPUT_NOT_READY','本项目已有要求提取在进行；请先查看该任务，未使其过期',409,{'job_id':running[0]['id']})
                reuse=None
                # Explicit dependency compatibility, never a forged snapshot/hash:
                # only current published output, identical source/context/scope,
                # batches, prompt/model/protocol config; input_revision may advance
                # solely because that prior publication created the current list.
                if self.settings.requirement_reuse_compatible and project['current_requirement_job_id']:
                    prior=connection.execute(select(jobs).where(jobs.c.id==project['current_requirement_job_id'],jobs.c.project_id==project_id)).mappings().one()
                    if prior['input_json'].get('config_hash')==self.config_hash(body.strategy) and self._extraction_dependencies(prior['input_json']['snapshot'])==self._extraction_dependencies(snapshot):
                        reuse={'strategy':'retain_valid_conditions_v1','job_id':prior['id'],'snapshot_hash':prior['input_json']['snapshot_hash'],
                            'dependency_hash':self._extraction_dependencies(snapshot)}
                accepted = self.store._enqueue(connection,project_id,'extract_requirements',
                    {'snapshot':snapshot,'snapshot_hash':digest(snapshot),'config_hash':self.config_hash(body.strategy),
                     'reused_extraction_parent':reuse,
                     'publication_key':new_id('EXT'),'actor':actor},'requirement-extraction:'+key)
                connection.execute(update(projects).where(projects.c.id==project_id).values(latest_requirement_job_id=accepted['job_id']))
                return accepted
            return perform_once(conn,project_id,'requirement-extraction',key,payload,create)

    def _lease(self, connection, job):
        row = connection.execute(select(jobs).where(jobs.c.id==job['id'],jobs.c.state=='running',jobs.c.claim_token==job['claim_token'])).mappings().first()
        if not row:
            raise DomainError('VERSION_CONFLICT','提取任务领取权已失效')
        return row

    def _assert_snapshot(self, connection, snapshot, job=None):
        project = get_project(connection,snapshot['project_id'])
        if project['input_revision'] != snapshot['input_revision'] or basis(project)!=snapshot['basis_hash']:
            raise DomainError('VERSION_CONFLICT','提取输入快照已过期')
        if job and project['latest_requirement_job_id'] != job['id']:
            raise DomainError('VERSION_CONFLICT','已有较新要求提取任务')
        for fid,pin in snapshot['pins'].items():
            row = connection.execute(select(files).where(files.c.id==fid,files.c.project_id==project['id'])).mappings().first()
            if not row or [row['sha256'],row['current_parse_job_id']] != list(pin) or row['source_kind']!='tender' or row['active_state'] in ('superseded','disabled'):
                raise DomainError('VERSION_CONFLICT','招标来源解析版本已变化')
        return project

    def _checkpoint(self, job, output):
        with self.db.transaction() as conn:
            self._lease(conn,job)
            self._assert_snapshot(conn,job['input_json']['snapshot'],job)
            conn.execute(update(jobs).where(jobs.c.id==job['id']).values(output_json=deepcopy(output)))

    @staticmethod
    def _extraction_dependencies(snapshot):
        # Only publication revision is excluded. Pins, every byte of source blocks,
        # context/scope, parsing gaps and the full batch plan remain bound.
        return digest({k:v for k,v in snapshot.items() if k!='input_revision'})

    def _prior_checkpoints(self, job):
        # Prefer this exact task's retry chain so refinements do not replay
        # already-resolved calls after an interruption. Then consider the
        # explicitly dependency-checked cross-publication producer.
        parent = job['parent_job_id']
        with self.db.engine.connect() as conn:
            while parent:
                row = conn.execute(select(jobs).where(jobs.c.id==parent,jobs.c.project_id==job['project_id'])).mappings().one()
                if row['input_json']['snapshot_hash'] != job['input_json']['snapshot_hash'] or row['input_json']['config_hash']!=job['input_json']['config_hash']:
                    break
                if row['output_json'] and row['output_json'].get('checkpoints'):
                    return deepcopy(row['output_json']['checkpoints'])
                parent = row['parent_job_id']
        reuse=job['input_json'].get('reused_extraction_parent')
        if reuse:
            with self.db.engine.connect() as conn:
                row=conn.execute(select(jobs).where(jobs.c.id==reuse['job_id'],jobs.c.project_id==job['project_id'])).mappings().one()
            if (row['input_json']['snapshot_hash']!=reuse['snapshot_hash'] or
                row['input_json']['config_hash']!=job['input_json']['config_hash'] or
                self._extraction_dependencies(row['input_json']['snapshot'])!=reuse['dependency_hash'] or
                self._extraction_dependencies(job['input_json']['snapshot'])!=reuse['dependency_hash']):
                raise DomainError('VERSION_CONFLICT','兼容检查点的来源或配置依赖不一致')
            return deepcopy(row['output_json'].get('checkpoints',[]))
        return []

    @staticmethod
    def _combine_refinement(previous, fresh, batch):
        """Monotone coverage across explicitly compatible immutable dependencies.

        A later model pass cannot erase earlier validated conditions or successful
        reads. New candidates must cite an earlier unresolved block; old/new
        doubts are retained. Nothing unreadable is relabelled by the server: the
        union requires at least one validated model pass that processed each ID.
        No condition/quote/tree is rewritten, and the public guards run again.
        """
        previous=schema_validate('AIRequirementsResponse',previous)
        validators.requirements(previous,batch)
        unresolved=set(previous['unresolved_block_ids'])
        def touches(candidate):
            return any(r['block_id'] in unresolved for refs in [candidate['source_refs']]+[c['source_refs'] for c in candidate['conditions']] for r in refs)
        processed=set(previous['processed_block_ids'])|set(fresh['processed_block_ids'])
        questions=list(dict.fromkeys(previous['questions']+fresh['questions']))
        if set(fresh['unresolved_block_ids']) & set(previous['processed_block_ids']):
            questions.append('同一不可变原文的后续模型处理存在分歧；保留先前已验证条件与所有疑问，须人工核对')
        combined={'candidates':deepcopy(previous['candidates'])+[deepcopy(c) for c in fresh['candidates'] if touches(c)],
            'questions':questions,'processed_block_ids':[bid for bid in batch.blocks if bid in processed],
            'unresolved_block_ids':[bid for bid in batch.blocks if bid not in processed]}
        return validators.requirements(schema_validate('AIRequirementsResponse',combined),batch)

    def handle(self, job, progress):
        payload = job['input_json']; snapshot = payload['snapshot']
        if digest(snapshot) != payload['snapshot_hash'] or self.config_hash('semantic_v2' if snapshot.get('plan') else 'legacy')!=payload['config_hash']:
            raise DomainError('VERSION_CONFLICT','提取快照或模型/提示词配置已变化；请新建任务')
        with self.db.transaction() as conn:
            self._lease(conn,job)
            project = get_project(conn,job['project_id'])
            previous = project['operation_records_json'].get('effect:publish-requirements:'+payload['publication_key'])
            if previous:
                result = deepcopy(previous['response'])
                result['replayed_publication'] = True
                result['published_current'] = project['current_requirement_job_id']==result['extraction_job_id'] and project['input_revision']==result['published_input_revision']
                return result
            self._assert_snapshot(conn,snapshot,job)
        context = EvidenceContext(self.db,self.settings,job['project_id'],list(snapshot['pins']),'tender')
        if context.revision != snapshot['input_revision'] or list(context.blocks.values())!=snapshot['blocks']:
            raise DomainError('VERSION_CONFLICT','原文块不是被冻结的完整来源集合')
        checkpoints = self._prior_checkpoints(job)
        staged = {'snapshot_hash':payload['snapshot_hash'],'checkpoints':[],'published_current':False,
            'reused_extraction_parent':deepcopy(payload.get('reused_extraction_parent'))}
        candidates, questions, processed, unresolved, calls = [], [], [], [], []
        ai_context = deepcopy(snapshot['context'])
        from app.schemas.core import DraftContext
        configured=DraftContext.model_validate(snapshot['context'])
        ai_context['deadline_date'] = configured.deadline_date.isoformat() if configured.deadline_date else None
        if snapshot.get('plan'):
            ai_context['extraction_policy']='semantic_v2_optional_context'
        if snapshot.get('plan'):
            from app.services.requirement_execution import extract_batches
            staged['batch_checkpoints']={}
            extracted=extract_batches(self,job,context,ai_context,snapshot,staged,progress)
            # Network concurrency ends here. Publication and all subsequent writes
            # stay owned by this one worker/lease and existing atomic transaction.
            for checkpoint in extracted:
                output=checkpoint['payload'];candidates.extend(output['candidates']);questions.extend(output['questions']);calls.append(checkpoint['call'])
                processed.extend(output['processed_block_ids']);unresolved.extend(output['unresolved_block_ids'])
        for index, ids in enumerate([] if snapshot.get('plan') else snapshot['batches']):
            batch = context.batch(ids)
            progress({'stage':'extracting','completed':index,'planned':len(snapshot['batches'])})
            if index < len(checkpoints) and checkpoints[index]['block_ids']==ids and not (payload.get('reused_extraction_parent') and checkpoints[index]['payload']['unresolved_block_ids']):
                checkpoint = checkpoints[index]
                output = schema_validate('AIRequirementsResponse',checkpoint['payload'])
                validators.requirements(output,batch)
            else:
                result = self.workflow_factory(self.settings,batch).extract_requirements(list(batch.blocks.values()),ai_context,snapshot['scope'])
                output = result.payload
                inherited=None
                if (payload.get('reused_extraction_parent',{} ) or {}).get('strategy')=='retain_valid_conditions_v1' and index<len(checkpoints) and checkpoints[index]['block_ids']==ids:
                    output=self._combine_refinement(checkpoints[index]['payload'],output,batch)
                    inherited={'producer':payload['reused_extraction_parent'],'call':checkpoints[index]['call']}
                checkpoint = {'block_ids':ids,'payload':deepcopy(output), 'call':{name:getattr(result,name) for name in ('provider','is_simulated','model_id','model_version','provider_run_id','prompt_version','prompt_hash','schema_hash','diagnostics','reference_protocol','reference_manifest_hash')}}
                if inherited:checkpoint['call']['inherited_checkpoint']=inherited
            staged['checkpoints'].append(deepcopy(checkpoint)); self._checkpoint(job,staged)
            candidates.extend(output['candidates']); questions.extend(output['questions']); calls.append(checkpoint['call'])
            processed.extend(output['processed_block_ids']); unresolved.extend(output['unresolved_block_ids'])
        validators.partition(processed,unresolved,context.blocks)
        candidates = exact_duplicates(candidates)
        cohorts = defaultdict(list)
        for candidate in candidates: cohorts[cohort_key(candidate)].append(candidate)
        reconciled = []; merge_started=perf_counter();merge_failures=[]
        for cohort in cohorts.values():
            if len(cohort)==1:
                reconciled.extend(cohort); continue
            questions.append('同主题跨章节条件已保留，合并关系及潜在冲突需人工确认：'+cohort[0]['title'])
            refs = {r['block_id'] for item in cohort for source in [item['source_refs']]+[c['source_refs'] for c in item['conditions']] for r in source}
            ids = [bid for bid in context.blocks if bid in refs]
            if len(ids)>self.settings.requirement_merge_blocks or sum(len(context.blocks[bid]['text']) for bid in ids)>self.settings.requirement_merge_chars or len(cohort)>self.settings.requirement_merge_candidates:
                note = '跨批相关候选超过合并批次限制，保留各自完整条件与来源，需人工整合：'+cohort[0]['title']
                questions.append(note)
                for item in cohort: item['ambiguities'].append(note)
                reconciled.extend(cohort); continue
            progress({'stage':'reconciling','candidate_count':len(cohort)})
            try:
                result = self.workflow_factory(self.settings,context.batch(ids)).reconcile_requirements(cohort,ai_context,snapshot['scope'])
                validate_reconciliation(cohort,result.payload['candidates'])
            except DomainError as error:
                if not snapshot.get('plan') or error.code not in ('AI_OUTPUT_INVALID','AI_UPSTREAM_FAILED','AI_TIMEOUT'):
                    raise
                # A rejected merge is not permission to rewrite validated source
                # conditions. Retain every original candidate/tree/reference and
                # an explicit unresolved relationship, rather than losing reads.
                note='跨章节模型合并未通过，保留原候选全部条件/逻辑/来源，关系待人工核对'
                questions.append(note);merge_failures.append({'code':error.code,'details':error.details,'candidate_count':len(cohort)})
                for item in cohort:item['ambiguities'].append(note)
                reconciled.extend(cohort);continue
            if result.payload['unresolved_block_ids']:
                questions.append('跨章节合并仍有未解决来源，请人工复核')
            questions.extend(result.payload['questions']); reconciled.extend(result.payload['candidates'])
            calls.append({name:getattr(result,name) for name in ('provider','is_simulated','model_id','model_version','provider_run_id','prompt_version','prompt_hash','schema_hash','diagnostics','reference_protocol','reference_manifest_hash')})
        if snapshot.get('plan'):
            staged['performance']['reconciliation_seconds']=round(perf_counter()-merge_started,3)
            staged['performance']['merge_failures']=merge_failures
            staged['performance']['merge_calls']=max(0,len(calls)-len(snapshot['batches']))
            self._checkpoint(job,staged)
        selected, excluded = [], []
        domains = snapshot['scope'].get('requirement_domains',[])
        for candidate in reconciled:
            (selected if not domains or candidate['requirement_domain'] in domains or candidate['requirement_domain']=='unknown' else excluded).append(candidate)
        if unresolved: questions.append('部分招标原文未解决，清单不代表完整提取')
        if snapshot['parse_issues']: questions.append('所选招标解析存在缺口，未解析内容不能视为无要求')
        if not context.blocks: questions.append('未取得可提取原文，不能据此判断没有要求')
        coverage = {'input_block_ids':list(context.blocks),'processed_block_ids':processed,'unresolved_block_ids':unresolved,
            'parse_issues':snapshot['parse_issues'],'page_manifest':snapshot['page_manifest'],
            'complete':bool(context.blocks) and not unresolved and not snapshot['parse_issues']}
        output = {**staged,'candidates':selected,'out_of_scope_candidates':excluded,'questions':list(dict.fromkeys(questions)),
            'coverage':coverage,'calls':calls,'provider':self.settings.ai_provider,'is_simulated':self.settings.ai_provider=='mock',
            'scope':snapshot['scope'],'extraction_job_id':job['id']}
        progress({'stage':'publishing','completed':len(snapshot['batches']),'planned':len(snapshot['batches'])})
        with self.db.transaction() as conn:
            self._lease(conn,job)
            if not context.blocks or (unresolved and not selected):
                output['_task_error']={'code':'INPUT_NOT_READY','message':'来源不可读或全部未解决，未替换当前要求清单'}
                conn.execute(update(jobs).where(jobs.c.id==job['id']).values(output_json=output))
                return output
            try:
                project = self._assert_snapshot(conn,snapshot,job)
            except DomainError:
                output['_task_error']={'code':'VERSION_CONFLICT','message':'迟到提取结果仅留任务历史，未发布'}
                conn.execute(update(jobs).where(jobs.c.id==job['id']).values(output_json=output))
                return output
            def publish(connection):
                ids = []
                provenance = {'basis_hash':snapshot['basis_hash'],'pins':snapshot['pins'],'scope':snapshot['scope'],
                    'snapshot_hash':payload['snapshot_hash'],'provider':output['provider'],'is_simulated':output['is_simulated'],'calls':calls}
                for candidate in selected:
                    rid = new_id('REQ'); ids.append(rid)
                    self._insert(connection,job['project_id'],rid,1,candidate,job['id'],provenance)
                output.update(requirement_ids=ids,published_current=True,published_input_revision=project['input_revision']+1)
                connection.execute(update(projects).where(projects.c.id==project['id']).values(current_requirement_job_id=job['id'],
                    input_revision=project['input_revision']+1,current_verification_job_id=None,
                    state=project['state'] if project['state'] in ('archived','abandoned') else 'reviewing',updated_at=now()))
                connection.execute(update(jobs).where(jobs.c.id==job['id']).values(output_json=output,
                    provider_run_ids_json=list(dict.fromkeys(_provider_ids(calls)))))
                return output
            return perform_once(conn,job['project_id'],'publish-requirements',payload['publication_key'],{'snapshot_hash':payload['snapshot_hash']},publish)

    def _insert(self, conn, pid, rid, revision, candidate, extraction_job_id, provenance):
        row = {key+'_json' if key in JSON_FIELDS else key:deepcopy(candidate[key]) for key in FIELDS}
        row.update(project_id=pid,requirement_id=rid,revision=revision,extraction_job_id=extraction_job_id,
            provenance_json=deepcopy(provenance), content_hash=digest({'candidate':candidate,'basis':provenance['basis_hash'],'pins':provenance['pins']}))
        conn.execute(insert(requirements).values(**row))
        return row

    def _stale(self, conn, project, row):
        provenance = row['provenance_json']
        if row['extraction_job_id'] is None or row['extraction_job_id']!=project['current_requirement_job_id'] or provenance.get('basis_hash')!=basis(project):
            return True
        for fid,pin in provenance.get('pins',{}).items():
            file = conn.execute(select(files).where(files.c.id==fid,files.c.project_id==project['id'])).mappings().first()
            if not file or [file['sha256'],file['current_parse_job_id']]!=list(pin) or file['active_state'] in ('superseded','disabled'):
                return True
        latest = conn.execute(select(requirements.c.revision).where(requirements.c.requirement_id==row['requirement_id']).order_by(requirements.c.revision.desc()).limit(1)).scalar()
        return latest != row['revision']

    def _view(self, conn, project, row):
        review = conn.execute(select(review_records).where(review_records.c.project_id==project['id'],review_records.c.target_kind=='requirement',review_records.c.target_id==row['requirement_id'],review_records.c.target_revision==row['revision'],review_records.c.target_content_hash==row['content_hash']).order_by(review_records.c.created_at.desc(),review_records.c.id.desc()).limit(1)).mappings().first()
        state = 'stale' if self._stale(conn,project,row) else 'confirmed' if review and review['decision']=='confirm' else 'pending'
        return {**candidate_view(row),'requirement_id':row['requirement_id'],'revision':row['revision'],'content_hash':row['content_hash'],'review_state':state}

    def list(self, project_id, include_history=False):
        with self.db.transaction() as conn:
            project = get_project(conn,project_id)
            query = select(requirements).where(requirements.c.project_id==project_id).order_by(requirements.c.requirement_id,requirements.c.revision.desc())
            rows = list(conn.execute(query).mappings())
            if not include_history:
                current = {}; rows = [row for row in rows if row['extraction_job_id']==project['current_requirement_job_id'] and row['extraction_job_id'] is not None]
                for row in rows: current.setdefault(row['requirement_id'],row)
                rows = list(current.values())
            items = [self._view(conn,project,row) for row in rows]
            attach_reference_pages(conn, items)
            job = conn.execute(select(jobs).where(jobs.c.id==project['current_requirement_job_id'])).mappings().first()
            output = job['output_json'] if job else None
            info = {key:deepcopy(output[key]) for key in ('extraction_job_id','provider','is_simulated','scope','coverage','questions','snapshot_hash')} if output else None
            return {'items':items,'total':len(items),'extraction':info}

    def _current(self, conn, rid, pid=None):
        row = conn.execute(select(requirements).where(requirements.c.requirement_id==rid).order_by(requirements.c.revision.desc()).limit(1)).mappings().first()
        if not row or (pid and row['project_id']!=pid):
            raise DomainError('RESOURCE_NOT_FOUND','要求不存在',404)
        project = get_project(conn,row['project_id'],lock=True)
        if row['extraction_job_id'] is None or row['extraction_job_id']!=project['current_requirement_job_id']:
            raise DomainError('VERSION_CONFLICT','要求不属于当前提取清单')
        return project,row

    def revise(self, rid, body, key, actor):
        with self.db.transaction() as conn:
            initial = conn.execute(select(requirements.c.project_id).where(requirements.c.requirement_id==rid)).first()
            if not initial: raise DomainError('RESOURCE_NOT_FOUND','要求不存在',404)
            def change(connection):
                project,row = self._current(connection,rid)
                if row['revision']!=body.expected_revision:
                    raise DomainError('VERSION_CONFLICT','要求修订版本已变化')
                provenance = deepcopy(row['provenance_json'])
                context = EvidenceContext(self.db,self.settings,project['id'],list(provenance['pins']),'tender')
                candidate = schema_validate('RequirementCandidate',body.candidate)
                validators.requirements({'candidates':[candidate],'processed_block_ids':list(context.blocks),'unresolved_block_ids':[]},context)
                provenance.update(basis_hash=basis(project),pins=context._pins,actor=actor,modified_at=now(),origin='manual_revision')
                new = self._insert(connection,project['id'],rid,row['revision']+1,candidate,row['extraction_job_id'],provenance)
                connection.execute(update(projects).where(projects.c.id==project['id']).values(input_revision=project['input_revision']+1,current_verification_job_id=None,
                    state=project['state'] if project['state'] in ('archived','abandoned') else 'reviewing',updated_at=now()))
                return self._view(connection,project,new)
            return perform_once(conn,initial[0],'revise-requirement',key,{'rid':rid,'body':body.model_dump(mode='json'),'actor':actor},change)

    def review(self, project_id, body, key, actor):
        with self.db.transaction() as conn:
            def record(connection):
                project = get_project(connection,project_id,lock=True)
                if body.target_kind!='requirement':
                    raise DomainError('FEATURE_NOT_AVAILABLE','S06只开放要求确认，核验结果复核尚未实现',409)
                if body.expected_input_revision!=project['input_revision']:
                    raise DomainError('VERSION_CONFLICT','项目输入版本已变化')
                project,row = self._current(connection,body.target_id,project_id)
                if body.target_revision!=row['revision'] or self._stale(connection,project,row):
                    raise DomainError('VERSION_CONFLICT','要求内容/来源已变化，不能确认旧版本')
                value = {'id':new_id('REV'),'project_id':project_id,'target_kind':'requirement','target_id':body.target_id,
                    'target_revision':row['revision'],'target_content_hash':row['content_hash'],'decision':body.decision,'note':body.note,
                    'actor_id':actor,'snapshot_id':None,'created_at':now()}
                connection.execute(insert(review_records).values(**value))
                return review_view(value)
            return perform_once(conn,project_id,'requirement-review',key,{'body':body.model_dump(mode='json'),'actor':actor},record)

    def review_batch(self, project_id, body, key, actor):
        """Confirm/request changes for all current requirements behind one board row.

        The board is a projection, not a separate persisted object.  A row may
        aggregate several extracted requirements, so item-level review must
        record one review per current requirement in one transaction.  It uses
        the same content-hash/staleness checks as the single-requirement review;
        a changed row fails the whole batch instead of partially confirming it.
        """
        requirement_ids = list(dict.fromkeys(body.requirement_ids))
        with self.db.transaction() as conn:
            def record(connection):
                project = get_project(connection, project_id, lock=True)
                if body.expected_input_revision != project['input_revision']:
                    raise DomainError('VERSION_CONFLICT', '项目输入版本已变化')
                values = []
                for requirement_id in requirement_ids:
                    project, row = self._current(connection, requirement_id, project_id)
                    if self._stale(connection, project, row):
                        raise DomainError('VERSION_CONFLICT', '要求内容/来源已变化，不能确认旧版本')
                    value = {
                        'id': new_id('REV'), 'project_id': project_id,
                        'target_kind': 'requirement', 'target_id': requirement_id,
                        'target_revision': row['revision'], 'target_content_hash': row['content_hash'],
                        'decision': body.decision, 'note': body.note,
                        'actor_id': actor, 'snapshot_id': None, 'created_at': now(),
                    }
                    connection.execute(insert(review_records).values(**value))
                    values.append(review_view(value))
                return {'items': values, 'total': len(values)}
            return perform_once(
                conn, project_id, 'requirement-review-batch', key,
                {'body': {**body.model_dump(mode='json'), 'requirement_ids': requirement_ids}, 'actor': actor},
                record,
            )

    def confirmed_for_verification(self, project_id, requirement_ids):
        with self.db.transaction() as conn:
            result = []
            for rid in requirement_ids:
                project,row = self._current(conn,rid,project_id)
                value = self._view(conn,project,row)
                if value['review_state']!='confirmed':
                    raise DomainError('REQUIREMENT_UNCONFIRMED','正式核验只能使用当前已确认要求')
                result.append(value)
            return result

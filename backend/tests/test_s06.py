"""S06 tests use real parsed synthetic PDFs and explicit output fixtures, no gold."""
from copy import deepcopy
import json
import os
import subprocess
import sys
import pytest
from sqlalchemy import select, update, insert
from fastapi.testclient import TestClient
from app.main import create_app
from app.models import projects, files, requirements, jobs, review_records, source_blocks
from app.ai.input import EvidenceContext
from app.ai.port import Workflow
from app.ai.mock import MockWorkflowAdapter
from app.services.requirements import RequirementService
from app.services.requirement_pipeline import validate_reconciliation
from app.services.parsing import ParseService
from app.services.common import DomainError, now
from app.schemas.requirements import ExtractionRequest
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from test_s02 import env, create, validate
from test_s04 import SAMPLES


@pytest.fixture
def tender(env):
    db,client,settings = env
    pid = create(client)['project_id']
    ids=[]
    for index in range(2):
        response=client.post(f'/api/v1/projects/{pid}/files',files={'file':('tender.pdf',(SAMPLES/'output/pdf/模拟招标要求.pdf').read_bytes())},data={'source_kind':'tender'},headers={'Idempotency-Key':f'u{index}'})
        fid=response.json()['file_id']; ids.append(fid)
        parser=ParseService(db,settings);parser.request(fid,{},f'p{index}','tester')
        run_once(JobStore(db),{'parse':parser.handle})
    return env,pid,ids


def accept(case,key='extract',scope=None):
    env,pid,ids=case
    body={'file_ids':ids,'expected_input_revision':env[1].get(f'/api/v1/projects/{pid}').json()['input_revision']}
    if scope is not None: body['scope']=scope
    r=env[1].post(f'/api/v1/projects/{pid}/requirement-extractions',json=body,headers={'Idempotency-Key':key})
    assert r.status_code==202,r.text
    validate('JobAccepted',r.json())
    return r.json(),body


def force_new_generation(case,key):
    """Fault injection: normal API now coalesces/rejects live duplicates.

    Simulate a newer persisted generation from another writer so the lower-level
    late-publication/version guard remains tested independently of that UI guard.
    """
    from app.services.common import new_id
    env,pid,_=case;db=env[0];store=JobStore(db)
    with db.transaction() as c:
        p=c.execute(select(projects).where(projects.c.id==pid)).mappings().one()
        old=c.execute(select(jobs).where(jobs.c.id==p['latest_requirement_job_id'])).mappings().one()
        payload=deepcopy(old['input_json']);payload['publication_key']=new_id('EXT')
        from app.services.requirement_pipeline import batches
        from app.services.common import digest
        settings=env[2]
        payload['snapshot']['batches']=batches({b['block_id']:b for b in payload['snapshot']['blocks']},settings.requirement_batch_blocks,settings.requirement_batch_chars)
        payload['snapshot_hash']=digest(payload['snapshot'])
        payload['config_hash']=RequirementService(db,settings).config_hash()
        accepted=store._enqueue(c,pid,'extract_requirements',payload,'fault-new:'+key)
        c.execute(update(projects).where(projects.c.id==pid).values(latest_requirement_job_id=accepted['job_id']))
        return accepted


def listing(case,history=False):
    env,pid,_=case
    r=env[1].get(f'/api/v1/projects/{pid}/requirements',params={'include_history':history})
    assert r.status_code==200,r.text
    validate('RequirementList',r.json())
    return r.json()


def run(case,service=None):
    env,_,_=case
    service=service or RequirementService(env[0],env[2])
    assert run_once(JobStore(env[0]),{'extract_requirements':service.handle})


def test_checklist_is_read_only_and_reports_current_verification_state(tender):
    env,pid,ids=tender;db,client,settings=env
    accepted,_=accept(tender);run(tender)
    before_revision=client.get(f'/api/v1/projects/{pid}').json()['input_revision']
    r=client.get(f'/api/v1/projects/{pid}/checklist')
    assert r.status_code==200,r.text
    data=r.json();assert data['status']=='projected' and data['items']
    assert all('verification' in item for item in data['items'])
    # No WF03 has run in this fixture, so no checklist item may claim support.
    assert all(item['verification']['status'] in ('not_verified','needs_review','missing','not_applicable') for item in data['items'])
    assert client.get(f'/api/v1/projects/{pid}').json()['input_revision']==before_revision


def test_tender_only_list_review_revision_history_restart(tender):
    env,pid,ids=tender; db,client,settings=env
    assert listing(tender)['items']==[]
    accepted,body=accept(tender)
    assert client.post(f'/api/v1/projects/{pid}/requirement-extractions',json=body,headers={'Idempotency-Key':'extract'}).json()==accepted
    run(tender)
    job=JobStore(db).get(accepted['job_id']);assert job['state']=='succeeded',job
    assert job['output']['published_current'] is True
    result=listing(tender);assert result['total']>0
    assert result['extraction']['is_simulated'] and result['extraction']['coverage']['complete']
    # All files are tender; material input and verification jobs are unnecessary.
    with db.engine.connect() as conn: assert set(conn.execute(select(files.c.source_kind)).scalars())=={'tender'}
    item=result['items'][0];service=RequirementService(db,settings)
    with pytest.raises(DomainError) as error:service.confirmed_for_verification(pid,[item['requirement_id']])
    assert error.value.code=='REQUIREMENT_UNCONFIRMED'
    revision=client.get(f'/api/v1/projects/{pid}').json()['input_revision']
    review={'target_kind':'requirement','target_id':item['requirement_id'],'target_revision':1,'expected_input_revision':revision,'decision':'confirm','note':'仅确认提取结构，不是资格结论'}
    r=client.post(f'/api/v1/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'review'})
    assert r.status_code==200,r.text;validate('ReviewRecord',r.json())
    assert client.post(f'/api/v1/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'review'}).json()==r.json()
    assert service.confirmed_for_verification(pid,[item['requirement_id']])[0]['review_state']=='confirmed'
    assert client.get(f'/api/v1/projects/{pid}').json()['input_revision']==revision
    candidate={key:item[key] for key in ('title','category','subject_role','expected_material_types','conditions','logic','source_refs','phase','ambiguities','requirement_domain','handling_type','proof_forms')}
    candidate['title']='人工修订标题'
    update_body={'expected_revision':1,'candidate':candidate}
    url='/api/v1/requirements/'+item['requirement_id']
    revised=client.put(url,json=update_body,headers={'Idempotency-Key':'edit'})
    assert revised.status_code==200,revised.text
    assert revised.json()['revision']==2 and revised.json()['review_state']=='pending'
    assert client.put(url,json=update_body,headers={'Idempotency-Key':'edit'}).json()==revised.json()
    assert client.put(url,json=update_body,headers={'Idempotency-Key':'old-edit'}).status_code==409
    old={**review,'expected_input_revision':revision+1}
    assert client.post(f'/api/v1/projects/{pid}/reviews',json=old,headers={'Idempotency-Key':'old-review'}).status_code==409
    history=listing(tender,True)['items']
    assert any(i['revision']==1 and i['review_state']=='stale' for i in history)
    with db.engine.connect() as conn:
        record=conn.execute(select(review_records)).mappings().one()
        assert record['target_revision']==1 and record['target_content_hash']==item['content_hash']
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f'/api/v1/projects/{pid}/requirements').json()==listing(tender)
    assert client.options(url,headers={'Origin':'http://localhost:5173','Access-Control-Request-Method':'PUT'}).status_code==200


class RecordingAdapter:
    def __init__(self, fail_on=None, mutate=None):self.calls=[];self.fail_on=fail_on;self.mutate=mutate
    def invoke(self,operation,prompt,payload,images):
        self.calls.append(deepcopy(payload))
        if len(self.calls)==self.fail_on:raise DomainError('AI_UPSTREAM_FAILED','显式测试故障',503)
        data=json.loads(MockWorkflowAdapter().invoke(operation,prompt,payload,images))
        if self.mutate:self.mutate(data,payload)
        return json.dumps(data,ensure_ascii=False)


def factory(adapter):
    return lambda settings,context: Workflow.for_testing(settings,context,adapter)


def test_complete_batch_snapshot_and_checkpoint_retry(tender):
    env,pid,ids=tender;db,client,settings=env
    settings=settings.model_copy(update={'requirement_batch_blocks':1})
    service=RequirementService(db,settings)
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'batch','tester')
    adapter=RecordingAdapter(fail_on=2);service.workflow_factory=factory(adapter)
    run(tender,service)
    failed=JobStore(db).get(accepted['job_id']);assert failed['state']=='failed'
    assert len(failed['output']['checkpoints'])==1
    assert listing(tender)['total']==0
    retry=JobStore(db).retry(accepted['job_id'],'retry','tester')
    resumed=RecordingAdapter();service.workflow_factory=factory(resumed)
    run(tender,service)
    result=JobStore(db).get(retry['job_id']);assert result['state']=='succeeded',result
    coverage=result['output']['coverage']
    assert len(coverage['processed_block_ids'])==len(set(coverage['input_block_ids']))
    assert set(coverage['processed_block_ids'])==set(coverage['input_block_ids'])
    assert not any(set(b['block_id'] for b in call['blocks'])==set(failed['output']['checkpoints'][0]['block_ids']) for call in resumed.calls)
    assert set(r['block_id'] for item in result['output']['candidates'] for r in item['source_refs'])==set(coverage['input_block_ids'])


def test_publication_commit_then_interruption_retry_does_not_duplicate(tender):
    env,pid,_=tender;db,client,settings=env
    accepted,_=accept(tender);store=JobStore(db);job=store.claim()
    service=RequirementService(db,settings)
    output=service.handle(job,lambda value:store.progress(job['id'],job['claim_token'],value))
    assert output['published_current']
    store.finish(job['id'],job['claim_token'],error={'code':'TEST_CRASH','message':'发布后中断'})
    before=listing(tender)
    child=store.retry(job['id'],'resume-published','tester')
    adapter=RecordingAdapter(fail_on=1);service.workflow_factory=factory(adapter)
    run(tender,service)
    assert JobStore(db).get(child['job_id'])['output']['replayed_publication']
    assert not adapter.calls and listing(tender)==before
    with db.engine.connect() as conn: assert len(list(conn.execute(select(requirements))))==before['total']


@pytest.mark.parametrize('change',['new_job','context','parse'])
def test_old_running_task_cannot_publish(tender,change):
    env,pid,ids=tender;db,client,settings=env
    accepted,_=accept(tender);store=JobStore(db);old=store.claim()
    if change=='new_job':force_new_generation(tender,'new')
    elif change=='context':
        assert client.patch(f'/api/v1/projects/{pid}',json={'expected_input_revision':1,'scope':{'label':'新范围'}},headers={'Idempotency-Key':'context'}).status_code==200
    else:ParseService(db,settings).request(ids[0],{'force':True},'reparse','tester')
    service=RequirementService(db,settings)
    with pytest.raises(DomainError):service.handle(old,lambda _:None)
    store.finish(old['id'],old['claim_token'],error={'code':'VERSION_CONFLICT','message':'过期'})
    assert listing(tender)['total']==0
    if change=='new_job':
        assert client.post('/api/v1/jobs/'+old['id']+'/retry',headers={'Idempotency-Key':'old-retry'}).status_code==409
        run(tender)
        assert listing(tender)['total']>0


def test_late_completion_after_model_does_not_replace_new_generation(tender):
    env,pid,ids=tender;db,client,settings=env
    accept(tender)
    class Late(RecordingAdapter):
        def invoke(self,*args):
            raw=super().invoke(*args)
            if len(self.calls)==1:force_new_generation(tender,'newer')
            return raw
    adapter=Late();run(tender,RequirementService(db,settings,factory(adapter)))
    with db.engine.connect() as conn:
        old=conn.execute(select(jobs).where(jobs.c.kind=='extract_requirements').order_by(jobs.c.created_at)).mappings().first()
        assert old['state']=='failed' and old['error_json']['code']=='VERSION_CONFLICT'
    assert listing(tender)['total']==0
    run(tender);assert listing(tender)['total']>0


@pytest.mark.parametrize('bad',['foreign_file','material_file','duplicate_file','stale_revision','bad_quote','bad_block'])
def test_request_and_revision_source_guards(tender,bad):
    env,pid,ids=tender;db,client,settings=env
    if bad in ('bad_quote','bad_block'):
        accept(tender);run(tender);item=listing(tender)['items'][0]
        candidate={k:v for k,v in item.items() if k not in ('requirement_id','revision','content_hash','review_state')}
        candidate['source_refs'][0].update({'quote':'伪造摘录'} if bad=='bad_quote' else {'block_id':'BLK-foreign'})
        response=client.put('/api/v1/requirements/'+item['requirement_id'],json={'expected_revision':1,'candidate':candidate},headers={'Idempotency-Key':'invalid'})
        assert response.status_code==422
        assert listing(tender)['items'][0]['revision']==1
        return
    body={'file_ids':ids,'expected_input_revision':1}
    if bad=='foreign_file':
        other=create(client,'other')['project_id']
        response=client.post(f'/api/v1/projects/{other}/requirement-extractions',json=body,headers={'Idempotency-Key':'invalid'})
    else:
        if bad=='material_file':
            with db.transaction() as conn:conn.execute(update(files).where(files.c.id==ids[0]).values(source_kind='material'))
        if bad=='duplicate_file':body['file_ids']=[ids[0],ids[0]]
        if bad=='stale_revision':body['expected_input_revision']=2
        response=client.post(f'/api/v1/projects/{pid}/requirement-extractions',json=body,headers={'Idempotency-Key':'invalid'})
    assert response.status_code in (409,422),response.text
    with db.engine.connect() as conn:assert not list(conn.execute(select(jobs).where(jobs.c.kind=='extract_requirements')))


def test_unresolved_sources_and_scope_visible_without_false_complete(tender):
    env,pid,ids=tender;db,client,settings=env
    def unresolved(data,payload):
        # Keep the first candidate only and explicitly account for the other block.
        data['candidates']=data['candidates'][:1]
        keep={r['block_id'] for c in data['candidates'] for r in c['source_refs']}
        data['processed_block_ids']=[b['block_id'] for b in payload['blocks'] if b['block_id'] in keep]
        data['unresolved_block_ids']=[b['block_id'] for b in payload['blocks'] if b['block_id'] not in keep]
        data['questions'].append('引用附件未提供，开标时点未知；保留待澄清')
    accept(tender,scope={'label':'人工范围','selection_mode':'human_selected','requirement_domains':['supplier'],'section_titles':['资格']})
    run(tender,RequirementService(db,settings,factory(RecordingAdapter(mutate=unresolved))))
    result=listing(tender)
    assert result['extraction']['coverage']['complete'] is False
    assert result['extraction']['coverage']['unresolved_block_ids']
    assert '开标' in ''.join(result['extraction']['questions'])
    assert result['extraction']['scope']['requirement_domains']==['supplier']
    assert result['items'][0]['requirement_domain']=='unknown'  # no guessing to fit scope


def test_real_unconfigured_job_explicit_failure(tender):
    env,pid,ids=tender;db,_,settings=env
    settings=settings.model_copy(update={'ai_provider':'internal_model','model_base_url':'','model_name':''})
    service=RequirementService(db,settings)
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'real','tester')
    run(tender,service)
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='AI_NOT_CONFIGURED'
    assert listing(tender)['total']==0


class CrossChapterAdapter:
    """Explicit Q01—Q04 fixture; never an extraction-accuracy assertion."""
    def __init__(self, first_file, bad=None):self.first_file=first_file;self.bad=bad;self.phases=[]
    def invoke(self, operation, prompt, payload, images):
        self.phases.append(payload.get('phase','extract'))
        if payload.get('phase')=='reconcile':
            before=deepcopy(payload['candidates']); merged=deepcopy(before[0]);merged['conditions']=[];roots=[]
            for item in before:
                names={c['condition_key']:f'K{len(merged["conditions"])+i}' for i,c in enumerate(item['conditions'])}
                def rename(logic):
                    return names[logic] if isinstance(logic,str) else {k:[rename(c) for c in v] for k,v in logic.items()}
                roots.append(rename(item['logic']))
                for c in item['conditions']:c['condition_key']=names[c['condition_key']];merged['conditions'].append(c)
            merged['logic']={'all':roots}
            merged['source_refs']=[r for item in before for r in item['source_refs']]
            merged['ambiguities']=list(dict.fromkeys(a for item in before for a in item['ambiguities']))
            if self.bad=='condition':merged['conditions'].pop()
            if self.bad=='any':merged['logic']['all'][0]={'all':['K0','K1']}
            if self.bad=='quote':merged['source_refs'][0]['quote']='不是原文'
            if self.bad=='refs':
                merged['source_refs']=before[0]['source_refs']
                merged['conditions'][-1]['source_refs']=before[0]['source_refs']
            if self.bad=='ambiguity':merged['ambiguities']=[]
            candidates=[merged]
        else:
            candidates=[]
            for block in payload['blocks']:
                ref={'block_id':block['block_id'],'quote':block['text']}
                first=block['file_id']==self.first_file
                candidate={'title':'Q01 跨章节条件','category':'eligibility','requirement_domain':'supplier','handling_type':'evidence','proof_forms':['测试证明'],'subject_role':'bidder','expected_material_types':['unknown'],'phase':'bid','source_refs':[ref],'ambiguities':['引用附件未提供；开标时间未知'], 'conditions':[], 'logic':{'any':['A','B']} if first else {'all':['C']}}
                for key in ('A','B') if first else ('C',):
                    candidate['conditions'].append({'condition_key':key,'description':'显式测试条件'+key,'field_key':key,'operator':'unknown','expected':None,'unit':None,'source_refs':[ref]})
                candidates.append(candidate)
                if first:
                    for number,domain,handling,category,phase in [(2,'supplier','evidence','eligibility','bid'),(3,'commercial','response','submission','bid'),(4,'commercial','future_obligation','delivery','delivery')]:
                        other=deepcopy(candidate);other.update(title=f'Q0{number} 独立条款',requirement_domain=domain,handling_type=handling,category=category,phase=phase)
                        candidates.append(other)
        return json.dumps({'candidates':candidates,'questions':['显式fixture只验证结构/版本，不证明真实提取语义'],'processed_block_ids':[b['block_id'] for b in payload['blocks']],'unresolved_block_ids':[]},ensure_ascii=False)


def test_cross_batch_q01_q04_reconciliation_keeps_all_any_and_questions(tender):
    env,pid,ids=tender;db,client,settings=env
    settings=settings.model_copy(update={'requirement_batch_blocks':1})
    adapter=CrossChapterAdapter(ids[0]);service=RequirementService(db,settings,factory(adapter))
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'cross','tester')
    run(tender,service)
    job=JobStore(db).get(accepted['job_id']);assert job['state']=='succeeded',job
    assert adapter.phases.count('extract')==len(job['output']['coverage']['input_block_ids'])
    assert adapter.phases[-1]=='reconcile' and adapter.phases.count('reconcile')==1
    result=listing(tender);assert result['total']==4
    merged=next(i for i in result['items'] if i['title'].startswith('Q01'))
    assert merged['logic']=={'all':[{'any':['K0','K1']},{'all':['K2']}]}
    assert len(merged['conditions'])==3 and set(r['block_id'] for r in merged['source_refs'])==set(job['output']['coverage']['input_block_ids'])
    assert '开标时间未知' in ''.join(merged['ambiguities'])
    assert all(i['review_state']=='pending' for i in result['items'])
    assert {i['handling_type'] for i in result['items']}=={'evidence','response','future_obligation'}
    # No conditions or required business impact are replaced by a check_state.
    assert all('check_state' not in item for item in result['items'])


def test_tender_evidence_excludes_page_less_or_fallback_blocks(tender):
    """Decision B: native Word text without a physical page is view-only and must
    not become tender AI evidence, even if a historical row still has text."""
    case,pid,ids=tender; db,_,settings=case
    first=EvidenceContext(db,settings,pid,ids,'tender')
    target=next(iter(first.blocks.values()))
    with db.transaction() as connection:
        connection.execute(update(source_blocks).where(source_blocks.c.id==target['block_id']).values(page_index=None))
    filtered=EvidenceContext(db,settings,pid,ids,'tender')
    assert target['block_id'] not in filtered.blocks
    # Role is a second guard: even a row with a stale page must not become
    # evidence when it was produced as view-only fallback text.
    with db.transaction() as connection:
        connection.execute(update(source_blocks).where(source_blocks.c.id==target['block_id']).values(
            page_index=1, quality_json={**target['quality'], 'role':'fallback_view_only'}))
    role_filtered=EvidenceContext(db,settings,pid,ids,'tender')
    assert target['block_id'] not in role_filtered.blocks
    with db.transaction() as connection:
        connection.execute(update(source_blocks).where(source_blocks.c.file_id.in_(ids)).values(page_index=None))
    with pytest.raises(DomainError) as error:
        EvidenceContext(db,settings,pid,ids,'tender')
    assert error.value.code=='AI_OUTPUT_INVALID'


@pytest.mark.parametrize('bad',['condition','any','quote','refs','ambiguity'])
def test_unsafe_reconciliation_does_not_replace_existing_list(tender,bad):
    env,pid,ids=tender;db,client,settings=env
    accept(tender);run(tender);before=listing(tender)
    settings=settings.model_copy(update={'requirement_batch_blocks':1})
    adapter=CrossChapterAdapter(ids[0],bad);service=RequirementService(db,settings,factory(adapter))
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=2),'bad-merge','tester')
    run(tender,service)
    failed=JobStore(db).get(accepted['job_id'])
    assert failed['state']=='failed' and failed['error']['code']=='AI_OUTPUT_INVALID'
    assert listing(tender)==before


def test_interrupted_worker_process_retry_and_durable_read(tender):
    env,pid,ids=tender;db,client,settings=env
    accepted,_=accept(tender);store=JobStore(db);claimed=store.claim()
    with db.transaction() as conn:conn.execute(update(jobs).where(jobs.c.id==claimed['id']).values(heartbeat_at='2020-01-01T00:00:00+00:00'))
    clean_env={k:v for k,v in os.environ.items() if not k.startswith('ZB_')}
    clean_env.update(ZB_DATABASE_URL=settings.database_url,ZB_STORAGE_DIR=str(settings.storage_dir),ZB_AI_PROVIDER='mock',ZB_OCR_PROVIDER='none')
    command=[sys.executable,'-c','from app.settings import Settings; import app.tasks.worker as worker; worker.Settings=lambda:Settings(_env_file=None); worker.main()']
    subprocess.run(command+['--recover-only'],cwd=__import__('app.settings',fromlist=['PROJECT_ROOT']).PROJECT_ROOT/'backend',env=clean_env,check=True,capture_output=True)
    assert store.get(accepted['job_id'])['state']=='interrupted'
    child=store.retry(accepted['job_id'],'process-retry','tester')
    subprocess.run(command+['--once'],cwd=__import__('app.settings',fromlist=['PROJECT_ROOT']).PROJECT_ROOT/'backend',env=clean_env,check=True,capture_output=True)
    assert store.get(child['job_id'])['state']=='succeeded'
    with TestClient(create_app(settings)) as restarted:
        response=restarted.get(f'/api/v1/projects/{pid}/requirements')
        assert response.status_code==200 and response.json()['total']>0


def test_context_reparse_and_new_extraction_stale_old_confirmations(tender):
    env,pid,ids=tender;db,client,settings=env
    accept(tender);run(tender);item=listing(tender)['items'][0]
    review={'target_kind':'requirement','target_id':item['requirement_id'],'target_revision':1,'expected_input_revision':2,'decision':'confirm','note':''}
    assert client.post(f'/api/v1/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'review'}).status_code==200
    ParseService(db,settings).request(ids[0],{'force':True},'new-parse','tester')
    assert listing(tender)['items'][0]['review_state']=='stale'
    assert client.post(f'/api/v1/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'stale'}).status_code==409
    run_once(JobStore(db),{'parse':ParseService(db,settings).handle})
    accept(tender,'new-extract');run(tender)
    assert item['requirement_id'] not in {r['requirement_id'] for r in listing(tender)['items']}
    assert any(r['requirement_id']==item['requirement_id'] and r['review_state']=='stale' for r in listing(tender,True)['items'])
    with db.engine.connect() as conn:assert conn.execute(select(review_records)).first()


def test_entirely_unresolved_does_not_publish_empty_replacement(tender):
    env,pid,ids=tender;db,client,settings=env
    accept(tender);run(tender);before=listing(tender)
    def unresolved(data,payload):
        data.update(candidates=[],processed_block_ids=[],unresolved_block_ids=[b['block_id'] for b in payload['blocks']])
    accepted,_=accept(tender,'unresolved')
    run(tender,RequirementService(db,settings,factory(RecordingAdapter(mutate=unresolved))))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='failed' and job['output']['published_current'] is False
    assert listing(tender)==before


def test_upgrade_existing_s02_preserves_legacy_rows_and_confirmations(tmp_path,monkeypatch):
    from alembic import command
    from alembic.config import Config
    from app.settings import PROJECT_ROOT, Settings
    from app.repositories.database import Database
    from app.services.common import digest
    from test_s02 import migrate, BODY
    url='sqlite:///'+str(tmp_path/'legacy.db')
    migrate(url,'0001_s02')
    db=Database(url)
    with db.transaction() as conn:
        conn.execute(insert(projects).values(id='PRJ-legacy',name='legacy',context_json=BODY['context'],scope_json=BODY['scope'],input_revision=1,state='preparing',current_verification_job_id=None,decision_json=None,created_at=now(),updated_at=now(),create_request_key='legacy',create_request_hash='legacy',create_response_json={},operation_records_json={}))
        conn.execute(insert(requirements).values(requirement_id='REQ-legacy',revision=1,project_id='PRJ-legacy',title='原始要求',category='unknown',subject_role='unknown',expected_material_types_json=[],conditions_json=[{'condition_key':'C','description':'原条件','field_key':'unknown','operator':'unknown','expected':None,'unit':None,'source_refs':[]}],logic_json={'all':['C']},source_refs_json=[],phase='unknown',ambiguities_json=['历史待复核'],content_hash='old-hash'))
        conn.execute(insert(review_records).values(id='REV-legacy',project_id='PRJ-legacy',target_kind='requirement',target_id='REQ-legacy',target_revision=1,target_content_hash='old-hash',decision='confirm',note='历史记录',actor_id='tester',snapshot_id=None,created_at=now()))
    migrate(url)
    with db.engine.connect() as conn:
        row=conn.execute(select(requirements)).mappings().one()
        assert row['title']=='原始要求' and row['content_hash']=='old-hash'
        assert row['requirement_domain']==row['handling_type']=='unknown' and row['proof_forms_json']==[]
        assert conn.execute(select(review_records.c.id)).scalar()=='REV-legacy'
    settings=Settings(_env_file=None,database_url=url,storage_dir=tmp_path/'storage')
    service=RequirementService(db,settings)
    assert service.list('PRJ-legacy')['items']==[]
    assert service.list('PRJ-legacy',True)['items'][0]['review_state']=='stale'
    config=Config(str(PROJECT_ROOT/'backend/alembic.ini'));monkeypatch.setenv('ZB_DATABASE_URL',url)
    command.check(config)
    db.engine.dispose()


def test_request_replay_conflict_scope_and_null_validation(tender):
    env,pid,ids=tender;_,client,_=env
    accepted,body=accept(tender)
    for different in [{**body,'file_ids':ids[:1]},{**body,'scope':{'label':'different'}}]:
        response=client.post(f'/api/v1/projects/{pid}/requirement-extractions',json=different,headers={'Idempotency-Key':'extract'})
        assert response.status_code==409 and response.json()['error']['code']=='IDEMPOTENCY_CONFLICT'
    for invalid in [{**body,'scope':None},{**body,'scope':{'label':'x','requirement_domains':['eligibility']}},{**body,'file_ids':[]}]:
        assert client.post(f'/api/v1/projects/{pid}/requirement-extractions',json=invalid,headers={'Idempotency-Key':'invalid'}).status_code==422


def test_reconcile_over_limit_is_visible_and_never_discards_candidates(tender):
    env,pid,ids=tender;db,_,settings=env
    settings=settings.model_copy(update={'requirement_batch_blocks':1,'requirement_merge_blocks':1})
    adapter=CrossChapterAdapter(ids[0]);service=RequirementService(db,settings,factory(adapter))
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'limit','tester')
    run(tender,service)
    result=listing(tender)
    assert 'reconcile' not in adapter.phases and result['total']==5
    assert '超过合并批次限制' in ''.join(result['extraction']['questions'])
    assert len([r for r in result['items'] if r['title'].startswith('Q01')])==2


def test_atomic_publish_rejects_newer_request_after_reconciliation(tender):
    env,pid,ids=tender;db,_,settings=env
    settings=settings.model_copy(update={'requirement_batch_blocks':1})
    class LateReconcile(CrossChapterAdapter):
        def invoke(self,operation,prompt,payload,images):
            raw=super().invoke(operation,prompt,payload,images)
            if payload.get('phase')=='reconcile':force_new_generation(tender,'new-after-model')
            return raw
    service=RequirementService(db,settings,factory(LateReconcile(ids[0])))
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'old','tester')
    run(tender,service)
    old=JobStore(db).get(accepted['job_id'])
    assert old['state']=='failed' and old['output']['published_current'] is False
    assert old['output']['candidates'] and old['error']['code']=='VERSION_CONFLICT'
    assert listing(tender)['total']==0
    run(tender);assert listing(tender)['total']>0


def test_batch_cannot_cite_different_block_from_global_snapshot(tender):
    env,pid,ids=tender;db,_,settings=env
    context=EvidenceContext(db,settings,pid,ids,'tender')
    settings=settings.model_copy(update={'requirement_batch_blocks':1})
    def mutate(data,payload):
        first=payload['blocks'][0]
        other=next(b for b in context.blocks.values() if b['file_id']!=first['file_id'] and b['text']==first['text'])
        data['candidates'][0]['source_refs']=[{'block_id':other['block_id'],'quote':other['text']}]
    service=RequirementService(db,settings,factory(RecordingAdapter(mutate=mutate)))
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'foreign-batch','tester')
    run(tender,service)
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='AI_OUTPUT_INVALID'
    assert listing(tender)['total']==0


def test_unreadable_tender_preserves_previous_list(tender):
    env,pid,_=tender;db,client,settings=env
    accept(tender);run(tender);before=listing(tender)
    response=client.post(f'/api/v1/projects/{pid}/files',files={'file':('unread.png',(SAMPLES/'initial/01_营业执照_模拟.png').read_bytes())},data={'source_kind':'tender'},headers={'Idempotency-Key':'image'})
    fid=response.json()['file_id'];parser=ParseService(db,settings);parser.request(fid,{},'image-parse','tester')
    run_once(JobStore(db),{'parse':parser.handle})
    body=ExtractionRequest(file_ids=[fid],expected_input_revision=2)
    with pytest.raises(DomainError) as error:
        RequirementService(db,settings).request(pid,body,'unread','tester')
    assert error.value.code=='AI_OUTPUT_INVALID'
    assert listing(tender)==before


def test_overlong_block_rejected_before_enqueue(tender):
    env,pid,ids=tender;db,_,settings=env
    settings=settings.model_copy(update={'requirement_batch_chars':20})
    with pytest.raises(DomainError) as error:
        RequirementService(db,settings).request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'limit-chars','tester')
    assert error.value.code=='AI_INPUT_LIMIT'
    with db.engine.connect() as conn:assert not list(conn.execute(select(jobs).where(jobs.c.kind=='extract_requirements')))


def test_review_request_changes_preserves_history_and_input_revision(tender):
    env,pid,_=tender;db,client,settings=env
    accept(tender);run(tender);item=listing(tender)['items'][0]
    body={'target_kind':'requirement','target_id':item['requirement_id'],'target_revision':1,'expected_input_revision':2,'decision':'confirm','note':''}
    for key,decision in [('confirm','confirm'),('change','request_changes')]:
        response=client.post(f'/api/v1/projects/{pid}/reviews',json={**body,'decision':decision},headers={'Idempotency-Key':key})
        assert response.status_code==200,response.text
    assert listing(tender)['items'][0]['review_state']=='pending'
    assert client.get(f'/api/v1/projects/{pid}').json()['input_revision']==2
    with db.engine.connect() as conn:assert len(list(conn.execute(select(review_records))))==2
    with pytest.raises(DomainError):RequirementService(db,settings).confirmed_for_verification(pid,[item['requirement_id']])


def test_new_publication_reuses_only_dependency_compatible_completed_batches(tender):
    """New snapshot/revision, same immutable extraction dependencies; no fake hash."""
    case,pid,ids=tender;db,client,settings=case
    settings=settings.model_copy(update={'requirement_batch_blocks':1,'requirement_reuse_compatible':True})
    adapter=RecordingAdapter();service=RequirementService(db,settings,factory(adapter))
    first=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'first-compatible','tester')
    run(tender,service);old=JobStore(db).get(first['job_id']);assert old['state']=='succeeded'
    second=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=2),'second-compatible','tester')
    with db.engine.connect() as c:
        new=c.execute(select(jobs).where(jobs.c.id==second['job_id'])).mappings().one()
        previous=c.execute(select(jobs).where(jobs.c.id==first['job_id'])).mappings().one()
    assert new['input_json']['snapshot_hash']!=previous['input_json']['snapshot_hash']
    assert new['input_json']['reused_extraction_parent']['job_id']==first['job_id']
    replay=RecordingAdapter();service.workflow_factory=factory(replay);run(tender,service)
    result=JobStore(db).get(second['job_id']);assert result['state']=='succeeded'
    assert not [call for call in replay.calls if call.get('phase')!='reconcile']
    assert result['output']['coverage']['complete']
    # Changing a model/output setting cannot borrow the old extraction.
    changed=RequirementService(db,settings.model_copy(update={'model_max_tokens':settings.model_max_tokens+1}))
    third=changed.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=3),'changed-config','tester')
    with db.engine.connect() as c:row=c.execute(select(jobs).where(jobs.c.id==third['job_id'])).mappings().one()
    assert row['input_json']['reused_extraction_parent'] is None


def test_refinement_retains_prior_conditions_and_joins_validated_source_coverage(tender):
    """A second partial read cannot erase previous conditions or reader progress."""
    from app.ai.input import EvidenceContext
    from app.ai import validators
    from app.services.requirement_pipeline import condition_identity
    case,pid,ids=tender;context=EvidenceContext(case[0],case[2],pid,ids,'tender')
    blocks=list(context.blocks);target=blocks[-1]
    good=json.loads(MockWorkflowAdapter().invoke('wf01','',{'blocks':list(context.blocks.values())},()))
    def refers(candidate,bid):return any(r['block_id']==bid for refs in [candidate['source_refs']]+[c['source_refs'] for c in candidate['conditions']] for r in refs)
    previous=deepcopy(good);previous['candidates']=[c for c in previous['candidates'] if not refers(c,target)]
    previous['processed_block_ids']=[bid for bid in blocks if bid!=target];previous['unresolved_block_ids']=[target]
    fresh=deepcopy(good);fresh['candidates']=[c for c in fresh['candidates'] if refers(c,target)]
    fresh['processed_block_ids']=[target];fresh['unresolved_block_ids']=[bid for bid in blocks if bid!=target]
    validators.requirements(previous,context);validators.requirements(fresh,context)
    combined=RequirementService._combine_refinement(previous,fresh,context)
    assert set(combined['processed_block_ids'])==set(blocks) and not combined['unresolved_block_ids']
    assert combined['candidates'][:len(previous['candidates'])]==previous['candidates']
    assert combined['questions'] and any('分歧' in q for q in combined['questions'])
    broken=deepcopy(fresh);broken['candidates'][0]['source_refs'][0]['quote']='invented quote'
    with pytest.raises(DomainError):RequirementService._combine_refinement(previous,broken,context)

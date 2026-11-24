"""Performance boundaries and direct intake transactions, not model accuracy.

Real acceptance is separate. These cases exercise honest missing context,
lossless planning, live-intent coalescing, durable advancement and failure retry.
"""
import json,time
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import select
from app.models import jobs,projects
from app.schemas.core import ProjectCreate
from app.schemas.requirements import ExtractionRequest
from app.settings import Settings
from app.services.requirement_planner import plan
from app.services.common import DomainError
from app.services.requirements import RequirementService
from app.services.tender_intakes import TenderIntakeService
from app.services.parsing import ParseService
from app.services.verification_rules import compare
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from test_s02 import env,validate
from test_s06 import tender,RecordingAdapter,factory
from test_s04 import SAMPLES


def test_planner_keeps_all_sources_and_explicit_hard_budget():
    settings=Settings(_env_file=None)
    blocks={}
    for i in range(400):
        blocks[str(i)]={'block_id':str(i),'file_id':'f','parse_job_id':'p','page_index':i//20+1,'method':'ocr' if i%2 else 'native_text','native_anchor':None,'text':'重复页眉' if i%10==0 else '完整约束、例外与条件'*8}
    result=plan(blocks,settings)
    assert [k for ids in result['batches'] for k in ids]==list(blocks)
    assert len(result['batches'])<50 and result['deduplication_applied'] is False
    assert result['exact_repeat_occurrences_observed']>0
    assert all(m['block_count']<=128 and m['text_chars']<=16000 for m in result['batch_metrics'])
    blocks['0']['text']='x'*16001
    with pytest.raises(DomainError,match='未截断'):plan(blocks,settings)


def test_draft_has_no_fake_context_and_time_never_admits_or_blocks(env):
    _,client,_=env
    response=client.post('/api/v1/projects',json={'name':'仅提取招标要求'},headers={'Idempotency-Key':'draft'})
    assert response.status_code==201,response.text
    p=response.json();validate('Project',p)
    assert all(p['context'][k] is None for k in ('bidder_name','project_leader','deadline'))
    condition={'operator':'gte_context_date','expected':'deadline_date','field_key':'valid_until','unit':None}
    assert compare(condition,'2026-01-01',None,p['context'])=='unknown'
    # Historical dates are accepted as data; no current-date comparison gates API.
    assert client.patch('/api/v1/projects/'+p['project_id'],json={'expected_input_revision':1,'context':{**p['context'],'deadline':'2000-01-01T00:00:00Z'}},headers={'Idempotency-Key':'past'}).status_code==200


def test_direct_intake_read_never_starts_work_and_worker_recovers(env):
    db,client,s=env;blob=(SAMPLES/'output/pdf/模拟招标要求.pdf').read_bytes()
    def start():return client.post('/api/v1/tender-intakes',files={'file':('招标.pdf',blob)},headers={'Idempotency-Key':'intake'})
    first=start();assert first.status_code==202,first.text
    state=first.json();pid=state['project_id'];parser_id=state['intake']['job_id']
    assert start().json()['intake']['job_id']==parser_id
    service=TenderIntakeService(db,s);store=JobStore(db)
    for _ in range(3):assert client.get(f'/api/v1/projects/{pid}/tender-intake').json()['intake']['stage']=='parsing'
    with db.engine.connect() as c:assert len(c.execute(select(jobs)).all())==1
    run_once(store,{'parse':ParseService(db,s).handle})
    assert service.get(pid)['intake']['stage']=='waiting_extraction'
    service.advance();service.advance()
    extraction_id=service.get(pid)['intake']['job_id']
    with db.engine.connect() as c:assert len(c.execute(select(jobs)).all())==2
    run_once(store,{'extract_requirements':RequirementService(db,s).handle})
    assert service.get(pid)['intake']['stage']=='completed'
    job=store.get(extraction_id);assert job['output']['coverage']['complete']
    assert start().json()['intake']['job_id']==extraction_id
    assert client.get(f'/api/v1/projects/{pid}/requirements').json()['total']>0


def test_live_extraction_intents_coalesce_without_retiring_old_job(tender):
    env,pid,ids=tender;db,_,s=env;service=RequirementService(db,s)
    body=ExtractionRequest(file_ids=ids,expected_input_revision=1,strategy='semantic_v2')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda key:service.request(pid,body,key,'tester'),['a','b']))
    assert results[0]['job_id']==results[1]['job_id']
    other=body.model_copy(update={'file_ids':[ids[0]]})
    with pytest.raises(DomainError) as rejected:service.request(pid,other,'changed','tester')
    assert rejected.value.code=='INPUT_NOT_READY'
    with db.engine.connect() as c:assert c.execute(select(projects.c.latest_requirement_job_id).where(projects.c.id==pid)).scalar()==results[0]['job_id']


def test_parallel_failure_keeps_valid_indexed_checkpoints_and_retry(tender,monkeypatch):
    env,pid,ids=tender;db,_,s=env
    import app.services.requirement_planner as planner
    original=planner.plan
    def small_fixture_plan(blocks,settings):
        p=original(blocks,settings);p['batches']=[[k] for k in blocks];return p
    monkeypatch.setattr(planner,'plan',small_fixture_plan)
    service=RequirementService(db,s)
    body=ExtractionRequest(file_ids=ids,expected_input_revision=1,strategy='semantic_v2')
    accepted=service.request(pid,body,'parallel','tester');store=JobStore(db)
    with db.engine.connect() as c:source=c.execute(select(jobs.c.input_json).where(jobs.c.id==accepted['job_id'])).scalar()['snapshot']['batches']
    fail=source[0][0];seen=[]
    class FailedFirst(RecordingAdapter):
        def invoke(self,operation,prompt,payload,images):
            bid=payload['blocks'][0]['block_id'];seen.append(bid)
            if bid==fail:
                time.sleep(.05);raise DomainError('AI_UPSTREAM_FAILED','事务故障测试',503)
            return super().invoke(operation,prompt,payload,images)
    service.workflow_factory=factory(FailedFirst());run_once(store,{'extract_requirements':service.handle})
    failed=store.get(accepted['job_id']);assert failed['state']=='failed'
    checkpoints=failed['output']['batch_checkpoints'];assert checkpoints and '0' not in checkpoints
    old=set(checkpoints)
    child=store.retry(accepted['job_id'],'retry-parallel','tester');recorder=RecordingAdapter();service.workflow_factory=factory(recorder)
    run_once(store,{'extract_requirements':service.handle});result=store.get(child['job_id']);assert result['state']=='succeeded'
    for index in old:
        assert not any(set(x['block_id'] for x in call['blocks'])==set(source[int(index)]) for call in recorder.calls if not call.get('phase'))
    assert result['output']['coverage']['complete'] and result['output']['performance']['reused_batch_checkpoints']==len(old)


def test_compact_wire_keys_preserve_exact_public_sources_and_reject_foreign_keys(tender):
    from app.ai.fragments import CompactRequirementReferences
    from app.ai.input import EvidenceContext
    env,pid,ids=tender;db,_,s=env;context=EvidenceContext(db,s,pid,ids,'tender')
    codec=CompactRequirementReferences(context);wire=codec.payload()
    assert [b['text'] for b in wire['blocks']]==[b['text'] for b in context.blocks.values()]
    assert all('block_id' not in b for b in wire['blocks'])
    first=next(iter(codec.mapping));data={'processed_block_ids':list(codec.block_keys),'unresolved_block_ids':[],
        'candidates':[{'source_refs':[{'fragment_key':first}]}]}
    decoded=codec.decode(data)
    assert decoded['processed_block_ids']==list(context.blocks)
    ref=decoded['candidates'][0]['source_refs'][0]
    assert ref['quote'] in context.blocks[ref['block_id']]['text']
    data['processed_block_ids']=['B-foreign']
    with pytest.raises(DomainError):codec.decode(data)


def test_edited_intake_requires_explicit_current_basis_and_coalesces_resume(env):
    """Parse → project edit → visible advance error → explicit versioned resume."""
    db,client,s=env
    started=client.post('/api/v1/tender-intakes',files={'file':('招标.pdf',(SAMPLES/'output/pdf/模拟招标要求.pdf').read_bytes())},headers={'Idempotency-Key':'edit-intake'}).json();pid=started['project_id']
    store=JobStore(db);service=TenderIntakeService(db,s)
    run_once(store,{'parse':ParseService(db,s).handle})
    client.patch('/api/v1/projects/'+pid,json={'expected_input_revision':1,'scope':{'label':'编辑后的范围'}},headers={'Idempotency-Key':'edit-basis'})
    service.advance();r=service.get(pid)['intake'];assert r['advance_error']['code']=='VERSION_CONFLICT'
    endpoint=f'/api/v1/projects/{pid}/tender-intake/resume'
    assert client.post(endpoint,json={},headers={'Idempotency-Key':'no-confirm'}).status_code==409
    assert client.post(endpoint,json={'expected_input_revision':1},headers={'Idempotency-Key':'stale-confirm'}).status_code==409
    body={'expected_input_revision':2};headers={'Idempotency-Key':'confirmed-resume'}
    first=client.post(endpoint,json=body,headers=headers);assert first.status_code==202,first.text
    second=client.post(endpoint,json=body,headers=headers);assert second.status_code==202,second.text
    assert first.json()['intake']['job_id']==second.json()['intake']['job_id']
    with db.engine.connect() as c:assert len(c.execute(select(jobs).where(jobs.c.kind=='extract_requirements')).all())==1


@pytest.mark.parametrize('state',['pass','fail'])
def test_model_cannot_decide_against_unconfigured_identity(monkeypatch,state):
    """Isolate post-model semantic guard; source admission has its own tests."""
    from types import SimpleNamespace
    from app.ai import validators
    monkeypatch.setattr(validators,'check_inputs',lambda *args:None)
    monkeypatch.setattr(validators,'refs',lambda *args,**kwargs:None)
    context=SimpleNamespace(business_context={'bidder_name':None},blocks={'b':{'method':'native_text'}})
    ref={'material_id':'m','fact_id':'f','block_id':'b','quote':'原文主体'}
    material={'material_id':'m','facts':[{'fact_id':'f','field_key':'entity_name','extraction_state':'clear','source_refs':[{'block_id':'b','quote':'原文主体'}]}]}
    requirement={'requirement_id':'r','conditions':[{'condition_key':'c','operator':'eq_context','expected':'bidder_name','field_key':'entity_name'}]}
    data={'requirement_id':'r','check_state':'needs_review','condition_results':[{'condition_key':'c','state':state,'evidence_refs':[ref]}]}
    with pytest.raises(DomainError,match='未配置的上下文'):validators.check(data,context,requirement,[material],{'c':'unknown'},{})


@pytest.mark.parametrize('parallelism',[1,4])
def test_configured_batch_parallelism_is_observed_and_publishes_once(tender,monkeypatch,parallelism):
    """Measure overlapping model reads; this is not real provider throughput QA."""
    from threading import Lock
    import app.services.requirement_planner as planner
    original=planner.plan
    def independent_fixture_batches(blocks,settings):
        p=original(blocks,settings);p['batches']=[[k] for k in blocks];return p
    monkeypatch.setattr(planner,'plan',independent_fixture_batches)
    env,pid,ids=tender;db,_,settings=env
    settings=settings.model_copy(update={'requirement_semantic_concurrency':parallelism})
    active=0;peak=0;lock=Lock()
    class ObservedReads(RecordingAdapter):
        def invoke(self,operation,prompt,payload,images):
            nonlocal active,peak
            if payload.get('phase')=='reconcile':return super().invoke(operation,prompt,payload,images)
            with lock:active+=1;peak=max(peak,active)
            try:
                time.sleep(.08)
                return super().invoke(operation,prompt,payload,images)
            finally:
                with lock:active-=1
    service=RequirementService(db,settings,factory(ObservedReads()))
    accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1,strategy='semantic_v2'),'observed-width','tester')
    store=JobStore(db);run_once(store,{'extract_requirements':service.handle})
    result=store.get(accepted['job_id']);assert result['state']=='succeeded',result['error']
    assert peak==min(parallelism,result['output']['performance']['planned_batches'])
    assert result['output']['performance']['concurrency']==parallelism
    assert result['output']['published_input_revision']==2
    assert result['output']['coverage']['complete']


def test_batch_parallelism_environment_bounds():
    from pydantic import ValidationError
    assert Settings(_env_file=None).requirement_semantic_concurrency==4
    for value in (1,4,16):
        assert Settings(_env_file=None,requirement_semantic_concurrency=value).requirement_semantic_concurrency==value
    for value in (0,17):
        with pytest.raises(ValidationError):Settings(_env_file=None,requirement_semantic_concurrency=value)


def test_resume_does_not_adopt_input_changed_after_confirmation(env,monkeypatch):
    """Concurrent edits after confirmation cannot silently rebase resumed intake."""
    from sqlalchemy import update
    db,client,s=env
    started=client.post('/api/v1/tender-intakes',files={'file':('招标.pdf',(SAMPLES/'output/pdf/模拟招标要求.pdf').read_bytes())},headers={'Idempotency-Key':'race-intake'}).json()
    pid=started['project_id'];service=TenderIntakeService(db,s)
    run_once(JobStore(db),{'parse':ParseService(db,s).handle})
    with db.transaction() as c:c.execute(update(projects).where(projects.c.id==pid).values(input_revision=2))
    service.advance()
    original=service._patch
    def concurrent_edit(project_id,fid,patch):
        if patch.get('advance_error','unset') is None:
            with db.transaction() as c:c.execute(update(projects).where(projects.c.id==pid).values(input_revision=3))
        return original(project_id,fid,patch)
    monkeypatch.setattr(service,'_patch',concurrent_edit)
    state=service.resume(pid,'confirmed-race','tester',expected_input_revision=2)
    assert state['intake']['advance_error']['code']=='VERSION_CONFLICT'
    assert state['intake']['extraction_job_id'] is None
    with db.engine.connect() as c:assert not c.execute(select(jobs.c.id).where(jobs.c.kind=='extract_requirements')).first()

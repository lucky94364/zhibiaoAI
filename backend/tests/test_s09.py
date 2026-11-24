"""S09 transaction/source/recovery tests; fixture model output is explicitly mock.

Real end-to-end calls are separate in accept_s09.py. These tests never certify
fixture image contents or mark needs_review artifacts usable for a demo.
"""
from copy import deepcopy
import json
import pytest
from sqlalchemy import select,update,insert,func
from app.models import files,jobs,projects,materials,supplement_operations,check_results,requirements
from app.services.supplements import SupplementService
from app.services.materials import MaterialService
from app.services.verifications import VerificationService
from app.services.requirements import RequirementService,basis,candidate_view
from app.services.common import DomainError,now
from app.schemas.requirements import ReviewRequest
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from app.ai.port import Workflow
from app.services import verification_rules as rules
from test_s02 import env,validate
from test_s08 import ready,request as verify_request,run as verify_run,matrix
from test_s07 import Adapter
from test_s04 import SAMPLES


@pytest.fixture
def case(ready):
    (db,client,s),pid=ready
    # Use the actual installed OCR provider so the full-parse readiness gate is
    # tested; model semantics remain explicitly simulated in this file.
    s.ocr_provider='tesseract'
    # Add independently reviewed transaction fixture requirements, not real
    # business assertions. No gold or expected-results input is read.
    with db.transaction() as c:
        p=c.execute(select(projects).where(projects.c.id==pid)).mappings().one()
        original=c.execute(select(requirements).where(requirements.c.requirement_id=='REQ-0')).mappings().one()
        for rid,kind,field in [('REQ-financial','financial_report','report_year'),('REQ-person','personnel_certificate','expiry_date')]:
            candidate=candidate_view(original);candidate.update(title='独立程序边界条款',expected_material_types=[kind]);candidate['conditions'][0]['field_key']=field
            RequirementService(db,s)._insert(c,pid,rid,1,candidate,original['extraction_job_id'],{'basis_hash':basis(p),'pins':{}})
    for rid in ['REQ-financial','REQ-person']:
        RequirementService(db,s).review(pid,ReviewRequest(target_kind='requirement',target_id=rid,target_revision=1,expected_input_revision=1,decision='confirm',note='程序边界fixture'),rid,'test')
    scope=['REQ-0','REQ-financial','REQ-person','REQ-2','REQ-3'];verify_request(ready,ids=scope);verify_run(ready)
    return ready


def upload(case,key='new',sample='supplement/01_负责人证书_有效_模拟.png',content=None):
    (db,client,s),pid=case;path=SAMPLES/sample
    r=client.post(f'/api/v1/projects/{pid}/files',files={'file':(path.name,content if content is not None else path.read_bytes())},data={'source_kind':'material'},headers={'Idempotency-Key':key})
    assert r.status_code==201,r.text;return r.json()['file_id']


def accept(case,ids,key='sup',target=None):
    (db,client,s),pid=case;revision=client.get('/api/v1/projects/'+pid).json()['input_revision']
    body={'operation':'replace' if target else 'add','new_file_ids':ids,'target_file_id':target,'expected_input_revision':revision,'reason':'明确模拟补材事务测试'}
    r=client.post(f'/api/v1/projects/{pid}/supplements',json=body,headers={'Idempotency-Key':key})
    assert r.status_code==202,r.text;validate('SupplementOperation',r.json());return r.json(),body


def service(case,kind='personnel_certificate',broken=None,verify=None,callback=None):
    (db,client,s),pid=case
    def mutate(output,payload):
        for o in output['visual_observations']:o['observation']='测试公司'
        for m in output['material_candidates']:
            m.update(material_type=kind,labels=[kind],entity_name='测试公司')
            for fact in m['facts']:fact.update(raw_value='测试公司',normalized_value='测试公司')
        if broken:broken(output,payload)
    adapter=Adapter(mutate=mutate,callback=callback)
    ms=MaterialService(db,s,workflow_factory=lambda s,c:Workflow.for_testing(s,c,adapter))
    return SupplementService(db,s,material_service=ms,verification_service=verify),adapter


def run(case,svc=None):
    svc=svc or service(case)[0];run_once(JobStore(case[0][0]),{'supplement':svc.handle})


def operation(case,oid):
    r=case[0][1].get('/api/v1/supplements/'+oid);assert r.status_code==200,r.text
    validate('SupplementOperation',r.json());return r.json()


def test_pending_isolation_add_impacts_missing_and_reuses_exact_confirmation(case):
    (db,client,s),pid=case;old=matrix(case);unchanged=next(i for i in old['items'] if i['requirement_id']=='REQ-financial')
    response=client.post(f'/api/v1/projects/{pid}/reviews',json={'target_kind':'check','target_id':unchanged['result']['check_id'],'target_revision':None,'expected_input_revision':1,'decision':'confirm','note':'只复核旧结果'},headers={'Idempotency-Key':'old-review'})
    assert response.status_code==200,response.text
    old=matrix(case);fid=upload(case)
    assert matrix(case)==old  # Upload is not an effective input.
    accepted,body=accept(case,[fid]);assert matrix(case)==old
    assert client.post(f'/api/v1/projects/{pid}/supplements',json=body,headers={'Idempotency-Key':'sup'}).json()==accepted
    svc,adapter=service(case);run(case,svc);op=operation(case,accepted['operation_id'])
    assert op['state']=='completed',op
    assert adapter.calls==1 and op['details']['committed_revision']==2
    fresh=matrix(case);byid={i['requirement_id']:i for i in fresh['items']}
    assert byid['REQ-person']['result']['check_state']=='needs_review'
    assert 'REQ-person' in op['affected_requirement_ids']
    item=byid['REQ-financial'];assert item['binding_kind']=='reused' and item['validity']=='current'
    assert item['result']==unchanged['result'] and item['review_state']=='confirmed'
    assert item['review_record_id']==response.json()['review_id'] and 'original_snapshot=' in item['reuse_reason']
    assert client.post(f'/api/v1/projects/{pid}/supplements',json=body,headers={'Idempotency-Key':'sup'}).json()==accepted
    assert client.get('/api/v1/projects/'+pid).json()['input_revision']==2


def test_replace_preserves_history_and_does_not_ocr_unchanged(case):
    first=upload(case,'old');a,_=accept(case,[first],'initial');run(case)
    assert operation(case,a['operation_id'])['state']=='completed'
    (db,client,s),pid=case
    with db.engine.connect() as c:old_file=dict(c.execute(select(files).where(files.c.id==first)).mappings().one());parse_count=c.execute(select(func.count()).select_from(jobs).where(jobs.c.kind=='parse')).scalar()
    old_materials=client.get(f'/api/v1/projects/{pid}/materials').json()['items'];second=upload(case,'replacement')
    old_matrix=matrix(case);a,_=accept(case,[second],'replace',first);assert matrix(case)==old_matrix
    run(case);op=operation(case,a['operation_id']);assert op['state']=='completed',op
    with db.engine.connect() as c:
        prior=c.execute(select(files).where(files.c.id==first)).mappings().one();new=c.execute(select(files).where(files.c.id==second)).mappings().one()
        assert prior['active_state']=='superseded' and prior['sha256']==old_file['sha256'] and prior['current_parse_job_id']==old_file['current_parse_job_id']
        assert new['active_state']=='active' and new['version_no']==2 and new['logical_file_id']==prior['logical_file_id'] and new['replaces_file_id']==first
        assert c.execute(select(func.count()).select_from(jobs).where(jobs.c.kind=='parse')).scalar()==parse_count+1
        assert all(c.execute(select(materials.c.artifact_state).where(materials.c.id==m['material_id'])).scalar()=='superseded' for m in old_materials)
    changed=next(x for x in matrix(case)['items'] if x['requirement_id']=='REQ-person')
    assert changed['review_state']=='pending' and changed['result']['check_state']=='needs_review'


def test_failure_before_switch_keeps_old_matrix_and_active_files(case):
    before=matrix(case);fid=upload(case,content=b'broken image bytes');a,_=accept(case,[fid]);run(case)
    op=operation(case,a['operation_id']);assert op['state']=='failed' and op['error'],op
    assert matrix(case)==before
    with case[0][0].engine.connect() as c:assert c.execute(select(files.c.active_state).where(files.c.id==fid)).scalar()=='pending'


def test_incomplete_model_stage_does_not_publish_and_explicit_retry_reuses_parse(case):
    before=matrix(case);fid=upload(case);a,_=accept(case,[fid])
    def partial(o,p):o['processed_asset_ids']=[];o['unresolved_asset_ids']=[x['asset_id'] for x in p['visual_assets']]
    svc,adapter=service(case,broken=partial);run(case,svc);op=operation(case,a['operation_id'])
    assert op['state']=='failed' and matrix(case)==before
    (db,client,s),pid=case
    with db.engine.connect() as c:parse=c.execute(select(files.c.current_parse_job_id).where(files.c.id==fid)).scalar()
    retry=JobStore(db).retry(op['job_id'],'retry-stage','test');run(case)
    assert operation(case,a['operation_id'])['state']=='completed'
    with db.engine.connect() as c:assert c.execute(select(files.c.current_parse_job_id).where(files.c.id==fid)).scalar()==parse
    assert client.get('/api/v1/projects/'+pid).json()['input_revision']==2


def test_post_switch_failure_keeps_switch_and_unaffected_matrix_then_retry(case):
    (db,client,s),pid=case;before=matrix(case);fid=upload(case);a,_=accept(case,[fid])
    class Broken:
        def evaluate_requirement(self,*args):raise DomainError('AI_UPSTREAM_FAILED','明确上游故障测试')
    vs=VerificationService(db,s,lambda s,c:Broken());svc,_=service(case,verify=vs);run(case,svc)
    op=operation(case,a['operation_id']);assert op['state']=='recheck_failed',op
    during=matrix(case);byid={x['requirement_id']:x for x in during['items']}
    assert byid['REQ-person']['validity']=='stale' and byid['REQ-financial']['validity']=='current'
    assert byid['REQ-financial']['result']==next(x['result'] for x in before['items'] if x['requirement_id']=='REQ-financial')
    assert client.get('/api/v1/projects/'+pid).json()['input_revision']==2
    retry=JobStore(db).retry(op['job_id'],'retry-recheck','test');run(case)
    op=operation(case,a['operation_id']);assert op['state']=='completed',op
    assert client.get('/api/v1/projects/'+pid).json()['input_revision']==2
    assert not matrix(case)['has_stale']


def test_new_conflicting_subject_expands_previous_results(case):
    fid=upload(case);a,_=accept(case,[fid])
    def conflict(o,p):
        for v in o['visual_observations']:v['observation']='另一公司'
        for m in o['material_candidates']:
            m['entity_name']='另一公司'
            for f in m['facts']:f.update(raw_value='另一公司',normalized_value='另一公司')
    svc,_=service(case,broken=conflict);run(case,svc);op=operation(case,a['operation_id'])
    assert op['state']=='completed' and set(op['affected_requirement_ids'])=={'REQ-0','REQ-financial','REQ-person','REQ-2','REQ-3'}
    assert any('主体不匹配' in why for rs in op['details']['impact_reasons'].values() for why in rs)


def test_concurrent_input_change_fences_precommit_and_child_retry(case):
    (db,client,s),pid=case;fid=upload(case);a,_=accept(case,[fid])
    def change():
        with db.transaction() as c:c.execute(update(projects).where(projects.c.id==pid).values(input_revision=2))
    svc,_=service(case,callback=change);run(case,svc);op=operation(case,a['operation_id'])
    assert op['state']=='failed',op
    with db.engine.connect() as c:assert c.execute(select(files.c.active_state).where(files.c.id==fid)).scalar()=='pending'
    child=op['details']['children']['extract']
    with pytest.raises(DomainError):JobStore(db).retry(child,'direct-child','test')


def test_hard_rules_cannot_borrow_other_subject_or_bypass_missing_page():
    ref={'block_id':'B','quote':'另一个主体的过期证明'}
    def fact(key,value):return {'fact_id':key,'field_key':key,'normalized_value':value,'unit':None,'extraction_state':'clear','source_refs':[ref]}
    req={'conditions':[{'condition_key':'C','field_key':'expiry_date','operator':'gte_context_date','expected':'deadline_date','unit':None}],'logic':'C','ambiguities':[],'subject_role':'bidder'}
    mat={'material_id':'M','facts':[fact('entity_name','另一公司'),fact('expiry_date','2020-01-01')]}
    context={'bidder_name':'测试公司','deadline':'2026-11-30T01:00:00Z','timezone':'Asia/Shanghai'}
    out=rules.evaluate(req,[mat],context,{'B':{'method':'native_text','quality':{}}},{'M':['U']});assert out[0]['state']=='unknown'
    hard=[{'condition_key':'C','state':'fail','reason':'已知日期','evidence_refs':[{}]}]
    suggestion={'condition_results':[{'condition_key':'C','state':'fail','reason':'建议','evidence_refs':[{}]}],'conflicts':[],'issues':[]}
    assert rules.constrain(req,suggestion,hard,{'complete':False,'unresolved':True})['check_state']=='needs_review'
    suggestion['conflicts']=['图文冲突']
    assert rules.constrain(req,suggestion,hard,{'complete':True})['check_state']=='needs_review'


def test_restart_after_atomic_switch_never_switches_twice(case):
    """Lost parent after commit keeps old lease fenced and resumes only recheck."""
    (db,client,s),pid=case;fid=upload(case);a,_=accept(case,[fid]);svc,_=service(case)
    commit=svc._commit
    def crash(job,extracted):
        commit(job,extracted)
        raise KeyboardInterrupt()
    svc._commit=crash
    with pytest.raises(KeyboardInterrupt):run(case,svc)
    op=operation(case,a['operation_id']);assert op['state']=='recheck_failed'
    assert client.get('/api/v1/projects/'+pid).json()['input_revision']==2
    with db.engine.connect() as c:count=c.execute(select(func.count()).select_from(jobs).where(jobs.c.kind=='parse')).scalar()
    JobStore(db).retry(op['job_id'],'restart-parent','test')
    # The durable pre-crash queued child may be first; its old parent lease
    # rejects publication before any model call. Then the new parent resumes.
    run_once(JobStore(db),{'verify':VerificationService(db,s).handle,'supplement':service(case)[0].handle})
    run(case)
    assert operation(case,a['operation_id'])['state']=='completed'
    assert client.get('/api/v1/projects/'+pid).json()['input_revision']==2
    with db.engine.connect() as c:assert c.execute(select(func.count()).select_from(jobs).where(jobs.c.kind=='parse')).scalar()==count


def test_replacement_retires_duplicate_group_and_keeps_relation_history(case):
    """A replaced canonical source cannot keep its old evidence unit current."""
    from test_s07 import group
    (db,client,s),pid=case;fids=[upload(case,'leaf-1'),upload(case,'leaf-2')]
    a,_=accept(case,fids);run(case);assert operation(case,a['operation_id'])['state']=='completed'
    items=client.get(f'/api/v1/projects/{pid}/materials').json()['items']
    response=group(case,items,'duplicate_views',items[0]['material_id']);assert response.status_code==200,response.text
    old_group=response.json();verify_request(case,'after-group',ids=['REQ-0','REQ-financial','REQ-person','REQ-2','REQ-3']);verify_run(case)
    fid=upload(case,'replacement-group');a,_=accept(case,[fid],'replace-group',target=items[0]['file_ids'][0]);run(case)
    op=operation(case,a['operation_id']);assert op['state']=='completed',op
    assert old_group['material_id'] in op['details']['retired_material_ids']
    history=client.get(f'/api/v1/projects/{pid}/materials',params={'include_history':'true'}).json()['items']
    old=next(x for x in history if x['material_id']==old_group['material_id'])
    assert old['artifact_state']=='superseded' and old['group_members']==old_group['group_members']
    assert any('canonical' in reason for reasons in op['details']['impact_reasons'].values() for reason in reasons)

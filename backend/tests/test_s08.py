"""Deterministic S08 transaction/rule boundaries, not model accuracy acceptance.

Synthetic stored requirement rows stand for already reviewed fixtures. They are
never sent to real models here; real WF03 acceptance uses its own isolated runner.
"""
from copy import deepcopy
import json
import pytest
from sqlalchemy import insert,update,select,func
from app.models import projects,jobs,requirements,check_results,files,snapshots
from app.services.requirements import RequirementService,basis
from app.services.verifications import VerificationService
from app.services.common import now,new_id,DomainError
from app.schemas.requirements import ReviewRequest
from app.schemas.verifications import VerifyRequest
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from app.services import verification_rules as rules
from app.ai.port import Workflow
from test_s02 import env,create,validate


@pytest.fixture
def ready(env):
    db,client,s=env;pid=create(client)['project_id'];store=JobStore(db)
    extraction=store.enqueue(pid,'extract_requirements',{},'fixture')
    def seed(job,progress):
        with db.transaction() as c:
            p=c.execute(select(projects).where(projects.c.id==pid)).mappings().one()
            for i,handling in enumerate(['evidence','response','future_obligation','unknown']):
                candidate={'title':'明确标注的事务测试条款','category':'eligibility','requirement_domain':'supplier','handling_type':handling,
                    'proof_forms':[],'subject_role':'bidder','expected_material_types':['business_license'],'phase':'bid','ambiguities':[],
                    'conditions':[{'condition_key':'C1','description':'测试主体','field_key':'entity_name','operator':'semantic','expected':None,'unit':None,'source_refs':[]}],
                    'logic':'C1','source_refs':[]}
                RequirementService(db,s)._insert(c,pid,f'REQ-{i}',1,candidate,job['id'],{'basis_hash':basis(p),'pins':{}})
            c.execute(update(projects).where(projects.c.id==pid).values(current_requirement_job_id=job['id']))
        return {'extraction_job_id':job['id'],'provider':'mock','is_simulated':True,'scope':{},'coverage':{'complete':False,'unresolved_block_ids':['BLK-fixture']},'questions':['测试覆盖缺口'],'snapshot_hash':'fixture'}
    run_once(store,{'extract_requirements':seed})
    service=RequirementService(db,s)
    for i in range(4):service.review(pid,ReviewRequest(target_kind='requirement',target_id=f'REQ-{i}',target_revision=1,expected_input_revision=1,decision='confirm',note='仅确定性事务测试'),f'r{i}','test')
    return env,pid


def request(case,key='v',ids=None):
    env,pid=case;client=env[1];body={'requirement_ids':ids or ['REQ-0','REQ-1','REQ-2','REQ-3'],'expected_input_revision':client.get('/api/v1/projects/'+pid).json()['input_revision']}
    response=client.post(f'/api/v1/projects/{pid}/verifications',json=body,headers={'Idempotency-Key':key})
    assert response.status_code==202,response.text
    validate('JobAccepted',response.json());return response.json(),body


def run(case,service=None):
    (db,_,s),_=case;run_once(JobStore(db),{'verify':(service or VerificationService(db,s)).handle})


def matrix(case):
    response=case[0][1].get('/api/v1/projects/'+case[1]+'/checks');assert response.status_code==200,response.text
    validate('CheckMatrix',response.json());return response.json()


def test_api_worker_scope_actions_and_review_only(ready):
    (db,client,s),pid=ready;accepted,body=request(ready)
    assert client.post(f'/api/v1/projects/{pid}/verifications',json=body,headers={'Idempotency-Key':'v'}).json()==accepted
    run(ready);job=JobStore(db).get(accepted['job_id']);assert job['state']=='succeeded',job
    result=matrix(ready);assert len(result['items'])==4 and not result['has_stale']
    assert result['coverage']['requirement_extraction']['coverage']['complete'] is False
    assert [x['action_state'] for x in result['items'] if x['result'] is None]==['awaiting_response','future_reminder','awaiting_clarification']
    item=next(x for x in result['items'] if x['result']);state=item['result']['check_state']
    body={'target_kind':'check','target_id':item['result']['check_id'],'target_revision':None,'expected_input_revision':1,'decision':'confirm','note':'只确认结果复核信息'}
    a=client.post(f'/api/v1/projects/{pid}/reviews',json=body,headers={'Idempotency-Key':'review-check'});assert a.status_code==200,a.text
    assert client.post(f'/api/v1/projects/{pid}/reviews',json=body,headers={'Idempotency-Key':'review-check'}).json()==a.json()
    fresh=matrix(ready)['items'][0];assert fresh['review_state']=='confirmed' and fresh['result']['check_state']==state
    body['target_id']='REQ-1';assert client.post(f'/api/v1/projects/{pid}/reviews',json=body,headers={'Idempotency-Key':'action-review'}).status_code==409
    with db.engine.connect() as c:assert c.execute(select(func.count()).select_from(check_results)).scalar()==1


def test_late_request_and_stale_matrix_do_not_replace(ready):
    (db,client,s),pid=ready;first,_=request(ready,'first');run(ready);old=matrix(ready)
    second,_=request(ready,'second');third,_=request(ready,'third');run(ready)
    assert JobStore(db).get(second['job_id'])['state']=='failed'
    assert matrix(ready)==old
    run(ready);assert matrix(ready)['verification_job_id']==third['job_id']
    p=client.get('/api/v1/projects/'+pid).json();context=p['context'];context['bidder_name']='变更测试主体'
    assert client.patch('/api/v1/projects/'+pid,json={'expected_input_revision':1,'context':context},headers={'Idempotency-Key':'change'}).status_code==200
    stale=matrix(ready);assert stale['has_stale'] and all(x['validity']=='stale' for x in stale['items'])
    assert stale['verification_job_id'] is None


def test_lease_and_input_change_during_model_is_fenced(ready):
    (db,client,s),pid=ready;request(ready)
    class Change:
        def invoke(self,op,prompt,payload,images):
            with db.transaction() as c:c.execute(update(projects).where(projects.c.id==pid).values(input_revision=2))
            r=payload['requirement'];return json.dumps({'requirement_id':r['requirement_id'],'check_state':'needs_review','condition_results':[{'condition_key':'C1','state':'unknown','reason':'测试','evidence_refs':[]}],'conflicts':[],'issues':[],'supplement_requests':[]})
    svc=VerificationService(db,s,lambda s,c:Workflow.for_testing(s,c,Change()));run(ready,svc)
    with db.engine.connect() as c:assert c.execute(select(func.count()).select_from(check_results)).scalar()==0
    assert matrix(ready)['items']==[]


def test_failure_keeps_old_matrix_and_retry_is_latest_fenced(ready):
    (db,client,s),pid=ready;request(ready,'good');run(ready);old=matrix(ready)
    bad,_=request(ready,'bad')
    class Broken:
        def evaluate_requirement(self,*args):raise DomainError('AI_UPSTREAM_FAILED','明确测试上游异常')
    run(ready,VerificationService(db,s,lambda s,c:Broken()))
    assert matrix(ready)==old
    retry=JobStore(db).retry(bad['job_id'],'r','test');run(ready)
    assert JobStore(db).get(retry['job_id'])['state']=='succeeded'
    newer,_=request(ready,'newer')
    with pytest.raises(DomainError):JobStore(db).retry(bad['job_id'],'different','test')


def test_complete_publication_replay_no_duplicate_rows(ready):
    (db,client,s),pid=ready;accepted,_=request(ready);store=JobStore(db);job=store.claim();svc=VerificationService(db,s)
    first=svc.handle(job,lambda x:None);second=svc.handle(job,lambda x:None)
    assert second['replayed_publication'] and second['result_bindings']==first['result_bindings']
    with db.engine.connect() as c:assert c.execute(select(func.count()).select_from(check_results)).scalar()==1
    store.finish(job['id'],job['claim_token'],output=second)


def test_parse_failure_is_unknown_not_missing(ready):
    (db,_,s),pid=ready
    with db.transaction() as c:
        c.execute(insert(files).values(id='DOC-failed',project_id=pid,logical_file_id='LFILE-failed',version_no=1,source_kind='material',original_name='license-supported.pdf',relative_path='license',sha256='a'*64,storage_key='objects/'+'a'*64,active_state='active',parse_state='failed'))
    accepted,_=request(ready,ids=['REQ-0']);run(ready);item=matrix(ready)['items'][0]
    assert JobStore(db).get(accepted['job_id'])['state']=='succeeded'
    assert item['result']['check_state']=='needs_review' and any('解析' in x for x in item['result']['issues'])
    assert item['action_state']=='awaiting_clarification'
    body={'target_kind':'check','target_id':item['result']['check_id'],'target_revision':None,'expected_input_revision':1,'decision':'confirm','note':'复核并未解决解析失败'}
    response=ready[0][1].post(f'/api/v1/projects/{pid}/reviews',json=body,headers={'Idempotency-Key':'review-unclear'})
    assert response.status_code==200,response.text
    after=matrix(ready)['items'][0]
    assert after['review_state']=='confirmed' and after['action_state']=='awaiting_clarification' and after['result']['check_state']=='needs_review'


def test_unconfirmed_requirement_and_scope_reject(ready):
    (db,client,s),pid=ready
    RequirementService(db,s).review(pid,ReviewRequest(target_kind='requirement',target_id='REQ-0',target_revision=1,expected_input_revision=1,decision='request_changes',note='需修订'),'change','test')
    response=client.post(f'/api/v1/projects/{pid}/verifications',json={'requirement_ids':['REQ-0'],'expected_input_revision':1},headers={'Idempotency-Key':'no'})
    assert response.status_code==409 and response.json()['error']['code']=='REQUIREMENT_UNCONFIRMED'
    with pytest.raises(ValueError):VerifyRequest(requirement_ids=['R'],recheck_requirement_ids=['OUTSIDE'],expected_input_revision=1)


def condition(field='expiry_date',operator='gte_context_date',expected='deadline_date',unit=None):
    return {'condition_key':'C','field_key':field,'operator':operator,'expected':expected,'unit':unit}


def test_date_subject_amount_year_unknown_units_and_no_opening_guess():
    ctx={'deadline':'2026-11-30T01:00:00Z','timezone':'Asia/Shanghai','bidder_name':'测试公司','project_leader':'甲'}
    assert rules.compare(condition(),'2026-11-29',None,ctx)=='fail'
    assert rules.compare(condition(),'2026-11-30',None,ctx)=='pass'
    assert rules.compare(condition(expected='opening_date'),'2026-11-30',None,ctx)=='unknown'
    assert rules.compare(condition('entity_name','eq_context','bidder_name'),'另一公司',None,ctx)=='fail'
    assert rules.compare(condition('contract_amount','gte',100,'万元'),99,'元',ctx)=='unknown'
    assert rules.compare(condition('contract_amount','gte',100,'万元'),99,'万元',ctx)=='fail'
    assert rules.compare(condition('report_year','eq',2025),2024,None,ctx)=='fail'
    assert rules.compare(condition('report_year','eq',2025),'2025',None,ctx)=='unknown'


def test_all_any_alternatives_and_hard_failure_override():
    assert rules.reduce_logic({'all':['A',{'any':['B','C']}]},{'A':'pass','B':'fail','C':'pass'})=='pass'
    assert rules.reduce_logic({'any':['B','C']},{'B':'fail','C':'unknown'})=='unknown'
    req={'logic':'C','ambiguities':[]};suggestion={'check_state':'supported','condition_results':[{'condition_key':'C','state':'pass','evidence_refs':[],'reason':'模型建议'}],'conflicts':[],'issues':[]}
    fixed=[{'condition_key':'C','state':'fail','reason':'过期硬规则','evidence_refs':[{'quote':'明确过期'}]}]
    out=rules.constrain(req,suggestion,fixed,{'complete':True,'candidate_count':1,'catalog_count':1})
    assert out['check_state']=='contradicted' and out['condition_results'][0]['state']=='fail'


def test_unknown_material_vocabulary_keeps_candidates_instead_of_missing(ready):
    (db,_,s),pid=ready;svc=VerificationService(db,s)
    frozen={'project_id':pid,'materials':[{'material_id':'MAT-unknown','material_type':'business_license','labels':[],
        'provenance':{'leaf_material_ids':[]},'extraction_state':'needs_review'}]}
    # The fake ID fails real admission; it must still be visible, not become an
    # empty catalog merely because WF01 used a natural-language material name.
    possible,admitted,excluded,units=svc._candidates(frozen,{'expected_material_types':['营业执照']})
    assert len(possible)==1 and not admitted and excluded


def test_quantity_uses_distinct_units_and_conflicts_remain_unknown():
    ref={'block_id':'B','quote':'项目A，测试公司'};block={'method':'native_text','quality':{}}
    facts=[{'fact_id':'F1','field_key':'project_name','normalized_value':'A','extraction_state':'clear','source_refs':[ref]},
           {'fact_id':'F2','field_key':'entity_name','normalized_value':'测试公司','extraction_state':'clear','source_refs':[ref]}]
    materials=[{'material_id':mid,'material_type':'performance_contract','facts':deepcopy(facts)} for mid in ['M1','M2']]
    c=condition('performance_count','gte',2,'项');req={'conditions':[c]}
    out=rules.evaluate(req,materials,{'bidder_name':'测试公司'},{'B':block},{'M1':['U'],'M2':['U']})
    assert out[0]['state']=='unknown'
    out=rules.evaluate(req,materials,{'bidder_name':'测试公司'},{'B':block},{'M1':['U1'],'M2':['U2']})
    assert out[0]['state']=='pass'
    materials[1]['facts'][1]['extraction_state']='conflicting'
    out=rules.evaluate(req,materials,{'bidder_name':'测试公司'},{'B':block},{'M1':['U1'],'M2':['U2']})
    assert out[0]['state']=='unknown'


def test_missing_image_conflict_and_credit_blank_guard(ready):
    (db,_,s),pid=ready;svc=VerificationService(db,s)
    frozen={'files':[{'id':'D','parse_state':'succeeded','page_count':2}],
        'parses':[{'image_integrity':[{'available_and_matching':False}]}],
        'page_manifest':[{'file_id':'D','image_state':'missing'}], 'extractions':[],
        'materials':[{'file_ids':['D']}], 'blocks':[], 'context':{'bidder_name':'公司','project_leader':'人员'}}
    material={'material_type':'credit_query','material_id':'M','facts':[{'field_key':'query_result','normalized_value':None,'extraction_state':'unclear'}]}
    coverage=svc._coverage(frozen,[material],[material],[],{'subject_role':'bidder','expected_material_types':['credit_query'],'conditions':[]})
    assert not coverage['complete'] and coverage['unresolved']
    assert any('缺页' in x for x in coverage['limitations']) and any('空白' in x for x in coverage['limitations'])
    req={'logic':'C','ambiguities':[]};out={'check_state':'supported','condition_results':[{'condition_key':'C','state':'pass','reason':'声明','evidence_refs':[]}],'conflicts':['图文主体冲突'],'issues':[]}
    assert rules.constrain(req,out,[{'condition_key':'C','state':'unknown'}],coverage)['check_state']=='needs_review'


def test_lost_lease_and_sibling_retry_fence(ready):
    (db,_,s),pid=ready;accepted,_=request(ready);store=JobStore(db);job=store.claim()
    with db.transaction() as c:c.execute(update(jobs).where(jobs.c.id==job['id']).values(claim_token='CLAIM-new'))
    with pytest.raises(DomainError):VerificationService(db,s).handle(job,lambda x:None)
    with db.engine.connect() as c:assert c.execute(select(func.count()).select_from(check_results)).scalar()==0


def test_all_requires_confirmed_evidence_unit_and_any_preserves_alternative():
    """Unrelated contracts/acceptances cannot be spliced into one project proof."""
    req={'logic':{'all':['A','B']},'ambiguities':[]}
    rows=[{'condition_key':key,'state':'pass','reason':'明确事实','evidence_refs':[{'material_id':mid}]} for key,mid in [('A','M1'),('B','M2')]]
    suggestion={'condition_results':rows,'conflicts':[],'issues':[]};hard=[{'condition_key':key,'state':'unknown'} for key in ['A','B']]
    coverage={'complete':True,'candidate_count':2,'catalog_count':2,'evidence_units':{'M1':['U1'],'M2':['U2']}}
    assert rules.constrain(req,suggestion,hard,coverage)['check_state']=='needs_review'
    req['logic']={'any':['A','B']}
    assert rules.constrain(req,suggestion,hard,coverage)['check_state']=='supported'
    req['logic']={'all':['A','B']};coverage['evidence_units']['M2']=['U1']
    assert rules.constrain(req,suggestion,hard,coverage)['check_state']=='supported'


def test_unknown_stage_is_action_and_one_condition_cannot_splice_projects(ready):
    (db,_,s),pid=ready
    with db.transaction() as c:c.execute(update(requirements).where(requirements.c.requirement_id=='REQ-0').values(phase='unknown'))
    # This fixture changes phase before requesting; production revisions are
    # immutable and the public revision service additionally changes content hash.
    accepted,_=request(ready,ids=['REQ-0']);run(ready)
    assert matrix(ready)['items'][0]['action_state']=='awaiting_clarification'
    assert matrix(ready)['items'][0]['result'] is None
    req={'logic':'C','ambiguities':[],'conditions':[{'condition_key':'C','field_key':'semantic_project_proof'}]}
    suggestion={'condition_results':[{'condition_key':'C','state':'pass','reason':'两份证明','evidence_refs':[{'material_id':'A'},{'material_id':'B'}]}],'conflicts':[],'issues':[]}
    cov={'complete':True,'candidate_count':2,'catalog_count':2,'evidence_units':{'A':['U1'],'B':['U2']}}
    assert rules.constrain(req,suggestion,[{'condition_key':'C','state':'unknown'}],cov)['check_state']=='needs_review'

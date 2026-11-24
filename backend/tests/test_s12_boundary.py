"""Deterministic migration/format safety, separate from opt-in REAL acceptance.

These tests never claim model quality. They prove both legacy uniqueness rules
survive all hash orders and regenerated outputs still pass the original schema,
logic and exact-source checks. Real calls are in accept_real_models.py.
"""
from copy import deepcopy
import json
import os
import subprocess
import sys
import pytest
from sqlalchemy import select, insert, inspect
from sqlalchemy.exc import IntegrityError
from app.models import jobs
from app.settings import PROJECT_ROOT
from app.tasks.store import JobStore
from app.ai.port import Workflow
from app.ai.model import ModelResponse
from app.ai.mock import MockWorkflowAdapter
from app.services.common import DomainError
from test_s02 import env,create
from test_s06 import tender


def test_distinct_job_uniques_survive_hash_orders_and_enforce_both(env):
    db,client,settings=env;pid=create(client)['project_id'];store=JobStore(db)
    accepted=store.enqueue(pid,'verify',{},'request-once')
    names={tuple(u['column_names']):u['name'] for u in inspect(db.engine).get_unique_constraints('jobs')}
    assert names[('project_id','id')]=='uq_jobs_project_id_id'
    assert names[('project_id','request_key')]=='uq_jobs_project_id_request_key'
    supplement={tuple(u['column_names']):u['name'] for u in inspect(db.engine).get_unique_constraints('supplement_operations')}
    assert supplement[('project_id','id')]=='uq_supplement_operations_project_id_id'
    assert supplement[('project_id','request_key')]=='uq_supplement_operations_project_id_request_key'
    with db.engine.connect() as c:row=dict(c.execute(select(jobs).where(jobs.c.id==accepted['job_id'])).mappings().one())
    with pytest.raises(IntegrityError),db.transaction() as c:c.execute(insert(jobs).values(**{**row,'id':'JOB-other'}))
    with db.engine.connect() as c:assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    # Each check is a fresh interpreter, matching the independently observed failure.
    for seed in ('0','1','13','42','random'):
        result=subprocess.run([sys.executable,'-m','alembic','check'],cwd=PROJECT_ROOT/'backend',
            env={**os.environ,'ZB_DATABASE_URL':settings.database_url,'PYTHONHASHSEED':seed},capture_output=True,text=True,timeout=15)
        assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('invalid',['leaf_object','duplicate_key','wrong_quote'])
def test_real_format_retry_regenerates_and_never_relaxes_validation(tender,monkeypatch,invalid):
    case,pid,ids=tender;db,client,settings=case
    from app.ai.input import EvidenceContext
    from pydantic import SecretStr
    settings=settings.model_copy(update={'ai_provider':'internal_model','ai_format_retries':1})
    context=EvidenceContext(db,settings,pid,ids,'tender')
    payload={'blocks':list(context.blocks.values())}
    good=json.loads(MockWorkflowAdapter().invoke('wf01','',payload,()))
    bad=deepcopy(good)
    if invalid=='leaf_object':bad['candidates'][0]['logic']={'all':[{'condition_key':'C01'}]}
    elif invalid=='wrong_quote':bad['candidates'][0]['source_refs'][0]['quote']='invented quote'
    raw=json.dumps(bad) if invalid!='duplicate_key' else '{"candidates":[],"candidates":[]}'
    class Adapter:
        def __init__(self):self.requests=[]
        def complete(self,request):
            self.requests.append(request)
            return ModelResponse(raw if len(self.requests)==1 else json.dumps(good),'test-transport',provider_run_id='transport-'+str(len(self.requests)))
    adapter=Adapter();monkeypatch.setattr('app.ai.port.model_client',lambda _:adapter)
    result=Workflow(settings,context).extract_requirements(list(context.blocks.values()),{}, {})
    assert len(adapter.requests)==2 and len(result.diagnostics)==2
    assert 'format_feedback' in adapter.requests[1].payload
    assert result.diagnostics[0]['error_code']=='AI_OUTPUT_INVALID'
    assert result.diagnostics[1]['validated']
    assert result.payload['candidates'][0]['source_refs'][0]['quote']!='invented quote'
    # Repeated malformed output must fail closed, including diagnostics without raw text.
    adapter.requests=[]
    def always_bad(request):return ModelResponse(raw,'test-transport',provider_run_id='invalid')
    adapter.complete=always_bad
    with pytest.raises(DomainError) as error:Workflow(settings,context).extract_requirements(list(context.blocks.values()),{}, {})
    assert error.value.code=='AI_OUTPUT_INVALID' and len(error.value.details['attempts'])==2
    assert 'invented quote' not in json.dumps(error.value.details)


def test_image_evidence_binding_and_guard_not_a_model_name_switch(tmp_path):
    from pydantic import SecretStr
    from app.settings import Settings
    from app.services.common import digest
    from app.ai.capabilities import image_evidence,require_images
    from app.ai.model import ChatCompletionsAdapter,ModelRequest
    from app.ai.input import ResolvedImage
    import httpx
    settings=Settings(_env_file=None,ai_provider='internal_model',model_base_url='https://example.invalid/v1',
        model_name='fixture-deployment',model_api_key=SecretStr('fixture-key'),model_capability_file=tmp_path/'evidence.json')
    with pytest.raises(DomainError):require_images(settings,settings.model_name)
    evidence={'version':1,'is_simulated':False,'binding':digest({'base_url':settings.model_base_url,'protocol':settings.model_protocol,'model_id':settings.model_name}),
        'model_id':settings.model_name,'image_delivery_verified':True,'ordered_multi_image_verified':True,'blank_control_verified':True,
        'provider_run_id':'explicit-boundary-fixture','image_sha256':['0'*64,'1'*64,'2'*64]}
    settings.model_capability_file.write_text(json.dumps(evidence));assert image_evidence(settings,settings.model_name)
    assert image_evidence(settings,'different-deployment') is None
    assert image_evidence(settings.model_copy(update={'model_base_url':'https://other.invalid/v1'}),settings.model_name) is None
    for field in ('is_simulated','blank_control_verified'):
        invalid={**evidence,field:True if field=='is_simulated' else False}
        settings.model_capability_file.write_text(json.dumps(invalid));assert image_evidence(settings,settings.model_name) is None
    settings.model_capability_file.write_text(json.dumps(evidence))
    # Even a valid wire probe never permits a WF02 request with no real image bytes.
    client=ChatCompletionsAdapter(settings,transport=httpx.MockTransport(lambda _:pytest.fail('must fail before HTTP')))
    with pytest.raises(DomainError) as error:client.complete(ModelRequest('wf02','',{},(),settings.model_name,'openai_chat',10,0))
    assert error.value.code=='AI_IMAGE_INPUT_UNAVAILABLE'


from test_s05 import inputs,visual_output


@pytest.mark.parametrize('state',['unclear','conflicting'])
def test_visual_state_retry_points_to_fact_and_keeps_uncertainty(inputs,monkeypatch,state):
    """A real-output shape error must regenerate uncertainty, never upgrade evidence.

    Transport is deterministic here; actual image controls are recorded separately.
    """
    from app.ai import validators
    case,_,context,request=inputs
    bad=visual_output(context);bad['visual_observations'][0]['state']=state
    good=deepcopy(bad);good['material_candidates'][0]['facts'][0]['extraction_state']=state
    settings=case[2].model_copy(update={'ai_provider':'internal_model','ai_format_retries':1})
    class Adapter:
        def __init__(self):self.requests=[]
        def complete(self,r):
            self.requests.append(r)
            return ModelResponse(json.dumps(bad if len(self.requests)==1 else good),'boundary-fixture',provider_run_id='boundary')
    adapter=Adapter();monkeypatch.setattr('app.ai.port.model_client',lambda _:adapter)
    validate=lambda d:validators.materials(d,context,request,list(context.assets))
    result=Workflow(settings,context)._invoke('wf02',request.payload(),'AIMaterialsResponse',validate=validate)
    feedback=adapter.requests[1].payload['format_feedback']
    assert feedback['path']==['material_candidates',0,'facts',0,'extraction_state']
    assert feedback['related_path']==['visual_observations',0,'state']
    assert feedback['observation_state']==state
    assert result['material_candidates'][0]['facts'][0]['extraction_state']==state
    assert result['visual_observations'][0]['state']==state


def test_fragment_keys_are_exact_version_bound_and_not_model_quotes(inputs):
    """Internal keys can only select immutable slices; public refs are exact."""
    from app.ai.fragments import FragmentReferences
    from app.ai.contracts import parse_output
    case,tender,_,_=inputs
    codec=FragmentReferences(tender);key,fragment=next(iter(codec.mapping.items()))
    ref=codec.decode({'source_refs':[{'fragment_key':key}]})['source_refs'][0]
    block=tender.blocks[ref['block_id']]
    assert ref['quote']==block['text'][fragment['start']:fragment['end']]
    assert ref['quote'] in block['text']
    with pytest.raises(DomainError):codec.decode({'source_refs':[{'fragment_key':'foreign-version'}]})
    with pytest.raises(DomainError):codec.decode({'fragment_key':key,'quote':'model rewrite'})
    # Exact source windows cover every character with no normalization or gaps.
    for bid,block in tender.blocks.items():
        pieces=[v for v in codec.mapping.values() if v['block_id']==bid]
        assert ''.join(v['text'] for v in pieces)==block['text']
    output=json.loads(MockWorkflowAdapter().invoke('wf01','',{'blocks':list(tender.blocks.values())},()))
    first=output['candidates'][0]
    first['source_refs']=[{'fragment_key':key}]
    for c in first['conditions']:c['source_refs']=[{'fragment_key':key}]
    # Use one candidate to exercise internal schema without legacy refs elsewhere.
    output['candidates']=[first]
    internal=parse_output('AIRequirementsResponse',json.dumps(output),codec.schema('AIRequirementsResponse'))
    assert codec.decode(internal)['candidates'][0]['source_refs'][0]==ref
    first['source_refs']=[{'block_id':ref['block_id'],'quote':ref['quote']}]
    with pytest.raises(DomainError):parse_output('AIRequirementsResponse',json.dumps(output),codec.schema('AIRequirementsResponse'))


def test_reconciliation_immutable_conditions_are_revalidated_inside_regeneration(tender,monkeypatch):
    """Malformed merges regenerate, and the unchanged final public guard remains."""
    from app.ai.input import EvidenceContext
    case,pid,ids=tender;db,_,settings=case
    context=EvidenceContext(db,settings,pid,ids,'tender')
    good=json.loads(MockWorkflowAdapter().invoke('wf01','',{'blocks':list(context.blocks.values())},()))
    bad=deepcopy(good);bad['candidates'][0]['conditions'][0]['description']='unapproved rewrite'
    class Adapter:
        def __init__(self):self.requests=[]
        def complete(self,r):
            self.requests.append(r)
            return ModelResponse(json.dumps(bad if len(self.requests)==1 else good),'boundary',provider_run_id='merge-boundary')
    adapter=Adapter();monkeypatch.setattr('app.ai.port.model_client',lambda _:adapter)
    settings=settings.model_copy(update={'ai_provider':'internal_model','ai_format_retries':1})
    result=Workflow(settings,context).reconcile_requirements(good['candidates'],{}, {})
    assert len(adapter.requests)==2
    assert adapter.requests[1].payload['format_feedback']['message']=='跨章节合并改变或遗漏条件'
    from app.ai import validators
    assert result.payload['candidates']==validators.requirements(deepcopy(good),context)['candidates']


def test_merge_selection_copies_conditions_and_partitions_every_candidate(tender):
    """Selection cannot rewrite conditions, drop candidates or alter prior subtrees."""
    from app.ai.input import EvidenceContext
    from app.ai.reconciliation import ReconciliationSelection
    from app.services.requirement_pipeline import validate_reconciliation
    from app.ai.contracts import parse_output
    from app.ai import validators
    case,pid,ids=tender;context=EvidenceContext(case[0],case[2],pid,ids,'tender')
    response=json.loads(MockWorkflowAdapter().invoke('wf01','',{'blocks':list(context.blocks.values())},()))
    first=response['candidates'][0];second=deepcopy(first)
    second['conditions'][0]['description']='separate immutable condition'
    before=[first,second];codec=ReconciliationSelection(context,before);keys=list(codec.candidates)
    raw={'groups':[{'member_keys':keys,'operator':'all','questions':['must review relation']} ]}
    internal=parse_output('selection',json.dumps(raw),codec.schema(None))
    after=codec.decode(internal)
    validators.requirements(after,context);validate_reconciliation(before,after['candidates'])
    assert len(after['candidates'])==1
    assert [c['description'] for c in after['candidates'][0]['conditions']]==[c['description'] for m in before for c in m['conditions']]
    for members in ([keys[0]],[keys[0],keys[0]],['foreign']):
        with pytest.raises(DomainError):codec.decode({'groups':[{'member_keys':members,'operator':'all','questions':[]}]})
    with pytest.raises(DomainError):parse_output('selection',json.dumps({'groups':raw['groups'],'conditions':[]}),codec.schema(None))


def test_supplement_migration_preserves_history_and_both_unique_rules(tmp_path):
    """A populated pre-0006 table keeps history, request uniqueness and checks."""
    from test_s02 import migrate
    from app.settings import Settings
    from app.repositories.database import Database
    from app.main import create_app
    from app.models import supplement_operations
    from fastapi.testclient import TestClient
    url='sqlite:///'+str(tmp_path/'legacy.db');migrate(url,'0005_job_uniques')
    settings=Settings(_env_file=None,database_url=url,storage_dir=tmp_path/'storage')
    db=Database(url)
    # Seed with the actual pre-0006 reflected schema: current application code
    # requires the later S08 columns and must not run against an unmigrated DB.
    from sqlalchemy import Table,MetaData
    from app.services.common import now
    pid='PRJ-legacy-supplement'
    legacy=Table('projects',MetaData(),autoload_with=db.engine)
    with db.transaction() as conn:
        conn.execute(insert(legacy).values(id=pid,name='历史项目',context_json={},scope_json={},input_revision=1,state='preparing',
            created_at=now(),updated_at=now(),create_request_key='legacy',create_request_hash='legacy',create_response_json={},operation_records_json={}))
    row={'id':'SUP-history','project_id':pid,'operation':'add','target_file_id':None,'new_file_ids_json':[],
         'state':'completed','job_id':None,'base_input_revision':1,'affected_requirement_ids_json':['REQ-historical'],
         'request_key':'historic-once','error_json':None}
    with db.transaction() as conn:conn.execute(insert(supplement_operations).values(**row))
    migrate(url)
    with db.engine.connect() as conn:
        assert dict(conn.execute(select(supplement_operations)).mappings().one())=={**row,'details_json':{}}
        assert conn.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    with pytest.raises(IntegrityError),db.transaction() as conn:
        conn.execute(insert(supplement_operations).values(**{**row,'id':'SUP-duplicate'}))
    with pytest.raises(IntegrityError),db.transaction() as conn:
        conn.execute(insert(supplement_operations).values(**{**row,'id':'SUP-bad','request_key':'bad','operation':'replace'}))
    db.engine.dispose()

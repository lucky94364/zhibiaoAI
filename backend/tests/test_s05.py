from copy import deepcopy
import json
from pathlib import Path
import re
import pytest
from sqlalchemy import update
from app.models import files
from app.services.common import DomainError
from app.ai.contracts import parse_output
from app.ai.input import EvidenceContext, MultimodalMaterialInput, VisualAssetResolver
from app.ai.port import Workflow
from app.ai.mapping import prepare_visual_sources
from app.services.parsing import ParseService
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from test_s02 import env, create
from test_s04 import SAMPLES

@pytest.fixture
def inputs(env):
    db, client, settings = env
    pid = create(client)['project_id']
    ids = []
    for i, (kind, sample) in enumerate([('tender', 'output/pdf/模拟招标要求.pdf'), ('material','initial/01_营业执照_模拟.png')]):
        response = client.post(f'/api/v1/projects/{pid}/files', files={'file': (sample.split('/')[-1], (SAMPLES/sample).read_bytes())}, data={'source_kind': kind}, headers={'Idempotency-Key': f'u{i}'})
        fid = response.json()['file_id']; ids.append(fid)
        service = ParseService(db, settings)
        service.request(fid, {}, f'p{i}', 'tester')
        run_once(JobStore(db), {'parse': service.handle})
    tender = EvidenceContext(db, settings, pid, [ids[0]], 'tender')
    material = EvidenceContext(db, settings, pid, [ids[1]], 'material')
    request = MultimodalMaterialInput.from_context(material, {'unknown': {'observed_text': {'type':'string'}}}, ['unknown'])
    return env, tender, material, request

class FixtureAdapter:
    def __init__(self, output): self.output, self.received = output, None
    def invoke(self, op, prompt, payload, images):
        self.received = images
        assert '只返回一个 JSON 对象' in prompt
        assert 's05.1' not in prompt
        return json.dumps(self.output, ensure_ascii=False)

PROMPT_DIR = Path(__file__).resolve().parents[1] / 'app/ai/prompts'


def test_workflow_prompts_are_business_facing_and_have_consistent_layout():
    """Prompt text is business facing, not a development-stage note."""
    for name in ('wf01', 'wf02', 'wf03'):
        text = (PROMPT_DIR / f'{name}.txt').read_text()
        assert text.startswith('# ')
        assert '## 角色与目标' in text
        assert '## 输入说明' in text
        assert '只返回一个 JSON 对象' in text
        assert not re.search(r'(?<![A-Za-z0-9])(?:s05\.1|S0[1-9]|WF0[1-9]|P0[1-4]|2\.1\.1)(?![A-Za-z0-9])', text)
        assert '由旧' not in text
        assert '开发安排' not in text
        assert '进度标识' not in text
        if name == 'wf01':
            assert '顶层的 `questions`' in text
            assert '候选中的 `questions`' not in text
        if name == 'wf03':
            assert '`condition_results[].state` 只能取' in text
            assert '`check_state` 只能取' in text


def visual_output(context):
    aid = next(iter(context.assets))
    return {'material_candidates':[{'material_type':'unknown', 'labels':['unknown'], 'title':'显式测试候选', 'entity_name':None, 'person_name':None, 'product_model':None, 'source_block_ids':[], 'visual_asset_ids':[aid], 'facts':[{'field_key':'observed_text','raw_value':'测试观察', 'normalized_value':'测试观察','unit':None,'extraction_state':'clear','source_refs':[], 'visual_refs':[{'observation_key':'v1'}]}], 'questions':['测试观察不是图像语义验证']}], 'questions':[], 'unclassified_block_ids':list(context.blocks), 'visual_observations':[{'observation_key':'v1','asset_id':aid,'region':{'x':0,'y':0,'width':1,'height':1},'observation':'测试观察','state':'clear','ocr_block_ids':[],'questions':[]}], 'processed_asset_ids':[aid], 'unresolved_asset_ids':[], 'group_suggestions':[]}


def test_three_ports_and_real_bytes_mapping(inputs):
    env, tender, material, request = inputs
    settings = env[2]
    wf = Workflow(settings,tender)
    result = wf.extract_requirements(list(tender.blocks.values()),{}, {})
    assert result.is_simulated and result.provider == 'mock'
    candidate = result.payload['candidates'][0]
    requirement = {**candidate,'requirement_id':'REQ-test','revision':1,'review_state':'confirmed','content_hash':'test'}
    check = Workflow(settings,material).evaluate_requirement(requirement,[],{}, {'complete':False})
    assert check.payload['check_state'] == 'needs_review'
    default = Workflow(settings,material).extract_material_fields(request)
    assert default.payload['processed_asset_ids'] == []
    assert default.payload['unresolved_asset_ids'] == list(material.assets)
    fixture = FixtureAdapter(visual_output(material))
    result = Workflow.for_testing(settings, material,fixture).extract_material_fields(request)
    assert fixture.received[0].content.startswith(b'\x89PNG')
    assert result.image_semantics_verified is False and result.is_simulated
    mapped = prepare_visual_sources(result,material,request,'JOB-backend')
    assert mapped['source_rows'][0]['method'] == 'visual_observation'
    assert mapped['source_rows'][0]['bbox_json'] is None
    fact = mapped['material_candidates'][0]['facts'][0]
    assert 'visual_refs' not in fact and fact['source_refs'][0]['block_id'].startswith('BLK-')
    assert mapped['source_rows'][0]['quality_json']['semantic_verified'] is False

@pytest.mark.parametrize('mutate', [
 lambda d: d.update(provider='haier_workflow'),
 lambda d: d['visual_observations'][0].update(asset_id='foreign'),
 lambda d: d['visual_observations'][0].update(region={'x':.8,'y':0,'width':.4,'height':1}),
 lambda d: d['visual_observations'].append(deepcopy(d['visual_observations'][0])),
 lambda d: d.update(processed_asset_ids=[]),
 lambda d: d['unresolved_asset_ids'].append(d['processed_asset_ids'][0]),
 lambda d: d['material_candidates'][0]['facts'][0].update(visual_refs=[{'observation_key':'missing'}]),
 lambda d: d['material_candidates'][0]['facts'][0].update(field_key='unapproved'),
 lambda d: d['material_candidates'][0]['facts'][0].update(source_refs=[{'block_id':'invented','quote':'fake'}]),
 lambda d: d['visual_observations'][0].update(state='conflicting'),
 lambda d: d['visual_observations'][0].update(ocr_block_ids=['fake-ocr']),
])
def test_visual_rejections(inputs,mutate):
    env,tender,material,request=inputs
    output=visual_output(material);mutate(output)
    with pytest.raises(DomainError):
        Workflow.for_testing(env[2],material,FixtureAdapter(output)).extract_material_fields(request)


def test_source_quote_logic_and_stale(inputs):
    env,tender,material,request=inputs
    wf=Workflow(env[2],tender)
    good=wf.extract_requirements(list(tender.blocks.values()),{},{}).payload
    for change in ['quote','block','logic','condition','extra']:
        output=deepcopy(good);c=output['candidates'][0]
        if change=='quote': c['source_refs'][0]['quote']='not in original'
        if change=='block': c['source_refs'][0]['block_id']='other-project'
        if change=='logic': c['logic']={'all':['C99']}
        if change=='condition': c['conditions'].append(deepcopy(c['conditions'][0]))
        if change=='extra': c['requirement_id']='model-assigned'
        with pytest.raises(DomainError): Workflow.for_testing(env[2],tender,FixtureAdapter(output)).extract_requirements(list(tender.blocks.values()),{}, {})
    asset=next(iter(material.assets.values()))
    changed=deepcopy(asset);changed['sha256']='0'*64
    with pytest.raises(DomainError):VisualAssetResolver(material).resolve(changed)
    service=ParseService(env[0],env[2]);service.request(asset['file_id'],{'force':True},'new-parse','tester')
    with pytest.raises(DomainError):VisualAssetResolver(material).resolve(asset)

@pytest.mark.parametrize('provider',['haier_workflow','internal_model'])
def test_real_never_falls_back(inputs,provider):
    env,tender,material,request=inputs
    settings=env[2].model_copy(update={'ai_provider':provider,'workflow_base_url':'https://unused.example','workflow_api_key':'configured-but-protocol-unknown'})
    with pytest.raises(DomainError) as error:Workflow(settings,tender).extract_requirements(list(tender.blocks.values()),{}, {})
    assert error.value.code == 'AI_NOT_CONFIGURED'
    with pytest.raises(DomainError) as error:Workflow(settings,material).extract_material_fields(request)
    assert error.value.code == 'AI_NOT_CONFIGURED'

@pytest.mark.parametrize('raw',['not json','{"candidates":[],"candidates":[]}','{"x":NaN}', '[]'])
def test_strict_json(raw):
    with pytest.raises(DomainError):parse_output('AIRequirementsResponse',raw)

@pytest.fixture
def check_case(env):
    """Real parsed material text; fixture is model output only, never gold input."""
    db, client, settings = env
    pid = create(client)['project_id']
    file_ids = []
    for index in range(2):
        response = client.post(f'/api/v1/projects/{pid}/files', files={'file': ('proof.pdf', (SAMPLES/'output/pdf/模拟招标要求.pdf').read_bytes())}, data={'source_kind':'material'}, headers={'Idempotency-Key':f'check-upload-{index}'})
        fid = response.json()['file_id']; file_ids.append(fid)
        service = ParseService(db, settings)
        service.request(fid, {}, f'check-parse-{index}', 'tester')
        run_once(JobStore(db), {'parse':service.handle})
    context = EvidenceContext(db, settings, pid, file_ids, 'material')
    block = next(b for b in context.blocks.values() if b['file_id'] == file_ids[0])
    ref = {'block_id':block['block_id'], 'quote':block['text']}
    requirement = {'requirement_id':'REQ-check', 'revision':1, 'review_state':'confirmed', 'content_hash':'fixture', 'title':'测试条件', 'category':'eligibility', 'requirement_domain':'supplier', 'handling_type':'evidence', 'proof_forms':[], 'subject_role':'bidder', 'phase':'bid', 'expected_material_types':['unknown'], 'conditions':[{'condition_key':'C01','description':'测试条件','field_key':'value','operator':'eq','expected':'fixture','unit':None,'source_refs':[]}], 'logic':{'all':['C01']}, 'source_refs':[], 'ambiguities':[]}
    material = {'material_id':'MAT-check','file_ids':[file_ids[0]],'extraction_job_id':block['parse_job_id'],'artifact_state':'current','extraction_state':'usable','content_hash':'fixture','material_type':'unknown','labels':['unknown'],'title':'测试材料','entity_name':None,'person_name':None,'product_model':None,'source_block_ids':[block['block_id']],'questions':[], 'facts':[{'fact_id':'FCT-check','field_key':'value','raw_value':block['text'],'normalized_value':block['text'],'unit':None,'extraction_state':'clear','source_refs':[ref]}]}
    output = {'requirement_id':'REQ-check','check_state':'supported','condition_results':[{'condition_key':'C01','state':'pass','reason':'显式测试fixture','evidence_refs':[{'material_id':'MAT-check','fact_id':'FCT-check',**ref}]}], 'conflicts':[], 'issues':[], 'supplement_requests':[]}
    return settings, context, requirement, [material], {}, {'complete':True,'unresolved':[]}, output


def evaluate_case(case):
    settings, context, requirement, materials, rules, coverage, output = case
    return Workflow.for_testing(settings, context, FixtureAdapter(output)).evaluate_requirement(requirement, materials, rules, coverage)


def test_wf03_current_fact_pass_and_any_path(check_case):
    before = deepcopy(check_case[3])
    assert evaluate_case(check_case).payload['check_state'] == 'supported'
    assert check_case[3] == before
    _, _, req, _, rules, _, out = check_case
    req['conditions'].append({**deepcopy(req['conditions'][0]), 'condition_key':'C02'})
    req['logic'] = {'any':['C01','C02']}
    out['condition_results'].append({**deepcopy(out['condition_results'][0]),'condition_key':'C02','state':'fail'})
    rules['C02'] = 'fail'
    assert evaluate_case(check_case).payload['check_state'] == 'supported'
    req['logic'] = {'all':['C01','C02']}
    with pytest.raises(DomainError): evaluate_case(check_case)


@pytest.mark.parametrize('scenario', [
    'fact_missing', 'material_missing', 'fact_wrong_material', 'quote_wrong',
    'block_missing', 'block_wrong_fact', 'fact_other_file', 'material_other_file',
    'hard_rule_fail', 'pending_requirement', 'stale_requirement',
    'superseded_material', 'partial_material', 'unclear_fact', 'condition_gap',
    'duplicate_condition', 'unknown_condition', 'logic_gap', 'duplicate_fact',
    'supported_incomplete', 'supported_unresolved', 'supported_visual_gap',
    'supported_conflict', 'missing_incomplete', 'missing_unresolved',
    'missing_visual_gap', 'missing_conflict', 'missing_with_pass', 'p1_response',
    'no_evidence', 'visual_unverified',
])
def test_wf03_rejects_invalid_evidence_and_coverage(check_case, scenario):
    settings, context, req, mats, rules, coverage, out = check_case
    evidence = out['condition_results'][0]['evidence_refs'][0]
    other = next(b for b in context.blocks.values() if b['file_id'] != mats[0]['file_ids'][0])
    if scenario == 'fact_missing': evidence['fact_id'] = 'FCT-invented'
    if scenario == 'material_missing': evidence['material_id'] = 'MAT-invented'
    if scenario == 'fact_wrong_material':
        extra = deepcopy(mats[0]); extra['material_id']='MAT-other'; extra['facts'][0]['fact_id']='FCT-other'; mats.append(extra)
        evidence['fact_id']='FCT-other'
    if scenario == 'quote_wrong': evidence['quote']='not in original'
    if scenario == 'block_missing': evidence['block_id']='BLK-invented'
    if scenario == 'block_wrong_fact': evidence.update(block_id=other['block_id'], quote=other['text'])
    if scenario == 'fact_other_file': mats[0]['facts'][0]['source_refs']=[{'block_id':other['block_id'],'quote':other['text']}]
    if scenario == 'material_other_file': mats[0]['source_block_ids']=[other['block_id']]
    if scenario == 'hard_rule_fail': rules['C01']='fail'
    if scenario in ('pending_requirement','stale_requirement'): req['review_state']=scenario.split('_')[0]
    if scenario == 'superseded_material': mats[0]['artifact_state']='superseded'
    if scenario == 'partial_material': mats[0]['extraction_state']='partial'
    if scenario == 'unclear_fact': mats[0]['facts'][0]['extraction_state']='unclear'
    if scenario == 'condition_gap': out['condition_results']=[]
    if scenario == 'duplicate_condition': out['condition_results'].append(deepcopy(out['condition_results'][0]))
    if scenario == 'unknown_condition': out['condition_results'][0]['condition_key']='C99'
    if scenario == 'logic_gap': req['logic']={'all':['C99']}
    if scenario == 'duplicate_fact': mats[0]['facts'].append(deepcopy(mats[0]['facts'][0]))
    if scenario.startswith('missing_'):
        out['check_state']='missing'
        if scenario != 'missing_with_pass': out['condition_results'][0].update(state='unknown', evidence_refs=[])
    if scenario.endswith('_incomplete'): coverage['complete']=False
    if scenario.endswith('_unresolved'): coverage['unresolved']=['failed-page']
    if scenario.endswith('_visual_gap'): coverage['unverified_visual']=True
    if scenario.endswith('_conflict'): out['conflicts']=['图文冲突']
    if scenario == 'p1_response':
        out['condition_results'][0]['evidence_refs']=[{'kind':'response_record','response_id':'RSP-test','revision':1,'quote':'测试声明'}]
    if scenario == 'no_evidence': out['condition_results'][0]['evidence_refs']=[]
    if scenario == 'visual_unverified':
        context._blocks[evidence['block_id']]['method']='visual_observation'
        context._blocks[evidence['block_id']]['quality']={'human_verified':False}
    with pytest.raises(DomainError) as error: evaluate_case(check_case)
    assert error.value.code == 'AI_OUTPUT_INVALID'
    if scenario == 'p1_response':
        assert 'P0未开放' in error.value.message


def test_model_and_ocr_configuration_boundaries(tmp_path):
    from app.settings import Settings
    from app.ai.model import model_request, UnconfiguredModelAdapter
    from app.ocr.provider import probe, recognize
    from app.main import create_app
    from fastapi.testclient import TestClient
    from pydantic import ValidationError
    settings = Settings(_env_file=None, ai_provider='internal_model', model_name='default-unverified', wf02_model_id='vision-unverified', model_protocol='unverified-private-name', ocr_provider='mineru', mineru_api_key='do-not-leak', storage_dir=tmp_path, database_url='sqlite:///:memory:')
    one = model_request(settings,'wf01','prompt',{})
    two = model_request(settings,'wf02','prompt',{})
    assert one.model_id == 'default-unverified' and two.model_id == 'vision-unverified'
    assert one.timeout_seconds == 120 and one.max_retries == 1
    adapter = UnconfiguredModelAdapter()
    assert not adapter.capabilities.text_verified and not adapter.capabilities.image_verified
    with pytest.raises(DomainError, match='协议'): adapter.complete(two)
    assert probe(settings) is None
    with pytest.raises(DomainError) as error: recognize(tmp_path/'unused.png',settings)
    assert error.value.code == 'OCR_UNAVAILABLE'
    caps = TestClient(create_app(settings)).get('/api/v1/capabilities').json()
    assert caps['model_api'] == caps['material_multimodal'] == caps['ocr'] == caps['workflow_api'] == 'unavailable'
    assert 'do-not-leak' not in repr(settings) and 'do-not-leak' not in str(caps)
    for values in [{'ai_max_retries':4},{'ai_timeout_seconds':0}]:
        with pytest.raises(ValidationError): Settings(_env_file=None, **values)


def test_official_chat_protocol_and_metadata_without_network(inputs, monkeypatch):
    import httpx
    from app.ai.model import ChatCompletionsAdapter
    import app.ai.port as port
    env, tender, _, _ = inputs
    settings = env[2].model_copy(update={'ai_provider':'internal_model','model_base_url':'https://group.invalid/private/v1','model_api_key':__import__('pydantic').SecretStr('private-key'), 'model_name':'configured-model-id', 'model_json_mode':True})
    output = Workflow(env[2],tender).extract_requirements(list(tender.blocks.values()),{},{}).payload
    for candidate in output['candidates']:
        for ref in candidate['source_refs']: ref.pop('source_method', None)
        for condition in candidate['conditions']:
            for ref in condition['source_refs']: ref.pop('source_method', None)
    calls = []
    def handle(request):
        calls.append(request)
        assert str(request.url) == 'https://group.invalid/private/v1/chat/completions'
        assert request.headers['Authorization'] == 'Bearer private-key'
        body = json.loads(request.content)
        assert body['model'] == 'configured-model-id' and body['stream'] is False
        assert body['response_format'] == {'type':'json_object'}
        assert body['messages'][0]['role'] == 'system'
        assert json.loads(body['messages'][1]['content'])['blocks'] == list(tender.blocks.values())
        return httpx.Response(200,json={'id':'run-1','model':'server-model-version','choices':[{'finish_reason':'stop','message':{'content':json.dumps(output)}}]})
    monkeypatch.setattr(port,'model_client',lambda _: ChatCompletionsAdapter(settings,httpx.MockTransport(handle)))
    result = Workflow(settings,tender).extract_requirements(list(tender.blocks.values()),{}, {})
    assert len(calls) == 1 and result.provider == 'internal_model' and not result.is_simulated
    assert result.model_id == 'configured-model-id' and result.model_version == 'server-model-version' and result.provider_run_id == 'run-1'
    assert len(result.prompt_hash) == 64 and 'private-key' not in repr(result)


@pytest.mark.parametrize('scenario', ['retry_success','retry_exhausted','auth','redirect','read_timeout','truncated','bad_envelope','oversize','image'])
def test_chat_failure_limits_and_no_fallback(scenario):
    import httpx
    from app.settings import Settings
    from app.ai.model import ChatCompletionsAdapter, model_request
    settings = Settings(_env_file=None,ai_provider='internal_model',model_base_url='https://group.invalid/v1',model_api_key='private-key',model_name='user-configured-id',ai_max_retries=1)
    calls = []
    def handle(request):
        calls.append(request)
        if scenario in ('retry_success','retry_exhausted') and (len(calls)==1 or scenario=='retry_exhausted'): return httpx.Response(503,text='private-key server-body')
        if scenario == 'auth': return httpx.Response(401,text='private-key server-body')
        if scenario == 'redirect': return httpx.Response(302,headers={'location':'https://other.invalid'})
        if scenario == 'read_timeout': raise httpx.ReadTimeout('private-key request-body')
        if scenario == 'oversize': return httpx.Response(200,content=b'x'*2_100_001)
        if scenario == 'bad_envelope': return httpx.Response(200,json={'choices':[]})
        return httpx.Response(200,json={'id':'run','model':'version','choices':[{'finish_reason':'length' if scenario=='truncated' else 'stop','message':{'content':'{}'}}]})
    request = model_request(settings,'wf02' if scenario=='image' else 'wf01','prompt',{})
    adapter = ChatCompletionsAdapter(settings,httpx.MockTransport(handle))
    if scenario == 'retry_success':
        assert adapter.complete(request).text == '{}'
        assert len(calls) == 2
    else:
        with pytest.raises(DomainError) as error: adapter.complete(request)
        assert 'private-key' not in str(error.value) and 'server-body' not in str(error.value)
        assert len(calls) == (0 if scenario=='image' else 2 if scenario=='retry_exhausted' else 1)


def test_group_mineru_image_protocol_is_independent_ocr(inputs):
    import base64
    import httpx
    from app.ocr.mineru import MinerUChatClient
    from app.ocr.provider import probe
    from pydantic import SecretStr
    env, _, context, _ = inputs
    image = VisualAssetResolver(context).resolve(next(iter(context.assets.values())))
    settings = env[2].model_copy(update={'ocr_provider':'mineru','mineru_protocol':'haier_chat','mineru_base_url':'https://modelapi-test.haier.net/model/v1','mineru_model_id':'mineru2_5','mineru_api_key':SecretStr('ocr-key'), 'model_api_key':SecretStr('other-llm-key')})
    seen = []
    def handle(request):
        seen.append(request)
        assert str(request.url) == 'https://modelapi-test.haier.net/model/v1/chat/completions'
        assert request.headers['authorization'] == 'Bearer ocr-key'
        body = json.loads(request.content)
        assert body['model'] == 'mineru2_5' and body['stream'] is False
        assert body['max_tokens'] == 1024 and body['top_p'] == .95 and body['temperature'] == 1
        assert 'response_format' not in body and 'chat_template_kwargs' not in body
        content = body['messages'][1]['content']
        assert content[0]['type'] == 'image_url' and content[1]['type'] == 'text'
        prefix, encoded = content[0]['image_url']['url'].split(',',1)
        assert prefix == 'data:image/png;base64' and base64.b64decode(encoded) == image.content
        assert '逐字OCR' in body['messages'][0]['content']
        return httpx.Response(200,json={'id':'ocr-run','model':'mineru2_5','choices':[{'finish_reason':'stop','message':{'content':'显式OCR测试文字'}}]})
    result = MinerUChatClient(settings,httpx.MockTransport(handle)).recognize_image(image)
    assert len(seen) == 1 and result.text == '显式OCR测试文字'
    assert result.asset_id == image.asset_id and result.sha256 == image.sha256
    assert result.coordinate_mapping_verified is False
    assert probe(settings) is None  # wire fixture is not real OCR acceptance
    missing = settings.model_copy(update={'mineru_api_key':SecretStr('')})
    with pytest.raises(DomainError) as error: MinerUChatClient(missing,httpx.MockTransport(handle)).recognize_image(image)
    assert error.value.code == 'AI_NOT_CONFIGURED' and len(seen) == 1


def test_group_text_sample_optional_thinking_and_no_forced_json_mode():
    import httpx
    from app.settings import Settings
    from app.ai.model import ChatCompletionsAdapter, model_request
    settings = Settings(_env_file=None, ai_provider='internal_model', model_base_url='https://modelapi-test.haier.net/model/v1', model_name='DeepSeek-V4-Flash', model_api_key='llm-key', model_enable_thinking=True, model_reasoning_effort='high')
    def handle(request):
        body = json.loads(request.content)
        assert body['model'] == 'DeepSeek-V4-Flash'
        assert body['chat_template_kwargs'] == {'enable_thinking':True,'reasoning_effort':'high'}
        assert 'response_format' not in body
        return httpx.Response(200,json={'id':'text-run','model':'DeepSeek-V4-Flash','choices':[{'finish_reason':'stop','message':{'content':'{}'}}]})
    result = ChatCompletionsAdapter(settings,httpx.MockTransport(handle)).complete(model_request(settings,'wf01','JSON prompt',{}))
    assert result.provider_run_id == 'text-run'

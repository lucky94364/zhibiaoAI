"""Real synthetic image bytes, explicitly simulated semantic responses; no gold input."""
from copy import deepcopy
import json
import pytest
from sqlalchemy import select, update, insert
from fastapi.testclient import TestClient
from app.models import materials, files, jobs, projects, source_blocks
from app.main import create_app
from app.services.materials import MaterialService,_edge_noise_block_ids,_low_quality_ocr_context_block_ids
from app.services.parsing import ParseService
from app.services.common import DomainError, now
from app.schemas.requirements import ExtractionRequest
from app.ai.input import EvidenceContext
from app.ai.port import Workflow
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from test_s02 import env, create, validate, migrate
from test_s04 import SAMPLES


@pytest.fixture
def material_inputs(env):
    db,client,settings=env;pid=create(client)['project_id'];ids=[]
    for i,sample in enumerate(['initial/01_营业执照_模拟.png','output/pdf/模拟负责人证书_过期_扫描版.pdf','output/pdf/模拟财务资料_2025_文字版.pdf']):
        # Deliberately unrelated names/order, OCR none; bytes are actual parsed images.
        path=SAMPLES/sample
        r=client.post(f'/api/v1/projects/{pid}/files',files={'file':(f'mixed-{9-i}{path.suffix}',path.read_bytes())},data={'source_kind':'material'},headers={'Idempotency-Key':f'u{i}'})
        assert r.status_code==201,r.text
        fid=r.json()['file_id'];ids.append(fid)
        parser=ParseService(db,settings);parser.request(fid,{},f'p{i}','tester');run_once(JobStore(db),{'parse':parser.handle})
    return env,pid,ids


class Adapter:
    def __init__(self,mutate=None,callback=None):self.mutate=mutate;self.callback=callback;self.calls=0;self.received=()
    def invoke(self,op,prompt,payload,images):
        self.calls+=1;self.received=images
        assert op=='wf02' and images and all(i.content.startswith(b'\x89PNG') for i in images)
        output={'material_candidates':[],'questions':['显式模拟语义，非真实提取准确率验收'],
            'unclassified_block_ids':[],
            'visual_observations':[],'processed_asset_ids':[a['asset_id'] for a in payload['visual_assets']],
            'unresolved_asset_ids':[],'group_suggestions':[]}
        for i,asset in enumerate(payload['visual_assets']):
            # Values intentionally defined here, never read expected_results/reference bids.
            key=f'V{i}';value='显式测试主体'
            kind=['business_license','personnel_certificate','financial_report'][i%3]
            output['visual_observations'].append({'observation_key':key,'asset_id':asset['asset_id'],'region':None,
                'observation':value,'state':'clear','ocr_block_ids':[],'questions':[]})
            output['material_candidates'].append({'material_type':kind,'labels':[kind],'title':'显式测试候选',
                'entity_name':value,'person_name':None,'product_model':None,'source_block_ids':[b['block_id'] for b in payload['blocks'] if b['file_id']==asset['file_id'] and b['page_index']==asset['page_index']],
                'visual_asset_ids':[asset['asset_id']], 'questions':[], 'facts':[{'field_key':'entity_name',
                    'raw_value':value,'normalized_value':value,'unit':None,'extraction_state':'clear',
                    'source_refs':[],'visual_refs':[{'observation_key':key}]}]})
        if self.mutate:self.mutate(output,payload)
        if self.callback:self.callback()
        return json.dumps(output,ensure_ascii=False)


class FolderMergeAdapter(Adapter):
    """Merge all per-asset candidates inside one folder package into one card.

    The test intentionally keeps the default Adapter's split behavior in a
    separate case: folder grouping is only a boundary hint, not a force-merge.
    """

    def invoke(self, op, prompt, payload, images):
        raw = super().invoke(op, prompt, payload, images)
        data = json.loads(raw)
        if payload.get('package') and len(data['material_candidates']) > 1:
            merged = data['material_candidates'][0]
            merged['source_block_ids'] = list(dict.fromkeys(
                block_id for candidate in data['material_candidates'] for block_id in candidate['source_block_ids']))
            merged['visual_asset_ids'] = list(dict.fromkeys(
                asset_id for candidate in data['material_candidates'] for asset_id in candidate['visual_asset_ids']))
            data['material_candidates'] = [merged]
        return json.dumps(data, ensure_ascii=False)


def folder_inputs(env):
    """Create files under two direct folders plus one root-level file."""
    db, client, settings = env
    pid = create(client)['project_id']
    source = (SAMPLES / 'initial/01_营业执照_模拟.png').read_bytes()
    paths = (('合同/01.png', 'contract-1'), ('合同/02.png', 'contract-2'),
             ('补充/01.png', 'extra-1'), ('营业执照.png', 'root-1'))
    ids = {}
    for relative_path, key in paths:
        response = client.post(f'/api/v1/projects/{pid}/files', files={'file': (relative_path.split('/')[-1], source)},
            data={'source_kind': 'material', 'relative_path': relative_path}, headers={'Idempotency-Key': key})
        assert response.status_code == 201, response.text
        file_id = response.json()['file_id']
        ids[key] = file_id
        parser = ParseService(db, settings)
        parser.request(file_id, {}, f'parse-{key}', 'tester')
        assert run_once(JobStore(db), {'parse': parser.handle})
    return env, pid, ids


def service(case,adapter=None):
    (db,client,settings),_,_=case
    return MaterialService(db,settings,workflow_factory=(lambda s,c:Workflow.for_testing(s,c,adapter)) if adapter else Workflow)


def revision(case):return case[0][1].get('/api/v1/projects/'+case[1]).json()['input_revision']


def accept(case,key='extract',ids=None):
    (db,client,settings),pid,fids=case
    body={'file_ids':ids or fids,'expected_input_revision':revision(case)}
    r=client.post(f'/api/v1/projects/{pid}/material-extractions',json=body,headers={'Idempotency-Key':key})
    assert r.status_code==202,r.text
    validate('JobAccepted',r.json());return r.json(),body


def run(case,adapter=None):
    assert run_once(JobStore(case[0][0]),{'extract_materials':service(case,adapter).handle})


def listing(case,history=False):
    r=case[0][1].get(f'/api/v1/projects/{case[1]}/materials',params={'include_history':history})
    assert r.status_code==200,r.text;validate('MaterialList',r.json());return r.json()


def published(case,adapter=None):
    a=adapter or Adapter();accepted,_=accept(case);run(case,a)
    job=JobStore(case[0][0]).get(accepted['job_id']);assert job['state']=='succeeded',job
    return listing(case)['items'],job,a


def test_visual_mapping_three_materials_restart_and_evidence_guard(material_inputs):
    case=material_inputs;(db,client,settings),pid,ids=case
    items,job,adapter=published(case)
    assert len(items)==3 and len(adapter.received)==3 and revision(case)==2
    assert job['output']['coverage']['complete'] and all(p['model_state']=='processed' for p in job['output']['coverage']['pages'])
    assert {i['material_type'] for i in items}=={'business_license','personnel_certificate','financial_report'}
    for item in items:
        assert item['artifact_state']=='current' and item['extraction_state']=='needs_review'
        assert item['provenance']['call']['is_simulated']
        fact=item['facts'][0];assert 'visual_refs' not in fact
        ref=fact['source_refs'][0];assert ref['source_method']=='visual_observation'
        with db.engine.connect() as c:
            block=c.execute(select(source_blocks).where(source_blocks.c.id==ref['block_id'])).mappings().one()
            assert block['text']==ref['quote'] and block['bbox_json'] is None
            assert block['quality_json']['producer_job_id']==job['job_id']
            assert block['quality_json']['asset_sha256'] and block['quality_json']['source_transform']
            assert block['quality_json']['snapshot_hash']==job['output']['snapshot_hash']
        with pytest.raises(DomainError):service(case).evidence_units(pid,[item['material_id']])
    # Derived visual sources do not contaminate future raw OCR/native input.
    context=EvidenceContext(db,settings,pid,ids,'material');assert all(b['method'] in ('native_text','ocr') for b in context.blocks.values())
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f'/api/v1/projects/{pid}/materials').json()==listing(case)


def test_file_description_is_stored_without_requiring_fact_sources(material_inputs):
    """The file-level narrative is useful context, not a citable evidence row."""
    case=material_inputs
    def add_description(data,payload):
        for candidate in data['material_candidates']:
            candidate['description']='这是一份由页面图像和OCR共同理解得到的文件说明，用于人工快速阅读。'
    accepted,_=accept(case);run(case,Adapter(add_description))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert items
    assert all(item['provenance']['description']=='这是一份由页面图像和OCR共同理解得到的文件说明，用于人工快速阅读。' for item in items)


def test_unclear_fact_may_be_description_only_and_stays_unusable(material_inputs):
    """No hard source requirement for an explicitly unclear fact; it cannot support pass."""
    case=material_inputs
    def strip_sources(data,payload):
        for candidate in data['material_candidates']:
            for fact in candidate['facts']:
                fact['source_refs']=[]
                fact['visual_refs']=[]
                fact['extraction_state']='unclear'
    accepted,_=accept(case);run(case,Adapter(strip_sources))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert items
    for item in items:
        assert item['extraction_state']=='needs_review'
        assert item['facts'] and item['facts'][0]['source_refs']==[]
        assert item['facts'][0]['extraction_state']=='unclear'


def test_clear_fact_without_any_source_degrades_to_unclear(material_inputs):
    """A model-only clear claim stays visible but cannot be used as evidence."""
    case=material_inputs
    def clear_without_source(data,payload):
        for candidate in data['material_candidates']:
            candidate['description']='说明存在，但字段没有可核验来源。'
            for fact in candidate['facts']:
                fact['source_refs']=[];fact['visual_refs']=[];fact['extraction_state']='clear'
    accepted,_=accept(case);run(case,Adapter(clear_without_source))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert len(items)==3
    for item in items:
        assert item['extraction_state']=='needs_review'
        assert item['facts'] and all(f['extraction_state']=='unclear' for f in item['facts'])
        assert all(f['source_refs']==[] for f in item['facts'])
        assert any('清晰事实缺少可核验来源' in q for q in item['questions'])


def test_duplicate_fact_field_is_conflicting_not_a_batch_failure(material_inputs):
    """A dense contract page may repeat a field; keep both rows but block clear use."""
    case=material_inputs
    def duplicate_first_fact(data,payload):
        for candidate in data['material_candidates']:
            candidate['facts'].append(deepcopy(candidate['facts'][0]))
    accepted,_=accept(case);run(case,Adapter(duplicate_first_fact))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert len(items)==3
    for item in items:
        assert len(item['facts'])==2 and len({f['field_key'] for f in item['facts']})==1
        assert all(f['extraction_state']=='conflicting' for f in item['facts'])
        assert item['extraction_state']=='needs_review'
        assert any('重复输出' in question for question in item['questions'])


def test_duplicate_source_ids_are_deduped_without_failing(material_inputs):
    """Repeated harmless ids are formatting noise, not a reason to lose the material."""
    case=material_inputs
    def duplicate_ids(data,payload):
        for candidate in data['material_candidates']:
            if candidate['source_block_ids']:
                candidate['source_block_ids'].append(candidate['source_block_ids'][0])
            candidate['labels'].append(candidate['labels'][0])
    accepted,_=accept(case);run(case,Adapter(duplicate_ids))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert len(items)==3
    for item in items:
        assert len(item['source_block_ids'])==len(set(item['source_block_ids']))
        assert len(item['labels'])==len(set(item['labels']))


def test_untraceable_ocr_reference_degrades_to_visual_source(material_inputs):
    """Low-quality OCR is auxiliary: a valid visual observation keeps the fact auditable."""
    case=material_inputs
    def add_untraceable_ref(data,payload):
        assert payload['blocks']
        fallback=payload['blocks'][0]['block_id']
        for candidate in data['material_candidates']:
            if not candidate['source_block_ids']: candidate['source_block_ids']=[fallback]
            for fact in candidate['facts']:
                fact['source_refs']=[{'block_id':candidate['source_block_ids'][0],'quote':'OCR-NOT-PRESENT'}]
    accepted,_=accept(case);run(case,Adapter(add_untraceable_ref))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert len(items)==3
    for item in items:
        assert item['extraction_state']=='needs_review'
        assert item['facts'] and all(ref['source_method']=='visual_observation' for ref in item['facts'][0]['source_refs'])
        assert any('原文引用无法逐字核验' in q for q in item['questions'])
    assert job['output']['coverage']['complete'] is True


def test_one_untraceable_extra_ref_keeps_traceable_fact(material_inputs):
    """An extra bad citation is dropped only when another strict ref survives."""
    case=material_inputs
    def add_bad_extra(data,payload):
        for candidate in data['material_candidates']:
            source=next(b for b in payload['blocks'] if b['text'])
            bid=source['block_id'];text=source['text']
            if bid not in candidate['source_block_ids']:
                candidate['source_block_ids'].append(bid)
            for fact in candidate['facts']:
                fact['source_refs']=[{'block_id':bid,'quote':text},
                    {'block_id':bid,'quote':'OCR-NOT-PRESENT'}]
                fact['visual_refs']=[]
    accepted,_=accept(case);run(case,Adapter(add_bad_extra))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(case)['items'];assert len(items)==3
    for item in items:
        assert len(item['facts'][0]['source_refs'])==1
        assert item['facts'][0]['source_refs'][0]['quote']
        assert any('多条原文引用' in q for q in item['questions'])


def test_untraceable_native_reference_without_visual_still_fails(material_inputs):
    """Native text remains strict: a bad quote with no visual fallback fails closed."""
    case=material_inputs
    def add_untraceable_ref_no_visual(data,payload):
        assert payload['blocks']
        fallback=payload['blocks'][0]['block_id']
        for candidate in data['material_candidates']:
            if not candidate['source_block_ids']: candidate['source_block_ids']=[fallback]
            for fact in candidate['facts']:
                fact['source_refs']=[{'block_id':candidate['source_block_ids'][0],'quote':'OCR-NOT-PRESENT'}]
                fact['visual_refs']=[]
    accepted,_=accept(case);run(case,Adapter(add_untraceable_ref_no_visual))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='failed',job
    assert job['error']['code']=='AI_OUTPUT_INVALID'
    assert not listing(case)['items']


def test_untraceable_ocr_reference_without_visual_degrades_to_unclear(material_inputs):
    """An OCR-only quote that cannot be traced stays reviewable, not batch-fatal."""
    db,client,settings=material_inputs[0];pid=material_inputs[1]
    # Make the retained source rows genuinely OCR; the fixture normally parses
    # with OCR off, but the degradation rule must not depend on that test setup.
    with db.transaction() as c:
        c.execute(update(source_blocks).where(source_blocks.c.project_id==pid).values(method='ocr'))
    def degrade(data,payload):
        targets=[candidate for candidate in data['material_candidates'] if candidate['source_block_ids']]
        assert targets
        for candidate in targets:
            for fact in candidate['facts']:
                fact['source_refs']=[{'block_id':candidate['source_block_ids'][0],'quote':'OCR-NOT-PRESENT'}]
                fact['visual_refs']=[]
    accepted,_=accept(material_inputs);run(material_inputs,Adapter(degrade))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    items=listing(material_inputs)['items'];assert len(items)==3
    degraded=[f for item in items for f in item['facts'] if f['field_key']=='entity_name' and not f['source_refs']]
    assert degraded and all(f['extraction_state']=='unclear' for f in degraded)
    assert any('OCR 原文引用无法逐字核验' in q for item in items for q in item['questions'])
    assert all(item['extraction_state']=='needs_review' for item in items)


def test_omitted_ocr_block_is_advisory_not_a_publication_blocker(material_inputs):
    """OCR unclassified is visible in coverage and review, but not a hard gate."""
    db,client,settings=material_inputs[0];pid=material_inputs[1]
    with db.engine.connect() as c:
        block=c.execute(select(source_blocks).where(source_blocks.c.project_id==pid)).mappings().first()
    assert block
    with db.transaction() as c:
        c.execute(update(source_blocks).where(source_blocks.c.id==block['id']).values(method='ocr'))
    def omit_ocr(data,payload):
        for candidate in data['material_candidates']:
            candidate['source_block_ids']=[bid for bid in candidate['source_block_ids'] if bid!=block['id']]
        data['unclassified_block_ids']=[]
    accepted,_=accept(material_inputs);run(material_inputs,Adapter(omit_ocr))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    coverage=job['output']['coverage']
    assert block['id'] in coverage['ocr_unclassified_block_ids']
    assert coverage['complete'] is True
    assert coverage['all_blocks_classified'] is False
    assert any('OCR 块未归属' in q for q in job['output']['questions'])
    items=listing(material_inputs)['items'];assert items and all(i['extraction_state']=='needs_review' for i in items)


def test_same_page_ocr_block_omitted_from_candidate_is_adopted(material_inputs):
    """A same-page OCR locator is bookkeeping, not a foreign evidence source."""
    case=material_inputs;(db,_,_),_,ids=case
    with db.engine.begin() as c:
        c.execute(update(source_blocks).where(source_blocks.c.project_id==case[1]).values(method='ocr'))
    seen={}
    def omit_and_cite(data,payload):
        candidate=next(c for c in data['material_candidates'] if c['source_block_ids'])
        target_id=candidate['source_block_ids'][0]
        hit=next(b for b in payload['blocks'] if b['block_id']==target_id)
        candidate['source_block_ids']=[bid for bid in candidate['source_block_ids'] if bid!=target_id]
        candidate['facts'][0]['source_refs']=[{'block_id':target_id,'quote':hit['text']}]
        candidate['facts'][0]['visual_refs']=[]
        seen['target_id']=target_id
    accepted,_=accept(case);run(case,Adapter(omit_and_cite))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    item=next(i for i in listing(case)['items'] if seen['target_id'] in i['source_block_ids'])
    assert seen['target_id'] in item['source_block_ids']
    assert item['facts'][0]['source_refs'][0]['block_id']==seen['target_id']
    assert any('自动补入候选' in q for q in item['questions'])
    assert item['extraction_state']=='needs_review'


@pytest.mark.parametrize('mode,method',[('unknown',None),('native','native_text')])
def test_scope_relaxation_never_adopts_unknown_or_native(material_inputs,mode,method):
    """Unknown ids and native blocks stay fail-closed, with actionable diagnostics."""
    case=material_inputs;(db,_,_),_,ids=case
    if method:
        with db.engine.begin() as c:
            c.execute(update(source_blocks).where(source_blocks.c.project_id==case[1]).values(method=method))
    seen={}
    def cite_invalid(data,payload):
        candidate_index=next(i for i,c in enumerate(data['material_candidates']) if c['source_block_ids'])
        candidate=data['material_candidates'][candidate_index]
        if mode=='unknown':
            target_id='BLK-NOT-FOUND';quote='NOT-PRESENT'
        else:
            target_id=candidate['source_block_ids'][0]
            quote=next(b for b in payload['blocks'] if b['block_id']==target_id)['text']
            candidate['source_block_ids']=[bid for bid in candidate['source_block_ids'] if bid!=target_id]
        candidate['facts'][0]['source_refs']=[{'block_id':target_id,'quote':quote}]
        candidate['facts'][0]['visual_refs']=[]
        seen.update(target_id=target_id,candidate_index=candidate_index)
    accepted,_=accept(case);run(case,Adapter(cite_invalid))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='AI_OUTPUT_INVALID',job
    details=job['error']['details']['attempts'][0]
    assert details['block_id']==seen['target_id']
    assert details['path']==['material_candidates',seen['candidate_index'],'facts',0,'source_refs',0]
    if mode=='unknown':
        assert details['reason']=='unknown_block'
    else:
        assert details['reason']=='outside_candidate' and details['block_method']==method
    assert not listing(case)['items']


def test_ocr_overlap_between_candidate_and_unclassified_is_reconciled(material_inputs):
    """The candidate owns a duplicated OCR block; remove the duplicate bookkeeping row."""
    case=material_inputs;(db,_,_),_,ids=case
    with db.engine.begin() as c:
        c.execute(update(source_blocks).where(source_blocks.c.project_id==case[1]).values(method='ocr'))
    seen={}
    def duplicate(data,payload):
        candidate=next(c for c in data['material_candidates'] if c['source_block_ids'])
        target=candidate['source_block_ids'][0]
        data['unclassified_block_ids']=[target]
        seen['target_id']=target
    accepted,_=accept(case);run(case,Adapter(duplicate))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    assert job['output']['coverage']['complete'] is True
    assert seen['target_id'] not in job['output']['coverage']['unclassified_block_ids']
    assert any('同时出现在候选来源' in q for q in job['output']['questions'])
    assert len(listing(case)['items'])==3


def test_native_overlap_between_candidate_and_unclassified_still_fails(material_inputs):
    """Native text cannot be both published evidence and unclassified context."""
    case=material_inputs;(db,_,_),_,ids=case
    with db.engine.begin() as c:
        c.execute(update(source_blocks).where(source_blocks.c.project_id==case[1]).values(method='native_text'))
    def duplicate(data,payload):
        candidate=next(c for c in data['material_candidates'] if c['source_block_ids'])
        data['unclassified_block_ids']=[candidate['source_block_ids'][0]]
    accepted,_=accept(case);run(case,Adapter(duplicate))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='AI_OUTPUT_INVALID',job
    details=job['error']['details']['attempts'][0]
    assert details['reason']=='native_overlap'
    assert details['overlap_block_ids']


def test_invalid_group_suggestion_is_dropped_without_blocking_materials(material_inputs):
    """Grouping is advisory; one bad suggestion cannot reject the extraction batch."""
    case=material_inputs
    def bad_group(data,payload):
        first,second=data['material_candidates'][:2]
        data['group_suggestions']=[{
            'member_block_ids':[], 'member_asset_ids':[first['visual_asset_ids'][0],second['visual_asset_ids'][0]],
            'relation_kind':'same_document','reason':'仅模拟错误归组建议',
            'source_refs':[{'block_id':'BLK-NOT-FOUND','quote':'NOT-PRESENT'}],'visual_refs':[]}]
    accepted,_=accept(case);run(case,Adapter(bad_group))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    assert job['output']['group_suggestions']==[]
    assert any('归组建议 1 未通过' in q and '已丢弃' in q for q in job['output']['questions'])
    assert len(listing(case)['items'])==3


def test_default_unseen_mock_keeps_unknown_not_current(material_inputs):
    case=material_inputs;accepted,_=accept(case);run(case)
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='INPUT_NOT_READY'
    assert not job['output']['published_current'] and job['output']['coverage']['unresolved_asset_ids']
    assert listing(case)['total']==0 and revision(case)==1


def test_classification_correction_history_invalidation_and_idempotency(material_inputs):
    case=material_inputs;(db,client,settings),pid,_=case
    items,job,_=published(case);item=items[0];old_fact=deepcopy(item['facts'][0])
    body={'expected_input_revision':2,'material_type':'qualification_certificate','labels':['qualification_certificate','personnel_certificate'],'reason':'人工核对类别'}
    url=f"/api/v1/materials/{item['material_id']}/classification"
    r=client.post(url,json=body,headers={'Idempotency-Key':'class'});assert r.status_code==200,r.text
    changed=r.json();validate('Material',changed)
    assert changed['supersedes_material_id']==item['material_id'] and changed['content_hash']!=item['content_hash']
    assert client.post(url,json=body,headers={'Idempotency-Key':'class'}).json()==changed
    assert client.post(url,json={**body,'expected_input_revision':3},headers={'Idempotency-Key':'old'}).status_code==409
    correction={'expected_input_revision':3,'reason':'人工对照原页誊写','corrections':[{'fact_id':changed['facts'][0]['fact_id'],
        'source_block_id':changed['facts'][0]['source_refs'][0]['block_id'],'transcription_text':'人工测试主体',
        'normalized_value':'人工测试主体','unit':None}]}
    url=f"/api/v1/materials/{changed['material_id']}/corrections"
    r=client.post(url,json=correction,headers={'Idempotency-Key':'correct'});assert r.status_code==200,r.text
    corrected=r.json();assert corrected['extraction_state']=='needs_review' and revision(case)==4
    fact=corrected['facts'][0];assert fact['fact_id']!=old_fact['fact_id'] and fact['source_refs'][0]['source_method']=='manual_correction'
    with db.engine.connect() as c:
        old=c.execute(select(materials).where(materials.c.id==item['material_id'])).mappings().one()
        assert old['facts_json'][0]==old_fact
        block=c.execute(select(source_blocks).where(source_blocks.c.id==fact['source_refs'][0]['block_id'])).mappings().one()
        assert block['quality_json']['human_verified'] and block['quality_json']['is_simulated']
    assert corrected['provenance']['invalidation']['recheck_state']=='awaiting_verification'
    assert client.post(url,json=correction,headers={'Idempotency-Key':'correct'}).json()==corrected
    assert listing(case,True)['total']==5


def test_field_confirmation_appends_human_source_and_promotes_only_when_gate_passes(material_inputs):
    """Human visual confirmation is auditable and cannot bypass simulated/coverage gates."""
    case=material_inputs;(db,client,settings),pid,_=case
    items,_,_=published(case);item=items[0]
    # This fixture is honestly simulated; confirmation must keep it non-usable.
    body={'expected_input_revision':revision(case),'reason':'对照原页逐字段确认',
        'confirmations':[{'fact_id':f['fact_id'],'source_block_id':f['source_refs'][0]['block_id']} for f in item['facts']],
        'accept_questions':True}
    url=f"/api/v1/materials/{item['material_id']}/confirmations"
    r=client.post(url,json=body,headers={'Idempotency-Key':'confirm'});assert r.status_code==200,r.text
    changed=r.json();validate('Material',changed)
    assert changed['extraction_state']=='needs_review' and changed['supersedes_material_id']==item['material_id']
    assert changed['provenance']['call']['is_simulated'] is True
    for fact in changed['facts']:
        ref=fact['source_refs'][0];assert ref['source_method']=='manual_correction'
        with db.engine.connect() as c:
            block=c.execute(select(source_blocks).where(source_blocks.c.id==ref['block_id'])).mappings().one()
            assert block['quality_json']['human_verified'] is True
            assert block['quality_json']['confirmation_kind']=='field_visual_confirmation'
    assert client.post(url,json=body,headers={'Idempotency-Key':'confirm'}).json()==changed
    # Controlled promotion test: make the stored call non-simulated, then confirm
    # all facts.  This tests the gate, not a real model success.
    with db.transaction() as c:
        provenance=changed['provenance'];provenance['call']['is_simulated']=False
        c.execute(update(materials).where(materials.c.id==changed['material_id']).values(provenance_json=provenance))
    body={'expected_input_revision':revision(case),'reason':'真实调用来源已具备，逐字段确认',
        'confirmations':[{'fact_id':f['fact_id'],'source_block_id':f['source_refs'][0]['block_id']} for f in changed['facts']],
        'accept_questions':True}
    r=client.post(f"/api/v1/materials/{changed['material_id']}/confirmations",json=body,headers={'Idempotency-Key':'confirm-real'})
    assert r.status_code==200,r.text
    usable=r.json();assert usable['extraction_state']=='usable',usable['provenance']['coverage']
    assert usable['provenance']['origin_kind']=='manual_confirmation'
    assert usable['material_id'] in {m['material_id'] for m in client.get(f'/api/v1/projects/{pid}/materials').json()['items']}
    assert service(case).evidence_units(pid,[usable['material_id']])


def test_weaker_reextraction_does_not_evict_human_confirmed_usable(material_inputs):
    """A new review-only batch is history; it cannot silently replace usable."""
    case=material_inputs;(db,client,settings),pid,_=case
    items,_,_=published(case);old=items[0]
    with db.transaction() as c:
        c.execute(update(materials).where(materials.c.id==old['material_id']).values(extraction_state='usable'))
    accepted,_=accept(case,'weak-reextract')
    assert run_once(JobStore(db),{'extract_materials':service(case,Adapter()).handle})
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='MATERIAL_EXTRACTION_INCOMPLETE'
    assert job['output']['published_current'] is False
    current=listing(case)['items']
    assert {i['material_id'] for i in current} == {i['material_id'] for i in items}
    assert next(i for i in current if i['material_id']==old['material_id'])['extraction_state']=='usable'
    new_ids=set(job['output']['material_ids'])
    assert new_ids and new_ids.isdisjoint({i['material_id'] for i in current})
    assert all(i['artifact_state']=='superseded' for i in listing(case,True)['items'] if i['material_id'] in new_ids)


def test_material_page_profile_is_read_only_and_reports_quality_hints(material_inputs):
    case=material_inputs;(db,client,settings),pid,ids=case
    items,job,_=published(case)
    before=listing(case,True);rev=revision(case)
    r=client.get(f'/api/v1/projects/{pid}/material-profile')
    assert r.status_code==200,r.text
    profile=r.json();assert profile['protocol']=='material_page_profile_v1'
    assert {f['file_id'] for f in profile['files']}==set(ids)
    assert all(f['page_count'] is not None for f in profile['files'])
    assert profile['duplicate_candidates']==[]
    assert profile['group_candidates']==[] and profile['group_candidate_count']==0
    assert profile['quality_summary']['pages']==sum(len(f['pages']) for f in profile['files'])
    assert profile['watermark_page_count']==profile['quality_summary']['watermark_suspected_pages']
    assert listing(case,True)==before and revision(case)==rev
    assert job['output']['page_profile']['protocol']=='material_page_profile_v1'


def test_page_label_parser_avoids_amounts_and_dates():
    from app.services.material_profile import _page_label
    assert _page_label('合同\n第 2 页 共 11 页')==('2/11',11)
    assert _page_label('金额 610000 元\n2026-04-14')==(None,None)
    assert _page_label('3/9')==('3/9',9)


def test_page_profile_group_hints_are_file_level_and_never_automatic():
    from app.services.material_profile import _group_candidates
    def page(file_id, page_index, label, total, doc_type, key=None, value=None):
        return {"file_id": file_id, "original_name": file_id + ".png", "page_index": page_index,
                "printed_page_no": label, "printed_page_total": total,
                "likely_doc_type": doc_type, "doc_key_kind": key, "doc_key": value}
    first = {"file_id": "F1", "original_name": "1.png", "pages": [page("F1", 1, "1/2", 2, "performance_contract", "合同编号", "HT-1")]}
    second = {"file_id": "F2", "original_name": "2.png", "pages": [page("F2", 2, "2/2", 2, "performance_contract", "合同编号", "HT-1")]}
    # A third file sharing only the template/page 1 is not silently merged.
    third = {"file_id": "F3", "original_name": "3.png", "pages": [page("F3", 1, "1/2", 2, "performance_contract")]}
    duplicate = [{"left": first["pages"][0], "right": second["pages"][0], "reason": "版式与文字高度接近"}]
    groups = _group_candidates([first, second, third], duplicate)
    assert all(group["confirmed"] is False for group in groups)
    same = [group for group in groups if group["relation_hint"] == "same_document"]
    assert any(group["file_ids"] == ["F1", "F2"] for group in same)
    assert not any(group["file_ids"] == ["F1", "F2", "F3"] for group in same)
    assert any(group["relation_hint"] == "duplicate_views" and group["file_ids"] == ["F1", "F2"] for group in groups)


def test_package_request_forces_one_complete_wf02_call(material_inputs):
    """A human-declared package boundary overrides per-file batching, never auto-groups."""
    case=material_inputs;(db,client,settings),pid,ids=case
    settings.material_file_batches=True
    adapter=Adapter();body={'file_ids':ids,'expected_input_revision':revision(case),'group_by_folder':True,
        'package':{'title':'同一份业绩合同与验收资料','relation_hint':'evidence_set','instructions':'按页序核对合同、发票、验收关系'}}
    r=client.post(f'/api/v1/projects/{pid}/material-extractions',json=body,headers={'Idempotency-Key':'pkg'})
    assert r.status_code==202,r.text
    accepted=r.json();run(case,adapter)
    job=JobStore(db).get(accepted['job_id']);assert job['state']=='succeeded',job
    assert adapter.calls==1 and len(adapter.received)==3
    assert 'subcalls' not in job['output']['call']
    items=listing(case)['items'];assert len(items)==3
    assert job['output']['coverage']['complete']
    assert all(i['provenance']['package']['title']=='同一份业绩合同与验收资料' for i in items)
    assert all(i['provenance']['package_origin']=='manual' for i in items)
    assert all(i['relation_kind']=='atomic' for i in items)


def folder_extract(case,adapter,key,group_by_folder=True):
    (db,client,settings),pid,ids=case
    body={'file_ids':list(ids.values()),'expected_input_revision':revision(case),'group_by_folder':group_by_folder}
    response=client.post(f'/api/v1/projects/{pid}/material-extractions',json=body,headers={'Idempotency-Key':key})
    assert response.status_code==202,response.text
    accepted=response.json();run(case,adapter)
    job=JobStore(db).get(accepted['job_id']);assert job['state']=='succeeded',job
    return job,listing(case)['items']


def test_folder_grouping_merges_each_direct_folder_but_keeps_root_files_separate(env):
    """A direct folder becomes one candidate boundary; root files stay independent."""
    case=folder_inputs(env);adapter=FolderMergeAdapter()
    job,items=folder_extract(case,adapter,'folder-merge')
    assert adapter.calls==3
    assert len(items)==3
    contract={case[2]['contract-1'],case[2]['contract-2']}
    merged=next(item for item in items if set(item['file_ids'])==contract)
    assert merged['title']=='合同'
    assert merged['provenance']['package_origin']=='folder'
    assert merged['provenance']['folder']=='合同'
    assert merged['provenance']['package']['title']=='合同'
    assert len(merged['file_ids'])==2
    extra=next(item for item in items if item['file_ids']==[case[2]['extra-1']])
    assert extra['title']=='补充' and extra['provenance']['package_origin']=='folder'
    root=next(item for item in items if item['file_ids']==[case[2]['root-1']])
    assert root['provenance']['package'] is None and root['provenance']['package_origin'] is None
    subcalls=job['output']['call']['subcalls'];assert len(subcalls)==3
    contract_call=next(call for call in subcalls if call['folder']=='合同')
    assert set(contract_call['file_ids'])==contract and 'file_id' not in contract_call
    assert job['output']['coverage']['complete']


def test_folder_grouping_keeps_ai_split_for_mixed_folder(env):
    """The folder hint never force-merges candidates from a mixed folder."""
    case=folder_inputs(env);adapter=Adapter()
    job,items=folder_extract(case,adapter,'folder-split')
    assert adapter.calls==3
    contract_items=[item for item in items if set(item['file_ids'])&{case[2]['contract-1'],case[2]['contract-2']}]
    assert len(contract_items)==2
    assert {tuple(item['file_ids']) for item in contract_items}=={(case[2]['contract-1'],),(case[2]['contract-2'],)}
    assert all(item['provenance']['package_origin']=='folder' for item in contract_items)
    assert all(item['provenance']['call']['folder']=='合同' for item in contract_items)
    assert all(item['title']!='合同' for item in contract_items)
    split_call=next(call for call in job['output']['call']['subcalls'] if call['folder']=='合同')
    assert set(split_call['file_ids'])=={case[2]['contract-1'],case[2]['contract-2']}


def test_folder_grouping_can_be_disabled_from_request(env):
    """An explicit false keeps the legacy per-file semantic units."""
    case=folder_inputs(env);case[0][2].material_file_batches=True;adapter=FolderMergeAdapter()
    job,items=folder_extract(case,adapter,'folder-off',False)
    assert adapter.calls==4 and len(items)==4
    assert all(item['provenance']['package'] is None and item['provenance']['package_origin'] is None for item in items)
    assert len(job['output']['call']['subcalls'])==4




def _break_contract_quote(data, payload):
    """Make only the contract folder fail contract validation, not its siblings."""
    package = payload.get('package') or {}
    if package.get('title') != '合同':
        return
    candidate = data['material_candidates'][0]
    candidate['facts'][0]['source_refs'] = [
        {'block_id': 'BLK-does-not-exist', 'quote': '不存在的引文'}
    ]


def test_folder_failure_does_not_block_siblings_and_only_publishes_success(env):
    """One malformed folder must not discard valid sibling folders or publish its files."""
    case = folder_inputs(env)
    (db, client, settings), pid, ids = case
    body = {'file_ids': list(ids.values()), 'expected_input_revision': revision(case), 'group_by_folder': True}
    response = client.post(f'/api/v1/projects/{pid}/material-extractions', json=body,
                           headers={'Idempotency-Key': 'partial-folder'})
    assert response.status_code == 202, response.text
    accepted = response.json()
    run(case, Adapter(mutate=_break_contract_quote))
    job = JobStore(db).get(accepted['job_id'])
    assert job['state'] == 'failed', job
    assert job['error']['code'] == 'MATERIAL_FOLDERS_PARTIAL', job['error']
    assert job['output']['published_current'] is True
    assert job['output']['coverage']['complete'] is True
    assert len(job['output']['call']['subcalls']) == 2
    assert [entry['folder'] for entry in job['output']['failed_folders']] == ['合同']
    assert set(job['output']['failed_folders'][0]['file_ids']) == {ids['contract-1'], ids['contract-2']}
    activity = client.get(f'/api/v1/projects/{pid}/activity').json()
    summary = next(row for row in activity['jobs'] if row['job_id'] == accepted['job_id'])
    assert summary['failed_folders'][0]['label'] == '合同'
    assert summary['failed_folders'][0]['file_count'] == 2
    assert 'details' not in summary['failed_folders'][0]
    assert 'file_ids' not in summary['failed_folders'][0]
    items = listing(case)['items']
    assert len(items) == 2
    assert not any(set(item['file_ids']) & {ids['contract-1'], ids['contract-2']} for item in items)
    assert all(item['artifact_state'] == 'current' and item['extraction_state'] == 'needs_review' for item in items)

    # Retry only the failed folder; the already published folders must remain current
    # and must not be duplicated by the folder-scoped job.
    revision_before_retry = revision(case)
    retried = client.post(
        f'/api/v1/projects/{pid}/material-extractions/{accepted["job_id"]}/folders/0/retry',
        json={'expected_input_revision': revision_before_retry},
        headers={'Idempotency-Key': 'retry-contract-folder'},
    )
    assert retried.status_code == 202, retried.text
    retry_job_id = retried.json()['job_id']
    run(case, FolderMergeAdapter())
    retry_job = JobStore(db).get(retry_job_id)
    assert retry_job['state'] == 'succeeded', retry_job
    assert retry_job['output']['published_current'] is True
    assert retry_job['output']['failed_folders'] == []
    items = listing(case)['items']
    assert len(items) == 3
    contract_item = next(item for item in items if set(item['file_ids']) == {ids['contract-1'], ids['contract-2']})
    assert contract_item['provenance']['folder'] == '合同'
    assert all(item['artifact_state'] == 'current' for item in items)
    repeated = client.post(
        f'/api/v1/projects/{pid}/material-extractions/{accepted["job_id"]}/folders/0/retry',
        json={'expected_input_revision': revision(case)},
        headers={'Idempotency-Key': 'repeat-resolved-folder'},
    )
    assert repeated.status_code == 409, repeated.text
    assert repeated.json()['error']['code'] == 'INPUT_NOT_READY'


def test_folder_retry_rejects_stale_revision_and_generic_retry(env):
    """A stale retry cannot run against newer input; the full-batch retry stays fenced."""
    case = folder_inputs(env)
    (db, client, settings), pid, ids = case
    body = {'file_ids': list(ids.values()), 'expected_input_revision': revision(case), 'group_by_folder': True}
    response = client.post(f'/api/v1/projects/{pid}/material-extractions', json=body,
                           headers={'Idempotency-Key': 'partial-folder-stale'})
    assert response.status_code == 202, response.text
    accepted = response.json()
    run(case, Adapter(mutate=_break_contract_quote))
    parent = JobStore(db).get(accepted['job_id'])
    assert parent['state'] == 'failed' and parent['output']['failed_folders']

    stale = client.post(
        f'/api/v1/projects/{pid}/material-extractions/{accepted["job_id"]}/folders/0/retry',
        json={'expected_input_revision': 1},
        headers={'Idempotency-Key': 'stale-folder-retry'},
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()['error']['code'] == 'VERSION_CONFLICT'

    generic = client.post(f'/api/v1/jobs/{accepted["job_id"]}/retry',
                          headers={'Idempotency-Key': 'generic-folder-retry'})
    assert generic.status_code == 409, generic.text
    assert generic.json()['error']['code'] == 'INPUT_NOT_READY'
    missing = client.post(
        f'/api/v1/projects/{pid}/material-extractions/{accepted["job_id"]}/folders/9/retry',
        json={'expected_input_revision': revision(case)},
        headers={'Idempotency-Key': 'missing-folder-retry'},
    )
    assert missing.status_code == 404, missing.text


def test_partial_reextract_keeps_old_material_from_failed_folder(env):
    """Successful siblings may switch current, but a failed folder's old material survives."""
    case = folder_inputs(env)
    (db, client, settings), pid, ids = case
    initial_job, initial_items = folder_extract(case, FolderMergeAdapter(), 'partial-reextract-initial')
    contract = next(item for item in initial_items if set(item['file_ids']) == {ids['contract-1'], ids['contract-2']})

    body = {'file_ids': list(ids.values()), 'expected_input_revision': revision(case), 'group_by_folder': True}
    response = client.post(f'/api/v1/projects/{pid}/material-extractions', json=body,
                           headers={'Idempotency-Key': 'partial-reextract-second'})
    assert response.status_code == 202, response.text
    accepted = response.json()
    run(case, Adapter(mutate=_break_contract_quote))
    job = JobStore(db).get(accepted['job_id'])
    assert job['state'] == 'failed' and job['error']['code'] == 'MATERIAL_FOLDERS_PARTIAL'
    items = listing(case)['items']
    assert len(items) == 3
    preserved = next(item for item in items if item['material_id'] == contract['material_id'])
    assert preserved['artifact_state'] == 'current'
    assert preserved['extraction_job_id'] == initial_job['job_id']


def test_all_folder_failures_publish_nothing_but_keep_retry_selectors(env):
    """When every folder fails, the current set is untouched and each selector survives."""
    case = folder_inputs(env)
    (db, client, settings), pid, ids = case

    def break_all(data, payload):
        data['material_candidates'][0]['facts'][0]['source_refs'] = [
            {'block_id': 'BLK-does-not-exist', 'quote': '不存在的引文'}
        ]

    body = {'file_ids': list(ids.values()), 'expected_input_revision': revision(case), 'group_by_folder': True}
    response = client.post(f'/api/v1/projects/{pid}/material-extractions', json=body,
                           headers={'Idempotency-Key': 'all-folder-fail'})
    assert response.status_code == 202, response.text
    accepted = response.json()
    run(case, Adapter(mutate=break_all))
    job = JobStore(db).get(accepted['job_id'])
    assert job['state'] == 'failed'
    assert job['error']['code'] == 'MATERIAL_FOLDERS_FAILED'
    assert job['output']['published_current'] is False
    assert job['output']['material_ids'] == []
    assert listing(case)['items'] == []
    assert {entry['folder'] for entry in job['output']['failed_folders']} == {'合同', '补充', None}
    assert revision(case) == 1


def group(case,items,relation='same_document',canonical=None,key='group',**extra):
    body={'expected_input_revision':revision(case),'title':'人工证据组','material_type':'performance_package',
        'member_material_ids':[i['material_id'] for i in items],'relation_kind':relation,'reason':'人工查看两页来源',**extra}
    if canonical:body['canonical_member_id']=canonical
    return case[0][1].post(f'/api/v1/projects/{case[1]}/material-groups',json=body,headers={'Idempotency-Key':key})


@pytest.mark.parametrize('relation,allowed',[('evidence_set',True),('same_document',False)])
def test_evidence_set_keeps_expected_multiple_parties(material_inputs,relation,allowed):
    """A project package may contain buyer and supplier; one document may not."""
    case=material_inputs
    def parties(data,payload):
        for index,candidate in enumerate(data['material_candidates']):
            candidate['entity_name']='主体甲方' if index==0 else '主体乙方'
    items,_,_=published(case,Adapter(parties))
    r=group(case,items,relation,key=f'parties-{relation}')
    if not allowed:
        assert r.status_code==422 and '主体/人员/产品冲突' in r.text
        assert listing(case)['total']==3
        return
    assert r.status_code==200,r.text
    merged=r.json()
    assert merged['entity_name'] is None
    assert any('成员主体字段不一致' in q for q in merged['questions'])
    assert {m['material_id'] for m in merged['group_members']}=={i['material_id'] for i in items}


def test_evidence_set_does_not_promote_single_member_person(material_inputs):
    """A person on one honorary certificate must not become the group's person."""
    case=material_inputs
    def one_person(data,payload):
        for index,candidate in enumerate(data['material_candidates']):
            candidate['person_name']='张三' if index==0 else None
    items,_,_=published(case,Adapter(one_person))
    r=group(case,items,'evidence_set',key='single-person')
    assert r.status_code==200,r.text
    merged=r.json()
    assert merged['person_name'] is None
    assert any('组级人员字段仅来自部分成员' in q for q in merged['questions'])


def test_human_groups_duplicate_canonical_dependencies_and_history(material_inputs):
    case=material_inputs;items,_,_=published(case)
    r=group(case,items[:2]);assert r.status_code==200,r.text
    same=r.json();assert same['extraction_job_id'] is None and len(same['facts'])==2
    assert len(same['provenance']['evidence_unit_ids'])==1 and len(same['provenance']['leaf_material_ids'])==2
    r=group(case,items[:2],'duplicate_views',items[0]['material_id'],key='dup');assert r.status_code==200,r.text
    duplicate=r.json();assert len(duplicate['facts'])==1
    assert duplicate['provenance']['evidence_unit_ids']==items[0]['provenance']['evidence_unit_ids']
    assert {m['role'] for m in duplicate['group_members']}=={'canonical','duplicate_view'}
    # A group cannot include itself through one of its leaves / nested overlap.
    assert group(case,[same,items[0]],key='cycle').status_code==422
    # Mutating a member retires dependent groups, not member facts.
    body={'expected_input_revision':revision(case),'material_type':'business_license','labels':['business_license'],'reason':'复核分类'}
    r=case[0][1].post(f"/api/v1/materials/{items[0]['material_id']}/classification",json=body,headers={'Idempotency-Key':'member-edit'})
    assert r.status_code==200,r.text
    current={i['material_id'] for i in listing(case)['items']}
    assert same['material_id'] not in current and duplicate['material_id'] not in current
    assert any(i['material_id']==same['material_id'] for i in listing(case,True)['items'])


@pytest.mark.parametrize('mutation', ['foreign_asset','bad_region','missing_asset','bad_quote','wrong_observation','unclear_clear'])
def test_visual_bad_output_cannot_publish(material_inputs,mutation):
    def mutate(o,p):
        if mutation=='foreign_asset':o['visual_observations'][0]['asset_id']='ASSET-foreign'
        elif mutation=='bad_region':o['visual_observations'][0]['region']={'x':.8,'y':0,'width':.5,'height':1}
        elif mutation=='missing_asset':o['processed_asset_ids'].pop()
        elif mutation=='bad_quote':o['material_candidates'][0]['facts'][0]['source_refs']=[{'block_id':'BLK-fake','quote':'伪造OCR'}]
        elif mutation=='wrong_observation':o['material_candidates'][0]['facts'][0]['visual_refs']=[{'observation_key':'none'}]
        else:o['visual_observations'][0]['state']='unclear'
    accepted,_=accept(material_inputs);run(material_inputs,Adapter(mutate))
    job=JobStore(material_inputs[0][0]).get(accepted['job_id']);assert job['state']=='failed',job
    assert listing(material_inputs)['total']==0


@pytest.mark.parametrize('case_kind',['blank','cropped','conflict','empty_ocr_explicit'])
def test_empty_ocr_visual_cases_never_usable_or_fill_context(material_inputs,case_kind):
    def mutate(o,p):
        item=o['material_candidates'][0];fact=item['facts'][0];obs=o['visual_observations'][0]
        if case_kind=='blank':
            obs.update(observation='空白或未加载，未见明确查询结果',state='unclear',questions=['未见结果不等于无记录'])
            fact.update(raw_value=None,normalized_value=None,extraction_state='unclear');item['questions']=['页面未加载']
        elif case_kind=='cropped':
            item['entity_name']=None;obs.update(observation='主体被裁切',state='unclear')
            fact.update(raw_value=None,normalized_value=None,extraction_state='unclear');item['questions']=['主体未知']
        elif case_kind=='conflict':
            obs.update(observation='图文冲突',state='conflicting');fact['extraction_state']='conflicting';item['questions']=['图文冲突保留人工复核']
        else:
            item['material_type']='credit_query';item['labels']=['credit_query'];fact['field_key']='query_result'
            obs['observation']='页面明确显示暂无记录';fact.update(raw_value='暂无记录',normalized_value='暂无记录')
    items,_,_=published(material_inputs,Adapter(mutate))
    assert all(i['extraction_state']=='needs_review' for i in items)
    assert not any(i['entity_name']=='测试公司' for i in items)
    if case_kind=='cropped':assert any(i['entity_name'] is None for i in items)


@pytest.mark.parametrize('change',['new_request','context','reparse'])
def test_late_task_cannot_overwrite_current(material_inputs,change):
    case=material_inputs;items,_,_=published(case);accepted,_=accept(case,'late')
    def callback():
        if change=='new_request':accept(case,'newer')
        elif change=='context':
            client=case[0][1];p=client.get('/api/v1/projects/'+case[1]).json()
            r=client.patch('/api/v1/projects/'+case[1],json={'expected_input_revision':p['input_revision'],'context':{**p['context'],'bidder_name':'新主体'}},headers={'Idempotency-Key':'context'})
            assert r.status_code==200,r.text
        else:ParseService(case[0][0],case[0][2]).request(case[2][0],{'force':True},'reparse','tester')
    run(case,Adapter(callback=callback));job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='failed' and (job['output'] is None or not job['output']['published_current'])
    with case[0][0].engine.connect() as c:
        assert len(list(c.execute(select(materials))))==len(items)


def test_partial_failed_reextract_preserves_current_and_retry_no_duplicates(material_inputs):
    case=material_inputs;items,_,_=published(case)
    accepted,_=accept(case,'unseen');run(case)
    job=JobStore(case[0][0]).get(accepted['job_id']);assert job['state']=='failed'
    assert {i['material_id'] for i in listing(case)['items']}=={i['material_id'] for i in items}
    total=listing(case,True)['total']
    retry=JobStore(case[0][0]).retry(accepted['job_id'],'retry','tester');run(case)
    replay=JobStore(case[0][0]).get(retry['job_id']);assert replay['output']['replayed_publication']
    assert listing(case,True)['total']==total


def test_failed_initial_material_retry_reruns_with_new_publication_key(material_inputs):
    """No current material exists yet, so a failed first publish must not replay as final."""
    case=material_inputs
    def no_candidate_output(data,payload):
        data['unclassified_block_ids']=[b['block_id'] for b in payload['blocks']]
        for candidate in data['material_candidates']:
            candidate['source_block_ids']=[]
    accepted,_=accept(case)
    run(case,Adapter(no_candidate_output))
    parent=JobStore(case[0][0]).get(accepted['job_id'])
    assert parent['state']=='failed' and parent['output']['published_current'] is False
    assert not listing(case)['items']
    child=JobStore(case[0][0]).retry(accepted['job_id'],'retry-initial','tester')
    assert child['job_id']!=accepted['job_id']
    with case[0][0].engine.connect() as c:
        parent_key=c.execute(select(jobs.c.input_json).where(jobs.c.id==accepted['job_id'])).scalar()['publication_key']
        child_key=c.execute(select(jobs.c.input_json).where(jobs.c.id==child['job_id'])).scalar()['publication_key']
    assert parent_key!=child_key
    run(case,Adapter())
    result=JobStore(case[0][0]).get(child['job_id'])
    assert result['state']=='succeeded',result
    assert result['output']['published_current'] is True
    assert len(listing(case)['items'])==3


def test_publish_commit_then_worker_failure_retry_once(material_inputs):
    case=material_inputs;adapter=Adapter();accepted,_=accept(case)
    svc=service(case,adapter)
    def crash(job,progress):
        svc.handle(job,progress)
        raise RuntimeError('simulate process failure after committed publication')
    run_once(JobStore(case[0][0]),{'extract_materials':crash})
    before=listing(case);rev=revision(case);calls=adapter.calls
    child=JobStore(case[0][0]).retry(accepted['job_id'],'after-commit','tester')
    run(case,adapter)
    job=JobStore(case[0][0]).get(child['job_id'])
    assert job['state']=='succeeded' and job['output']['replayed_publication']
    assert adapter.calls==calls and listing(case)==before and revision(case)==rev


@pytest.mark.parametrize('bad',['cross_project','duplicate_members','canonical_missing','canonical_foreign','subject_conflict','old_version'])
def test_invalid_groups_refused(material_inputs,bad):
    case=material_inputs;items,_,_=published(case);selected=items[:2];kwargs={}
    if bad=='cross_project':
        other=create(case[0][1],'other')['project_id']
        response=case[0][1].post(f'/api/v1/projects/{other}/material-groups',json={'expected_input_revision':1,'title':'bad','material_type':'performance_package','member_material_ids':[i['material_id'] for i in selected],'relation_kind':'same_document','reason':'bad'},headers={'Idempotency-Key':'bad'})
        assert response.status_code==404;return
    if bad=='duplicate_members':selected=[items[0],items[0]]
    elif bad=='canonical_missing':kwargs['relation']='duplicate_views'
    elif bad=='canonical_foreign':kwargs.update(relation='duplicate_views',canonical=items[2]['material_id'])
    elif bad=='subject_conflict':
        with case[0][0].transaction() as c:c.execute(update(materials).where(materials.c.id==items[1]['material_id']).values(entity_name='不同主体'))
    else:kwargs['expected_input_revision']=1
    response=group(case,selected,key='bad',**kwargs)
    assert response.status_code in (409,422),response.text


def test_unconfigured_real_provider_never_sends_images(material_inputs):
    case=material_inputs;(db,client,settings),pid,ids=case
    settings=settings.model_copy(update={'ai_provider':'internal_model','model_base_url':'','model_name':'','model_api_key':''})
    svc=MaterialService(db,settings)
    accepted=svc.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'real','tester')
    run_once(JobStore(db),{'extract_materials':svc.handle})
    job=JobStore(db).get(accepted['job_id']);assert job['state']=='failed' and job['error']['code']=='AI_NOT_CONFIGURED'
    assert listing(case,True)['total']==0


def test_scope_replay_foreign_and_tender_inputs_rejected(material_inputs):
    case=material_inputs;accepted,body=accept(case)
    client=case[0][1];url=f'/api/v1/projects/{case[1]}/material-extractions'
    assert client.post(url,json=body,headers={'Idempotency-Key':'extract'}).json()==accepted
    for extra in [{'file_ids':[case[2][0]]},{'scope':{'label':'different'}}]:
        assert client.post(url,json={**body,**extra},headers={'Idempotency-Key':'extract'}).status_code==409
    for extra in [{'file_ids':[case[2][0],case[2][0]]},{'scope':None},{'expected_input_revision':9},{'file_ids':['FIL-foreign']}]:
        assert client.post(url,json={**body,**extra},headers={'Idempotency-Key':'invalid'+str(extra)}).status_code in (409,422)
    with case[0][0].transaction() as c:c.execute(update(files).where(files.c.id==case[2][0]).values(source_kind='tender'))
    assert client.post(url,json=body,headers={'Idempotency-Key':'tender'}).status_code==422


def test_correction_rejects_foreign_fact_source_and_duplicates(material_inputs):
    case=material_inputs;items,_,_=published(case);item=items[0]
    body={'expected_input_revision':revision(case),'reason':'bad','corrections':[{'fact_id':item['facts'][0]['fact_id'],
        'source_block_id':items[1]['facts'][0]['source_refs'][0]['block_id'],'transcription_text':'bad','normalized_value':'bad','unit':None}]}
    url=f"/api/v1/materials/{item['material_id']}/corrections"
    assert case[0][1].post(url,json=body,headers={'Idempotency-Key':'bad-source'}).status_code==422
    body['corrections'][0]['source_block_id']=item['facts'][0]['source_refs'][0]['block_id']
    body['corrections']*=2
    assert case[0][1].post(url,json=body,headers={'Idempotency-Key':'duplicate'}).status_code==422
    assert listing(case)['total']==3 and revision(case)==2


def test_multiple_materials_one_file_and_suggestions_not_auto_groups(material_inputs):
    case=material_inputs
    def mutate(o,p):
        item=deepcopy(o['material_candidates'][0]);item['material_type']='qualification_certificate';item['labels']=['qualification_certificate']
        o['material_candidates'].append(item)
        # Two independent candidates associated with two assets; no official material IDs are supplied.
        keys=[x['observation_key'] for x in o['visual_observations'][:2]]
        o['group_suggestions']=[{'member_asset_ids':o['processed_asset_ids'][:2],'relation_kind':'same_document','reason':'仅模拟建议',
            'source_refs':[],'visual_refs':[{'observation_key':keys[0]}]}]
    items,job,_=published(case,Adapter(mutate))
    assert len(items)==4 and all(i['relation_kind']=='atomic' for i in items)
    assert len([i for i in items if case[2][0] in i['file_ids']])==2
    suggestion=job['output']['group_suggestions'][0]
    assert suggestion['confirmed'] is False and len(suggestion['member_material_ids'])>=2
    assert suggestion['source_refs'][0]['source_method']=='visual_observation'


def test_legacy_material_upgrade_preserves_hash_and_facts(tmp_path,monkeypatch):
    from sqlalchemy import MetaData, Table
    from alembic import command
    from alembic.config import Config
    from app.settings import Settings, PROJECT_ROOT
    from app.repositories.database import Database
    from test_s02 import BODY
    url='sqlite:///'+str(tmp_path/'legacy.db');migrate(url,'0001_s02');db=Database(url)
    oldmeta=MetaData();oldp=Table('projects',oldmeta,autoload_with=db.engine);oldm=Table('materials',oldmeta,autoload_with=db.engine)
    accepted=JobStore(db)
    with db.transaction() as c:
        c.execute(insert(oldp).values(id='PRJ-old',name='legacy',context_json=BODY['context'],scope_json=BODY['scope'],input_revision=1,state='preparing',current_verification_job_id=None,decision_json=None,created_at=now(),updated_at=now(),create_request_key='legacy',create_request_hash='legacy',create_response_json={},operation_records_json={}))
    with db.transaction() as c:job=accepted._enqueue(c,'PRJ-old','extract_materials',{},'legacy')
    with db.transaction() as c:
        c.execute(insert(oldm).values(id='MAT-old',project_id='PRJ-old',file_ids_json=[],extraction_job_id=job['job_id'],supersedes_material_id=None,material_type='unknown',entity_name=None,person_name=None,product_model=None,facts_json=[{'fact_id':'FCT-old','field_key':'entity_name','raw_value':None,'normalized_value':None,'unit':None,'extraction_state':'unclear','source_refs':[]}],extraction_state='needs_review',artifact_state='current',content_hash='old-hash'))
    migrate(url)
    with db.engine.connect() as c:
        row=c.execute(select(materials)).mappings().one()
        assert row['content_hash']=='old-hash' and row['facts_json'][0]['fact_id']=='FCT-old'
        assert row['labels_json']==[] and row['provenance_json']=={}
    settings=Settings(_env_file=None,database_url=url,storage_dir=tmp_path/'storage')
    svc=MaterialService(db,settings);assert svc.list('PRJ-old')['total']==0
    assert svc.list('PRJ-old',True)['items'][0]['artifact_state']=='superseded'
    validate('MaterialList',svc.list('PRJ-old',True))
    # Legacy evidence remains historical, never automatically activated.
    config=Config(str(PROJECT_ROOT/'backend/alembic.ini'));monkeypatch.setenv('ZB_DATABASE_URL',url);command.check(config)
    db.engine.dispose()


def test_independent_worker_recover_retry_restart(material_inputs):
    import os
    import subprocess
    import sys
    from app.settings import PROJECT_ROOT
    case=material_inputs;(db,client,settings),pid,ids=case
    accepted,_=accept(case);store=JobStore(db);claimed=store.claim();assert claimed['id']==accepted['job_id']
    with db.transaction() as c:c.execute(update(jobs).where(jobs.c.id==claimed['id']).values(heartbeat_at='2000-01-01T00:00:00+00:00'))
    assert store.recover()==1
    retry=client.post('/api/v1/jobs/'+claimed['id']+'/retry',json={},headers={'Idempotency-Key':'recover'})
    assert retry.status_code==202,retry.text
    code='''
import sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/'tests'))
from test_s07 import Adapter
from app.ai.port import Workflow
from app.settings import Settings
from app.repositories.database import Database
from app.services.materials import MaterialService
from app.tasks.store import JobStore
from app.tasks.worker import run_once
settings=Settings(_env_file=None,database_url=sys.argv[1],storage_dir=sys.argv[2],ai_provider='mock',ocr_provider='none')
db=Database(settings.database_url)
service=MaterialService(db,settings,lambda s,c:Workflow.for_testing(s,c,Adapter()))
assert run_once(JobStore(db),{'extract_materials':service.handle})
'''
    result=subprocess.run([sys.executable,'-c',code,settings.database_url,str(settings.storage_dir)],cwd=PROJECT_ROOT/'backend',
        env={k:v for k,v in os.environ.items() if not k.startswith('ZB_')},capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert store.get(retry.json()['job_id'])['state']=='succeeded'
    frozen=listing(case);assert frozen['total']==3
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f'/api/v1/projects/{pid}/materials').json()==frozen


def test_successor_request_blocks_retry_and_source_staleness(material_inputs):
    case=material_inputs;items,_,_=published(case);accepted,_=accept(case,'will-fail')
    run(case) # explicit default mock fails to replace usable catalogue
    accept(case,'newest')
    with pytest.raises(DomainError) as error:JobStore(case[0][0]).retry(accepted['job_id'],'too-late','tester')
    assert error.value.code=='VERSION_CONFLICT'
    # Parsing a member file anew invalidates its immutable old sources and dependent groups.
    # Each artifact conservatively pins the entire source batch.
    ParseService(case[0][0],case[0][2]).request(case[2][0],{'force':True},'new-parse','tester')
    assert listing(case)['total']==0
    assert all(i['artifact_state']=='superseded' for i in listing(case,True)['items'])


def test_group_revision_preserves_old_relation(material_inputs):
    case=material_inputs;items,_,_=published(case)
    first=group(case,items[:2]);assert first.status_code==200,first.text
    old=first.json()
    revised=group(case,items[:2],'duplicate_views',items[1]['material_id'],key='revise-group',supersedes_material_id=old['material_id'])
    assert revised.status_code==200,revised.text
    new=revised.json();assert new['supersedes_material_id']==old['material_id'] and new['content_hash']!=old['content_hash']
    assert old['material_id'] not in {i['material_id'] for i in listing(case)['items']}
    previous=next(i for i in listing(case,True)['items'] if i['material_id']==old['material_id'])
    assert previous['relation_kind']=='same_document' and previous['group_members']==old['group_members']
    with case[0][0].engine.connect() as c:
        row=c.execute(select(materials).where(materials.c.id==old['material_id'])).mappings().one()
        assert row['content_hash']==old['content_hash']


def test_new_material_types_and_group_roles_are_in_contract_views():
    import json
    from app.settings import PROJECT_ROOT
    domain=json.loads((PROJECT_ROOT/'docs/current/contracts/domain.schema.json').read_text())
    openapi=json.loads((PROJECT_ROOT/'docs/current/contracts/openapi.json').read_text())
    for view in (domain['$defs'], openapi['components']['schemas']):
        for name in ('MaterialClassificationRequest','MaterialGroupRequest'):
            enum=view[name]['properties']['material_type']['enum']
            assert 'award_notice' in enum and 'id_card' in enum, name
        roles=view['MaterialGroupRequest']['properties']['member_roles']['anyOf'][0]['additionalProperties']['enum']
        assert {'contract','acceptance','invoice','announcement','certificate','query','other'} <= set(roles)


def test_group_member_roles_are_controlled_hints_not_proof(material_inputs):
    case=material_inputs;items,_,_=published(case)
    roles={items[0]['material_id']:'contract',items[1]['material_id']:'acceptance'}
    r=group(case,items[:2],member_roles=roles);assert r.status_code==200,r.text
    assert {m['material_id']:m['role'] for m in r.json()['group_members']}==roles
    assert r.json()['extraction_state']=='needs_review'
    bad=group(case,items[:2],member_roles={items[0]['material_id']:'invented'},key='bad-role')
    assert bad.status_code==422


def test_lost_lease_cannot_write_sources_or_materials(material_inputs):
    case=material_inputs;accepted,_=accept(case)
    def callback():
        with case[0][0].transaction() as c:c.execute(update(jobs).where(jobs.c.id==accepted['job_id']).values(claim_token='new-owner'))
    run(case,Adapter(callback=callback))
    assert listing(case,True)['total']==0
    with case[0][0].engine.connect() as c:
        assert not list(c.execute(select(source_blocks).where(source_blocks.c.method=='visual_observation')))


def test_pending_partial_extraction_publishes_known_subset_without_unknown(material_inputs):
    """One unknown navigation page must not suppress all known first-batch materials."""
    case=material_inputs
    def mutate(o,p):
        o['material_candidates'][0]['material_type']='unknown';o['material_candidates'][0]['labels']=['unknown']
    accepted,_=accept(case);run(case,Adapter(mutate));job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='MATERIAL_EXTRACTION_INCOMPLETE'
    # The unknown candidate stays history; the two known candidates are a
    # reviewable current subset.  Activating the batch pins is required for the
    # current rows to remain valid after publication.
    assert job['output']['partial'] and job['output']['published_current']
    assert len(job['output']['current_material_ids'])==2
    assert len(job['output']['unpublished_material_ids'])==1
    assert listing(case)['total']==2 and listing(case,True)['total']==3
    assert all(i['artifact_state']=='current' for i in listing(case)['items'])
    with case[0][0].engine.connect() as c:
        assert {r[0] for r in c.execute(select(files.c.active_state).where(files.c.id.in_(case[2])))}=={'active'}


def test_existing_current_set_is_not_replaced_by_unknown_partial_batch(material_inputs):
    """A later unknown/partial batch must leave the prior complete current set intact."""
    case=material_inputs
    before,_,_=published(case)
    def mutate(o,p):
        o['material_candidates'][0]['material_type']='unknown';o['material_candidates'][0]['labels']=['unknown']
    accepted,_=accept(case,key='retry-unknown',ids=[case[2][0]]);run(case,Adapter(mutate))
    job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='failed' and not job['output']['published_current']
    assert listing(case)['items']==before
    assert all(i['artifact_state']=='current' for i in listing(case)['items'])


def test_final_asset_pin_change_rejects_publication(material_inputs):
    case=material_inputs;accepted,_=accept(case)
    def callback():
        with case[0][0].transaction() as c:
            fid=case[2][0];f=c.execute(select(files).where(files.c.id==fid)).mappings().one()
            j=c.execute(select(jobs).where(jobs.c.id==f['current_parse_job_id'])).mappings().one()
            output=deepcopy(j['output_json']);output['visual_assets'][0]['sha256']='0'*64
            c.execute(update(jobs).where(jobs.c.id==j['id']).values(output_json=output))
    run(case,Adapter(callback=callback));job=JobStore(case[0][0]).get(accepted['job_id'])
    assert job['state']=='failed' and job['error']['code']=='VERSION_CONFLICT'
    assert not job['output']['published_current'] and listing(case,True)['total']==0


def test_evidence_unit_guard_requires_canonical_relation_not_image_count(material_inputs):
    case=material_inputs;items,_,_=published(case)
    r=group(case,items[:2],'duplicate_views',items[0]['material_id']);assert r.status_code==200,r.text
    grouped=r.json()
    # Explicit DB fixtures emulate already verified artifacts solely to test the future-use guard.
    # This does not enable the real model image capability or upgrade the stage acceptance.
    with case[0][0].transaction() as c:
        for item in [*items,grouped]:
            provenance=deepcopy(item['provenance']);provenance['call']['is_simulated']=False
            c.execute(update(materials).where(materials.c.id==item['material_id']).values(extraction_state='usable',provenance_json=provenance))
    with pytest.raises(DomainError):service(case).evidence_units(case[1],[items[0]['material_id'],items[1]['material_id']])
    units=service(case).evidence_units(case[1],[grouped['material_id']])
    assert units==items[0]['provenance']['evidence_unit_ids'] and len(units)==1


def test_two_synthetic_contract_pages_manual_group(env):
    import io
    from PIL import Image, ImageDraw
    db,client,settings=env;pid=create(client)['project_id'];ids=[]
    for page in (2,1):
        image=Image.new('RGB',(640,480),'white');draw=ImageDraw.Draw(image)
        draw.text((30,30),f'S07 SYNTHETIC CONTRACT\nProject Alpha\nTest Supplier\nPage {page}/2',fill='black')
        output=io.BytesIO();image.save(output,'PNG')
        r=client.post(f'/api/v1/projects/{pid}/files',files={'file':(f'unrelated-{7-page}.png',output.getvalue())},data={'source_kind':'material'},headers={'Idempotency-Key':f'contract-{page}'})
        assert r.status_code==201,r.text
        fid=r.json()['file_id'];ids.append(fid)
        parser=ParseService(db,settings);parser.request(fid,{},f'parse-contract-{page}','tester')
        run_once(JobStore(db),{'parse':parser.handle})
    case=(env,pid,ids)
    def mutate(o,p):
        for item in o['material_candidates']:
            item.update(material_type='performance_contract',labels=['performance_contract'],entity_name='Test Supplier',title='Synthetic contract page')
            item['facts'][0].update(field_key='project_name',raw_value='Project Alpha',normalized_value='Project Alpha')
        for obs in o['visual_observations']:obs['observation']='Project Alpha'
    items,_,_=published(case,Adapter(mutate))
    assert len(items)==2 and all(i['material_type']=='performance_contract' for i in items)
    response=group(case,items);assert response.status_code==200,response.text
    combined=response.json()
    assert len(combined['file_ids'])==2 and len(combined['provenance']['evidence_unit_ids'])==1
    assert len(combined['facts'])==2 and all(f['field_key']=='project_name' for f in combined['facts'])
    assert len({f['source_refs'][0]['block_id'] for f in combined['facts']})==2
    assert combined['extraction_state']=='needs_review'


def test_file_batches_preserve_atomic_sources_and_no_cross_file_suggestions(material_inputs):
    """Complete-file children retain every page/block; publish only once globally."""
    case=material_inputs;(db,client,settings),pid,ids=case
    settings.material_file_batches=True
    adapter=Adapter();accepted,_=accept(case);run(case,adapter)
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    assert len(job['output']['call']['subcalls'])==3
    assert len(listing(case)['items'])==3 and revision(case)==2
    assert job['output']['coverage']['complete']
    for item in listing(case)['items']:
        assert item['provenance']['call']['file_id']==item['file_ids'][0]
    assert {x['file_id'] for x in job['output']['call']['subcalls']}==set(ids)
    # Failure in a later child must not commit any first-child material/source.
    accepted,_=accept(case,'again')
    class FailLater(Adapter):
        def invoke(self,*args):
            if self.calls==1:raise DomainError('AI_UPSTREAM_FAILED','controlled child failure',503)
            return super().invoke(*args)
    before=listing(case)
    run(case,FailLater())
    failed=JobStore(db).get(accepted['job_id'])
    assert failed['state']=='failed' and revision(case)==2
    assert listing(case)==before


def test_edge_ocr_noise_is_preserved_without_blocking_publication():
    """Narrow page-edge OCR fragments stay visible as quality noise, never facts."""
    blocks={
        'BLK-noise':{'method':'ocr','text':'ac. at','quality':{'confidence':43.06},'bbox':{'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906}},
        'BLK-center':{'method':'ocr','text':'ac. at','quality':{'confidence':43.06},'bbox':{'xyxy':[600,800,624,877],'page_width':1473,'page_height':1906}},
        'BLK-high':{'method':'ocr','text':'ac. at','quality':{'confidence':91.0},'bbox':{'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906}},
        'BLK-chinese':{'method':'ocr','text':'第1页','quality':{'confidence':43.06},'bbox':{'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906}},
        'BLK-long':{'method':'ocr','text':'扫描全能王 创建','quality':{'confidence':43.06},'bbox':{'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906}},
        'BLK-native':{'method':'native_text','text':'ac. at','quality':{'confidence':43.06},'bbox':{'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906}},
        'BLK-stamp':{'method':'ocr','text':'[= yer =)','quality':{'confidence':74.5},'bbox':{'xyxy':[1109,748,1159,970],'page_width':1224,'page_height':1584}},
        'BLK-high-long':{'method':'ocr','text':'Business Stamp','quality':{'confidence':91.0},'bbox':{'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906}},
        'BLK-single-center':{'method':'ocr','text':'一','quality':{'confidence':95.0},'bbox':{'xyxy':[931,502,953,525],'page_width':1224,'page_height':1584}},
        'BLK-single-very-high':{'method':'ocr','text':'一','quality':{'confidence':98.1},'bbox':{'xyxy':[931,502,953,525],'page_width':1224,'page_height':1584}},
    }
    assert _edge_noise_block_ids(list(blocks),blocks)==['BLK-noise','BLK-stamp','BLK-single-center']


def test_low_confidence_ocr_context_is_auxiliary_not_a_blocker(material_inputs):
    """A low-confidence OCR block on a delivered page is context, never a fact."""
    case=material_inputs;(db,_,_),_,ids=case
    with db.engine.begin() as c:
        target=c.execute(select(source_blocks).where(source_blocks.c.file_id.in_(ids)).limit(1)).mappings().one()
        c.execute(update(source_blocks).where(source_blocks.c.id==target['id']).values(
            method='ocr',text='其他页面表格中的低置信辅助文字',
            bbox_json={'xyxy':[300,300,500,360],'page_width':800,'page_height':1000},
            quality_json={'engine':'tesseract','confidence':41.2,'role':'primary_ocr'}))
        target_id=target['id']
    def low_confidence_only(data,payload):
        data['unclassified_block_ids']=[target_id]
        for candidate in data['material_candidates']:
            candidate['source_block_ids']=[bid for bid in candidate['source_block_ids'] if bid!=target_id]
    accepted,_=accept(case);run(case,Adapter(low_confidence_only))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    coverage=job['output']['coverage']
    assert coverage['quality_fragment_block_ids']==[]
    assert coverage['low_quality_ocr_context_block_ids']==[target_id]
    assert coverage['complete'] is True and coverage['all_blocks_classified'] is False
    assert any('低置信 OCR' in q for q in job['output']['questions'])
    assert listing(case)['items'] and all(i['extraction_state']=='needs_review' for i in listing(case)['items'])


def test_low_quality_ocr_helper_requires_delivered_page():
    blocks={
        'B-low':{'method':'ocr','file_id':'F','page_index':1,'quality':{'confidence':40},'text':'低置信文字','bbox':{'xyxy':[300,300,500,360],'page_width':800,'page_height':1000}},
        'B-high':{'method':'ocr','file_id':'F','page_index':1,'quality':{'confidence':80},'text':'高置信文字','bbox':{'xyxy':[300,300,500,360],'page_width':800,'page_height':1000}},
        'B-native':{'method':'native_text','file_id':'F','page_index':1,'quality':{'confidence':40},'text':'原生文字','bbox':{'xyxy':[300,300,500,360],'page_width':800,'page_height':1000}},
    }
    pages=[{'file_id':'F','page_index':1,'asset_id':'A','image_state':'ready'}]
    assert _low_quality_ocr_context_block_ids(list(blocks),blocks,pages,{'A'})==['B-low']
    assert _low_quality_ocr_context_block_ids(list(blocks),blocks,pages,set())==[]


def test_one_edge_noise_fragment_publishes_but_keeps_review_question(material_inputs):
    """A preserved edge fragment must not deadlock initial publishing, but never becomes usable."""
    case=material_inputs;(db,_,_),_,ids=case
    with db.engine.begin() as c:
        target=c.execute(select(source_blocks).where(source_blocks.c.file_id.in_(ids)).limit(1)).mappings().one()
        c.execute(update(source_blocks).where(source_blocks.c.id==target['id']).values(
            method='ocr',text='ac. at',
            bbox_json={'xyxy':[1360,1454,1384,1531],'page_width':1473,'page_height':1906},
            quality_json={'engine':'tesseract','confidence':43.06,'role':'primary_ocr'}))
        target_id=target['id']
    def edge_only(data,payload):
        data['unclassified_block_ids']=[target_id]
        for candidate in data['material_candidates']:
            candidate['source_block_ids']=[bid for bid in candidate['source_block_ids'] if bid!=target_id]
    accepted,_=accept(case);run(case,Adapter(edge_only))
    job=JobStore(db).get(accepted['job_id'])
    assert job['state']=='succeeded',job
    assert job['output']['coverage']['quality_fragment_block_ids']==[target_id]
    assert target_id in job['output']['coverage']['unclassified_block_ids']
    assert job['output']['coverage']['complete'] is True
    assert job['output']['coverage']['all_blocks_classified'] is False
    assert any('质量噪声' in q for q in job['output']['questions'])
    assert listing(case)['items'] and all(i['extraction_state']=='needs_review' for i in listing(case)['items'])


@pytest.mark.parametrize('review_invalid',[False,True])
def test_coverage_review_is_model_owned_and_retains_valid_partial_on_failure(material_inputs,review_invalid):
    """Coverage review never autoassigns blocks or upgrades a failed review."""
    case=material_inputs;settings=case[0][2];settings.material_coverage_retries=1
    class Review(Adapter):
        def invoke(self,op,prompt,payload,images):
            if self.calls==1:
                assert payload['coverage_feedback']['unclassified_block_ids']
                if review_invalid:raise DomainError('AI_OUTPUT_INVALID','controlled invalid review',422)
            return super().invoke(op,prompt,payload,images)
    adapter=Review()
    def first_partial(data,payload):
        if adapter.calls==1:
            bid=payload['blocks'][-1]['block_id']
            for candidate in data['material_candidates']:
                candidate['source_block_ids']=[x for x in candidate['source_block_ids'] if x!=bid]
            data['unclassified_block_ids']=[bid]
    adapter.mutate=first_partial
    accepted,_=accept(case);run(case,adapter)
    result=JobStore(case[0][0]).get(accepted['job_id'])
    assert adapter.calls==2 if not review_invalid else adapter.calls==1
    assert result['output']['coverage']['complete'] is (not review_invalid)
    assert result['state']==('failed' if review_invalid else 'succeeded')
    if review_invalid:
        assert result['output']['coverage']['unclassified_block_ids']
        assert result['error']['code']=='MATERIAL_EXTRACTION_INCOMPLETE'

"""Deterministic UI transaction controls, explicitly mock, NOT model acceptance.

Run only while the separate worker is stopped. Uses two copies of one synthetic
license so duplicate-view/canonical interactions have an honest fixture relation.
No expected-result/gold/reference files, no real model invocation. Never run this
against a user's normal database; this runner is fixed to the S10 isolated copy.
"""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'backend'))
from app.settings import Settings
from app.main import create_app
from app.repositories.database import Database
from app.services.parsing import ParseService
from app.services.materials import MaterialService
from app.schemas.requirements import ExtractionRequest
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from app.ai.port import Workflow
from fastapi.testclient import TestClient

class ControlAdapter:
    """Fixed fixture facts with explicit mock provenance; no semantic certification."""
    def invoke(self,operation,prompt,payload,images):
        assert operation=='wf02' and images
        out={'material_candidates':[],'questions':['S10 deterministic mock UI control, not semantic acceptance'], 'unclassified_block_ids':[], 'visual_observations':[], 'processed_asset_ids':[a['asset_id'] for a in payload['visual_assets']], 'unresolved_asset_ids':[], 'group_suggestions':[]}
        for i,a in enumerate(payload['visual_assets']):
            key='control-'+str(i);value='青禾数智测试有限公司'
            out['visual_observations'].append({'observation_key':key,'asset_id':a['asset_id'],'region':None,'observation':value,'state':'clear','ocr_block_ids':[],'questions':['显式模拟观察']})
            out['material_candidates'].append({'material_type':'business_license','labels':['business_license'],'title':'S10模拟营业执照视图','entity_name':value,'person_name':None,'product_model':None,'source_block_ids':[b['block_id'] for b in payload['blocks'] if b['file_id']==a['file_id']], 'visual_asset_ids':[a['asset_id']],'questions':['仅程序事务控制，模拟事实未认证'], 'facts':[{'field_key':'entity_name','raw_value':value,'normalized_value':value,'unit':None,'extraction_state':'clear','source_refs':[],'visual_refs':[{'observation_key':key}]}]})
        return json.dumps(out,ensure_ascii=False)

def main():
    folder=ROOT/'var/acceptance/s10-live';record=folder/'mock-controls.json'
    if record.exists():raise SystemExit('Existing control record preserved')
    if not (folder/'app.db').exists():raise SystemExit('Run serve_s10.py prepare first')
    s=Settings().model_copy(update={'database_url':'sqlite:///'+str(folder/'app.db'),'storage_dir':folder/'storage','ai_provider':'mock','ocr_provider':'tesseract'})
    db=Database(s.database_url);store=JobStore(db)
    def take(r):
        assert r.status_code<400,r.text
        return r.json()
    with TestClient(create_app(s)) as client:
        p=take(client.post('/api/v1/projects',json={'name':'S10确定性UI事务（mock）','context':{'bidder_name':'青禾数智测试有限公司','project_leader':'林明','deadline':'2026-11-30T09:00:00+08:00','timezone':'Asia/Shanghai'},'scope':{'label':'仅界面事务控制，不核验模型准确率'}},headers={'Idempotency-Key':'s10-mock-control'}));pid=p['project_id'];ids=[]
        path=ROOT/'docs/group_platform_materials_v1/samples/initial/01_营业执照_模拟.png'
        for i in range(2):
            f=take(client.post(f'/api/v1/projects/{pid}/files',files={'file':(f'同件视图-{i+1}.png',path.read_bytes())},data={'source_kind':'material'},headers={'Idempotency-Key':f'control-file-{i}'}));ids.append(f['file_id'])
            take(client.post('/api/v1/files/'+f['file_id']+'/parse',json={},headers={'Idempotency-Key':f'control-parse-{i}'}));run_once(store,{'parse':ParseService(db,s).handle})
        service=MaterialService(db,s,workflow_factory=lambda s,c:Workflow.for_testing(s,c,ControlAdapter()))
        accepted=service.request(pid,ExtractionRequest(file_ids=ids,expected_input_revision=1),'control-extract','s10-mock-fixture')
        run_once(store,{'extract_materials':service.handle});job=store.get(accepted['job_id']);assert job['state']=='succeeded',job['error']
        record.write_text(json.dumps({'project_id':pid,'file_ids':ids,'job_id':accepted['job_id'],'is_simulated':True,'real_model_called':False,'purpose':'UI transactions only'},indent=2)+'\n')
        print(json.dumps({'project_id':pid,'materials':len(service.list(pid)['items']),'is_simulated':True,'real_model_called':False}))
    db.engine.dispose()
if __name__=='__main__':main()

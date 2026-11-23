"""Opt-in S08 real WF01/WF03 acceptance on existing synthetic fixtures only.

Copy the passed synthetic WF02 database/storage, never change that evidence or
read gold/reference bids. Prepare does real extraction; reviewed IDs must be
explicitly supplied to verify, after comparing private candidates to original
text. Confirmation here is an audited synthetic acceptance review, not a claim
that an unreviewed real tender or material has been professionally certified.
"""
import argparse,json,os,sqlite3,subprocess,sys,shutil
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'backend'))
from app.settings import Settings
from app.main import create_app
from app.repositories.database import Database
from app.services.parsing import ParseService
from app.services.requirements import RequirementService
from app.services.verifications import VerificationService
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from fastapi.testclient import TestClient


def save(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('phase',choices=['prepare','verify']);parser.add_argument('--run');parser.add_argument('--reviewed-ids',nargs='+');parser.add_argument('--verification-key',default='s08-verify');args=parser.parse_args()
    folder=Path(args.run).resolve() if args.run else ROOT/'var/acceptance'/('s08-real-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    if not folder.is_relative_to(ROOT/'var/acceptance'):raise ValueError('Only local acceptance run directories')
    folder.mkdir(parents=True,exist_ok=True)
    if args.phase=='prepare':
        source=ROOT/'var/acceptance/real-materials-repeat-20261123-215054/run-1'
        if (folder/'app.db').exists():raise ValueError('New run required')
        with sqlite3.connect(source/'app.db') as old,sqlite3.connect(folder/'app.db') as new:old.backup(new)
        shutil.copytree(source/'storage',folder/'storage')
    s=Settings().model_copy(update={'ai_provider':'internal_model','database_url':'sqlite:///'+str(folder/'app.db'),'storage_dir':folder/'storage','ocr_provider':'none'})
    subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=ROOT/'backend',env={**os.environ,'ZB_DATABASE_URL':s.database_url},check=True,capture_output=True)
    db=Database(s.database_url);store=JobStore(db);calls=[]
    import app.ai.model as model
    original=model.ChatCompletionsAdapter.complete
    def capture(self,request):
        response=original(self,request);calls.append({'operation':request.operation,'provider_run_id':response.provider_run_id,'model_id':response.model_id})
        (folder/(args.phase+'-'+args.verification_key+f'-call-{len(calls):03d}-private.txt')).write_text(response.text);return response
    model.ChatCompletionsAdapter.complete=capture
    def take(response):
        if response.status_code>=400:raise RuntimeError('API error '+str(response.status_code)+': '+response.text)
        return response.json()
    try:
        with TestClient(create_app(s)) as client:
            pid=take(client.get('/api/v1/projects'))['items'][0]['project_id']
            if args.phase=='prepare':
                p=take(client.get('/api/v1/projects/'+pid))
                take(client.patch('/api/v1/projects/'+pid,json={'expected_input_revision':p['input_revision'],'context':{'bidder_name':'青禾数智测试有限公司','project_leader':'林明','deadline':'2026-11-30T09:00:00+08:00','timezone':'Asia/Shanghai'},'scope':{'label':'原初四项模拟要求S08限定验收'}},headers={'Idempotency-Key':'s08-context'}))
                source=ROOT/'docs/group_platform_materials_v1/samples/output/pdf/模拟招标要求.pdf'
                fid=take(client.post(f'/api/v1/projects/{pid}/files',files={'file':('synthetic-tender.pdf',source.read_bytes())},data={'source_kind':'tender'},headers={'Idempotency-Key':'s08-tender'}))['file_id']
                take(client.post(f'/api/v1/files/{fid}/parse',json={},headers={'Idempotency-Key':'s08-parse'}));run_once(store,{'parse':ParseService(db,s).handle})
                rev=take(client.get('/api/v1/projects/'+pid))['input_revision']
                accepted=take(client.post(f'/api/v1/projects/{pid}/requirement-extractions',json={'file_ids':[fid],'expected_input_revision':rev},headers={'Idempotency-Key':'s08-extract'}))
                run_once(store,{'extract_requirements':RequirementService(db,s).handle})
                reqs=take(client.get(f'/api/v1/projects/{pid}/requirements'));save(folder/'requirements-private.json',reqs)
                parsed=take(client.get('/api/v1/files/'+fid));save(folder/'tender-private.json',parsed)
                report={'phase':'prepare','project_id':pid,'job':store.get(accepted['job_id']),'requirements':reqs['total'],'is_simulated':False,'input_role':'synthetic_only','gold_used':False,'business_accuracy_verified':False}
            else:
                if not args.reviewed_ids:raise ValueError('Explicit reviewed IDs required')
                rev=take(client.get('/api/v1/projects/'+pid))['input_revision']
                for rid in args.reviewed_ids:
                    req=next(x for x in take(client.get(f'/api/v1/projects/{pid}/requirements'))['items'] if x['requirement_id']==rid)
                    take(client.post(f'/api/v1/projects/{pid}/reviews',json={'target_kind':'requirement','target_id':rid,'target_revision':req['revision'],'expected_input_revision':rev,'decision':'confirm','note':'S08模拟验收：执行者已对照模拟招标原文核对该条款；不认证材料真实性'},headers={'Idempotency-Key':'s08-review-'+rid,'X-Actor-ID':'synthetic-acceptance-reviewer'}))
                accepted=take(client.post(f'/api/v1/projects/{pid}/verifications',json={'requirement_ids':args.reviewed_ids,'expected_input_revision':rev},headers={'Idempotency-Key':args.verification_key}))
                run_once(store,{'verify':VerificationService(db,s).handle})
                job=store.get(accepted['job_id']);matrix=take(client.get(f'/api/v1/projects/{pid}/checks'));save(folder/(args.verification_key+'-matrix-private.json'),matrix);save(folder/(args.verification_key+'-job-private.json'),job)
                report={'phase':'verify','project_id':pid,'job_id':job['job_id'],'job_state':job['state'],'error':job['error'],'is_simulated':False,'input_role':'synthetic_only','gold_used':False,'business_accuracy_verified':False,
                    'scope_count':len(args.reviewed_ids),'matrix_count':len(matrix['items']),'states':[i['result']['check_state'] if i['result'] else i['action_state'] for i in matrix['items']],
                    'material_states':[m['extraction_state'] for m in take(client.get(f'/api/v1/projects/{pid}/materials'))['items']]}
            report['calls']=calls;save(folder/(args.phase+('-'+args.verification_key if args.phase=='verify' else '')+'-summary.json'),report)
            print(json.dumps({'run':str(folder.relative_to(ROOT)),**{k:v for k,v in report.items() if k not in ('job','project_id')}}),flush=True)
    finally:model.ChatCompletionsAdapter.complete=original;db.engine.dispose()

if __name__=='__main__':main()

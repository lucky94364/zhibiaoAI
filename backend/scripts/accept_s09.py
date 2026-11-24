"""Real S09 integration using copied S08 synthetic acceptance, never gold inputs.

Only the two pre-existing supplement fixtures are added. No reference bid or
expected-result file is read. The copied pending/active versions and all failed
steps remain available under ignored var/acceptance. No material is certified or
requirement auto-confirmed by this runner.
"""
import argparse,json,os,sqlite3,shutil,subprocess,sys
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'backend'))
from app.settings import Settings
from app.main import create_app
from app.repositories.database import Database
from app.services.verifications import VerificationService
from app.services.supplements import SupplementService
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from app.models import files,jobs
from sqlalchemy import select
from fastapi.testclient import TestClient


def save(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['setup','replace','add','parse-failure','retry']);parser.add_argument('--run');parser.add_argument('--operation-id');args=parser.parse_args()
    folder=Path(args.run).resolve() if args.run else ROOT/'var/acceptance'/('s09-real-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    if not folder.is_relative_to(ROOT/'var/acceptance'):raise ValueError('Use a local acceptance folder')
    folder.mkdir(parents=True,exist_ok=True)
    if args.mode=='setup':
        source=ROOT/'var/acceptance/s08-real-20261123-222653'
        if (folder/'app.db').exists():raise ValueError('New folder required')
        with sqlite3.connect(source/'app.db') as a,sqlite3.connect(folder/'app.db') as b:a.backup(b)
        shutil.copytree(source/'storage',folder/'storage')
    s=Settings().model_copy(update={'ai_provider':'internal_model','database_url':'sqlite:///'+str(folder/'app.db'),'storage_dir':folder/'storage','ocr_provider':'tesseract'})
    subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=ROOT/'backend',env={**os.environ,'ZB_DATABASE_URL':s.database_url},check=True,capture_output=True)
    db=Database(s.database_url);store=JobStore(db);calls=[];stamp=args.mode+'-'+datetime.now().strftime('%H%M%S')
    import app.ai.model as model
    original=model.ChatCompletionsAdapter.complete
    def capture(self,request):
        try:
            response=original(self,request);calls.append({'operation':request.operation,'provider_run_id':response.provider_run_id,'model_id':response.model_id})
            (folder/(stamp+f'-call-{len(calls):03d}-private.txt')).write_text(response.text);return response
        finally:save(folder/(stamp+'-calls.json'),calls)
    model.ChatCompletionsAdapter.complete=capture
    def take(response):
        if response.status_code>=400:raise RuntimeError('Acceptance API error '+str(response.status_code)+': '+response.text)
        return response.json()
    try:
        with TestClient(create_app(s)) as client:
            pid=take(client.get('/api/v1/projects'))['items'][0]['project_id'];base=f'/api/v1/projects/{pid}'
            before=take(client.get(base+'/checks'));p=take(client.get(base));revision=p['input_revision']
            with db.engine.connect() as c:parse_before={r['id']:r['current_parse_job_id'] for r in c.execute(select(files).where(files.c.project_id==pid,files.c.active_state=='active')).mappings()}
            report={'mode':args.mode,'is_simulated':False,'input_role':'synthetic_only','gold_used':False,'business_accuracy_verified':False,'before_revision':revision}
            if args.mode=='setup':
                ids=[x['requirement_id'] for x in take(client.get(base+'/requirements'))['items']]
                # The S08 synthetic reviewer confirmations are reused as-is; the
                # stricter S09 config requires a genuinely new verification.
                accepted=take(client.post(base+'/verifications',json={'requirement_ids':ids,'expected_input_revision':revision},headers={'Idempotency-Key':stamp}))
                run_once(store,{'verify':VerificationService(db,s).handle});job=store.get(accepted['job_id']);report.update(job_id=job['job_id'],job_state=job['state'],error=job['error'])
            else:
                if args.mode=='retry':
                    operation=take(client.get('/api/v1/supplements/'+args.operation_id));take(client.post('/api/v1/jobs/'+operation['job_id']+'/retry',json={},headers={'Idempotency-Key':stamp}))
                else:
                    path=ROOT/'docs/group_platform_materials_v1/samples/supplement'/('01_负责人证书_有效_模拟.png' if args.mode=='replace' else '02_实施服务合同_模拟.png')
                    content=b'broken synthetic image bytes' if args.mode=='parse-failure' else path.read_bytes()
                    fid=take(client.post(base+'/files',files={'file':(path.name,content)},data={'source_kind':'material'},headers={'Idempotency-Key':stamp+'-upload'}))['file_id']
                    after_upload=take(client.get(base+'/checks'));report['pending_upload_preserved_matrix']=after_upload==before
                    body={'operation':'replace' if args.mode=='replace' else 'add','new_file_ids':[fid],'expected_input_revision':revision,'reason':'S09既有模拟补材真实验收'}
                    if args.mode=='replace':
                        catalog=take(client.get(base+'/materials'))['items'];person=next(m for m in catalog if m['material_type']=='personnel_certificate');body['target_file_id']=person['file_ids'][0]
                        report['target_file_id']=body['target_file_id']
                    operation=take(client.post(base+'/supplements',json=body,headers={'Idempotency-Key':stamp}))
                    report['accepted_preserved_matrix']=take(client.get(base+'/checks'))==before
                oid=operation['operation_id'];report['operation_id']=oid
                run_once(store,{'supplement':SupplementService(db,s).handle});operation=take(client.get('/api/v1/supplements/'+oid))
                report.update(operation_state=operation['state'],error=operation['error'],affected_count=len(operation['affected_requirement_ids']),committed_revision=operation['details'].get('committed_revision'),children=operation['details'].get('children'))
                save(folder/(stamp+'-operation-private.json'),operation)
            matrix=take(client.get(base+'/checks'));save(folder/(stamp+'-matrix-private.json'),matrix)
            report.update(after_revision=take(client.get(base))['input_revision'],matrix_count=len(matrix['items']),states=[i['result']['check_state'] if i['result'] else i['action_state'] for i in matrix['items']],validities=[i['validity'] for i in matrix['items']],calls=calls)
            with db.engine.connect() as c:
                current={r['id']:r['current_parse_job_id'] for r in c.execute(select(files).where(files.c.project_id==pid,files.c.active_state=='active')).mappings()}
                report['unchanged_file_parse_reused']=all(current[fid]==jid for fid,jid in parse_before.items() if fid in current)
                if report.get('target_file_id'):
                    target=c.execute(select(files).where(files.c.id==report['target_file_id'])).mappings().one();report['old_target_preserved']=target['active_state']=='superseded' and target['current_parse_job_id']==parse_before[target['id']]
            save(folder/(stamp+'-summary.json'),report);print(json.dumps({'run':str(folder.relative_to(ROOT)),**report}),flush=True)
    finally:model.ChatCompletionsAdapter.complete=original;db.engine.dispose()

if __name__=='__main__':main()

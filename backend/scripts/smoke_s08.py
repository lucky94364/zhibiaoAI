"""Actual API + serial worker + process restart, isolated synthetic tender only."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import httpx

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT/'backend'
PYTHON = str(BACKEND/'.venv/bin/python')


def main():
    (ROOT/'var').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='s08-smoke-',dir=ROOT/'var') as temp:
        env={**os.environ,'ZB_AI_PROVIDER':'mock','ZB_OCR_PROVIDER':'none','ZB_DATABASE_URL':'sqlite:///'+str(Path(temp)/'app.db'),'ZB_STORAGE_DIR':str(Path(temp)/'storage')}
        subprocess.run([PYTHON,'-m','alembic','upgrade','head'],cwd=BACKEND,env=env,check=True,capture_output=True)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        url=f'http://127.0.0.1:{port}/api/v1'
        def start():
            process=subprocess.Popen([PYTHON,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],cwd=BACKEND,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            with httpx.Client(base_url=url,trust_env=False,timeout=2) as client:
                for _ in range(60):
                    try:
                        if client.get('/health').status_code==200:return process
                    except httpx.HTTPError:pass
                    if process.poll() is not None:raise RuntimeError('API startup failed')
                    time.sleep(.1)
            process.terminate();process.wait(timeout=5);raise RuntimeError('API startup timeout')
        def once():
            subprocess.run([PYTHON,'-m','app.tasks.worker','--once'],cwd=BACKEND,env=env,check=True,capture_output=True,timeout=60)
        process=start()
        try:
            with httpx.Client(base_url=url,trust_env=False,timeout=10) as client:
                body={'name':'S08独立招标清单验收','context':{'bidder_name':'模拟主体','project_leader':'模拟负责人','deadline':'2026-11-30T09:00:00+08:00','timezone':'Asia/Shanghai'},'scope':{'label':'S08模拟','requirement_domains':['supplier','commercial'],'selection_mode':'human_selected'}}
                response=client.post('/projects',json=body,headers={'Idempotency-Key':'project'});assert response.status_code==201,response.text
                pid=response.json()['project_id']
                pdf=(ROOT/'docs/group_platform_materials_v1/samples/output/pdf/模拟招标要求.pdf').read_bytes()
                response=client.post(f'/projects/{pid}/files',files={'file':('tender.pdf',pdf)},data={'source_kind':'tender'},headers={'Idempotency-Key':'upload'});assert response.status_code==201,response.text
                fid=response.json()['file_id']
                parsed=client.post(f'/files/{fid}/parse',json={},headers={'Idempotency-Key':'parse'});assert parsed.status_code==202,parsed.text
                once();assert client.get('/jobs/'+parsed.json()['job_id']).json()['state']=='succeeded'
                body={'file_ids':[fid],'expected_input_revision':1}
                accepted=client.post(f'/projects/{pid}/requirement-extractions',json=body,headers={'Idempotency-Key':'extract'});assert accepted.status_code==202,accepted.text
                once();job=client.get('/jobs/'+accepted.json()['job_id']).json();assert job['state']=='succeeded',job
                result=client.get(f'/projects/{pid}/requirements').json();assert result['total']>0 and result['extraction']['is_simulated']
                item=result['items'][0]
                review={'target_kind':'requirement','target_id':item['requirement_id'],'target_revision':item['revision'],'expected_input_revision':2,'decision':'confirm','note':'mock结构验收，不是业务核验结论'}
                response=client.post(f'/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'confirm'});assert response.status_code==200,response.text
                assert client.post(f'/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'confirm'}).json()==response.json()
                candidate={k:v for k,v in item.items() if k not in ('requirement_id','revision','content_hash','review_state')}
                candidate.update(handling_type='evidence',phase='bid',requirement_domain='supplier')
                for c in candidate['conditions']:c['operator']='semantic'
                revised=client.put('/requirements/'+item['requirement_id'],json={'expected_revision':item['revision'],'candidate':candidate},headers={'Idempotency-Key':'revise'});assert revised.status_code==200,revised.text
                item=revised.json();review.update(target_revision=item['revision'],expected_input_revision=3)
                assert client.post(f'/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'confirm-new'}).status_code==200
                payload={'requirement_ids':[item['requirement_id']],'expected_input_revision':3}
                accepted=client.post(f'/projects/{pid}/verifications',json=payload,headers={'Idempotency-Key':'verify'});assert accepted.status_code==202,accepted.text
                once();job=client.get('/jobs/'+accepted.json()['job_id']).json();assert job['state']=='succeeded',job
                frozen=client.get(f'/projects/{pid}/checks').json();assert len(frozen['items'])==1 and frozen['is_simulated']
                checked=frozen['items'][0];state=checked['result']['check_state']
                review.update(target_kind='check',target_id=checked['result']['check_id'],target_revision=None)
                response=client.post(f'/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'check-review'});assert response.status_code==200,response.text
                assert client.post(f'/projects/{pid}/reviews',json=review,headers={'Idempotency-Key':'check-review'}).json()==response.json()
                frozen=client.get(f'/projects/{pid}/checks').json()
                assert frozen['items'][0]['review_state']=='confirmed' and frozen['items'][0]['result']['check_state']==state
        finally:process.terminate();process.wait(timeout=5)
        process=start()
        try:
            with httpx.Client(base_url=url,trust_env=False,timeout=5) as client:
                assert client.get(f'/projects/{pid}/checks').json()==frozen
            print(json.dumps({'api_worker':'passed','tender_only':'passed','checks':len(frozen['items']),'review_replay':'passed','api_restart_read':'passed','provider':'mock','real_model_called':False},ensure_ascii=False))
        finally:process.terminate();process.wait(timeout=5)


if __name__=='__main__':main()

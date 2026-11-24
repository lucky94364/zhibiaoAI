"""S09 real HTTP + separate worker + restart; broken synthetic input, no model call."""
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
    with tempfile.TemporaryDirectory(prefix='s09-smoke-',dir=ROOT/'var') as temp:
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
                body={'name':'S09独立招标清单验收','context':{'bidder_name':'模拟主体','project_leader':'模拟负责人','deadline':'2026-11-30T09:00:00+08:00','timezone':'Asia/Shanghai'},'scope':{'label':'S09模拟','requirement_domains':['supplier','commercial'],'selection_mode':'human_selected'}}
                response=client.post('/projects',json=body,headers={'Idempotency-Key':'project'});assert response.status_code==201,response.text
                pid=response.json()['project_id']
                response=client.post(f'/projects/{pid}/files',files={'file':('broken.png',b'broken synthetic image')},data={'source_kind':'material'},headers={'Idempotency-Key':'upload'})
                assert response.status_code==201,response.text
                fid=response.json()['file_id'];before=client.get(f'/projects/{pid}/checks').json()
                body={'operation':'add','new_file_ids':[fid],'expected_input_revision':1,'reason':'S09独立进程故障验收'}
                response=client.post(f'/projects/{pid}/supplements',json=body,headers={'Idempotency-Key':'supplement'})
                assert response.status_code==202,response.text
                accepted=response.json();oid=accepted['operation_id']
                assert client.post(f'/projects/{pid}/supplements',json=body,headers={'Idempotency-Key':'supplement'}).json()==accepted
                assert client.get(f'/projects/{pid}/checks').json()==before
                once();op=client.get('/supplements/'+oid).json();assert op['state']=='failed',op
                assert client.get(f'/projects/{pid}').json()['input_revision']==1
                assert client.get(f'/projects/{pid}/checks').json()==before
                frozen=op
        finally:process.terminate();process.wait(timeout=5)
        process=start()
        try:
            with httpx.Client(base_url=url,trust_env=False,timeout=5) as client:
                assert client.get('/supplements/'+oid).json()==frozen
                response=client.post('/jobs/'+frozen['job_id']+'/retry',json={},headers={'Idempotency-Key':'retry-parent'})
                assert response.status_code==202,response.text
                once();op=client.get('/supplements/'+oid).json();assert op['state']=='failed' and op['job_id']==response.json()['job_id']
                assert client.get(f'/projects/{pid}').json()['input_revision']==1
            print(json.dumps({'api_worker':'passed','supplement_idempotency':'passed','precommit_failure':'passed','api_restart_read':'passed','explicit_parent_retry':'passed','provider':'mock','real_model_called':False}))
        finally:process.terminate();process.wait(timeout=5)


if __name__=='__main__':main()

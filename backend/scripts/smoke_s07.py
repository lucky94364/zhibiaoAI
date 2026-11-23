"""Real local HTTP/CLI worker: default mock remains unresolved, restart persists history."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import httpx

ROOT=Path(__file__).resolve().parents[2]
BACKEND=ROOT/'backend'
PYTHON=str(BACKEND/'.venv/bin/python')


def main():
    (ROOT/'var').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='s07-smoke-',dir=ROOT/'var') as temp:
        env={**os.environ,'ZB_AI_PROVIDER':'mock','ZB_OCR_PROVIDER':'none',
            'ZB_DATABASE_URL':'sqlite:///'+str(Path(temp)/'app.db'),'ZB_STORAGE_DIR':str(Path(temp)/'storage')}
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
        def once():subprocess.run([PYTHON,'-m','app.tasks.worker','--once'],cwd=BACKEND,env=env,check=True,capture_output=True,timeout=60)
        process=start()
        try:
            with httpx.Client(base_url=url,trust_env=False,timeout=10) as client:
                body={'name':'S07默认mock未看图验收','context':{'bidder_name':'模拟主体','project_leader':'模拟负责人',
                    'deadline':'2026-11-30T09:00:00+08:00','timezone':'Asia/Shanghai'},'scope':{'label':'S07模拟'}}
                r=client.post('/projects',json=body,headers={'Idempotency-Key':'project'});assert r.status_code==201,r.text
                pid=r.json()['project_id']
                data=(ROOT/'docs/group_platform_materials_v1/samples/output/pdf/模拟财务资料_2025_文字版.pdf').read_bytes()
                r=client.post(f'/projects/{pid}/files',files={'file':('renamed.pdf',data)},data={'source_kind':'material'},headers={'Idempotency-Key':'upload'});assert r.status_code==201,r.text
                fid=r.json()['file_id']
                r=client.post(f'/files/{fid}/parse',json={},headers={'Idempotency-Key':'parse'});assert r.status_code==202,r.text
                once();assert client.get('/jobs/'+r.json()['job_id']).json()['state']=='succeeded'
                body={'file_ids':[fid],'expected_input_revision':1}
                r=client.post(f'/projects/{pid}/material-extractions',json=body,headers={'Idempotency-Key':'extract'});assert r.status_code==202,r.text
                accepted=r.json();assert client.post(f'/projects/{pid}/material-extractions',json=body,headers={'Idempotency-Key':'extract'}).json()==accepted
                once();job=client.get('/jobs/'+accepted['job_id']).json()
                assert job['state']=='failed' and job['error']['code']=='INPUT_NOT_READY',job
                assert job['output']['call']['is_simulated'] and job['output']['coverage']['unresolved_asset_ids']
                assert client.get(f'/projects/{pid}/materials').json()['total']==0
                frozen=client.get(f'/projects/{pid}/materials?include_history=true').json();assert frozen['total']>0
        finally:process.terminate();process.wait(timeout=5)
        process=start()
        try:
            with httpx.Client(base_url=url,trust_env=False,timeout=5) as client:
                assert client.get(f'/projects/{pid}/materials?include_history=true').json()==frozen
                assert client.get('/jobs/'+accepted['job_id']).json()==job
            print(json.dumps({'api_worker':'passed','unseen_mock_not_current':'passed','history_persisted':'passed',
                'api_restart_read':'passed','provider':'mock','real_model_called':False}))
        finally:process.terminate();process.wait(timeout=5)


if __name__=='__main__':main()

"""S10 recovery/source read APIs: project isolation and no input/output leakage.

These program checks do not certify real models. Browser and real calls are
recorded separately in S10.md and the ignored synthetic acceptance directory.
"""
from test_s02 import env, create
from test_s04 import parse, SAMPLES
from app.tasks.store import JobStore


def test_activity_restores_persisted_tasks_without_private_payloads(env):
    db,client,_=env;pid=create(client)['project_id'];other=create(client,'other')['project_id']
    store=JobStore(db)
    jid=store.enqueue(pid,'verify',{'private_snapshot':'never-in-recovery-index','stage':{'operation_id':'SUP-test-owner'}},'read-index')['job_id']
    store.enqueue(other,'verify',{},'other-job')
    response=client.get(f'/api/v1/projects/{pid}/activity');assert response.status_code==200
    data=response.json();assert [j['job_id'] for j in data['jobs']]==[jid]
    assert 'input' not in response.text and 'private_snapshot' not in response.text
    assert 'output' not in data['jobs'][0] and data['jobs'][0]['state']=='queued'
    assert data['jobs'][0]['owner_operation_id']=='SUP-test-owner'
    assert client.get('/api/v1/projects/unknown/activity').status_code==404
    assert client.get(f'/api/v1/projects/{pid}/activity').json()==data


def test_source_locator_pins_real_parse_and_refuses_cross_project(env):
    db,client,s=env
    fid,jid,_=parse(env,(SAMPLES/'output/pdf/模拟财务资料_2025_文字版.pdf').read_bytes(),'finance.pdf')
    pid=create(client)['project_id']
    detail=client.get('/api/v1/files/'+fid).json();block=detail['blocks'][0]
    response=client.get(f'/api/v1/projects/{pid}/sources/'+block['block_id']);assert response.status_code==200
    source=response.json();assert source['block']['parse_job_id']==jid and source['block']['page_index']==block['page_index']
    assert source['file']['current_parse_job_id']==jid
    assert source['file']['supplement_operation_id'] is None
    other=create(client,'source-other')['project_id']
    assert client.get(f'/api/v1/projects/{other}/sources/'+block['block_id']).status_code==404

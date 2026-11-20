"""Real HTTP upload/download across API process restart in an isolated var directory."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx

root = Path(__file__).resolve().parents[2]
backend = root / 'backend'
(root / 'var').mkdir(exist_ok=True)
work = Path(tempfile.mkdtemp(prefix='s03-smoke-', dir=root / 'var'))
env = {**os.environ, 'ZB_DATABASE_URL': 'sqlite:///' + str(work / 'db.sqlite'), 'ZB_STORAGE_DIR': str(work / 'storage')}
subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=backend, env=env, check=True)
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
base = f'http://127.0.0.1:{port}/api/v1'
def start():
    process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--port', str(port)], cwd=backend, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            httpx.get(base + '/health').raise_for_status()
            return process
        except httpx.HTTPError:
            time.sleep(.1)
    process.terminate()
    process.wait()
    raise RuntimeError('API startup failed')
process = start()
records = []
try:
    body = {'name': 'S03独立验收', 'context': {'bidder_name': '模拟主体', 'project_leader': '模拟人员', 'deadline': '2026-11-30T09:00:00+08:00', 'timezone': 'Asia/Shanghai'}, 'scope': {'label': '上传验收'}}
    response = httpx.post(base + '/projects', json=body, headers={'Idempotency-Key': 'project'})
    response.raise_for_status()
    pid = response.json()['project_id']
    samples = root / 'docs/group_platform_materials_v1/samples'
    for index, sample in enumerate(['output/pdf/模拟财务资料_2025_文字版.pdf', 'initial/01_营业执照_模拟.png']):
        path = samples / sample
        data = path.read_bytes()
        response = httpx.post(base + f'/projects/{pid}/files', files={'file': (path.name, data)}, data={'source_kind': 'material'}, headers={'Idempotency-Key': str(index)})
        response.raise_for_status()
        records.append((response.json()['file_id'], data))
finally:
    process.terminate()
    process.wait(timeout=5)
process = start()
try:
    assert httpx.get(base + f'/projects/{pid}/files').json()['total'] == 2
    for fid, data in records:
        response = httpx.get(base + f'/files/{fid}/content')
        response.raise_for_status()
        assert response.content == data
    print('PASS: PDF/PNG HTTP upload, process restart, list and identical downloads; evidence:', work)
finally:
    process.terminate()
    process.wait(timeout=5)

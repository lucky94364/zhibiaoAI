"""Real API + independent worker evidence, using only existing simulated samples."""
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import httpx
from docx import Document

root = Path(__file__).resolve().parents[2]
backend = root / 'backend'
(root / 'var').mkdir(exist_ok=True)
work = Path(tempfile.mkdtemp(prefix='s04-smoke-', dir=root / 'var'))
env = {**os.environ, 'ZB_DATABASE_URL': 'sqlite:///' + str(work / 'db.sqlite'), 'ZB_STORAGE_DIR': str(work / 'storage'), 'ZB_OCR_PROVIDER': 'tesseract'}
subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=backend, env=env, check=True)
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
base = f'http://127.0.0.1:{port}/api/v1'
process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--port', str(port)], cwd=backend, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(60):
        try:
            httpx.get(base + '/health').raise_for_status(); break
        except httpx.HTTPError:
            time.sleep(.1)
    body = {'name': 'S04模拟验收', 'context': {'bidder_name': '模拟主体', 'project_leader': '模拟人员', 'deadline': '2026-11-30T09:00:00+08:00', 'timezone': 'Asia/Shanghai'}, 'scope': {'label': '解析验收'}}
    response = httpx.post(base + '/projects', json=body, headers={'Idempotency-Key': 'project'}); response.raise_for_status()
    pid = response.json()['project_id']
    samples = root / 'docs/group_platform_materials_v1/samples'
    inputs = [(Path(s).name, (samples / s).read_bytes()) for s in ['output/pdf/模拟财务资料_2025_文字版.pdf', 'output/pdf/模拟负责人证书_过期_扫描版.pdf', 'initial/01_营业执照_模拟.png', 'supplement/01_负责人证书_有效_模拟.png']]
    doc = Document()
    from docx.oxml.ns import qn
    doc.styles['Normal'].font.name = 'STSong'
    doc.styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'), 'STSong')
    doc.add_paragraph('模拟合同 编号A001 日期2026-11-20 金额100万元 比例10%')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0,0).text = '表头'; table.cell(0,0).merge(table.cell(0,1))
    table.cell(1,0).text = '金额'; table.cell(1,1).text = '100万元'
    stream = io.BytesIO(); doc.save(stream)
    inputs.append(('模拟合同.docx', stream.getvalue()))
    results = []
    for index, (name, data) in enumerate(inputs):
        result = httpx.post(base + f'/projects/{pid}/files', files={'file': (name, data)}, data={'source_kind': 'material'}, headers={'Idempotency-Key': f'upload-{index}'}); result.raise_for_status()
        fid = result.json()['file_id']
        result = httpx.post(base + f'/files/{fid}/parse', json={}, headers={'Idempotency-Key': f'parse-{index}'}); result.raise_for_status()
        jid = result.json()['job_id']
        subprocess.run([sys.executable, '-m', 'app.tasks.worker', '--once'], cwd=backend, env=env, check=True)
        detail = httpx.get(base + f'/files/{fid}').json()
        (work / f'{index}-detail.json').write_text(json.dumps(detail, ensure_ascii=False, indent=2))
        for asset in detail['visual_assets']:
            image = httpx.get(base + f"/files/{fid}/pages/{asset['page_index']}"); image.raise_for_status()
            (work / f"{index}-page-{asset['page_index']}.png").write_bytes(image.content)
        job = httpx.get(base + f'/jobs/{jid}').json()
        results.append({'name': name, 'state': job['state'], 'text': '\n'.join(b['text'] for b in detail['blocks']), 'pages': detail['page_manifest'], 'issues': detail['issues']})
    (work / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print('EVIDENCE', work)
    for result in results:
        print(result['name'], result['state'], result['text'][:180])
finally:
    process.terminate(); process.wait(timeout=5)

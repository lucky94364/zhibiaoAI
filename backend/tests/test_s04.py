import io
import json
from pathlib import Path
import pytest
from PIL import Image
from sqlalchemy import select, update
from fastapi.testclient import TestClient
from app.models import files, source_blocks
from app.services.parsing import ParseService
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from app.settings import PROJECT_ROOT
from test_s02 import env, create, validate
from test_s03 import upload

SAMPLES = PROJECT_ROOT / 'docs/group_platform_materials_v1/samples'


def parse(env, data, name, key='one', settings=None):
    db, client, config = env
    pid = create(client)['project_id']
    fid = upload(client, pid, data, name, key).json()['file_id']
    response = client.post(f'/api/v1/files/{fid}/parse', json={}, headers={'Idempotency-Key': key})
    assert response.status_code == 202, response.text
    service = ParseService(db, settings or config)
    run_once(JobStore(db), {'parse': service.handle})
    return fid, response.json()['job_id'], service


def test_native_pdf_and_history(env):
    data = (SAMPLES / 'output/pdf/模拟财务资料_2025_文字版.pdf').read_bytes()
    fid, jid, service = parse(env, data, 'finance.pdf')
    db, client, settings = env
    detail = client.get(f'/api/v1/files/{fid}').json()
    validate('FileDetail', detail)
    text = '\n'.join(b['text'] for b in detail['blocks'])
    assert '2025' in text and '青禾' in text
    assert detail['visual_assets'] and detail['page_manifest'][0]['image_state'] == 'ready'
    image = client.get(f'/api/v1/files/{fid}/pages/1')
    assert image.status_code == 200
    import hashlib
    assert hashlib.sha256(image.content).hexdigest() == detail['visual_assets'][0]['sha256']
    assert Image.open(io.BytesIO(image.content)).width > 100
    for b in detail['blocks']:
        validate('SourceBlock', b)
    for asset in detail['visual_assets']:
        validate('VisualAsset', asset)
    newer = client.post(f'/api/v1/files/{fid}/parse', json={'force': True}, headers={'Idempotency-Key': 'new'}).json()
    run_once(JobStore(db), {'parse': service.handle})
    old = client.get(f'/api/v1/files/{fid}', params={'parse_job_id': jid}).json()
    assert old['blocks'] == detail['blocks']
    assert client.get(f'/api/v1/files/{fid}').json()['blocks'][0]['block_id'] != old['blocks'][0]['block_id']
    assert client.get(f'/api/v1/files/{fid}').json()['file']['active_state'] == 'pending'


def test_missing_ocr_preserves_image_and_retry(env):
    fid, jid, service = parse(env, (SAMPLES / 'initial/01_营业执照_模拟.png').read_bytes(), 'license.png')
    db, client, _ = env
    output = JobStore(db).get(jid)
    assert output['state'] == 'failed'
    assert output['output']['page_manifest'][0]['ocr_state'] == 'not_configured'
    assert output['output']['page_manifest'][0]['image_state'] == 'ready'
    retried = client.post(f'/api/v1/jobs/{jid}/retry', headers={'Idempotency-Key': 'retry'}).json()
    run_once(JobStore(db), {'parse': service.handle})
    assert JobStore(db).get(retried['job_id'])['output']['document_artifact_id'] != output['output']['document_artifact_id']
    assert client.get(f'/api/v1/files/{fid}/pages/1').status_code == 200


def test_corrupt_and_late_job(env):
    fid, jid, service = parse(env, b'not a pdf', 'bad.pdf')
    db, client, _ = env
    assert JobStore(db).get(jid)['state'] == 'failed'
    assert client.get(f'/api/v1/files/{fid}').json()['file']['parse_state'] == 'failed'
    # Queue two different jobs before running: older outputs may remain historical only.
    pid = create(client)['project_id']
    fid = upload(client, pid, (SAMPLES / 'output/pdf/模拟财务资料_2025_文字版.pdf').read_bytes(), key='good').json()['file_id']
    first = service.request(fid, {}, 'first', 'tester')
    second = service.request(fid, {'force': True}, 'second', 'tester')
    run_once(JobStore(db), {'parse': service.handle})
    assert JobStore(db).get(first['job_id'])['output']['published_current'] is False
    assert service.files.get_row(fid)['current_parse_job_id'] == second['job_id']
    run_once(JobStore(db), {'parse': service.handle})
    assert JobStore(db).get(second['job_id'])['output']['published_current'] is True


def test_partial_page_failure(env, monkeypatch):
    import pypdfium2
    original = pypdfium2.PdfPage.render
    def fail(self, *args, **kwargs):
        raise RuntimeError('injected render failure')
    monkeypatch.setattr(pypdfium2.PdfPage, 'render', fail)
    fid, jid, service = parse(env, (SAMPLES / 'output/pdf/模拟财务资料_2025_文字版.pdf').read_bytes(), 'render.pdf')
    output = JobStore(env[0]).get(jid)['output']
    assert output['blocks'] and output['parse_state'] == 'partial'
    assert output['page_manifest'][0]['image_state'] == 'failed'


def test_docx_native_without_converter(env, monkeypatch):
    from docx import Document
    import app.parsers.word as word
    doc = Document()
    from docx.oxml.ns import qn
    doc.styles['Normal'].font.name = 'STSong'
    doc.styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'), 'STSong')
    doc.add_paragraph('模拟合同 编号A001 日期2026-11-20 金额100万元 比例10%')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0,0).text = '表头'
    table.cell(0,0).merge(table.cell(0,1))
    table.cell(1,0).text = '金额'
    table.cell(1,1).text = '100万元'
    stream = io.BytesIO(); doc.save(stream)
    monkeypatch.setattr(word, 'converter', lambda _: None)
    fid, jid, service = parse(env, stream.getvalue(), 'native.docx')
    detail = service.detail(fid)
    assert any('10%' in b['text'] for b in detail['blocks'])
    assert any(b['native_anchor']['kind'] == 'table_cell' for b in detail['blocks'])
    assert all(b['page_index'] is None for b in detail['blocks'])
    assert not detail['visual_assets']
    assert JobStore(env[0]).get(jid)['state'] == 'failed'

def test_real_docx_conversion(env):
    from docx import Document
    doc = Document()
    from docx.oxml.ns import qn
    doc.styles['Normal'].font.name = 'STSong'
    doc.styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'), 'STSong')
    doc.add_paragraph('模拟合同 编号A001 日期2026-11-20 金额100万元 比例10%')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0,0).text = '表头'
    table.cell(0,0).merge(table.cell(0,1))
    table.cell(1,0).text = '金额'
    table.cell(1,1).text = '100万元'
    stream = io.BytesIO(); doc.save(stream)
    fid, jid, service = parse(env, stream.getvalue(), 'conversion.docx')
    output = JobStore(env[0]).get(jid)['output']
    assert output['converter_version'].startswith('LibreOffice')
    assert output['frozen_pdf_key']
    assert output['visual_assets']
    assert any(b['page_index'] == 1 and '10%' in b['text'] for b in output['blocks'])
    assert any(b['page_index'] is None and b['native_anchor'] for b in service.detail(fid)['blocks'])

@pytest.mark.parametrize('sample,expected', [
    ('output/pdf/模拟负责人证书_过期_扫描版.pdf', ['林明', '青禾数智测试有限公司', '2026年10月31日']),
    ('initial/01_营业执照_模拟.png', ['青禾数智测试有限公司', '长期']),
    ('supplement/01_负责人证书_有效_模拟.png', ['林明', '2027年12月31日']),
])
def test_real_chinese_ocr(env, sample, expected):
    settings = env[2].model_copy(update={'ocr_provider': 'tesseract'})
    from app.ocr.tesseract import probe
    assert probe(settings), '真实OCR测试需要已安装Tesseract及完整chi_sim+eng语言包'
    fid, jid, service = parse(env, (SAMPLES / sample).read_bytes(), Path(sample).name, settings=settings)
    output = JobStore(env[0]).get(jid)['output']
    text = ''.join(b['text'] for b in output['blocks'] if b['method'] == 'ocr')
    text = ''.join(text.split())
    for value in expected:
        assert value in text
    assert output['page_manifest'][0]['ocr_state'] == 'succeeded'


def test_rotated_image_and_empty_ocr(env):
    settings = env[2].model_copy(update={'ocr_provider': 'tesseract'})
    original = Image.open(SAMPLES / 'initial/01_营业执照_模拟.png')
    stream = io.BytesIO(); original.rotate(90, expand=True).save(stream, 'PNG')
    fid, jid, service = parse(env, stream.getvalue(), 'rotated.png', settings=settings)
    output = JobStore(env[0]).get(jid)['output']
    assert output['visual_assets'][0]['rotation'] == 90
    assert '长期' in ''.join(''.join(b['text'].split()) for b in output['blocks'])
    blank = io.BytesIO(); Image.new('RGB', (800,800), 'white').save(blank, 'PNG')
    fid, jid, service = parse(env, blank.getvalue(), 'blank.png', key='blank', settings=settings)
    manifest = JobStore(env[0]).get(jid)['output']['page_manifest'][0]
    assert manifest['ocr_state'] == 'empty' and manifest['image_state'] == 'ready'


def test_mixed_native_and_image_page(env):
    from docx import Document
    from docx.shared import Inches
    doc = Document()
    doc.add_paragraph('MIXED HEADER')
    doc.add_picture(str(SAMPLES / 'initial/01_营业执照_模拟.png'), width=Inches(5))
    stream = io.BytesIO(); doc.save(stream)
    settings = env[2].model_copy(update={'ocr_provider': 'tesseract'})
    fid, jid, service = parse(env, stream.getvalue(), 'mixed.docx', settings=settings)
    output = JobStore(env[0]).get(jid)['output']
    assert any('MIXED HEADER' in b['text'] and b['page_index'] == 1 for b in output['blocks'])
    assert any('长期' in ''.join(b['text'].split()) and b['method'] == 'ocr' for b in output['blocks'])

def test_multipage_failure_retry_keeps_history(env, monkeypatch):
    from docx import Document
    import pypdfium2
    doc = Document(); doc.add_paragraph('Page one 100%'); doc.add_page_break(); doc.add_paragraph('Page two 2026-11-20')
    stream = io.BytesIO(); doc.save(stream)
    original = pypdfium2.PdfPage.render
    count = [0]
    def fail_second(self, *args, **kwargs):
        count[0] += 1
        if count[0] == 2:
            raise RuntimeError('page two rendering failed')
        return original(self, *args, **kwargs)
    monkeypatch.setattr(pypdfium2.PdfPage, 'render', fail_second)
    fid, jid, service = parse(env, stream.getvalue(), 'two.docx')
    output = JobStore(env[0]).get(jid)['output']
    assert output['page_count'] == 2
    assert [p['image_state'] for p in output['page_manifest']] == ['ready', 'failed']
    assert output['parse_state'] == 'partial'
    monkeypatch.setattr(pypdfium2.PdfPage, 'render', original)
    child = JobStore(env[0]).retry(jid, 'repair-page', 'tester')
    run_once(JobStore(env[0]), {'parse': service.handle})
    assert JobStore(env[0]).get(child['job_id'])['output']['parse_state'] == 'succeeded'
    assert service.detail(fid, jid)['page_manifest'][1]['image_state'] == 'failed'
    assert service.detail(fid)['page_manifest'][1]['image_state'] == 'ready'

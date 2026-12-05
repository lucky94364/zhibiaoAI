import io
import json
from pathlib import Path
import pytest
from PIL import Image
from sqlalchemy import select, update
from fastapi.testclient import TestClient
from app.models import files, source_blocks
from app.services.parsing import ParseService
from app.parsers import word
from app.tasks.store import JobStore
from app.tasks.worker import run_once
from app.settings import PROJECT_ROOT, Settings
from test_s02 import env, create, validate
from test_s03 import upload

SAMPLES = PROJECT_ROOT / 'docs/group_platform_materials_v1/samples'


def test_relative_converter_binary_path_is_project_rooted():
    """A relative ZB_LIBREOFFICE_BIN must not depend on soffice's temp cwd."""
    relative = Settings(_env_file=None, libreoffice_bin='docs/current/README.md')
    assert Path(relative.libreoffice_bin) == PROJECT_ROOT / 'docs/current/README.md'
    bare = Settings(_env_file=None, libreoffice_bin='soffice')
    assert bare.libreoffice_bin == 'soffice'


def parse(env, data, name, key='one', settings=None, layout=None):
    db, client, config = env
    pid = create(client)['project_id']
    files = {'file': (name, data)}
    if layout is not None:
        files['layout_file'] = (Path(name).stem + '.pdf', layout)
    fid = client.post(f'/api/v1/projects/{pid}/files', files=files, data={'source_kind': 'material', 'relative_path': ''}, headers={'Idempotency-Key': key}).json()['file_id']
    response = client.post(f'/api/v1/files/{fid}/parse', json={}, headers={'Idempotency-Key': key})
    assert response.status_code == 202, response.text
    service = ParseService(db, settings or config)
    run_once(JobStore(db), {'parse': service.handle})
    return fid, response.json()['job_id'], service


def simple_pdf(pages):
    """Generate a tiny text PDF so layout tests do not need LibreOffice."""
    objects = ['<</Type/Catalog/Pages 2 0 R>>', None,
               '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>']
    kids = []
    for text in pages:
        content = f'BT /F1 20 Tf 72 700 Td ({text}) Tj ET'.encode()
        page_obj = len(objects) + 1
        content_obj = page_obj + 1
        kids.append(page_obj)
        objects.append(f'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents {content_obj} 0 R>>')
        objects.append(f'<</Length {len(content)}>>\nstream\n'.encode() + content + b'\nendstream')
    objects[1] = f'<</Type/Pages/Kids[{" ".join(f"{k} 0 R" for k in kids)}]/Count {len(kids)}>>'
    out = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f'{index} 0 obj\n'.encode())
        out.extend(obj if isinstance(obj, bytes) else obj.encode())
        out.extend(b'\nendobj\n')
    xref = len(out)
    out.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]:
        out.extend(f'{offset:010} 00000 n \n'.encode())
    out.extend(f'trailer\n<</Size {len(objects)+1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(out)


def test_native_pdf_and_history(env):
    data = (SAMPLES / 'output/pdf/模拟财务资料_2025_文字版.pdf').read_bytes()
    fid, jid, service = parse(env, data, 'finance.pdf')
    db, client, settings = env
    detail = client.get(f'/api/v1/files/{fid}').json()
    validate('FileDetail', detail)
    assert detail['artifacts']['markdown']['available'] is True
    assert detail['artifacts']['converter']['name'] == 'original_pdf'
    assert client.get(f'/api/v1/files/{fid}/markdown', params={'page': 1}).status_code == 200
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
    if not word.converter(env[2]):
        pytest.skip('LibreOffice is not installed; provided-PDF path is tested separately')
    fid, jid, service = parse(env, stream.getvalue(), 'conversion.docx')
    output = JobStore(env[0]).get(jid)['output']
    assert output['parse_state'] == 'succeeded'
    assert output['converter_name'] == 'libreoffice'
    assert output['converter_origin'] == 'docx_conversion'
    assert output['converter_version'].startswith('LibreOffice')
    assert output['layout_pdf']['key']
    assert output['markdown']['pages'] == 1
    assert '模拟合同' in env[1].get(f'/api/v1/files/{fid}/markdown', params={'page': 1}).content.decode('utf-8')
    assert output['visual_assets']
    assert any(b['page_index'] == 1 and '10%' in b['text'] for b in output['blocks'])
    assert all(b['page_index'] is not None for b in service.detail(fid)['blocks'])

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


def test_companion_pdf_upload_is_validated_before_parsing(env):
    """A companion PDF is an input to page numbers, not an arbitrary attachment."""
    from docx import Document
    db, client, _ = env
    pid = create(client)['project_id']
    doc = Document(); doc.add_paragraph('word'); stream = io.BytesIO(); doc.save(stream)
    response = client.post(
        f'/api/v1/projects/{pid}/files',
        files={'file': ('a.docx', stream.getvalue()), 'layout_file': ('a.pdf', b'not a pdf')},
        data={'source_kind': 'material', 'relative_path': ''},
        headers={'Idempotency-Key': 'bad-layout'},
    )
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'LAYOUT_PDF_INVALID'
    pdf = simple_pdf(['PDF ONLY'])
    response = client.post(
        f'/api/v1/projects/{pid}/files',
        files={'file': ('a.pdf', pdf), 'layout_file': ('a.pdf', pdf)},
        data={'source_kind': 'material', 'relative_path': ''},
        headers={'Idempotency-Key': 'pdf-layout'},
    )
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'LAYOUT_PDF_NOT_APPLICABLE'




def test_docx_table_slice_uses_data_row_not_short_substring():
    """A table continuing on a later page starts at any DOCX data row.

    The scoring table's second page begins with ``质保期``; ``5分`` is also a
    substring of ``35分`` on the first page, so a substring-only match silently
    repairs the wrong table.  This locks the row offset and header handling.
    """
    from app.parsers.page_markdown import apply_docx_table, find_docx_table
    header = ['评审项', '分值', '评分准则']
    pdf_rows = [
        header,
        ['', '', '得分。'],
        ['质保期', '5分', '基本项：响应招标文件质保期得2分。'],
        ['现场述标及投\n标人综合考评', '6分', '综合考评。'],
    ]
    docx_rows = [
        header, ['报价', '35分', '价格分。'], ['投标文件', '3分', '完整性。'],
        ['近三年同类业绩', '6分', '业绩。'], ['售后服务方案', '6分', '方案。'],
        ['付款方式', '2分', '付款。'], ['质保期', '5分', '基本项：响应招标文件质保期得2分。'],
        ['现场述标及投标人综合考评', '6分', '综合考评。'],
    ]
    matched = find_docx_table(pdf_rows, [docx_rows])
    assert matched is not None
    table, offset = matched
    assert offset == 6
    repaired = apply_docx_table(pdf_rows, table, offset)
    assert repaired[0] == header
    assert repaired[1][0] == '质保期'
    assert repaired[2][0] == '现场述标及投标人综合考评'
    assert all('<br>' not in cell for row in repaired for cell in row)




def test_provided_pdf_keeps_native_page_text(env):
    from docx import Document
    doc = Document(); doc.add_paragraph('MIXED HEADER')
    stream = io.BytesIO(); doc.save(stream)
    fid, jid, service = parse(env, stream.getvalue(), 'mixed.docx', layout=simple_pdf(['MIXED HEADER', 'SECOND PAGE']))
    output = JobStore(env[0]).get(jid)['output']
    assert output['page_count'] == 2
    assert any('MIXED HEADER' in b['text'] and b['page_index'] == 1 for b in output['blocks'])
    assert output['layout_pdf']['origin'] == 'provided_pdf'
    detail = service.detail(fid)
    assert detail['artifacts']['markdown']['available'] is True
    assert len(detail['artifacts']['markdown_pages']) == 2
    client = env[1]
    markdown = client.get(f'/api/v1/files/{fid}/markdown')
    assert markdown.status_code == 200 and '第 1 页' in markdown.text
    page_markdown = client.get(f'/api/v1/files/{fid}/markdown', params={'page': 2})
    assert page_markdown.status_code == 200 and 'SECOND PAGE' in page_markdown.text
    pinned = client.get(f'/api/v1/files/{fid}/markdown', params={'page': 1, 'parse_job_id': jid})
    assert pinned.status_code == 200
    layout = client.get(f'/api/v1/files/{fid}/layout-pdf')
    assert layout.status_code == 200 and layout.content.startswith(b'%PDF-')
    assert layout.headers['x-content-type-options'] == 'nosniff'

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
    fid, jid, service = parse(env, stream.getvalue(), 'two.docx', layout=simple_pdf(['PAGE ONE 100%', 'PAGE TWO 2026-11-20']))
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

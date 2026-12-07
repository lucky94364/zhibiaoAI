import hashlib
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import create_app
from app.models import files
from app.services.files import FileService
from app.storage.local import LocalStorage
from app.settings import PROJECT_ROOT
from test_s02 import env, create, validate

SAMPLES = PROJECT_ROOT / 'docs/group_platform_materials_v1/samples'

def upload(client, pid, data=b'%PDF-1.7 test', name='same.pdf', key='one', path='分类/same.pdf'):
    return client.post(f'/api/v1/projects/{pid}/files', files={'file': (name, data)}, data={'source_kind': 'material', 'relative_path': path}, headers={'Idempotency-Key': key})

@pytest.mark.parametrize('sample', ['output/pdf/模拟财务资料_2025_文字版.pdf', 'initial/01_营业执照_模拟.png'])
def test_real_bytes_and_restart(env, sample):
    db, client, settings = env
    pid = create(client)['project_id']
    data = (SAMPLES / sample).read_bytes()
    result = upload(client, pid, data, Path(sample).name).json()
    validate('FileRecord', result)
    assert result['sha256'] == hashlib.sha256(data).hexdigest()
    assert result['active_state'] == result['parse_state'] == 'pending'
    assert upload(client, pid, data, Path(sample).name).json() == result
    second = upload(client, pid, data, Path(sample).name, key='two').json()
    assert second['logical_file_id'] != result['logical_file_id']
    assert second['version_no'] == result['version_no'] == 1
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f"/api/v1/files/{result['file_id']}/content").content == data
        listing = restarted.get(f'/api/v1/projects/{pid}/files').json()
        validate('FileRecordList', listing)
        assert listing['total'] == 2
        validate('FileDetail', restarted.get(f"/api/v1/files/{result['file_id']}").json())
        assert restarted.get(f"/api/v1/files/{result['file_id']}/pages/1").json()['error']['code'] == 'INPUT_NOT_READY'
    assert len(list(settings.storage_dir.glob('objects/*'))) == 2
    assert client.get(f'/api/v1/projects/{pid}').json()['input_revision'] == 1

def test_file_list_uses_natural_directory_and_filename_order(env):
    """The API must not expose random UUID order in the material library."""
    _, client, _ = env
    pid = create(client)['project_id']
    paths = ('项目合同10/01.png', '项目合同2/10.png', '项目合同1/01.png', '项目合同2/2.png')
    for index, path in enumerate(paths):
        response = upload(client, pid, b'%PDF-1.7 order', name=path.split('/')[-1], key=f'order-{index}', path=path)
        assert response.status_code == 201, response.text
    listing = client.get(f'/api/v1/projects/{pid}/files').json()
    assert [item['relative_path'] for item in listing['items']] == [
        '项目合同1/01.png', '项目合同2/2.png', '项目合同2/10.png', '项目合同10/01.png']


def test_conflict_paths_isolation_and_errors(env):
    db, client, settings = env
    pid = create(client)['project_id']
    record = upload(client, pid).json()
    assert upload(client, pid, b'other').status_code == 409
    assert upload(client, pid, path='other').status_code == 409
    for path in ['../escape', '/absolute', 'C:\\escape', 'a/../b', 'a//b', '%2e%2e/x']:
        assert upload(client, pid, key=path, path=path).status_code == 422
    assert upload(client, pid, name='../evil.pdf', key='evil').status_code == 422
    second = create(client, 'second')['project_id']
    assert client.get(f'/api/v1/projects/{second}/files').json()['total'] == 0
    assert client.get('/api/v1/projects/missing/files').status_code == 404
    assert upload(client, 'missing').status_code == 404
    assert client.get('/api/v1/files/missing/content').status_code == 404
    rejected = upload(client, pid, b'original-zip', 'archive.zip', 'unsupported')
    assert rejected.status_code == 422
    fid = rejected.json()['error']['details']['file_id']
    assert client.get(f'/api/v1/files/{fid}/content').content == b'original-zip'
    assert upload(client, pid, b'original-zip', 'archive.zip', 'unsupported').json()['error']['details']['file_id'] == fid
    assert client.get(f'/api/v1/files/{fid}').json()['file']['parse_state'] == 'failed'
    assert len(list(settings.storage_dir.glob('objects/*'))) == 2

def test_failure_after_publish_and_retry(env, monkeypatch):
    db, client, settings = env
    pid = create(client)['project_id']
    original = LocalStorage.publish
    def crash(*args):
        original(*args)
        raise OSError('simulated crash before database registration')
    monkeypatch.setattr(LocalStorage, 'publish', crash)
    assert upload(client, pid).status_code == 503
    assert client.get(f'/api/v1/projects/{pid}/files').json()['total'] == 0
    assert len(list(settings.storage_dir.glob('objects/*'))) == 1
    monkeypatch.setattr(LocalStorage, 'publish', original)
    assert upload(client, pid).status_code == 201
    assert len(list(settings.storage_dir.glob('objects/*'))) == 1
    assert not list(settings.storage_dir.glob('.upload-*'))

def test_size_and_corruption(env):
    db, client, settings = env
    pid = create(client)['project_id']
    limited = settings.model_copy(update={'max_upload_mb': 1})
    with TestClient(create_app(limited)) as bounded:
        assert upload(bounded, pid, b'x' * (1024 * 1024 + 1)).status_code == 413
    assert client.get(f'/api/v1/projects/{pid}/files').json()['total'] == 0
    result = upload(client, pid).json()
    with db.engine.connect() as connection:
        row = connection.execute(select(files)).mappings().one()
    (settings.storage_dir / row['storage_key']).write_bytes(b'corrupted externally')
    assert client.get(f"/api/v1/files/{result['file_id']}/content").status_code == 503

def test_concurrent_replay_and_chunked_limit(env):
    from concurrent.futures import ThreadPoolExecutor
    db, client, settings = env
    pid = create(client)['project_id']
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(pool.map(lambda _: upload(client, pid), range(3)))
    assert all(r.status_code == 201 for r in replies)
    assert len({r.json()['file_id'] for r in replies}) == 1
    assert len(list(settings.storage_dir.glob('objects/*'))) == 1
    with TestClient(create_app(settings.model_copy(update={'max_upload_mb': 1}))) as bounded:
        def chunks():
            yield b'--abc\r\nContent-Disposition: form-data; name="file"; filename="big.pdf"\r\n\r\n'
            for _ in range(20):
                yield b'x' * 65536
            yield b'\r\n--abc--\r\n'
        response = bounded.post(f'/api/v1/projects/{pid}/files', content=chunks(), headers={'Content-Type': 'multipart/form-data; boundary=abc', 'Idempotency-Key': 'chunked'})
        assert response.status_code == 413, response.text


def test_directory_upload_path_normalization(env):
    """目录上传的 filename 可能是相对路径，且名称可能带冒号/百分号或 "./" 前缀。

    这些是合法元数据字符，不应让整批上传失败；真正的绝对路径、父目录段
    和百分号编码遍历仍必须拒绝。
    """
    db, client, settings = env
    pid = create(client)['project_id']
    cases = [
        ('colon', '分类/项目合同2:南昌工学院/31.png', 'same.pdf'),
        ('percent', '100%材料/证书.png', 'same.pdf'),
        ('dot', './分类/证明.pdf', 'same.pdf'),
        ('filename-colon', '分类/证明.pdf', '证明:2026.pdf'),
        ('filename-percent', '分类/证明.pdf', '100%证明.pdf'),
    ]
    for key, path, name in cases:
        response = upload(client, pid, name=name, key=key, path=path)
        assert response.status_code == 201, response.text
    dot = upload(client, pid, name='same.pdf', key='dot-check', path='./分类/证明.pdf').json()
    assert dot['relative_path'] == '分类/证明.pdf'
    # Chromium 目录上传会把 webkitRelativePath 直接作为 multipart filename；
    # 服务端应只保留最后一段作为 original_name，目录由 relative_path 表达。
    full_path = upload(client, pid, name='合同:2026/证明 100%.png', key='browser-full-path', path='合同:2026/证明 100%.png')
    assert full_path.status_code == 201, full_path.text
    assert full_path.json()['original_name'] == '证明 100%.png'
    assert full_path.json()['relative_path'] == '合同:2026/证明 100%.png'
    for path in ['C:/escape', 'a/%2e%2e/b', 'a/%2Fb']:
        assert upload(client, pid, key=path, path=path).status_code == 422

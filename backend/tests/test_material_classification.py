"""Read-only material classification: all items, mixed groups, no overclaiming."""
from test_s02 import env  # fixture dependency of test_s07.material_inputs
from test_s07 import material_inputs, published
from app.services.material_classification import MaterialClassificationService


def _row(mid, title, material_type, relation='atomic', leaves=None, files=1, facts=1):
    row = {
        'material_id': mid, 'title': title, 'material_type': material_type,
        'relation_kind': relation, 'file_ids': [f'FILE-{mid}'] * files,
        'facts': [{}] * facts, 'artifact_state': 'current',
        'provenance': {}, 'group_members': [],
    }
    if leaves:
        row['provenance']['leaf_material_ids'] = leaves
    return row


def _item(key, no, title, status='needs_review', evidence=()):
    return {
        'item_key': key, 'item_no': no, 'stage': 'qualification' if key.startswith('q') else 'commercial',
        'title': title, 'status': status, 'evidence_required': list(evidence),
    }


def test_classification_links_all_items_and_keeps_other_materials(monkeypatch):
    service = MaterialClassificationService(None, None)
    rows = [
        _row('MAT-BIZ', '营业执照', 'business_license'),
        _row('MAT-BANK', '资信证明', 'bank_credit_proof'),
        _row('MAT-TAX', '纳税与社保混合组', 'tax_payment_proof', 'evidence_set',
             leaves=['MAT-TAX-1', 'MAT-SOC-1'], files=2, facts=2),
        _row('MAT-TAX-1', '完税证明', 'tax_payment_proof'),
        _row('MAT-SOC-1', '社保凭证', 'social_security_proof'),
        _row('MAT-CREDIT', '信用查询组', 'credit_query', 'evidence_set',
             leaves=['MAT-CREDIT-1'], files=1, facts=1),
        _row('MAT-CREDIT-1', '失信查询', 'credit_query'),
        _row('MAT-PERF', '业绩包', 'performance_package', 'evidence_set',
             leaves=['MAT-CONTRACT-1', 'MAT-ACCEPT-1'], files=2, facts=2),
        _row('MAT-CONTRACT-1', '合同', 'performance_contract'),
        _row('MAT-ACCEPT-1', '验收报告', 'performance_acceptance'),
        _row('MAT-PERSON', '人员证书', 'personnel_certificate'),
        _row('MAT-HONOR', 'AAA 证书', 'qualification_certificate'),
    ]
    items = [
        _item('q01', '资格-01', '主体资格', evidence=['营业执照']),
        _item('q02', '资格-02', '财务资信', evidence=['银行资信']),
        _item('q04', '资格-04', '纳税', evidence=['完税证明']),
        _item('q05', '资格-05', '社保', evidence=['社保凭证']),
        _item('q07', '资格-07', '失信被执行人', evidence=['信用查询']),
        _item('q08', '资格-08', '重大税收违法', evidence=['信用查询']),
        _item('q09', '资格-09', '政府采购失信', evidence=['信用查询']),
        _item('q10', '资格-10', '市政资质', status='not_applicable', evidence=['资质证书']),
        _item('c02', '商务-02', '业绩', evidence=['合同', '验收报告']),
        _item('c03', '商务-03', '售后方案', evidence=['方案']),
    ]
    monkeypatch.setattr(service, '_materials', lambda pid: rows)
    monkeypatch.setattr(service, '_items', lambda pid: items)
    result = service.build('P')

    by_key = {item.checklist_item_key: item for item in result.items}
    assert by_key['q01'].coverage_state == 'linked'
    assert [m.material_id for m in by_key['q01'].materials] == ['MAT-BIZ']
    assert by_key['q02'].coverage_state == 'linked'
    assert by_key['q04'].coverage_state == 'linked'
    # The mixed package is one node under both tax and social, not duplicated
    # into a generic bucket.
    assert [m.material_id for m in by_key['q05'].materials] == ['MAT-TAX']
    assert by_key['q07'].coverage_state == 'linked'
    assert by_key['q08'].coverage_state == 'linked'
    assert by_key['q09'].coverage_state == 'missing'
    assert '政府采购' in by_key['q09'].note
    assert by_key['q10'].coverage_state == 'not_applicable'
    assert by_key['c02'].coverage_state == 'linked'
    assert by_key['c03'].coverage_state == 'missing'
    # Group nodes, not their leaves, are displayed; leaves remain covered.
    assert result.summary.current_materials == 12
    assert result.summary.represented_nodes == 7
    assert result.summary.linked_nodes == 5  # biz, bank, tax, credit, perf
    assert result.summary.other_nodes == 2  # personnel + honor
    # both personnel and honor are buckets
    buckets = {bucket.bucket_key: bucket for bucket in result.other_buckets}
    assert [m.material_id for m in buckets['personnel'].materials] == ['MAT-PERSON']
    assert [m.material_id for m in buckets['honors'].materials] == ['MAT-HONOR']
    assert result.unclassified_material_ids == []


def test_classification_endpoint_is_read_only(material_inputs):
    published(material_inputs)
    (db, client, settings), pid, _ = material_inputs
    before = client.get(f'/api/v1/projects/{pid}').json()['input_revision']
    response = client.get(f'/api/v1/projects/{pid}/material-classification')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['schema_version'] == 'material_classification_v1'
    assert body['project_id'] == pid
    assert body['summary']['current_materials'] == 3
    after = client.get(f'/api/v1/projects/{pid}').json()['input_revision']
    assert before == after

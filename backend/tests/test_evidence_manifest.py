"""c02 evidence-manifest prototype: hierarchy, current refs and read-only behavior."""
from test_s02 import env  # fixture dependency of test_s07.material_inputs
from test_s07 import material_inputs, published, group
from app.schemas.manifests import (
    EvidenceManifest, ManifestEvidence, ManifestInstance, ManifestQuantity,
)
from app.services.evidence_manifest import EvidenceManifestService


def _item(service, monkeypatch, key='c02'):
    monkeypatch.setattr(service, '_checklist_item', lambda pid, item_key: {
        'item_key': key, 'requirement_ids': ['REQ-TEST-C02'],
    } if item_key == key else None)


def _manifest(items, material_ids=None, two=False):
    ids = material_ids or [item['material_id'] for item in items]
    first = ManifestInstance(instance_key='c02-p1', title='测试业绩项目一', materials=[
        ManifestEvidence(role='contract', material_ids=[ids[0]]),
        ManifestEvidence(role='invoice', material_ids=[ids[1]], required=False),
        ManifestEvidence(role='acceptance', material_ids=[ids[2]], required=False),
    ])
    instances = [first]
    if two:
        instances.append(ManifestInstance(instance_key='c02-p2', title='测试业绩项目二', materials=[
            ManifestEvidence(role='contract', material_ids=[ids[0]]),
        ]))
    return EvidenceManifest(
        checklist_item_key='c02', requirement_ids=['REQ-TEST-C02'],
        purpose='commercial', quantity=ManifestQuantity(min=1, max=3, score_each=2, score_max=6),
        instances=instances,
    )


def test_manifest_resolves_hierarchy_to_current_files(material_inputs, monkeypatch):
    (db, client, settings), pid, _ = material_inputs
    items, _, _ = published(material_inputs)
    service = EvidenceManifestService(db, settings)
    _item(service, monkeypatch)
    result = service.validate(pid, _manifest(items))
    assert result.valid, result.issues
    assert result.summary.instances == 1
    assert result.summary.materials == 3
    assert result.instances[0].leaf_material_ids == sorted(i['material_id'] for i in items)
    assert result.unreferenced_current_material_ids == []


def test_manifest_rejects_stale_and_overlapping_materials(material_inputs, monkeypatch):
    (db, client, settings), pid, _ = material_inputs
    items, _, _ = published(material_inputs)
    service = EvidenceManifestService(db, settings)
    _item(service, monkeypatch)
    stale = _manifest(items, [items[0]['material_id'], 'MAT-not-current', items[2]['material_id']])
    result = service.validate(pid, stale)
    assert not result.valid
    assert any(i.code == 'MATERIAL_NOT_CURRENT' for i in result.issues)

    overlap = _manifest(items, two=True)
    result = service.validate(pid, overlap)
    assert not result.valid
    assert any(i.code == 'OVERLAPPING_EVIDENCE' for i in result.issues)


def test_manifest_builds_from_current_package_roles(material_inputs, monkeypatch):
    (db, client, settings), pid, _ = material_inputs
    items, _, _ = published(material_inputs)
    roles = {items[0]['material_id']: 'contract', items[1]['material_id']: 'invoice',
             items[2]['material_id']: 'acceptance'}
    response = group(material_inputs, items, relation='evidence_set', key='manifest-package',
                     member_roles=roles)
    assert response.status_code == 200, response.text
    package_id = response.json()['material_id']
    service = EvidenceManifestService(db, settings)
    _item(service, monkeypatch)
    manifest = service.build_c02(pid)
    assert len(manifest.instances) == 1
    assert [m.role for m in manifest.instances[0].materials] == ['contract', 'invoice', 'acceptance']
    result = service.validate(pid, manifest)
    assert result.valid, result.issues
    assert result.summary.materials == 3
    assert manifest.instances[0].materials[-1].required is False
    assert result.instances[0].score_state == 'full'
    assert result.summary.score_points == 2
    assert package_id not in result.unreferenced_current_material_ids


def test_contract_only_is_countable_performance_with_partial_score(material_inputs, monkeypatch):
    """A contract alone proves the project; acceptance only affects the score.

    c02 says contract+acceptance earns 2 points and contract-only earns 1, but
    it never says a contract-only project is not a performance or that the bid
    is disqualified.  The old prototype incorrectly marked acceptance required.
    """
    (db, client, settings), pid, _ = material_inputs
    items, _, _ = published(material_inputs)
    service = EvidenceManifestService(db, settings)
    _item(service, monkeypatch)
    manifest = EvidenceManifest(
        checklist_item_key='c02', requirement_ids=['REQ-TEST-C02'],
        purpose='commercial', quantity=ManifestQuantity(min=1, max=3, score_each=2, score_max=6),
        instances=[ManifestInstance(instance_key='c02-p1', title='只有合同的业绩', materials=[
            ManifestEvidence(role='contract', material_ids=[items[0]['material_id']]),
        ])],
    )
    result = service.validate(pid, manifest)
    assert result.valid, result.issues
    assert result.instances[0].missing_required_roles == []
    assert not any(i.code == 'MISSING_REQUIRED_ROLE' for i in result.issues)
    assert result.instances[0].score_state == 'partial'
    assert result.instances[0].score_points == 1
    assert result.summary.missing_required_roles == 0
    assert result.summary.score_points == 1
    assert result.summary.score_max == 6


def test_manifest_endpoint_is_read_only(material_inputs):
    (db, client, settings), pid, _ = material_inputs
    before = client.get(f'/api/v1/projects/{pid}').json()['input_revision']
    response = client.get(f'/api/v1/projects/{pid}/evidence-manifest/c02')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['schema_version'] == 'evidence_manifest_v1'
    assert body['valid'] is False  # no published c02 requirement in this fixture
    after = client.get(f'/api/v1/projects/{pid}').json()['input_revision']
    assert before == after

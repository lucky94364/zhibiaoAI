"""Prepare official visual source IDs in memory; S07 owns transactional persistence."""
from copy import deepcopy
from app.services.common import new_id
from app.ai.contracts import invalid, schema_validate
from app.ai import validators


def prepare_visual_sources(result, context, request, producer_job_id):
    if not producer_job_id:
        invalid('缺少后端提取任务身份')
    request.validate(context)
    data = schema_validate('AIMaterialsResponse', result.payload)
    validators.materials(data, context, request, [aid for aid, _ in result.delivered_assets])
    rows, mapping = [], {}
    for observation in data['visual_observations']:
        asset = context.assets[observation['asset_id']]
        block_id = new_id('BLK')
        mapping[observation['observation_key']] = {'block_id': block_id, 'quote': observation['observation'], 'source_method': 'visual_observation'}
        rows.append({'id': block_id, 'project_id': context.project_id, 'file_id': asset['file_id'], 'parse_job_id': asset['parse_job_id'], 'page_index': asset['page_index'], 'printed_page_label': None, 'section': None, 'text': observation['observation'], 'bbox_json': None, 'method': 'visual_observation', 'quality_json': {'visual_asset_id': asset['asset_id'], 'producer_job_id': producer_job_id, 'provider': result.provider, 'is_simulated': result.is_simulated, 'prompt_version': result.prompt_version, 'region': observation['region'], 'state': observation['state'], 'semantic_verified': result.image_semantics_verified, 'questions': observation['questions']}, 'page_image_key': context._objects[asset['asset_id']], 'document_artifact_id': asset['document_artifact_id'], 'native_anchor_json': None, 'visual_asset_id': asset['asset_id']})
    for row in rows:
        row['quality_json'].update(model_id=result.model_id, model_version=result.model_version,
            provider_run_id=result.provider_run_id, prompt_hash=result.prompt_hash, schema_hash=result.schema_hash,
            asset_sha256=context.assets[row['visual_asset_id']]['sha256'],
            source_transform=context.assets[row['visual_asset_id']]['source_transform'])
    for candidate in data['material_candidates']:
        for fact in candidate['facts']:
            fact['source_refs'].extend(deepcopy(mapping[r['observation_key']]) for r in fact.pop('visual_refs', []))
    for group in data.get('group_suggestions', []):
        group['source_refs'].extend(deepcopy(mapping[r['observation_key']]) for r in group.pop('visual_refs', []))
    return {'source_rows': rows, 'observation_map': mapping, 'material_candidates': data['material_candidates'], 'group_suggestions': data.get('group_suggestions', [])}

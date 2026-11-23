"""Deterministic development logic. Does not infer image contents or read gold data."""
import json

class MockWorkflowAdapter:
    def invoke(self, operation, prompt, payload, images):
        if operation == 'wf01' and payload.get('phase') == 'reconcile':
            output = {'candidates':payload['candidates'], 'questions':['显式mock保留跨章节候选及逻辑，未作语义合并'],
                'processed_block_ids':[b['block_id'] for b in payload['blocks']], 'unresolved_block_ids':[]}
        elif operation == 'wf01':
            candidates = []
            for block in payload['blocks']:
                if not block['text'].strip():
                    continue
                ref = {'block_id': block['block_id'], 'quote': block['text']}
                candidates.append({'title': '模拟待确认条款', 'category': 'unknown', 'requirement_domain': 'unknown', 'handling_type': 'unknown', 'proof_forms': [], 'subject_role': 'unknown', 'expected_material_types': [], 'phase': 'unknown', 'conditions': [{'condition_key': 'C01', 'description': block['text'], 'field_key': 'unknown', 'operator': 'unknown', 'expected': None, 'unit': None, 'source_refs': [ref]}], 'logic': {'all': ['C01']}, 'source_refs': [ref], 'ambiguities': ['显式mock，只保留原文供开发校验；未进行语义提取']})
            output = {'candidates': candidates, 'questions': ['模拟输出，需真实提取和人工确认'], 'processed_block_ids': [b['block_id'] for b in payload['blocks']], 'unresolved_block_ids': []}
        elif operation == 'wf02':
            output = {'material_candidates': [{'material_type': 'unknown', 'labels': ['unknown'], 'title': '模拟原文候选', 'entity_name': None, 'person_name': None, 'product_model': None, 'source_block_ids': [b['block_id']], 'facts': [], 'questions': ['仅按原文块建立开发候选，未看图或判断分类']} for b in payload['blocks']], 'questions': ['模拟适配收到真实图像字节，但不执行图像理解'], 'unclassified_block_ids': [], 'visual_observations': [], 'processed_asset_ids': [], 'unresolved_asset_ids': [a['asset_id'] for a in payload['visual_assets']], 'group_suggestions': []}
        else:
            requirement = payload['requirement']
            output = {'requirement_id': requirement['requirement_id'], 'check_state': 'needs_review', 'condition_results': [{'condition_key': c['condition_key'], 'state': 'unknown', 'reason': '显式mock未执行业务判断', 'evidence_refs': []} for c in requirement['conditions']], 'conflicts': [], 'issues': ['模拟建议不改变业务状态'], 'supplement_requests': []}
        return json.dumps(output, ensure_ascii=False)

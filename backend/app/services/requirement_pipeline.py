"""Bounded traversal and conservative reconciliation without answer fixtures."""
from collections import Counter
from copy import deepcopy
from app.services.common import digest, DomainError
from app.ai.contracts import invalid


def batches(blocks, max_blocks, max_chars):
    result, current, size = [], [], 0
    for block in blocks.values():
        if len(block['text']) > max_chars:
            raise DomainError('AI_INPUT_LIMIT', '单个来源块超过提取批次字符限制，需调整配置或解析分块；未截断', 422)
        if current and (len(current) == max_blocks or size + len(block['text']) > max_chars):
            result.append(current); current, size = [], 0
        current.append(block['block_id']); size += len(block['text'])
    if current: result.append(current)
    return result


def condition_identity(condition):
    return digest({k:v for k,v in condition.items() if k not in ('condition_key','source_refs')})


def logical_tree(candidate):
    keys = {c['condition_key']:condition_identity(c) for c in candidate['conditions']}
    def tree(value):
        if isinstance(value,str): return keys[value]
        kind, children = next(iter(value.items()))
        nodes = [tree(child) for child in children]
        return nodes[0] if len(nodes) == 1 else {kind:nodes}
    return tree(candidate['logic'])


def contains(tree, target):
    return tree == target or (isinstance(tree,dict) and any(contains(child,target) for child in next(iter(tree.values()))))


def references(candidate):
    return {(r['block_id'],r['quote']) for refs in [candidate['source_refs']]+[c['source_refs'] for c in candidate['conditions']] for r in refs}


def unique_refs(refs):
    return list({(r['block_id'],r['quote']):deepcopy(r) for r in refs}.values())


def cohort_key(candidate):
    return digest({k:candidate[k] for k in ('title','category','requirement_domain','handling_type','subject_role','phase')})


def exact_duplicates(candidates):
    groups = {}
    for original in candidates:
        candidate = deepcopy(original)
        fingerprint = digest({'cohort':cohort_key(candidate),'conditions':[condition_identity(c) for c in candidate['conditions']],
            'logic':logical_tree(candidate),'proof_forms':sorted(candidate['proof_forms']),
            'expected_material_types':sorted(candidate['expected_material_types'])})
        if fingerprint not in groups:
            groups[fingerprint] = candidate
        else:
            target = groups[fingerprint]
            target['source_refs'] = unique_refs(target['source_refs'] + candidate['source_refs'])
            target['ambiguities'] = list(dict.fromkeys(target['ambiguities']+candidate['ambiguities']))
            for left,right in zip(target['conditions'],candidate['conditions']):
                left['source_refs'] = unique_refs(left['source_refs']+right['source_refs'])
    return list(groups.values())


def validate_reconciliation(before, after):
    """Keep every condition, source, ambiguity and prior all/any subtree.

    Models can combine related candidates but cannot silently rewrite semantics.
    Final cross-chapter interpretation remains pending human confirmation.
    """
    if Counter(condition_identity(c) for item in before for c in item['conditions']) != Counter(condition_identity(c) for item in after for c in item['conditions']):
        invalid('跨章节合并改变或遗漏条件',{'path':['candidates'],'rule':'逐字段保留输入conditions原有字段值，除局部condition_key与引用协议外不得改写operator/value/target等字段，也不能删条件；无法安全合并时逐项保留原候选和逻辑，不强制合并。'})
    if {cohort_key(c) for c in after} != {cohort_key(c) for c in before}:
        invalid('跨章节合并改变要求属性',{'path':['candidates'],'immutable_fields':['title','category','requirement_domain','handling_type','subject_role','phase'],'rule':'这些属性必须逐字段逐字保留输入候选，不改标题、不重新分类。不能因重新理解原文就修改既有候选属性；不能安全合并时返回原独立候选。'})
    for original in before:
        targets = [item for item in after if contains(logical_tree(item),logical_tree(original)) and references(original) <= references(item)]
        if not targets:
            invalid('跨章节合并丢失逻辑子树或原文')
        if not any(set(original['ambiguities']) <= set(item['ambiguities']) and
                   set(original['proof_forms']) <= set(item['proof_forms']) and
                   set(original['expected_material_types']) <= set(item['expected_material_types']) for item in targets):
            invalid('跨章节合并丢失例外/疑问或证明形式')
    # A condition's quote must remain bound to that condition, not just a title.
    for original in (c for item in before for c in item['conditions']):
        possible = [c for item in after for c in item['conditions'] if condition_identity(c)==condition_identity(original)]
        refs = {(r['block_id'],r['quote']) for r in original['source_refs']}
        if not any(refs <= {(r['block_id'],r['quote']) for r in c['source_refs']} for c in possible):
            invalid('跨章节合并解绑条件原文')

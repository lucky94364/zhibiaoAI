from collections import Counter
from copy import deepcopy
from app.ai.contracts import invalid, schema_validate
from app.services.common import DomainError


def unique(values, path=None):
    if len(values) != len(set(values)):
        details={'path':path} if path is not None else None
        invalid('重复逻辑键或引用键',details)
    return set(values)


def dedupe(values):
    """Drop repeated harmless identifiers while preserving first-seen order."""
    return list(dict.fromkeys(values))


def mark_duplicate_fact_fields(candidate, candidate_index):
    """Keep every repeated fact but stop it from being a clear evidence claim.

    A dense contract page often makes the model emit several ``contract_subject``
    or ``project_name`` rows. Treating that as AI_OUTPUT_INVALID blocked the
    whole material; silently choosing one row is worse because the server would
    decide which value is true. Keep all rows, mark the group conflicting and
    surface a review question. The material remains needs_review and WF03 cannot
    pass on an ambiguous field. This is a competition-mode reliability repair,
    not a relaxation of clear-fact provenance.
    """
    groups = {}
    for fact in candidate['facts']:
        groups.setdefault(fact['field_key'], []).append(fact)
    for field_key, facts in groups.items():
        if len(facts) < 2:
            continue
        for fact in facts:
            fact['extraction_state'] = 'conflicting'
        candidate.setdefault('questions', []).append(
            f'模型对字段 {field_key} 重复输出 {len(facts)} 条事实，已保留全部内容并标为 conflicting，需人工核对。'
        )


def partition(processed, unresolved, allowed):
    p, u = unique(processed), unique(unresolved)
    if p & u or p | u != set(allowed):
        invalid('处理与未解决去向未完整互斥覆盖输入')


def refs(references, context, allowed=None, path=()):
    for index,ref in enumerate(references):
        block = context.blocks.get(ref['block_id'])
        if not block or (allowed is not None and ref['block_id'] not in allowed) or ref['quote'] not in block['text']:
            invalid('原文引用不存在、超范围或摘录不匹配', {'path':[*path,index]})
        if ref.get('source_method', block['method']) != block['method']:
            invalid('来源方法伪装')
        if getattr(context, 'source_kind', None) == 'tender' and block.get('page_index') is None:
            invalid('招标引用没有可靠物理页码')
        ref['source_method'] = block['method']


def logic_keys(logic, depth=0):
    if depth > 30:
        invalid('逻辑树过深')
    if isinstance(logic, str):
        return [logic]
    if not isinstance(logic, dict) or len(logic) != 1 or next(iter(logic)) not in ('all', 'any'):
        invalid('逻辑结构无效')
    return [key for child in next(iter(logic.values())) for key in logic_keys(child, depth + 1)]


def requirements(data, context):
    context.assert_current()
    if context.source_kind != 'tender' or any(b['method'] == 'visual_observation' for b in context.blocks.values()):
        invalid('招标条款不得采用材料视觉观察')
    partition(data['processed_block_ids'], data['unresolved_block_ids'], context.blocks)
    for candidate_index,candidate in enumerate(data['candidates']):
        if not candidate['source_refs']:
            invalid('要求没有原文依据')
        refs(candidate['source_refs'], context, set(data['processed_block_ids']), path=['candidates',candidate_index,'source_refs'])
        keys = unique([c['condition_key'] for c in candidate['conditions']], path=['candidates',candidate_index,'conditions'])
        leaves=Counter(logic_keys(candidate['logic']))
        if leaves != Counter(keys):
            invalid('逻辑键不完整或重复',{'path':['candidates',candidate_index,'logic'],
                'missing_condition_indices':[i for i,c in enumerate(candidate['conditions']) if not leaves[c['condition_key']]],
                'duplicate_leaf_count':sum(max(0,n-1) for n in leaves.values()),
                'duplicate_condition_indices':[i for i,c in enumerate(candidate['conditions']) if leaves[c['condition_key']]>1],
                'unexpected_leaf_count':sum(n for key,n in leaves.items() if key not in keys),
                'rule':'每个conditions条件都须在logic恰好出现一次；不能删除条件或例外来凑齐计数。仅在等价时用布尔分配律提取公共条件，例如(A或D)且(B或D)等价D或(A且B)，不是删掉一个D。由模型重新生成完整逻辑，不由程序改树。'})
        for condition_index,condition in enumerate(candidate['conditions']):
            refs(condition['source_refs'], context, set(data['processed_block_ids']),path=['candidates',candidate_index,'conditions',condition_index,'source_refs'])
    return data


def materials(data, context, request, delivered):
    context.assert_current()
    assets = context.assets
    partition(data['processed_asset_ids'], data['unresolved_asset_ids'], assets)
    if not set(data['processed_asset_ids']) <= set(delivered):
        invalid('未交付的图像不能报告已处理')
    observations = {o['observation_key']: o for o in data['visual_observations']}
    unique([o['observation_key'] for o in data['visual_observations']], path=['visual_observations'])
    for observation_index,observation in enumerate(observations.values()):
        aid = observation['asset_id']
        if aid not in assets or aid not in data['processed_asset_ids']:
            invalid('观察引用未处理或外来资产')
        region = observation['region']
        if region is not None and (region['x'] + region['width'] > 1 or region['y'] + region['height'] > 1):
            invalid('视觉区域越界')
        for bid in observation['ocr_block_ids']:
            block = context.blocks.get(bid)
            if not block or block['method'] != 'ocr' or block['file_id'] != assets[aid]['file_id'] or block['parse_job_id'] != assets[aid]['parse_job_id'] or block['page_index'] != assets[aid]['page_index']:
                invalid('视觉观察关联了错误OCR原文',{'path':['visual_observations',observation_index,'ocr_block_ids']})
    def visual(pointers):
        for pointer in pointers:
            if pointer['observation_key'] not in observations:
                invalid('局部视觉观察键不存在')
    candidate_blocks, candidate_assets = set(), set()
    for candidate_index,candidate in enumerate(data['material_candidates']):
        if candidate['material_type'] not in request.material_types or not set(candidate['labels']) <= set(request.material_types):
            invalid('材料类型或标签不在允许集')
        # Duplicate ids in these list fields carry no extra meaning. Deduplicate
        # instead of rejecting a long model response; the referenced objects are
        # still validated below. Observation keys remain strict because two
        # observations under one key are genuinely ambiguous.
        candidate['labels'] = dedupe(candidate['labels'])
        candidate['source_block_ids'] = dedupe(candidate['source_block_ids'])
        if 'visual_asset_ids' in candidate:
            candidate['visual_asset_ids'] = dedupe(candidate['visual_asset_ids'])
        bids = set(candidate['source_block_ids'])
        aids = set(candidate.get('visual_asset_ids', []))
        if not bids <= set(context.blocks) or not aids <= set(assets) or not aids <= set(data['processed_asset_ids']):
            invalid('候选引用超出输入或未处理')
        if not bids and not aids:
            invalid('材料候选缺少来源')
        candidate_blocks |= bids
        candidate_assets |= aids
        mark_duplicate_fact_fields(candidate, candidate_index)
        for fact_index,fact in enumerate(candidate['facts']):
            allowed_fields = request.field_definitions.get(candidate['material_type'], {})
            if fact['field_key'] not in allowed_fields:
                invalid('字段未在当前类别定义',{'path':['material_candidates',candidate_index,'facts',fact_index,'field_key'],'allowed_fields':list(allowed_fields)})
            ref_path=['material_candidates',candidate_index,'facts',fact_index,'source_refs']
            try:
                refs(fact['source_refs'], context, bids, path=ref_path)
            except DomainError:
                # OCR is an auxiliary locator, not the only way to read a
                # low-quality image. When the model also supplies a validated
                # visual observation, an OCR citation that cannot be traced
                # exactly must not fabricate a quote or block the whole material.
                # Drop only the untraceable refs, keep the visual evidence and
                # record the degradation for human review. No visual evidence
                # means the original strict error still fails closed.
                if fact.get('visual_refs'):
                    valid_refs, dropped = [], 0
                    for ref_index, ref in enumerate(fact['source_refs']):
                        # A fabricated block id is not an OCR-quality issue; it must
                        # keep failing closed even when a visual observation exists.
                        if ref.get('block_id') not in context.blocks:
                            raise
                        try:
                            refs([ref], context, bids, path=[*ref_path,ref_index])
                        except DomainError:
                            dropped += 1
                        else:
                            valid_refs.append(ref)
                    if not dropped:
                        raise
                    fact['source_refs'] = valid_refs
                    question = ('原文引用无法逐字核验，已改用页面视觉观察作为该字段来源；'
                                f'未把 OCR 文字当作证明，保留待复核（丢弃 {dropped} 条不可核验引用）。')
                elif len(fact['source_refs']) > 1:
                    # A dense page can produce one good citation plus an extra
                    # paraphrased/duplicated one. The extra ref must not force
                    # the reviewer to lose an otherwise traceable fact. Keep
                    # only refs that pass the same strict substring check; if
                    # none survives, fail closed exactly as before. Unknown
                    # block ids still fail closed rather than being hidden.
                    valid_refs, dropped = [], 0
                    for ref_index, ref in enumerate(fact['source_refs']):
                        if ref.get('block_id') not in context.blocks:
                            raise
                        try:
                            refs([ref], context, bids, path=[*ref_path,ref_index])
                        except DomainError:
                            dropped += 1
                        else:
                            valid_refs.append(ref)
                    if not valid_refs or not dropped:
                        raise
                    fact['source_refs'] = valid_refs
                    question = ('模型返回了多条原文引用，其中部分无法逐字核验，已丢弃不可核验项并保留可核验来源；'
                                f'该字段仍需人工复核（保留 {len(valid_refs)} 条，丢弃 {dropped} 条）。')
                else:
                    raise
                candidate.setdefault('questions', [])
                if question not in candidate['questions']:
                    candidate['questions'].append(question)
            visual(fact.get('visual_refs', []))
            for pointer_index,pointer in enumerate(fact.get('visual_refs', [])):
                if observations[pointer['observation_key']]['asset_id'] not in aids:
                    invalid('事实视觉引用不属于本候选')
                if observations[pointer['observation_key']]['state'] != 'clear' and fact['extraction_state'] == 'clear':
                    # A page can be readable while a specific figure conflicts. Keep
                    # field-level uncertainty rather than promoting the page to clear.
                    # Paths/enum states are safe diagnostics; never expose values.
                    observation_index = next(i for i,o in enumerate(data['visual_observations']) if o['observation_key']==pointer['observation_key'])
                    invalid('模糊或冲突观察不得变成清晰事实', {
                        'path':['material_candidates',candidate_index,'facts',fact_index,'extraction_state'],
                        'related_path':['visual_observations',observation_index,'state'],
                        'observation_state':observations[pointer['observation_key']]['state'],
                        'fact_state':fact['extraction_state'],
                        'rule':'引用unclear/conflicting观察的事实不能clear；保留不确定性，不可删除相关依据或将观察强改clear'})
            if fact['extraction_state']=='clear' and (fact['raw_value'] is not None or fact['normalized_value'] is not None) and not (fact['source_refs'] or fact.get('visual_refs')):
                # A clear value is a claim that can be used as evidence.  It may
                # not be accepted without provenance, otherwise the server would
                # turn a model guess into a citable fact.  An unclear/conflicting
                # value may stay description-only with empty refs; material
                # publication marks it needs_review and WF03 cannot pass on it.
                invalid('清晰事实缺少来源', {
                    'path':['material_candidates',candidate_index,'facts',fact_index],
                    'fact_extraction_state':fact['extraction_state'],
                    'source_ref_count':len(fact['source_refs']),
                    'visual_ref_count':len(fact.get('visual_refs', [])),
                    'observation_count':len(data['visual_observations'])})
    data['unclassified_block_ids'] = dedupe(data['unclassified_block_ids'])
    unclassified = set(data['unclassified_block_ids'])
    if unclassified & candidate_blocks or unclassified | candidate_blocks != set(context.blocks):
        invalid('材料原文去向不完整',{'path':['unclassified_block_ids'],'missing_block_ids':sorted(set(context.blocks)-unclassified-candidate_blocks),'overlap_block_ids':sorted(unclassified & candidate_blocks),'rule':'每个输入块须归属候选或unclassified，二者互斥；不要删除无法归属块'})
    for suggestion_index,suggestion in enumerate(data.get('group_suggestions', [])):
        suggestion['member_block_ids'] = dedupe(suggestion.get('member_block_ids', []))
        suggestion['member_asset_ids'] = dedupe(suggestion.get('member_asset_ids', []))
        bids = set(suggestion['member_block_ids'])
        aids = set(suggestion['member_asset_ids'])
        if not bids <= candidate_blocks or not aids <= candidate_assets:
            invalid('归组成员不能定位到候选')
        members = {i for i, c in enumerate(data['material_candidates']) if bids & set(c['source_block_ids']) or aids & set(c.get('visual_asset_ids', []))}
        if len(bids) + len(aids) < 2 or len(members) < 2 or not (suggestion['source_refs'] or suggestion.get('visual_refs')):
            invalid('归组至少两个独立候选并有依据',{'path':['group_suggestions',suggestion_index], 'rule':'明确member_block_ids或member_asset_ids定位至少两个不同候选；source_refs不是成员列表；没有逻辑证据关系则不建议归组'})
        refs(suggestion['source_refs'], context, bids)
        visual(suggestion.get('visual_refs', []))
    return data


def check_inputs(context, requirement, selected_materials):
    context.assert_current()
    if context.source_kind != 'material':
        invalid('核验证据必须来自材料范围')
    if requirement['review_state'] != 'confirmed':
        invalid('要求尚未确认或已过期')
    if Counter(logic_keys(requirement['logic'])) != Counter(unique([c['condition_key'] for c in requirement['conditions']])):
        invalid('输入要求逻辑键不完整')
    unique([m['material_id'] for m in selected_materials])
    unique([f['fact_id'] for m in selected_materials for f in m['facts']])
    for material in selected_materials:
        if material['artifact_state'] != 'current' or material['extraction_state'] != 'usable' or not material['file_ids'] or not set(material['file_ids']) <= set(context._pins):
            invalid('候选材料不是当前可用版本')
        allowed = {bid for bid, b in context.blocks.items() if b['file_id'] in material['file_ids']}
        if not set(material['source_block_ids']) <= allowed:
            invalid('材料来源块不属于该材料文件')
        for fact in material['facts']:
            refs(fact['source_refs'], context, allowed)


def check(data, context, requirement, selected_materials, rule_checks, coverage):
    check_inputs(context, requirement, selected_materials)
    if data['requirement_id'] != requirement['requirement_id']:
        invalid('要求编号不匹配')
    keys = unique([c['condition_key'] for c in requirement['conditions']])
    if unique([c['condition_key'] for c in data['condition_results']]) != keys:
        invalid('条件结果未覆盖当前要求')
    materials_by_id = {m['material_id']: m for m in selected_materials}
    for result in data['condition_results']:
        if result['state'] in ('pass', 'fail') and not result['evidence_refs']:
            invalid('明确结论缺少证据')
        for evidence in result['evidence_refs']:
            if evidence.get('kind', 'material') != 'material':
                invalid('P0未开放响应记录证据')
            material = materials_by_id.get(evidence['material_id'])
            fact = next((f for f in material['facts'] if f['fact_id'] == evidence['fact_id']), None) if material else None
            if not fact or not any(r['block_id'] == evidence['block_id'] and evidence['quote'] in r['quote'] for r in fact['source_refs']):
                invalid('fact/block不属于所引用材料')
            refs([{'block_id': evidence['block_id'], 'quote': evidence['quote']}], context)
            block = context.blocks[evidence['block_id']]
            if (data['check_state'] == 'supported' or result['state'] in ('pass','fail')) and (fact['extraction_state'] != 'clear' or (block['method'] == 'visual_observation' and not block['quality'].get('human_verified', False))):
                invalid('未核实视觉或未知事实不能支持')
        # Explicit decisions cannot cite unrelated fields as a substitute proof.
        condition=next(c for c in requirement['conditions'] if c['condition_key']==result['condition_key'])
        if result['state'] in ('pass','fail') and condition['operator'] not in ('semantic','unknown'):
            allowed={condition['field_key']}
            if condition['field_key'] in ('performance_count','project_count'):allowed={'project_name','entity_name'}
            for e in result['evidence_refs']:
                m=materials_by_id[e['material_id']]
                f=next(f for f in m['facts'] if f['fact_id']==e['fact_id'])
                if f['field_key'] not in allowed:invalid('条件证据字段不在当前允许范围')
        # A model may interpret text, but cannot invent an unconfigured bidder,
        # leader or date basis and turn that unknown into either pass or fail.
        business=getattr(context,'business_context',None)
        if business is not None and condition['operator']=='eq_context' and (not isinstance(condition['expected'],str) or not business.get(condition['expected'])) and result['state'] in ('pass','fail'):
            invalid('未配置的上下文不能给明确核验结论')
        if condition['operator']=='unknown' and result['state'] in ('pass','fail'):invalid('未知操作符不能给明确结论')
        if rule_checks.get(result['condition_key']) == 'fail' and result['state'] == 'pass':
            invalid('模型推翻明确规则失败')
    if data['check_state'] == 'supported':
        def passes(logic):
            if isinstance(logic, str):
                return next(r['state'] for r in data['condition_results'] if r['condition_key'] == logic) == 'pass'
            group, children = next(iter(logic.items()))
            return (all if group == 'all' else any)(passes(c) for c in children)
        if not passes(requirement['logic']) or data['conflicts'] or coverage.get('unresolved') or not coverage.get('complete', False) or coverage.get('unverified_visual'):
            invalid('存在未知/冲突/覆盖缺口不能支持')
    if data['check_state'] == 'missing' and (not coverage.get('complete', False) or coverage.get('unresolved') or coverage.get('unverified_visual') or data['conflicts'] or any(r['state'] == 'pass' for r in data['condition_results'])):
        invalid('处理失败或未完成不等于缺材料')
    return data

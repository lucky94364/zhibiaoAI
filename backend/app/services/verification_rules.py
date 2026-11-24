"""S08 bounded deterministic rules; only clear, cited, admitted facts may decide.

No fuzzy identity, currency conversion, filename inference or implicit date basis.
Unknown fields/operators and ambiguous evidence remain unknown. These rules do
not certify document authenticity or turn a human confirmation into evidence.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

VERSION = 's09.rules.1'


def reduce_logic(logic, states):
    """Reduce complete all/any trees; an unknown alternative never becomes pass."""
    if isinstance(logic, str):return states[logic]
    op, children = next(iter(logic.items()))
    values=[reduce_logic(c,states) for c in children]
    if op=='all':
        if 'fail' in values:return 'fail'
        if all(v=='pass' for v in values):return 'pass'
    else:
        if 'pass' in values:return 'pass'
        if all(v=='fail' for v in values):return 'fail'
    return 'unknown'


def evidence(material, fact):
    return [{'material_id':material['material_id'],'fact_id':fact['fact_id'],
        'block_id':r['block_id'],'quote':r['quote']} for r in fact['source_refs']]


def compare(condition, value, unit, context):
    """Return pass/fail only for explicit comparable values in matching units."""
    op=condition['operator'];expected=condition['expected'];field=condition['field_key']
    if op=='eq_context':
        if expected not in ('bidder_name','project_leader','consortium_members'):return 'unknown'
        expected=context.get(expected)
        if expected is None:return 'unknown'
        return 'pass' if (value in expected if isinstance(expected,list) else value==expected) else 'fail'
    if op in ('gte_context_date','lte_context_date'):
        # Do not substitute deadline for opening/award/issue date.
        if expected!='deadline_date':return 'unknown'
        try:
            expected=datetime.fromisoformat(context['deadline'].replace('Z','+00:00')).astimezone(ZoneInfo(context['timezone'])).date()
            value=date.fromisoformat(str(value))
        except (ValueError,TypeError,KeyError,AttributeError):return 'unknown'
        op='gte' if op.startswith('gte') else 'lte'
    elif op in ('gte','lte'):
        if condition['unit']!=unit:return 'unknown'
        try:
            if field.endswith('_date'):
                value=date.fromisoformat(str(value));expected=date.fromisoformat(str(expected))
            else:
                if isinstance(value,bool) or isinstance(expected,bool):return 'unknown'
                value=Decimal(str(value));expected=Decimal(str(expected))
                if not value.is_finite() or not expected.is_finite():return 'unknown'
        except (InvalidOperation,ValueError,TypeError):return 'unknown'
    elif op=='eq':
        if condition['unit']!=unit or type(value)!=type(expected):return 'unknown'
        return 'pass' if value==expected else 'fail'
    elif op=='in':
        if not isinstance(expected,list) or condition['unit']!=unit:return 'unknown'
        return 'pass' if value in expected else 'fail'
    else:return 'unknown'
    return 'pass' if (value>=expected if op=='gte' else value<=expected) else 'fail'


def evaluate(requirement, materials, context, blocks, units):
    """Produce per-condition hard results with exact evidence and rule provenance.

    `materials` already passed canonical evidence-unit admission. Visual model
    observations without audited human verification cannot be hard evidence.
    Count only distinct admitted units with explicit project and bidder facts.
    """
    results=[]
    def trusted(f):
        return f['extraction_state']=='clear' and bool(f['source_refs']) and all(
            r['block_id'] in blocks and (blocks[r['block_id']]['method']!='visual_observation' or blocks[r['block_id']]['quality'].get('human_verified') is True)
            for r in f['source_refs'])
    for condition in requirement['conditions']:
        matched=[]
        if condition['field_key'] in ('performance_count','project_count'):
            counted=set();refs=[]
            for m in materials:
                project=next((f for f in m['facts'] if f['field_key']=='project_name' and trusted(f)),None)
                subject=next((f for f in m['facts'] if f['field_key']=='entity_name' and trusted(f) and context.get('bidder_name') and f['normalized_value']==context['bidder_name']),None)
                if m['material_type'] in ('performance_contract','performance_package') and project and subject:
                    counted.update(units.get(m['material_id'],[]));refs.extend(evidence(m,project)+evidence(m,subject))
            # A lower bound can pass gte; unknown projects cannot prove an upper
            # bound or an explicit failure. No page/screenshot counting.
            state=compare(condition,len(counted),condition['unit'],context)
            state='pass' if state=='pass' and condition['operator']=='gte' and counted else 'unknown'
            results.append(dict(condition_key=condition['condition_key'],state=state,reason='独立证据单位下界；不按页数计数',evidence_refs=refs if state=='pass' else []));continue
        for m in materials:
            for fact in m['facts']:
                if fact['field_key']!=condition['field_key']:continue
                # A different/unknown subject's date or amount cannot become
                # either a positive or a negative decision about this bidder.
                identity_ok=True
                if condition['field_key'] not in ('entity_name','person_name','query_subject'):
                    identity_ok=any(f['field_key']=='entity_name' and trusted(f) and context.get('bidder_name') and f['normalized_value']==context.get('bidder_name') for f in m['facts'])
                    if requirement.get('subject_role') in ('person','personnel','project_leader','拟派负责人','负责人'):
                        identity_ok=identity_ok and any(f['field_key']=='person_name' and trusted(f) and context.get('project_leader') and f['normalized_value']==context.get('project_leader') for f in m['facts'])
                state=compare(condition,fact['normalized_value'],fact['unit'],context) if trusted(fact) and identity_ok else 'unknown'
                matched.append((state,evidence(m,fact)))
        values=[s for s,_ in matched]
        # Multiple contradictory values for the same field are not averaged.
        state=values[0] if values and len(set(values))==1 else 'unknown'
        refs=[r for s,rs in matched for r in rs] if state in ('pass','fail') else []
        results.append(dict(condition_key=condition['condition_key'],state=state,reason='明确可比的当前字段规则' if state!='unknown' else '没有唯一、清晰、可比的已准入事实',evidence_refs=refs))
    return results


def constrain(requirement, suggestion, hard, coverage):
    """Apply rules after WF03, then derive state from the full tree, never its label.

    Unknown/visual/conflicting/missing-page guards have priority over apparent
    support. An explicit safe hard failure still remains contradicted; alternative
    any branches are reduced before deciding the requirement as a whole.
    """
    from copy import deepcopy
    output=deepcopy(suggestion);by_key={c['condition_key']:c for c in hard}
    for c in output['condition_results']:
        fixed=by_key[c['condition_key']]
        if not coverage['complete'] or coverage.get('unverified_visual') or output['conflicts']:
            c.update(state='unknown',reason='材料/覆盖/视觉事实仍待复核',evidence_refs=[])
        elif fixed['state'] in ('pass','fail'):c.update(deepcopy(fixed))
    root=reduce_logic(requirement['logic'],{c['condition_key']:c['state'] for c in output['condition_results']})
    if root=='fail':state='contradicted'
    elif output['conflicts'] or coverage.get('unresolved') or coverage.get('unverified_visual') or requirement['ambiguities']:state='needs_review'
    elif root=='pass' and coverage['complete']:state='supported'
    elif not coverage['complete']:state='needs_review'
    elif not coverage.get('candidate_count') and not coverage.get('catalog_count'):state='missing'
    elif any(c['state']=='pass' for c in output['condition_results']):state='partial'
    else:state='needs_review'
    # Conditions combined by all must share a confirmed independent evidence
    # unit. Separate contracts/acceptances cannot prove one project merely by
    # having the same bidder. any still admits a complete alternative path.
    units=coverage.get('evidence_units',{})
    if root=='pass' and units:
        conditions={c['condition_key']:c for c in output['condition_results']}
        def path_units(logic):
            if isinstance(logic,str):
                cr=conditions[logic]
                if cr['state']!='pass':return set()
                found={u for e in cr['evidence_refs'] for u in units.get(e['material_id'],[])}
                field=next(c['field_key'] for c in requirement.get('conditions',[]) if c['condition_key']==logic) if requirement.get('conditions') else None
                if len(found)>1 and field not in ('performance_count','project_count'):return set()
                return found
            op,children=next(iter(logic.items()));paths=[path_units(c) for c in children]
            return set.intersection(*paths) if op=='all' else set.union(*paths)
        if not path_units(requirement['logic']):
            state='needs_review'
            output['issues'].append('完整通过路径跨不同独立证据单位，需人工确认同项目/同文档关系；不能拼接无关材料')
    output['check_state']=state
    output['issues']=list(dict.fromkeys(output['issues']+coverage.get('limitations',[])+requirement['ambiguities']))
    return output

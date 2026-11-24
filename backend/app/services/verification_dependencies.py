"""Conservative per-item dependencies for S09 reuse and influence explanations.

No result is copied/relabelled. A reusable binding points to its original check,
snapshot and exact content hash. Unknown catalog types, missing pages/coverage or
unmapped requirements broaden dependencies instead of assuming independence.
"""
from copy import deepcopy
from app.services.common import digest
from app.services.material_fields import MATERIAL_TYPES

PROTOCOL='s09.item.v1'


def candidates(frozen,req):
    expected=set(req['expected_material_types'])
    broad=not expected or bool(expected-set(MATERIAL_TYPES))
    return [m for m in frozen['materials'] if broad or m['material_type'] in expected or expected & set(m['labels']) or m['material_type']=='unknown']


def projection(frozen,req,config_hash):
    """Bind all relevant evidence and every global processing uncertainty.

    Exact parsed sources/visual transforms/manual corrections/relations and
    canonical leaves are retained. A new successfully classified unrelated file
    does not by itself invalidate an independent result; an unidentified or
    incomplete file does, including for previously missing requirements.
    """
    selected=candidates(frozen,req);fids={f for m in selected for f in m['file_ids']}
    catalog_fids={f for m in frozen['materials'] for f in m['file_ids']}
    uncertain=set()
    for f in frozen['files']:
        pages=[p for p in frozen['page_manifest'] if p['file_id']==f['id']]
        parse=next((p for p in frozen['parses'] if p['file_id']==f['id']),{})
        if (f['id'] not in catalog_fids or f['parse_state']!='succeeded' or not pages or
            (f['page_count'] and len(pages)<f['page_count']) or any(p['image_state']!='ready' for p in pages) or
            any(not a['available_and_matching'] for a in parse.get('image_integrity',[]))):uncertain.add(f['id'])
    for m in frozen['materials']:
        if not m['provenance'].get('coverage',{}).get('complete',False):uncertain.update(m['file_ids'])
        if m['material_type']=='unknown':uncertain.update(m['file_ids'])
    fids |= uncertain
    selected_ids={m['material_id'] for m in selected};extraction_ids={m['extraction_job_id'] for m in selected}
    return {'protocol':PROTOCOL,'config_hash':config_hash,'requirement':deepcopy(req),'context':frozen['context'],'scope':frozen['scope'],
        'requirement_extraction':frozen['requirement_extraction'],'materials':selected,'global_uncertain_file_ids':sorted(uncertain),
        'files':[f for f in frozen['files'] if f['id'] in fids],
        'blocks':[b for b in frozen['blocks'] if b['file_id'] in fids],
        'parses':[p for p in frozen['parses'] if p['file_id'] in fids],
        'page_manifest':[p for p in frozen['page_manifest'] if p['file_id'] in fids],
        'extractions':[e for e in frozen['extractions'] if e['job_id'] in extraction_ids]}


def item_hash(frozen,req,config_hash):return digest(projection(frozen,req,config_hash))


def impact(before,after,old_material_ids,config_hash):
    """Explain all changed item dependencies, not only prior evidence hits.

    Adding a same-type candidate affects prior missing and positive checks alike.
    Explicit changed identities and group/leaf changes expand the set; unknown
    mappings naturally broaden projection to the full catalog. User selection
    is never an upper bound on these server-derived affected targets.
    """
    previous={r['requirement_id']:r for r in before['requirements']} if before else {}
    changed=[m for m in after['materials'] if not before or m['material_id'] not in {m['material_id'] for m in before['materials']}]
    retired=[m for m in (before or {}).get('materials',[]) if m['material_id'] in old_material_ids]
    reasons={}
    for req in after['requirements']:
        rid=req['requirement_id'];why=[];prior=previous.get(rid)
        if not before or not prior:why.append('没有可核对的同范围旧快照')
        elif item_hash(before,prior,config_hash)!=item_hash(after,req,config_hash):why.append('要求/上下文/候选/来源/覆盖的逐项依赖已变化')
        expected=set(req['expected_material_types']);fields={c['field_key'] for c in req['conditions']}
        if any(m['material_type'] in expected or expected & set(m['labels']) for m in changed+retired):why.append('新旧材料类型/标签关联，覆盖原缺失项及潜在新证据')
        changed_fields=set()
        identity_context={'entity_name':'bidder_name','person_name':'project_leader'}
        for m in changed+retired:
            for fact in m['facts']:
                key=fact['field_key']
                if key in identity_context and fact['extraction_state']=='clear' and fact['normalized_value']==after['context'].get(identity_context[key]):continue
                changed_fields.add(key)
        if fields & changed_fields:why.append('新旧事实字段可能影响当前条件或冲突')
        if any(m['relation_kind']!='atomic' for m in retired):why.append('相关材料组/canonical/独立证据单位变化')
        if any(m.get('entity_name') and m['entity_name']!=after['context']['bidder_name'] for m in changed):why.append('新增主体不匹配，保守检查潜在冲突')
        if any(m['material_type']=='unknown' for m in changed+retired):why.append('类别未知，保守扩大范围')
        if why:reasons[rid]=list(dict.fromkeys(why))
    return reasons

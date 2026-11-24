"""Versioned semantic traversal; immutable sources are never deduplicated or cut.

Native DOC paragraphs retain document order. Rendered-page native/OCR blocks
share a unit, so nearby OCR-only details remain visible. A hard budget can split
units at block boundaries; it never assigns coverage to an unread block. Exact
text repeats are counted for audit only: a repeated heading is not equivalence.
"""
import json
import re
from collections import Counter
from app.services.common import DomainError, digest

VERSION = 'semantic_v2.2'
HEAD = re.compile(r'^(第[一二三四五六七八九十百0-9]+[章节部分]|[一二三四五六七八九十]+[、.．]|\d+(?:\.\d+){0,3}[、.．\s])')


def plan(blocks, settings):
    """Return stable IDs and audit budgets; input order and bytes stay unchanged.

    Small fragments are packed to a text target, preferring section/page/table
    boundaries. Output-list overhead is bounded by max_blocks; serialized input
    and citation expansion are conservatively budgeted too. An oversized single
    block fails explicitly instead of truncating or pretending it was processed.
    """
    target=settings.requirement_semantic_target_chars
    hard=settings.requirement_semantic_max_chars
    cap=settings.requirement_semantic_max_blocks
    prompt_cap=settings.requirement_semantic_prompt_chars
    units=[]; current=[]; previous=None
    for bid,b in blocks.items():
        anchor=b.get('native_anchor') or {}
        location=b.get('page_index')
        key=(b['file_id'], b['parse_job_id'], 'page',location) if location is not None else (b['file_id'],b['parse_job_id'],'native',anchor.get('table_index',bid))
        if current and key!=previous:units.append(current);current=[]
        current.append(bid);previous=key
    if current:units.append(current)
    result=[]; current=[]; text_size=0; input_size=0
    def cost(bid):
        b=blocks[bid]
        # SourceBlock JSON + fragment codec JSON/keys + bounded output-ID list.
        return len(json.dumps(b,ensure_ascii=False))+2*len(b['text'])+360
    for unit in units:
        starts_heading=bool(HEAD.match(blocks[unit[0]]['text'].strip()))
        unit_text=sum(len(blocks[k]['text']) for k in unit)
        if current and (text_size>=target or (starts_heading and text_size>=target//2) or
                        text_size+unit_text>hard or len(current)+len(unit)>cap or input_size+sum(cost(k) for k in unit)>prompt_cap):
            result.append(current);current=[];text_size=input_size=0
        for bid in unit:
            n=len(blocks[bid]['text']); estimated=cost(bid)
            if n>hard or estimated>prompt_cap:
                raise DomainError('AI_INPUT_LIMIT','单个不可变原文块超过新策略预算；原文未截断，请调整解析/预算',422,{'block_id':bid,'text_chars':n})
            if current and (text_size+n>hard or len(current)>=cap or input_size+estimated>prompt_cap):
                result.append(current);current=[];text_size=input_size=0
            current.append(bid);text_size+=n;input_size+=estimated
    if current:result.append(current)
    flat=[bid for batch in result for bid in batch]
    if flat!=list(blocks):raise AssertionError('planner must retain every immutable block exactly once, in order')
    repeats=Counter((b['file_id'],b.get('page_index'),b['text']) for b in blocks.values())
    return {'version':VERSION,'batches':result,'source_order_hash':digest(list(blocks)),
        'source_count':len(blocks),'text_chars':sum(len(b['text']) for b in blocks.values()),
        'exact_repeat_occurrences_observed':sum(n-1 for n in repeats.values()),
        'deduplication_applied':False,'coverage_policy':'every original block must be read or unresolved',
        'budgets':{'target_text_chars':target,'hard_text_chars':hard,'max_blocks':cap,'estimated_prompt_chars':prompt_cap,
                   'output_tokens':settings.model_max_tokens,'concurrency':settings.requirement_semantic_concurrency},
        'batch_metrics':[{'block_count':len(ids),'text_chars':sum(len(blocks[k]['text']) for k in ids),'estimated_prompt_chars':sum(cost(k) for k in ids)} for ids in result]}

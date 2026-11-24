"""Bounded parallel model reads, serial checkpoints, one final publication.

Threads never write business state. Every successful result is validated against
its own immutable batch, then stored by the lease-owning coordinator. An early
failure stops new dispatch; already running reads finish under their configured
HTTP timeout. Ordered checkpoints and the indexed map survive explicit retries.
"""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from time import perf_counter
from sqlalchemy import select
from app.models import jobs
from app.services.common import DomainError
from app.ai.contracts import schema_validate
from app.ai import validators

CALL_FIELDS=('provider','is_simulated','model_id','model_version','provider_run_id','prompt_version','prompt_hash','schema_hash','diagnostics','reference_protocol','reference_manifest_hash')


def extract_batches(service, job, context, ai_context, snapshot, staged, progress):
    """Read only independent batches concurrently; return results in plan order.

    Validation/truncation failures may split a whole batch at block boundaries,
    to a fixed depth. No output is patched and no source is dropped. Transport
    timeouts are not blindly replayed. Completed siblings are retained if another
    batch fails, even when completion order differs from source order.
    """
    start=perf_counter();plan=snapshot['batches'];saved={};all_blocks=context.blocks
    parent=job['parent_job_id']
    with service.db.engine.connect() as c:
        while parent:
            row=c.execute(select(jobs).where(jobs.c.id==parent,jobs.c.project_id==job['project_id'])).mappings().one()
            if any(row['input_json'].get(k)!=job['input_json'].get(k) for k in ('snapshot_hash','config_hash')):break
            for key,checkpoint in (row['output_json'] or {}).get('batch_checkpoints',{}).items():
                saved.setdefault(key,deepcopy(checkpoint))
            parent=row['parent_job_id']
    for key,checkpoint in saved.items():
        index=int(key)
        if index>=len(plan) or checkpoint['block_ids']!=plan[index]:raise DomainError('VERSION_CONFLICT','新策略检查点与不可变计划不匹配')
        validators.requirements(schema_validate('AIRequirementsResponse',checkpoint['payload']),context.batch(plan[index]))
    reused_count=len(saved)
    done=deepcopy(saved);failures={};running={};next_index=0
    width=service.settings.requirement_semantic_concurrency

    def read(ids, depth=0):
        began=perf_counter();batch=context.batch(ids)
        try:
            result=service.workflow_factory(service.settings,batch).extract_requirements(list(batch.blocks.values()),ai_context,snapshot['scope'])
            payload=validators.requirements(schema_validate('AIRequirementsResponse',result.payload),batch)
            return {'block_ids':ids,'payload':deepcopy(payload),'call':{k:getattr(result,k) for k in CALL_FIELDS},
                    'timing':{'elapsed_seconds':round(perf_counter()-began,3),'split_depth':depth,'successful_model_calls':1}}
        except DomainError as error:
            # Source/lease/config/network errors are not requests to change text.
            # A format/output-limit rejection alone may use smaller whole blocks.
            if error.code not in ('AI_OUTPUT_INVALID','AI_INPUT_LIMIT') or len(ids)<2 or depth>=service.settings.requirement_semantic_split_depth:
                raise
            midpoint=len(ids)//2
            # Prefer a page boundary near the midpoint; keep complete block bytes.
            candidates=[i for i in range(1,len(ids)) if all_blocks[ids[i-1]].get('page_index')!=all_blocks[ids[i]].get('page_index')]
            if candidates:midpoint=min(candidates,key=lambda i:abs(i-midpoint))
            parts=[read(ids[:midpoint],depth+1),read(ids[midpoint:],depth+1)]
            output={'candidates':[],'questions':[],'processed_block_ids':[],'unresolved_block_ids':[]}
            for part in parts:
                for key in output:output[key].extend(part['payload'][key])
            validators.requirements(schema_validate('AIRequirementsResponse',output),batch)
            return {'block_ids':ids,'payload':output,'call':{'provider':service.settings.ai_provider,'is_simulated':service.settings.ai_provider=='mock',
                'subcalls':[p['call'] for p in parts],'split_failure':{'code':error.code,'attempts':error.details.get('attempts',[]),'finish_reason':error.details.get('finish_reason')},
                'strategy':'bounded_whole_block_split'},'timing':{'elapsed_seconds':round(perf_counter()-began,3),'split_depth':depth,'successful_model_calls':sum(p['timing']['successful_model_calls'] for p in parts)}}

    def checkpoint():
        staged['batch_checkpoints']=deepcopy(done)
        prefix=[]
        for i in range(len(plan)):
            if str(i) not in done:break
            prefix.append(deepcopy(done[str(i)]))
        staged['checkpoints']=prefix
        staged['performance']={'strategy':snapshot['plan']['version'],'extraction_wall_seconds':round(perf_counter()-start,3),
            'completed_batches':len(done),'planned_batches':len(plan),'concurrency':width,'failed_batches':deepcopy(failures),
            'reused_batch_checkpoints':reused_count,'successful_model_calls':sum(c['timing']['successful_model_calls'] for c in done.values())}
        service._checkpoint(job,staged)
        elapsed=perf_counter()-start;new_done=len(done)-reused_count
        progress({'stage':'extracting','completed':len(done),'planned':len(plan),'in_flight':len(running),'elapsed_seconds':round(elapsed,1),
            'estimated_remaining_seconds':round(elapsed*(len(plan)-len(done))/new_done) if new_done else None,
            'estimate_basis':'observed completed batches; model latency/merge may vary','strategy':snapshot['plan']['version']})

    with ThreadPoolExecutor(max_workers=width,thread_name_prefix='wf01-read') as pool:
        checkpoint()
        while next_index<len(plan) or running:
            while not failures and next_index<len(plan) and len(running)<width:
                index=next_index;next_index+=1
                if str(index) in done:continue
                # Fence before each new network dispatch, not after all reads.
                with service.db.engine.connect() as c:
                    service._lease(c,job);service._assert_snapshot(c,snapshot,job)
                running[pool.submit(read,plan[index])]=index
            if not running:break
            finished,_=wait(running,return_when=FIRST_COMPLETED)
            for future in finished:
                index=running.pop(future)
                try:done[str(index)]=future.result()
                except DomainError as error:
                    failures[str(index)]={'code':error.code,'message':error.message,'details':error.details}
                checkpoint()
        if failures:
            first=failures[min(failures,key=int)]
            raise DomainError(first['code'],first['message'],422,{'batch_failures':failures,'completed_batches':len(done),'planned_batches':len(plan)})
    return [done[str(i)] for i in range(len(plan))]

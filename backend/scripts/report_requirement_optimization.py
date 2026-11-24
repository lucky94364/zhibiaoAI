"""Sanitized performance index; no source text, keys or raw model replies."""
import json,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];folder=ROOT/'var/acceptance/requirement-opt-v2'
r=json.loads((folder/'record.json').read_text());c=sqlite3.connect(folder/'app.db');c.row_factory=sqlite3.Row
job=c.execute('select * from jobs where id=?',(r['optimized_job_id'],)).fetchone();out=json.loads(job['output_json'] or '{}')
def calls(value):
    if isinstance(value,dict):
        if value.get('provider_run_id'):yield value['provider_run_id']
        for v in value.values():yield from calls(v)
    elif isinstance(value,list):
        for v in value:yield from calls(v)
probes=[]
for name in ['probes.json','probes-compact.json']:
    p=json.loads((folder/name).read_text());probes.append({'file':name,'batches':[{k:x[k] for k in ['batch_index','elapsed_seconds','state']}|{'actual_requests':len(set(calls(x))),'error_code':x.get('error',{}).get('code')} for x in p['batches']],'merge':{'state':p['merge']['state'],'elapsed_seconds':p['merge']['elapsed_seconds']}})
coverage=out.get('coverage') or {};data={'stage':'S06/S10/S12 optimization','status':'running' if job['state']=='running' else job['state'],'baseline':r['baseline'],'strategy':r['plan']['version'],'planned_batches':len(r['plan']['batches']),'job_id':job['id'],'project_id':r['project_id'],'started_at':job['started_at'],'ended_at':job['ended_at'],'progress':json.loads(job['progress_json']),'performance':out.get('performance'),'actual_request_count':len(set(calls(out))),'coverage':{k:len(coverage.get(k,[])) for k in ['input_block_ids','processed_block_ids','unresolved_block_ids']}|{'complete':coverage.get('complete')},'candidate_count':len(out.get('candidates',[])),'published_current':out.get('published_current',False),'probes':probes,'gold_or_reference_bid_input':False,'business_accuracy_verified':False,'original_db_modified_by_acceptance':False,'error_code':(json.loads(job['error_json'] or '{}') or {}).get('code')}
(ROOT/'docs/current/progress/requirement_optimization_real_runs.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'state':job['state'],'progress':data['progress'],'completed':len(out.get('batch_checkpoints',{}))},ensure_ascii=False))

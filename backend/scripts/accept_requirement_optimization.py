"""Authorized DOCX performance acceptance. Never changes the user's running DB.

prepare copies local original/input/parse history; probe reads representative
real batches/merge once; run executes one whole-file new-strategy task. Raw model
payloads and the isolated DB remain in ignored var, never gold/reference inputs.
"""
import argparse,json,sqlite3,shutil,sys,os,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'backend'))
FOLDER=ROOT/'var/acceptance/requirement-opt-v2';SOURCE=ROOT/'var/acceptance/s10-live';OLD='JOB-5ad5bedd-478d-4a99-b29b-48ac866a223d'

def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','probe','probe-compact','run','api','worker']);args=p.parse_args()
    if args.mode=='prepare':
        if (FOLDER/'app.db').exists():raise SystemExit('Existing acceptance copy preserved')
        FOLDER.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(SOURCE/'app.db') as a,sqlite3.connect(FOLDER/'app.db') as b:a.backup(b)
        shutil.copytree(SOURCE/'storage',FOLDER/'storage')
        with sqlite3.connect(FOLDER/'app.db') as c:
            r=c.execute('select input_json,state,created_at,ended_at,output_json from jobs where id=?',(OLD,)).fetchone();i=json.loads(r[0]);snapshot=i['snapshot'];pid=snapshot['project_id']
            baseline={'job_id':OLD,'state':r[1],'created_at':r[2],'ended_at':r[3],'planned_batches':len(snapshot['batches']),'completed_batches':len(json.loads(r[4] or '{}').get('checkpoints',[])),'blocks':len(snapshot['blocks']),'text_chars':sum(len(b['text']) for b in snapshot['blocks'])}
            context={'bidder_name':None,'project_leader':None,'deadline':None,'timezone':'Asia/Shanghai','consortium_members':[]}
            c.execute('update projects set context_json=?,input_revision=input_revision+1,current_verification_job_id=NULL where id=?',(json.dumps(context),pid))
            # A copied running job cannot be claimed or completed on behalf of
            # the user's original worker. This fixture remains explicitly paused.
            c.execute("update jobs set state='interrupted',claim_token=NULL where state in ('running','queued')")
        (FOLDER/'record.json').write_text(json.dumps({'project_id':pid,'file_ids':list(snapshot['pins']),'baseline':baseline},indent=2)+'\n');print('Prepared isolated authorized DOCX copy');return
    os.environ.update(ZB_DATABASE_URL='sqlite:///'+str(FOLDER/'app.db'),ZB_STORAGE_DIR=str(FOLDER/'storage'),ZB_AI_PROVIDER='internal_model',ZB_OCR_PROVIDER='tesseract')
    from app.settings import Settings
    from app.repositories.database import Database
    from app.services.requirements import RequirementService
    from app.services.requirement_planner import plan
    from app.ai.input import EvidenceContext
    from app.ai.port import Workflow
    from app.services.common import DomainError
    from app.schemas.requirements import ExtractionRequest
    from app.tasks.store import JobStore
    from app.tasks.worker import run_once
    s=Settings();db=Database(s.database_url)
    if args.mode=='api':
        import uvicorn
        from app.main import create_app
        uvicorn.run(create_app(s),host='127.0.0.1',port=8010,access_log=False);return
    if args.mode=='worker':
        from app.tasks.worker import main
        sys.argv=[sys.argv[0]];main();return
    r=json.loads((FOLDER/'record.json').read_text());pid=r['project_id'];ctx=EvidenceContext(db,s,pid,r['file_ids'],'tender');planner=plan(ctx.blocks,s)
    if args.mode in ('probe','probe-compact'):
        probe_path=FOLDER/('probes-compact.json' if args.mode=='probe-compact' else 'probes.json')
        if probe_path.exists():raise SystemExit('Existing probe preserved; inspect it before any new strategy')
        indices=list(dict.fromkeys([0,max(range(len(planner['batches'])),key=lambda i:planner['batch_metrics'][i]['text_chars'])]+([] if args.mode=='probe-compact' else [len(planner['batches'])//2])))
        results=[];context={'bidder_name':None,'project_leader':None,'deadline':None,'deadline_date':None,'timezone':'Asia/Shanghai','consortium_members':[],'extraction_policy':'semantic_v2_optional_context'}
        from concurrent.futures import ThreadPoolExecutor
        def probe(index):
            ids=planner['batches'][index];began=time.perf_counter()
            try:
                out=Workflow(s,ctx.batch(ids)).extract_requirements(list(ctx.batch(ids).blocks.values()),context,{'label':'供应商与商务要求'})
                value={'batch_index':index,'elapsed_seconds':round(time.perf_counter()-began,2),'state':'succeeded','payload':out.payload,'call':{k:getattr(out,k) for k in ['provider','is_simulated','model_id','provider_run_id','diagnostics']}}
            except DomainError as error:value={'batch_index':index,'elapsed_seconds':round(time.perf_counter()-began,2),'state':'failed','error':{'code':error.code,'details':error.details}}
            print(json.dumps({k:v for k,v in value.items() if k not in ('payload','call','error')}),flush=True);return value
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(probe,indices))
        valid=[x for x in results if x['state']=='succeeded' and x['payload']['candidates']]
        merge=None
        if valid:
            candidates=valid[0]['payload']['candidates'][:2]
            if len(candidates)==2:
                ids=list(dict.fromkeys(ref['block_id'] for item in candidates for refs in [item['source_refs']]+[c['source_refs'] for c in item['conditions']] for ref in refs));began=time.perf_counter()
                try:
                    out=Workflow(s,ctx.batch(ids)).reconcile_requirements(candidates,context,{'label':'供应商与商务要求'});merge={'state':'succeeded','elapsed_seconds':round(time.perf_counter()-began,2),'payload':out.payload,'provider_run_id':out.provider_run_id,'diagnostics':out.diagnostics}
                except DomainError as error:merge={'state':'failed','elapsed_seconds':round(time.perf_counter()-began,2),'error':{'code':error.code,'details':error.details}}
        probe_path.write_text(json.dumps({'plan':planner,'batches':results,'merge':merge},ensure_ascii=False,indent=2)+'\n');print('Probe file saved; inspect before full run',flush=True);return
    if args.mode=='run':
        if r.get('optimized_job_id'):raise SystemExit('Existing whole-file run preserved; use explicit checkpoint retry if needed')
        probes=json.loads((FOLDER/'probes-compact.json').read_text())
        if any(x['state']!='succeeded' for x in probes['batches']):raise SystemExit('Probe failure: revise strategy before full run')
        service=RequirementService(db,s);project=service.list(pid)
        with db.engine.connect() as c:
            from app.services.projects import get_project
            rev=get_project(c,pid)['input_revision']
        accepted=service.request(pid,ExtractionRequest(file_ids=r['file_ids'],expected_input_revision=rev,strategy='semantic_v2'),'optimized-full-v2-once','performance-acceptance');r['optimized_job_id']=accepted['job_id'];r['plan']=planner;(FOLDER/'record.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n');print('Started',accepted['job_id'],'batches',len(planner['batches']),flush=True)
        began=time.perf_counter();store=JobStore(db);run_once(store,{'extract_requirements':service.handle});job=store.get(accepted['job_id']);r['wall_seconds']=round(time.perf_counter()-began,2);r['final_state']=job['state'];(FOLDER/'record.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n');print('Finished',job['state'],r['wall_seconds'],flush=True)
if __name__=='__main__':main()

"""S07 durable WF02 artifacts; human amendments append evidence, never rewrite it."""
from copy import deepcopy
import re
from dataclasses import replace
from pathlib import Path, PurePosixPath
from sqlalchemy import select, insert, update
from app.models import materials, source_blocks, files, jobs, projects
from app.services.common import DomainError, digest, new_id, now
from app.services.projects import get_project
from app.services.idempotency import perform_once
from app.services.parsing import block_view
from app.services.material_fields import FIELD_DEFINITIONS, MATERIAL_TYPES
from app.services.material_profile import build_page_profile
from app.ai.input import EvidenceContext, MultimodalMaterialInput
from app.ai.port import Workflow
from app.ai.mapping import prepare_visual_sources
from app.ai.contracts import SCHEMA, schema_validate
from app.ai import validators
from app.tasks.store import JobStore
from app.services.supplement_guard import assert_stage

JSON_FIELDS = ('file_ids','labels','facts','source_block_ids','visual_asset_ids','questions','group_members','provenance')
SCALARS = ('title','material_type','entity_name','person_name','product_model','extraction_job_id',
    'supersedes_material_id','extraction_state','artifact_state','content_hash','relation_kind','canonical_member_id')
CALL_FIELDS = ('provider','is_simulated','prompt_version','schema_hash','model_id','model_version','provider_run_id','prompt_hash','image_semantics_verified','diagnostics','reference_protocol','reference_manifest_hash')


def _folder_of(relative_path: str | None) -> str | None:
    """Return the direct upload folder, never the file name.

    ``relative_path`` is browser metadata and is deliberately not used as a
    disk path.  A value with no slash is a root-level file: it must stay
    independent instead of turning the whole project root into one package.
    """
    value = (relative_path or '').strip()
    if '/' not in value:
        return None
    parent = PurePosixPath(value).parent.as_posix()
    return parent if parent not in ('', '.') else None


def _folder_groups(pins: list[str], relative_paths: dict[str, str]) -> list[tuple[str | None, list[str]]]:
    """Group selected files by their direct parent folder, preserving order.

    Root-level files receive a unique singleton key so they never merge with
    one another merely because their parent is empty.
    """
    groups: dict[tuple[str, str], list[str]] = {}
    for file_id in pins:
        folder = _folder_of(relative_paths.get(file_id))
        key = ('folder', folder) if folder else ('file', file_id)
        groups.setdefault(key, []).append(file_id)
    return [(folder if kind == 'folder' else None, members) for (kind, folder), members in groups.items()]


def _folder_package(folder: str) -> dict:
    """Build the prompt hint for one upload folder.

    This is a candidate boundary, not a group or a fact.  The instruction is
    explicit that the model may split a mixed folder, because a folder name is
    not proof that its files belong to the same material.
    """
    name = PurePosixPath(folder).name or folder
    return {'title': name, 'relation_hint': 'same_document',
            'instructions': '本材料包由上传文件夹自动推导：同一直接父文件夹内的文件默认视为同一份材料的连续页/附件。请按文档边界和材料类型核对；若其中包含明显不同的材料，请分别给出候选并保留问题，不能为了满足包边界强行合并。'}


def _folder_failure(folder: str | None, file_ids: list[str], paths: dict[str, str], error: DomainError) -> dict:
    """Describe one failed folder without copying model text or raw page quotes.

    The parent batch may still publish sibling folders.  This small record is
    persisted in the job output so the UI can offer a retry for exactly this
    folder after the worker has finished; IDs are internal selectors, while the
    user-facing label stays the upload folder name (or the root file name).
    """
    first_path = paths.get(file_ids[0], '') if file_ids else ''
    label = (PurePosixPath(folder).name if folder else PurePosixPath(first_path).name) or '根目录文件'
    entry = {'folder': folder, 'label': label, 'file_ids': list(file_ids), 'file_count': len(file_ids),
             'code': error.code, 'message': error.message}
    # Details are deterministic diagnostics (block IDs, reason, attempts), not
    # model prose.  Keeping them helps a reviewer distinguish a bad quote from
    # a temporary provider failure; the activity endpoint deliberately trims
    # this record down to the fields needed by the retry card.
    if error.details:
        entry['details'] = deepcopy(error.details)
    return entry


def view(row):
    return {'material_id':row['id'],**{k:deepcopy(row[k+'_json']) for k in JSON_FIELDS},**{k:row[k] for k in SCALARS}}


def _edge_noise_block_ids(unclassified: list[str], blocks: dict) -> list[str]:
    """Find OCR edge noise that may be explicitly unclassified without blocking publish.

    A scanner stamp residue is often a one/two-word Latin fragment at the page
    border, and a seal/table can yield an isolated single OCR character in the
    middle of a page.  The model correctly refuses to invent a business source
    for these, but an explicit unclassified bucket would otherwise block the
    whole initial material publication forever.  This rule is narrow and never
    turns the text into a fact: OCR only, short non-CJK text, confidence below
    80, and a box touching the outer 8% of the page; an isolated single character
    is allowed only below 98 confidence.  A longer fragment (up to 16 characters)
    must also contain punctuation, so a readable high-confidence business word
    is not hidden.  The block stays in unclassified and is surfaced for review.
    """
    found = []
    for block_id in unclassified:
        block = blocks.get(block_id) or {}
        if block.get('method') != 'ocr':
            continue
        text = str(block.get('text') or '').strip()
        if not text:
            continue
        try:
            confidence = float((block.get('quality') or {}).get('confidence'))
        except (TypeError, ValueError):
            continue
        if len(text) == 1 and confidence < 98:
            found.append(block_id)
            continue
        if len(text) > 16 or re.search(r'[\u4e00-\u9fff]', text):
            continue
        if not re.fullmatch(r"[A-Za-z0-9\s.,;:'\"()\[\]{}<>/\\|!?*+=_-]+", text):
            continue
        if confidence >= 80:
            continue
        if len(text) > 8 and not re.search(r"[^A-Za-z0-9\s]", text):
            continue
        bbox = block.get('bbox') or {}
        box = bbox.get('xyxy')
        width, height = bbox.get('page_width'), bbox.get('page_height')
        if not box or not width or not height:
            continue
        x1, y1, x2, y2 = box
        margin = 0.08
        if x1 <= width * margin or x2 >= width * (1 - margin) or y1 <= height * margin or y2 >= height * (1 - margin):
            found.append(block_id)
    return found


LOW_QUALITY_OCR_CONFIDENCE = 65.0


def _low_quality_ocr_context_block_ids(unclassified: list[str], blocks: dict, page_manifest: list[dict], delivered: set[str]) -> list[str]:
    """Return unclassified OCR blocks that are auxiliary context on a delivered low-quality page.

    OCR is a locator, not the only readable source.  When a page image was
    actually delivered and the OCR block is below the low-confidence threshold,
    leaving that block unclassified is honest: it is retained in the coverage
    report and questions, never turned into a fact.  High-confidence/native
    text still blocks publication so a readable business clause cannot be lost.
    """
    pages = {(p['file_id'], p['page_index']): p for p in page_manifest}
    found = []
    for block_id in unclassified:
        block = blocks.get(block_id) or {}
        if block.get('method') != 'ocr':
            continue
        try:
            confidence = float((block.get('quality') or {}).get('confidence'))
        except (TypeError, ValueError):
            continue
        if confidence >= LOW_QUALITY_OCR_CONFIDENCE:
            continue
        page = pages.get((block.get('file_id'), block.get('page_index')))
        if not page or page.get('image_state') != 'ready' or page.get('asset_id') not in delivered:
            continue
        found.append(block_id)
    return found


class MaterialService:
    def __init__(self, database, settings, workflow_factory=Workflow):
        self.db, self.settings, self.workflow_factory = database, settings, workflow_factory
        self.store = JobStore(database)

    def config_hash(self):
        """Freeze model/prompt/schema/field configuration for reproducible retries; exclude secrets."""
        config = self.settings.model_dump(mode='json',include={'ai_provider','model_base_url','model_name','model_protocol','wf02_model_id','model_json_mode','model_max_tokens','model_enable_thinking','model_reasoning_effort','ai_format_retries','material_file_batches','wf02_reference_protocol','material_coverage_retries'})
        from app.ai.capabilities import image_evidence
        evidence=image_evidence(self.settings,self.settings.wf02_model_id or self.settings.model_name)
        return digest({'config':config,'image_capability':evidence,'schema':SCHEMA,'fields':FIELD_DEFINITIONS,'pipeline':'s07.1',
            'prompt':(Path(__file__).parents[1]/'ai/prompts/wf02.txt').read_text()})

    def request(self, pid, body, key, actor, stage=None):
        """创建持久提取任务并冻结完整输入；同键同体返回旧受理，不重复入队。

        只接受当前 material 解析产物，替换提交留给 S09。此处仅更新最新任务
        指针，不发布材料或修改业务输入版本；版本/角色/来源不符即失败。"""
        with self.db.transaction() as conn:
            def create(c):
                p=get_project(c,pid)
                self._revision(p,body.expected_input_revision)
                context=EvidenceContext(self.db,self.settings,pid,body.file_ids,'material')
                for fid in body.file_ids:
                    f=c.execute(select(files).where(files.c.id==fid)).mappings().one()
                    if f['supplement_operation_id'] and f['active_state']=='pending' and not stage:raise DomainError('INPUT_NOT_READY','补材材料由操作编排，不可直接发布')
                    if f['replaces_file_id'] and f['active_state']=='pending' and not stage:
                        raise DomainError('FEATURE_NOT_AVAILABLE','替换材料切换属于S09，本阶段不提交替换',409)
                package=body.package.model_dump(mode='json') if getattr(body,'package',None) else None
                request=MultimodalMaterialInput.from_context(context,FIELD_DEFINITIONS,MATERIAL_TYPES,package)
                from app.ai.capabilities import image_evidence
                snapshot={'image_capability_evidence':image_evidence(self.settings,self.settings.wf02_model_id or self.settings.model_name),
                    'project_id':pid,'input_revision':p['input_revision'],'pins':context._pins,
                    'context':p['context_json'],'project_scope':p['scope_json'],
                    'scope':body.scope.model_dump(mode='json') if body.scope else p['scope_json'],
                    'package':package,'group_by_folder':bool(getattr(body,'group_by_folder',False)),
                    'multimodal':request.payload()}
                task={'snapshot':snapshot,'snapshot_hash':digest(snapshot),'config_hash':self.config_hash(),'publication_key':new_id('MEX'),'actor':actor}
                if stage:task['stage']=stage
                assert_stage(c,{'project_id':pid,'input_json':task},body.file_ids)
                accepted=self.store._enqueue(c,pid,'extract_materials',task,'material-extraction:'+key,parent=stage['parent_job_id'] if stage else None)
                c.execute(update(files).where(files.c.id.in_(body.file_ids),files.c.project_id==pid).values(latest_material_job_id=accepted['job_id']))
                return accepted
            return perform_once(conn,pid,'material-extraction',key,{'body':body.model_dump(mode='json',exclude_unset=True),'actor':actor},create)

    def failed_folder_file_ids(self, pid, job_id, folder_index):
        """Resolve one failed-folder selector for an explicit retry.

        The retry endpoint must not accept arbitrary file IDs from the browser:
        it resolves the selector from the parent job's persisted, server-written
        failure list.  A changed input revision is still checked by
        ``request`` when the child job is created, so an old selector cannot
        silently run against newer files.
        """
        with self.db.engine.connect() as c:
            job=c.execute(select(jobs).where(jobs.c.id==job_id,jobs.c.project_id==pid)).mappings().first()
            if not job:raise DomainError('RESOURCE_NOT_FOUND','任务不存在或不属于本项目',404)
            if job['kind']!='extract_materials':raise DomainError('INPUT_INVALID','只有材料识别任务可以按文件夹重试',422)
            if job['state'] not in ('failed','interrupted'):raise DomainError('INPUT_NOT_READY','任务尚未失败，不能按文件夹重试')
            # The worker is serial.  Queue one folder retry at a time so a
            # second folder cannot be snapshotted at the same project revision
            # and then fail globally when the first retry publishes.
            active=c.execute(select(jobs.c.id).where(jobs.c.project_id==pid,jobs.c.kind=='extract_materials',
                jobs.c.state.in_(['queued','running']))).first()
            if active:raise DomainError('INPUT_NOT_READY','已有材料识别任务正在处理，请完成后重试该文件夹')
            output=job['output_json'] or {}
            failed=output.get('failed_folders') or []
            if not failed:raise DomainError('INPUT_NOT_READY','该任务没有可单独重试的失败文件夹')
            if folder_index<0 or folder_index>=len(failed):raise DomainError('RESOURCE_NOT_FOUND','失败文件夹不存在',404)
            file_ids=failed[folder_index].get('file_ids') or []
            if not file_ids:raise DomainError('INPUT_NOT_READY','失败文件夹没有可重试的文件')
            # A successful (or merely newer) folder job updates the file's
            # latest-material pointer.  Refuse the old parent selector then, so
            # repeated clicks cannot re-extract and overwrite a resolved folder.
            rows=c.execute(select(files.c.id,files.c.latest_material_job_id).where(files.c.id.in_(file_ids))).mappings().all()
            if len(rows)!=len(file_ids) or any(row['latest_material_job_id']!=job_id for row in rows):
                raise DomainError('INPUT_NOT_READY','该文件夹已有新的材料处理任务，请查看最新记录',409)
            return [str(fid) for fid in file_ids]

    @staticmethod
    def _revision(project, expected):
        if project['input_revision']!=expected: raise DomainError('VERSION_CONFLICT','项目输入版本已变化')

    def _lease(self,c,job):
        if not c.execute(select(jobs.c.id).where(jobs.c.id==job['id'],jobs.c.state=='running',jobs.c.claim_token==job['claim_token'])).first():
            raise DomainError('VERSION_CONFLICT','提取任务领取权已失效')

    def _snapshot(self,c,snapshot,job):
        """在提交事务内复核项目、文件及资产版本，防止旧模型响应覆盖新输入。

        既检查 parse 指针，也比较图像/页清单；图像变化不得借同一文件 ID
        继承旧观察。返回当前项目，任一依赖变化抛 VERSION_CONFLICT。"""
        assert_stage(c,job,list(snapshot['pins']))
        p=get_project(c,job['project_id'])
        self._revision(p,snapshot['input_revision'])
        if p['context_json']!=snapshot['context'] or p['scope_json']!=snapshot['project_scope']:
            raise DomainError('VERSION_CONFLICT','项目上下文/范围已变化')
        for fid,pin in snapshot['pins'].items():
            f=c.execute(select(files).where(files.c.id==fid,files.c.project_id==p['id'])).mappings().first()
            if not f or f['source_kind']!='material' or [f['sha256'],f['current_parse_job_id']]!=list(pin) or f['active_state'] in ('disabled','superseded') or f['latest_material_job_id']!=job['id']:
                raise DomainError('VERSION_CONFLICT','材料来源或最新提取任务已变化')
            parsed=c.execute(select(jobs).where(jobs.c.id==f['current_parse_job_id'],jobs.c.project_id==p['id'])).mappings().one()
            frozen=snapshot['multimodal']
            if (parsed['output_json'].get('visual_assets',[]) != [a for a in frozen['visual_assets'] if a['file_id']==fid] or
                parsed['output_json'].get('page_manifest',[]) != [a for a in frozen['page_manifest'] if a['file_id']==fid]):
                raise DomainError('VERSION_CONFLICT','材料图像指纹或页面清单已变化')
        return p

    def handle(self,job,progress):
        """处理 WF02 任务：真实字节/文字输入、验证、映射来源、原子发布。

        模型只返回候选。正式 ID、当前性、发布门槛和幂等由本服务决定；
        未知/未处理图像不作为缺材料或可用证据，失败保留既有当前集合。
        已提交后重试只回放账本，避免重复来源、材料和输入版本副作用。"""
        payload=job['input_json'];snapshot=payload['snapshot']
        if digest(snapshot)!=payload['snapshot_hash'] or self.config_hash()!=payload['config_hash']:
            raise DomainError('VERSION_CONFLICT','快照/模型/提示词配置已变化，请新建任务')
        with self.db.transaction() as c:
            self._lease(c,job)
            p=get_project(c,job['project_id'])
            prior=p['operation_records_json'].get('effect:publish-materials:'+payload['publication_key'])
            if prior:
                result=deepcopy(prior['response']);result['replayed_publication']=True
                result['published_current']=bool(result.get('current_material_ids')) and p['input_revision']==result.get('published_input_revision') and all(self._valid(c,c.execute(select(materials).where(materials.c.id==mid)).mappings().one()) for mid in result['current_material_ids'])
                return result
            self._snapshot(c,snapshot,job)
        context=EvidenceContext(self.db,self.settings,job['project_id'],list(snapshot['pins']),'material')
        request=MultimodalMaterialInput.from_context(context,FIELD_DEFINITIONS,MATERIAL_TYPES,snapshot.get('package'))
        if request.payload()!=snapshot['multimodal'] or context.revision!=snapshot['input_revision']:
            raise DomainError('VERSION_CONFLICT','图像/原文/页面清单不是冻结快照')
        try:
            page_profile=build_page_profile(self.db,self.settings,job['project_id'],list(snapshot['pins']))
        except Exception as error:
            # The profile is an auxiliary quality view.  A storage/parse issue
            # must not be mistaken for missing material or block publication.
            page_profile={'protocol':'material_page_profile_v1','error':str(error),'files':[],'questions':['页级画像未生成']}
        progress({'stage':'multimodal_extraction','images':len(request.visual_assets),'blocks':len(request.blocks)})
        subcalls=[]
        folder_packages={}
        failed_folders=[]
        batches=None
        if snapshot.get('group_by_folder') and not snapshot.get('package'):
            # A folder is a candidate boundary, not a fact.  All files in one
            # direct parent folder go into one WF02 call so the model can see
            # page continuity; it may still return several candidates for a
            # mixed folder.  Root-level files remain independent.
            with self.db.engine.connect() as connection:
                paths={row['id']:row['relative_path'] for row in connection.execute(
                    select(files.c.id,files.c.relative_path).where(files.c.id.in_(list(snapshot['pins'])))).mappings()}
            batches=_folder_groups(list(snapshot['pins']),paths)
        elif self.settings.material_file_batches and not snapshot.get('package'):
            # Legacy per-file batches: each complete file stays a semantic unit
            # (including multi-page contracts).  No page/block is discarded and
            # no source is reassigned.
            batches=[(None,[fid]) for fid in snapshot['pins']]
        if batches is not None:
            # Each folder is an independent model/validation unit.  A malformed
            # quote, provider hiccup or image failure in one folder must not
            # discard already-validated siblings.  The final transaction still
            # rechecks the full frozen snapshot and publishes exactly once; only
            # successful folder pins enter that publication scope.
            prepared={'source_rows':[],'material_candidates':[],'group_suggestions':[],'candidate_folders':[]}
            payloads=[];results=[];successful_fids=[]
            for folder,batch_fids in batches:
                progress({'stage':'multimodal_file','file_id':batch_fids[0] if len(batch_fids)==1 else None,
                    'file_ids':batch_fids,'folder':folder,'completed':len(results),'planned':len(batches),
                    'failed':len(failed_folders)})
                package=_folder_package(folder) if folder else None
                try:
                    child=EvidenceContext(self.db,self.settings,job['project_id'],batch_fids,'material')
                    child_request=MultimodalMaterialInput.from_context(child,FIELD_DEFINITIONS,MATERIAL_TYPES,package)
                    child_result=self.workflow_factory(self.settings,child).extract_material_fields(child_request)
                    mapped=prepare_visual_sources(child_result,child,child_request,job['id'])
                except DomainError as error:
                    # Snapshot/lease drift is global: one folder must not publish
                    # a late result while the whole frozen batch is invalid.
                    # Model configuration absence is also global and would only
                    # repeat for every folder.  Other domain failures are scoped
                    # to this folder and remain retryable by themselves.
                    if error.code in ('VERSION_CONFLICT','AI_NOT_CONFIGURED'):
                        raise
                    failed_folders.append(_folder_failure(folder,batch_fids,paths,error))
                    continue
                if package:folder_packages[folder]=package
                for key in ('source_rows','material_candidates','group_suggestions'):prepared[key].extend(mapped[key])
                prepared['candidate_folders'].extend([folder]*len(mapped['material_candidates']))
                payloads.append(child_result.payload);results.append(child_result)
                successful_fids.extend(batch_fids)
                entry={'file_ids':batch_fids,'folder':folder,**{k:getattr(child_result,k) for k in CALL_FIELDS}}
                if len(batch_fids)==1:entry['file_id']=batch_fids[0]
                subcalls.append(entry)
            if not results:
                # Nothing validated: keep the failure record (including the
                # folder/file selector) for an explicit per-folder retry, but
                # never publish an empty/unknown set or mutate the current one.
                coverage={'page_manifest':[],'delivered_assets':[],'processed_asset_ids':[],
                    'unresolved_asset_ids':[],'unclassified_block_ids':[],'quality_fragment_block_ids':[],
                    'low_quality_ocr_context_block_ids':[],'ocr_unclassified_block_ids':[],
                    'blocking_unclassified_block_ids':[],'complete':False,'all_blocks_classified':False,'pages':[]}
                output={'published_current':False,'snapshot_hash':payload['snapshot_hash'],'coverage':coverage,
                    'page_profile':page_profile,'questions':[f'{len(failed_folders)} 个文件夹未完成，未发布任何材料'],
                    'call':{'subcalls':[]},'group_suggestions':[],'material_ids':[],'candidate_count':0,
                    'failed_folders':failed_folders,'requested_file_ids':list(snapshot['pins']),
                    'published_file_ids':[],'partial':True}
                output['_task_error']={'code':'MATERIAL_FOLDERS_FAILED',
                    'message':f'{len(failed_folders)} 个文件夹均未完成，未发布材料；请检查失败文件夹后单独重试'}
                return output
            successful=set(successful_fids)
            published_pins=[fid for fid in snapshot['pins'] if fid in successful]
            # Rebuild the controlled allowlist for the successful subset only.
            # This is the key isolation boundary: failed folder blocks/assets
            # can never be cited by a sibling candidate, and coverage is judged
            # against pages that actually produced a result.
            context=EvidenceContext(self.db,self.settings,job['project_id'],published_pins,'material')
            request=MultimodalMaterialInput.from_context(context,FIELD_DEFINITIONS,MATERIAL_TYPES,snapshot.get('package'))
            combined={key:[item for body in payloads for item in body[key]] for key in
                ('processed_asset_ids','unresolved_asset_ids','unclassified_block_ids','questions')}
            validators.partition(combined['processed_asset_ids'],combined['unresolved_asset_ids'],context.assets)
            # Reconcile block coverage, including valid explicit unclassified
            # output. Explicit unclassified stays visible; only narrow edge OCR
            # noise may be excluded from the publish gate below.
            result=replace(results[0],payload=combined,delivered_assets=tuple(pair for r in results for pair in r.delivered_assets))
        else:
            published_pins=list(snapshot['pins'])
            result=self.workflow_factory(self.settings,context).extract_material_fields(request)
            prepared=prepare_visual_sources(result,context,request,job['id'])
            prepared['candidate_folders']=[None]*len(prepared['material_candidates'])
        coverage={'page_manifest':list(request.page_manifest),'delivered_assets':[list(x) for x in result.delivered_assets],
            'processed_asset_ids':result.payload['processed_asset_ids'],'unresolved_asset_ids':result.payload['unresolved_asset_ids'],
            'unclassified_block_ids':result.payload['unclassified_block_ids']}
        # A model may correctly leave a scanner/stamp edge fragment unclassified.
        # Keep it visible, but do not let that one non-business fragment block an
        # otherwise complete initial publish.  The block ids remain in
        # unclassified_block_ids; this only records the deterministic noise view.
        delivered = {asset_id for asset_id, _ in result.delivered_assets}
        coverage['quality_fragment_block_ids']=_edge_noise_block_ids(coverage['unclassified_block_ids'],context.blocks)
        coverage['low_quality_ocr_context_block_ids']=_low_quality_ocr_context_block_ids(
            coverage['unclassified_block_ids'], context.blocks, request.page_manifest, delivered)
        # OCR is a reading aid, not a completeness gate.  An unclassified OCR
        # fragment stays visible and forces needs_review, but only a native-text
        # block can be a mandatory business destination.  This prevents one
        # scanner/stamp fragment from failing an otherwise image-complete batch
        # while preserving the hard failure for missing native source text.
        ocr_unclassified={bid for bid in coverage['unclassified_block_ids'] if context.blocks[bid]['method']=='ocr'}
        blocking_unclassified=set(coverage['unclassified_block_ids'])-ocr_unclassified
        coverage['ocr_unclassified_block_ids']=sorted(ocr_unclassified)
        coverage['blocking_unclassified_block_ids']=sorted(blocking_unclassified)
        coverage['complete']=bool(request.visual_assets) and not coverage['unresolved_asset_ids'] and not blocking_unclassified and all(p['image_state']=='ready' for p in request.page_manifest)
        coverage['all_blocks_classified']=not coverage['unclassified_block_ids']
        coverage['pages']=[{**page,'model_state':'processed' if page['asset_id'] in coverage['processed_asset_ids'] else 'unresolved' if page['asset_id'] in coverage['unresolved_asset_ids'] else 'image_unavailable'} for page in request.page_manifest]
        call={k:getattr(result,k) for k in CALL_FIELDS}
        if subcalls:call['subcalls']=subcalls
        coverage_questions=[]
        if coverage['quality_fragment_block_ids']:
            coverage_questions.append(f'{len(coverage["quality_fragment_block_ids"])} 个页面边缘短 OCR 碎片已保留为质量噪声，未作业务事实，需人工复核')
        if coverage['low_quality_ocr_context_block_ids']:
            coverage_questions.append(f'{len(coverage["low_quality_ocr_context_block_ids"])} 个低置信 OCR 块未归属，保留为辅助上下文，未作业务事实，需人工复核')
        other_ocr=ocr_unclassified-set(coverage['quality_fragment_block_ids'])-set(coverage['low_quality_ocr_context_block_ids'])
        if other_ocr:
            coverage_questions.append(f'{len(other_ocr)} 个 OCR 块未归属，保留为辅助上下文，不阻断材料发布，需人工复核')
        if failed_folders:
            coverage_questions.append(f'{len(failed_folders)} 个文件夹未完成，已成功的文件夹仍会按完整覆盖规则发布')
        output={'published_current':False,'snapshot_hash':payload['snapshot_hash'],'coverage':coverage,'page_profile':page_profile,
            'questions':result.payload['questions']+coverage_questions,
            'call':call,'group_suggestions':prepared['group_suggestions'],
            'material_ids':[],'candidate_count':len(prepared['material_candidates']),
            'failed_folders':failed_folders,'requested_file_ids':list(snapshot['pins']),
            'published_file_ids':published_pins}
        with self.db.transaction() as c:
            self._lease(c,job)
            try:p=self._snapshot(c,snapshot,job)
            except DomainError:
                output.update(_task_error={'code':'VERSION_CONFLICT','message':'迟到结果未发布'},candidates=prepared['material_candidates'])
                c.execute(update(jobs).where(jobs.c.id==job['id']).values(output_json=output));return output
            def publish(conn):
                for source in prepared['source_rows']:
                    source['quality_json'].update(snapshot_hash=payload['snapshot_hash'])
                    conn.execute(insert(source_blocks).values(**source))
                mapped_blocks={**context.blocks,**{r['id']:block_view(r) for r in prepared['source_rows']}}
                processed=set(coverage['processed_asset_ids'])
                # Only old materials that actually involve a successfully
                # re-extracted file may be retired.  A material belonging only
                # to failed folders keeps its current state, so a sibling
                # success cannot silently delete the failed folder's evidence.
                old=[r for r in conn.execute(select(materials).where(materials.c.project_id==p['id'],materials.c.artifact_state=='current')).mappings() if set(r['file_ids_json'])&set(published_pins) and self._valid(conn,r)]
                planned=[]
                candidate_folders=prepared.get('candidate_folders') or [None]*len(prepared['material_candidates'])
                folder_counts={}
                for folder in candidate_folders:
                    if folder:folder_counts[folder]=folder_counts.get(folder,0)+1
                for candidate,candidate_folder in zip(prepared['material_candidates'],candidate_folders):
                    item=deepcopy(candidate)
                    folder_package=folder_packages.get(candidate_folder) if candidate_folder else None
                    if snapshot.get('package') and len(prepared['material_candidates'])==1:
                        # A human-selected package has a known boundary; keep its title instead of an invented one.
                        item['title']=snapshot['package']['title']
                    elif folder_package and folder_counts.get(candidate_folder)==1:
                        # One folder yielded one candidate: use the folder name as
                        # a readable title.  Multiple candidates are the model's
                        # split decision, so keep its own titles for each.
                        item['title']=folder_package['title']
                    fact_refs=[r['block_id'] for f in item['facts'] for r in f['source_refs']]
                    bids=list(dict.fromkeys(item['source_block_ids']+fact_refs))
                    aids=list(dict.fromkeys(item.get('visual_asset_ids',[])+[aid for aid,a in context.assets.items() if any(mapped_blocks[bid]['file_id']==a['file_id'] and mapped_blocks[bid]['page_index']==a['page_index'] for bid in bids)]))
                    fids=list(dict.fromkeys([mapped_blocks[bid]['file_id'] for bid in bids]+[context.assets[aid]['file_id'] for aid in aids]))
                    eligible=item['material_type']!='unknown' and bool(aids) and set(aids)<=processed
                    state='needs_review' if result.is_simulated or not result.image_semantics_verified or item['questions'] or not item['facts'] or any(f['extraction_state']!='clear' for f in item['facts']) else 'usable'
                    source_methods={mapped_blocks[r['block_id']]['method'] for f in item['facts'] for r in f['source_refs']}
                    # OCR and visual observations are useful review evidence but
                    # neither can make a material automatically usable.  A fact
                    # whose only source is OCR stays needs_review until a human
                    # confirms it; native-text or manual correction can support
                    # the stronger state.
                    if 'visual_observation' in source_methods or (source_methods and source_methods <= {'ocr'}) or not any(item.get(k) for k in ('entity_name','person_name','product_model')):state='needs_review'
                    if not coverage['complete'] and state=='usable':state='partial'
                    if (coverage['quality_fragment_block_ids'] or coverage['low_quality_ocr_context_block_ids'] or coverage['ocr_unclassified_block_ids']) and state=='usable':state='needs_review'
                    for fact in item['facts']:fact['fact_id']=new_id('FCT')
                    # Description is a file-level narrative, not a citable fact.
                    # Keep it in provenance so the material API/UI can show it
                    # without adding a DB column or treating it as evidence.
                    description=item.pop('description',None)
                    item.update(file_ids=fids,source_block_ids=bids,visual_asset_ids=aids,extraction_job_id=job['id'],supersedes_material_id=None,
                        extraction_state=state,artifact_state='current' if eligible else 'superseded',relation_kind='atomic',group_members=[],canonical_member_id=None,
                        provenance={'description':description,'image_capability_evidence':snapshot.get('image_capability_evidence'),
                            'origin_kind':'ai_extraction','pins':{fid:snapshot['pins'][fid] for fid in published_pins},'snapshot_hash':payload['snapshot_hash'],
                            'call':next((entry for entry in subcalls if fids and (fids==(entry.get('file_ids') or ([entry['file_id']] if entry.get('file_id') else [])) or set(fids)<=set(entry.get('file_ids') or []))),call),
                            'coverage':coverage,'scope':snapshot['scope'],
                            'package':snapshot.get('package') or folder_package,
                            'package_origin':'manual' if snapshot.get('package') else ('folder' if folder_package else None),
                            'folder':candidate_folder if folder_package else None,
                            'evidence_unit_ids':[],'created_at':now()})
                    planned.append(item)
                switch=bool(planned) and all(x['artifact_state']=='current' for x in planned) and coverage['complete']
                # A weaker automated re-extraction must not silently replace a
                # human-confirmed usable material.  If the new batch cannot reach
                # usable, keep the old current set and leave the new rows as
                # superseded history for review; a human can still correct the
                # old material through the explicit confirmation/correction path.
                if switch and any(row['extraction_state']=='usable' for row in old) and not all(x['extraction_state']=='usable' for x in planned):
                    switch=False
                # A partial/unknown retry cannot evict a prior complete current set.
                if old and not switch:
                    for item in planned:item['artifact_state']='superseded'
                staging=bool(payload.get('stage'))
                # Staged observations/artifacts are immutable history, invisible
                # to current material/candidate views until the owner's commit.
                pending=any(conn.execute(select(files.c.active_state).where(files.c.id==fid)).scalar()=='pending' for fid in published_pins)
                # If this is the first effective extraction, a single unknown
                # navigation page must not suppress every known candidate.  Publish
                # the known subset, keep the unknown rows as history, and still
                # report the task as incomplete for review.  We deliberately do
                # not do this when transforms/coverage are incomplete, when an
                # old current set exists, or when a candidate is ineligible for
                # any reason other than being labeled unknown: those cases keep
                # the conservative all-or-nothing guard.
                publish_known_subset=(
                    not old and not staging and coverage['complete']
                    and any(x['artifact_state']=='current' for x in planned)
                    and any(x['artifact_state']!='current' for x in planned)
                    and all(x['artifact_state']=='current' or x['material_type']=='unknown' for x in planned))
                if staging or (pending and not switch and not publish_known_subset):
                    for item in planned:
                        item['artifact_state']='superseded'
                        if staging:item['provenance']['supplement_operation_id']=payload['stage']['operation_id']
                new_current=[]
                for item in planned:
                    mid=new_id('MAT');item['provenance']['evidence_unit_ids']=[mid];item['provenance']['leaf_material_ids']=[mid]
                    stored=self._insert(conn,p['id'],item,mid);output['material_ids'].append(stored['material_id'])
                    if stored['artifact_state']=='current':new_current.append(mid)
                if new_current:
                    # Activate the batch pins for both a full switch and an
                    # approved known-subset publication; otherwise _valid would
                    # hide the newly current materials because their pins remain
                    # pending.  Only a full switch retires the old current set.
                    if switch or publish_known_subset:
                        conn.execute(update(files).where(files.c.id.in_(list(published_pins)),files.c.active_state=='pending').values(active_state='active'))
                    if switch:
                        self._retire(conn,p['id'],[r['id'] for r in old])
                    output['invalidation']=self._invalidate(conn,p, [r['id'] for r in old] if switch else [], 'material_extraction')
                    output['published_current']=True
                    output['published_input_revision']=p['input_revision']+1
                elif not staging:
                    unknown_count=sum(1 for x in planned if x['material_type']=='unknown')
                    message='未知/未处理图像或不完整新产物未替换当前集合'
                    if pending:message+='；批次文件仍待启用'
                    if unknown_count:message+=f'；{unknown_count} 个候选标记为 unknown'
                    output['_task_error']={'code':'MATERIAL_EXTRACTION_INCOMPLETE' if any(x['material_type']!='unknown' for x in planned) else 'INPUT_NOT_READY','message':message}
                output['current_material_ids']=new_current
                output['unpublished_material_ids']=[mid for mid in output['material_ids'] if mid not in new_current]
                output['partial']=bool(output['unpublished_material_ids']) or not coverage['complete'] or bool(failed_folders)
                if new_current and output['partial']:
                    output['_task_error']={'code':'MATERIAL_EXTRACTION_INCOMPLETE','message':
                        f'仅发布 {len(new_current)} 个可核验材料；{len(output["unpublished_material_ids"])} 个未知/未就绪候选仅保留历史，待人工处理'}
                if failed_folders and not staging:
                    # A folder failure is not a reason to hide valid siblings.
                    # The task still exposes the failed folder selectors so the
                    # UI can retry just those folders; the successful publication
                    # already happened above in this same transaction.
                    done_folders=len(batches)-len(failed_folders)
                    if new_current:
                        output['_task_error']={'code':'MATERIAL_FOLDERS_PARTIAL','message':
                            f'{done_folders} 个文件夹已处理并发布 {len(new_current)} 个材料；{len(failed_folders)} 个文件夹失败，可单独重试'}
                    else:
                        output['_task_error']={'code':'MATERIAL_FOLDERS_FAILED','message':
                            f'{done_folders} 个文件夹虽已返回结果，但没有满足发布条件；{len(failed_folders)} 个文件夹失败，请检查后单独重试'}
                if staging:
                    output.update(staging_ready=switch,staged_material_ids=output['material_ids'],partial=not switch)
                    if not switch:output['_task_error']={'code':'MATERIAL_EXTRACTION_INCOMPLETE','message':'暂存提取未完整覆盖或分类未知，旧有效集合保持'}
                # Translate candidate locations to official material suggestions, never create groups automatically.
                for suggestion in output['group_suggestions']:
                    suggestion['member_material_ids']=[mid for mid,item in zip(output['material_ids'],planned) if set(suggestion.get('member_block_ids',[]))&set(item['source_block_ids']) or set(suggestion.get('member_asset_ids',[]))&set(item['visual_asset_ids'])]
                    suggestion['confirmed']=False
                conn.execute(update(jobs).where(jobs.c.id==job['id']).values(output_json=output,provider_run_ids_json=list(dict.fromkeys(c['provider_run_id'] for c in (subcalls or [call]) if c['provider_run_id']))))
                return output
            return perform_once(c,p['id'],'publish-materials',payload['publication_key'],{'snapshot_hash':payload['snapshot_hash']},publish)

    def _insert(self,c,pid,item,mid=None):
        """Append one immutable artifact after contract validation; lifecycle state is outside its content hash."""
        item=deepcopy(item);mid=mid or new_id('MAT')
        item.pop('material_id',None);item.pop('content_hash',None)
        item['content_hash']=digest({k:v for k,v in item.items() if k!='artifact_state'})
        schema_validate('Material',{'material_id':mid,**item})
        row={'id':mid,'project_id':pid,**{k+'_json':item[k] for k in JSON_FIELDS},**{k:item[k] for k in SCALARS}}
        c.execute(insert(materials).values(**row));return view(row)

    def _valid(self,c,row,seen=None):
        """判断材料及全部成员是否仍依赖当前来源；不改历史记录。

        当前保守绑定整批 pin。递归检查成员并防御历史脏数据中的环，
        关系不能因为文件名相同或成员 ID 仍存在就继续充当当前证据。"""
        seen=set() if seen is None else set(seen)
        if row['id'] in seen or row['artifact_state']!='current' or not row['provenance_json'].get('pins'):return False
        seen.add(row['id'])
        for fid,pin in row['provenance_json']['pins'].items():
            f=c.execute(select(files).where(files.c.id==fid,files.c.project_id==row['project_id'])).mappings().first()
            if not f or [f['sha256'],f['current_parse_job_id']]!=list(pin) or f['active_state']!='active':return False
        for member in row['group_members_json']:
            m=c.execute(select(materials).where(materials.c.id==member['material_id'],materials.c.project_id==row['project_id'])).mappings().first()
            if not m or not self._valid(c,m,seen):return False
        return True

    def list(self,pid,include_history=False):
        """返回当前有效目录或完整历史；current 不代表 usable/业务支持。

        旧来源/成员失效的行在视图中标 superseded，内容与 hash 不覆写。"""
        with self.db.transaction() as c:
            get_project(c,pid);items=[]
            for row in c.execute(select(materials).where(materials.c.project_id==pid).order_by(materials.c.id)).mappings():
                valid=self._valid(c,row)
                if not valid and not include_history:continue
                item=view(row)
                if not valid:item['artifact_state']='superseded'
                items.append(item)
            return {'items':items,'total':len(items)}

    def _current(self,c,mid,pid=None):
        """Resolve a same-project current artifact; reject missing, superseded or stale dependencies."""
        row=c.execute(select(materials).where(materials.c.id==mid)).mappings().first()
        if not row or (pid and row['project_id']!=pid):raise DomainError('RESOURCE_NOT_FOUND','材料不存在',404)
        if not self._valid(c,row):raise DomainError('VERSION_CONFLICT','材料或成员/来源已过期')
        return row

    def _retire(self,c,pid,ids):
        """退役旧产物及所有依赖组，只修改生命周期，不删除事实/来源或改哈希。"""
        retired=set(ids);changed=True
        rows=list(c.execute(select(materials).where(materials.c.project_id==pid,materials.c.artifact_state=='current')).mappings())
        while changed:
            changed=False
            for row in rows:
                if row['id'] not in retired and any(m['material_id'] in retired for m in row['group_members_json']):retired.add(row['id']);changed=True
        if retired:c.execute(update(materials).where(materials.c.project_id==pid,materials.c.id.in_(retired)).values(artifact_state='superseded'))
        return sorted(retired)

    def _invalidate(self,c,p,ids,reason):
        """递增输入版本并清空当前核验指针，记录变更依赖；用户须按当前输入明确发起核验。"""
        c.execute(update(projects).where(projects.c.id==p['id']).values(input_revision=p['input_revision']+1,
            current_verification_job_id=None,state=p['state'] if p['state'] in ('archived','abandoned') else 'reviewing',updated_at=now()))
        return {'old_input_revision':p['input_revision'],'new_input_revision':p['input_revision']+1,
            'changed_material_ids':ids,'reason':reason,'verification_invalidated':True,'recheck_state':'awaiting_verification'}

    def amend(self,mid,body,key,actor,kind):
        """人工分类/字段修订发布新产物，保留旧材料、事实及关联组历史。

        要求当前 input_revision 与当前成员/来源。同键重放无额外副作用。
        分类不能证明字段正确，人工修订也不能抹除模拟 provenance。"""
        with self.db.transaction() as c:
            initial=c.execute(select(materials).where(materials.c.id==mid)).mappings().first()
            if not initial:raise DomainError('RESOURCE_NOT_FOUND','材料不存在',404)
            pid=initial['project_id']
            def change(conn):
                p=get_project(conn,pid);self._revision(p,body.expected_input_revision)
                row=self._current(conn,mid);item=view(row)
                if kind=='classification':
                    if len(set(body.labels))!=len(body.labels):raise DomainError('INPUT_INVALID','标签重复',422)
                    item.update(material_type=body.material_type,labels=body.labels)
                elif kind=='confirmation':self._confirm(conn,row,item,body,actor)
                else:self._correct(conn,row,item,body,actor)
                item.update(supersedes_material_id=mid,artifact_state='current')
                provenance=item['provenance'];provenance.update(origin_kind='manual_'+kind,actor=actor,reason=body.reason,created_at=now())
                # Classification cannot certify original image semantics or resolve unseen fields.
                # Confirmation computes its own state after all selected fields have human-verified blocks.
                if kind=='classification':item['extraction_state']='needs_review'
                elif kind=='correction' and (provenance.get('call',{}).get('is_simulated') or any(f['extraction_state']!='clear' for f in item['facts'])):item['extraction_state']='needs_review'
                new_id_=new_id('MAT')
                if item['relation_kind']=='atomic':
                    provenance['evidence_unit_ids']=[new_id_];provenance['leaf_material_ids']=[new_id_]
                retired=self._retire(conn,pid,[mid]);provenance['invalidation']=self._invalidate(conn,p,retired,kind)
                return self._insert(conn,pid,item,new_id_)
            return perform_once(c,pid,'material-'+kind,key,{'mid':mid,'body':body.model_dump(mode='json'),'actor':actor},change)

    def _confirm(self,c,row,item,body,actor):
        """Append human visual confirmation for selected fields, never rewrite AI blocks.

        The reviewer sees the actual image and the current fact.  Each chosen
        field gets a new manual_correction source block whose quote is exactly
        the confirmed text, plus a new fact ID.  Existing AI observations stay
        immutable and remain visible in provenance.  A material becomes usable
        only when every fact has a human-verified source, coverage is complete,
        the call is real (not simulated), and no unresolved question remains.
        """
        if len({x.fact_id for x in body.confirmations})!=len(body.confirmations):
            raise DomainError('INPUT_INVALID','同字段不能重复确认',422)
        facts={f['fact_id']:f for f in item['facts']}
        bindings=[]
        for confirmation in body.confirmations:
            fact=facts.get(confirmation.fact_id)
            if not fact or confirmation.source_block_id not in {r['block_id'] for r in fact['source_refs']}:
                raise DomainError('INPUT_INVALID','字段和来源不属于当前材料',422)
            old=c.execute(select(source_blocks).where(source_blocks.c.id==confirmation.source_block_id,source_blocks.c.project_id==row['project_id'])).mappings().first()
            if not old or old['file_id'] not in row['file_ids_json']:
                raise DomainError('INPUT_INVALID','来源归属不符',422)
            raw=confirmation.transcription_text
            if raw is None:
                raw=fact.get('raw_value')
            text=raw if isinstance(raw,str) else '' if raw is None else str(raw)
            if not text.strip():
                raise DomainError('INPUT_INVALID','确认文本不能为空，请对照原页填写',422)
            explicit_normalized='normalized_value' in confirmation.model_fields_set
            normalized=confirmation.normalized_value if explicit_normalized else fact.get('normalized_value')
            if normalized is None and confirmation.transcription_text is not None:
                normalized=text
            if normalized is None or (isinstance(normalized,str) and not normalized.strip()):
                raise DomainError('INPUT_INVALID','确认后的规范值不能为空',422)
            source_asset=None
            parse=c.execute(select(jobs).where(jobs.c.id==old['parse_job_id'],jobs.c.project_id==row['project_id'])).mappings().one()
            for asset in parse['output_json'].get('visual_assets',[]):
                if asset['file_id']==old['file_id'] and asset['page_index']==old['page_index']:
                    source_asset=asset;break
            new=dict(old);bid=new_id('BLK');new.update(id=bid,text=text,method='manual_correction',bbox_json=None,
                quality_json={'origin_block_id':old['id'],'actor':actor,'reason':body.reason,'created_at':now(),'human_verified':True,
                    'confirmation_kind':'field_visual_confirmation','visual_asset_id':source_asset['asset_id'] if source_asset else old['visual_asset_id'],
                    'region':old['quality_json'].get('region'),'asset_sha256':source_asset['sha256'] if source_asset else old['quality_json'].get('asset_sha256'),
                    'source_transform':source_asset['source_transform'] if source_asset else None,
                    'is_simulated':row['provenance_json'].get('call',{}).get('is_simulated',False)})
            if source_asset:new['visual_asset_id']=source_asset['asset_id']
            c.execute(insert(source_blocks).values(**new))
            old_refs=[r for r in fact['source_refs'] if r['block_id']!=confirmation.source_block_id]
            fact.update(raw_value=text,normalized_value=normalized,unit=fact.get('unit'),extraction_state='clear',
                source_refs=[{'block_id':bid,'quote':text,'source_method':'manual_correction'}]+old_refs)
            item['source_block_ids'].append(bid)
            if fact['field_key'] in ('entity_name','person_name','product_model') and isinstance(normalized,str):
                item[fact['field_key']]=normalized
            bindings.append({'old_fact_id':confirmation.fact_id,'new_fact_id':fact['fact_id'],'origin_block_id':confirmation.source_block_id,'new_block_id':bid})
        fact_by_old_id={f['fact_id']:f for f in item['facts']}
        for fact in item['facts']:fact['fact_id']=new_id('FCT')
        for binding in bindings:binding['new_fact_id']=fact_by_old_id[binding['old_fact_id']]['fact_id']
        # Bindings refer to pre-renumber IDs; keep both sides explicit for audit.
        item['provenance']['confirmation_bindings']=bindings
        item['provenance']['human_confirmation']={'actor':actor,'reason':body.reason,'confirmed_at':now(),
            'field_count':len(body.confirmations),'accepted_questions':bool(body.accept_questions)}
        if body.accept_questions:
            item['provenance']['resolved_questions']=deepcopy(item.get('questions',[]))
            item['questions']=[]
        item['source_block_ids']=list(dict.fromkeys(item['source_block_ids']))
        item['extraction_state']='usable' if self._confirmed_usable(c,row,item) else 'needs_review'

    def _confirmed_usable(self,c,row,item):
        """Conservative promotion gate after human field confirmation."""
        call=row['provenance_json'].get('call') or {}
        coverage=row['provenance_json'].get('coverage') or {}
        if call.get('is_simulated',True) or not coverage.get('complete'):
            return False
        if not item['facts'] or item['questions'] or item['material_type']=='unknown':
            return False
        if any(f.get('extraction_state')!='clear' for f in item['facts']):
            return False
        blocks={b['id']:b for b in c.execute(select(source_blocks).where(source_blocks.c.project_id==row['project_id'])).mappings()}
        for fact in item['facts']:
            if not any((blocks.get(ref['block_id'],{}).get('quality_json') or {}).get('human_verified') is True for ref in fact.get('source_refs',[])):
                return False
        return True

    def _correct(self,c,row,item,body,actor):
        """核对 fact/source 归属后追加 manual_correction 来源和新事实 ID。

        旧 OCR/视觉观察不修改；新誊写绑定原页、原块、图像指纹及操作人。
        输入 normalized_value 是人工声明，不能据此认证网站、签章或真实性。"""
        if len({x.fact_id for x in body.corrections})!=len(body.corrections):raise DomainError('INPUT_INVALID','同字段不能重复修订',422)
        facts={f['fact_id']:f for f in item['facts']}
        for correction in body.corrections:
            fact=facts.get(correction.fact_id)
            if not fact or correction.source_block_id not in {r['block_id'] for r in fact['source_refs']}:
                raise DomainError('INPUT_INVALID','字段和来源不属于当前材料',422)
            old=c.execute(select(source_blocks).where(source_blocks.c.id==correction.source_block_id,source_blocks.c.project_id==row['project_id'])).mappings().first()
            if not old or old['file_id'] not in row['file_ids_json']:raise DomainError('INPUT_INVALID','来源归属不符',422)
            source_asset=None
            parse=c.execute(select(jobs).where(jobs.c.id==old['parse_job_id'],jobs.c.project_id==row['project_id'])).mappings().one()
            for asset in parse['output_json'].get('visual_assets',[]):
                if asset['file_id']==old['file_id'] and asset['page_index']==old['page_index']:
                    source_asset=asset;break
            new=dict(old);bid=new_id('BLK');new.update(id=bid,text=correction.transcription_text,method='manual_correction',bbox_json=None,
                quality_json={'origin_block_id':old['id'],'actor':actor,'reason':body.reason,'created_at':now(),'human_verified':True,
                    'visual_asset_id':source_asset['asset_id'] if source_asset else old['visual_asset_id'],'region':old['quality_json'].get('region'),
                    'asset_sha256':source_asset['sha256'] if source_asset else old['quality_json'].get('asset_sha256'),
                    'source_transform':source_asset['source_transform'] if source_asset else None,'is_simulated':row['provenance_json'].get('call',{}).get('is_simulated',False)})
            if source_asset:new['visual_asset_id']=source_asset['asset_id']
            c.execute(insert(source_blocks).values(**new))
            fact.update(raw_value=correction.transcription_text,normalized_value=correction.normalized_value,unit=correction.unit,
                extraction_state='clear',source_refs=[{'block_id':bid,'quote':correction.transcription_text,'source_method':'manual_correction'}])
            item['source_block_ids'].append(bid)
            if fact['field_key'] in ('entity_name','person_name','product_model'):
                item[fact['field_key']]=correction.normalized_value if isinstance(correction.normalized_value,str) else None
        # All copied facts get new IDs; old fact bindings remain immutable in old artifacts.
        for fact in item['facts']:fact['fact_id']=new_id('FCT')
        item['provenance']['correction_bindings']=[{'old_fact_id':x.fact_id,'new_fact_id':facts[x.fact_id]['fact_id'],
            'origin_block_id':x.source_block_id,'new_block_id':facts[x.fact_id]['source_refs'][0]['block_id']} for x in body.corrections]

    def group(self,pid,body,key,actor):
        """人工确认同文档、证据集或重复视图，追加关系产物及版本依赖。

        不从标题/相邻文件名生成事实。拒绝跨项目、旧成员、重叠叶子与环；
        重复视图仅取 canonical 事实/单位，不将截图数量当人数或业绩数。
        修订可替代旧组，但不能把被替代组或其上级再作为新组成员。"""
        with self.db.transaction() as c:
            def create(conn):
                p=get_project(conn,pid);self._revision(p,body.expected_input_revision)
                ids=body.member_material_ids
                if len(set(ids))!=len(ids):raise DomainError('INPUT_INVALID','成员不能重复',422)
                allowed_roles={'canonical','supporting','duplicate_view','contract','acceptance','invoice','announcement','certificate','query','other'}
                roles=body.member_roles or {}
                if set(roles)-set(ids):raise DomainError('INPUT_INVALID','成员角色指向了组外材料',422)
                if any(role not in allowed_roles for role in roles.values()):raise DomainError('INPUT_INVALID','成员角色不在受控词表',422)
                rows=[self._current(conn,mid,pid) for mid in ids]
                prior=None
                if body.supersedes_material_id:
                    prior=self._current(conn,body.supersedes_material_id,pid)
                    if prior['relation_kind']=='atomic':raise DomainError('INPUT_INVALID','归组修订只能替换关系产物',422)
                    pending=list(rows);visited=set()
                    while pending:
                        member=pending.pop()
                        if member['id']==prior['id']:raise DomainError('INPUT_INVALID','新组不能引用被替代的旧组或其上级',422)
                        if member['id'] in visited:continue
                        visited.add(member['id'])
                        pending.extend(self._current(conn,x['material_id'],pid) for x in member['group_members_json'])
                if body.relation_kind=='duplicate_views':
                    if body.canonical_member_id not in ids:raise DomainError('INPUT_INVALID','重复视图必须选择组内canonical',422)
                elif body.canonical_member_id is not None:raise DomainError('INPUT_INVALID','只有重复视图指定canonical',422)
                if body.canonical_member_id and roles.get(body.canonical_member_id) not in (None,'canonical'):
                    raise DomainError('INPUT_INVALID','canonical成员角色必须为canonical',422)
                if body.relation_kind=='duplicate_views' and any(role not in ('canonical','duplicate_view','supporting') for role in roles.values()):
                    raise DomainError('INPUT_INVALID','重复视图成员只能标记canonical/supporting/duplicate_view',422)
                # Disjoint leaf dependencies prevent nested cycles and double counting through overlapping groups.
                units=[set(r['provenance_json']['leaf_material_ids']) for r in rows]
                if any(units[i]&units[j] for i in range(len(units)) for j in range(i)):
                    raise DomainError('INPUT_INVALID','成员包含重叠证据或循环归组',422)
                # A same-document/duplicate group must describe one subject.
                # An evidence set is different: a real project package naturally
                # contains the buyer, supplier, invoice recipient and signers.
                # Keep those values on each member, never invent one shared
                # subject; a conflicting group-level field stays empty and a
                # review question explains why.
                group_fields={};field_conflicts=[]
                for field,label in (('entity_name','主体'),('person_name','人员'),('product_model','产品')):
                    values=[r[field] for r in rows if r[field]]
                    names=set(values)
                    if len(names)>1:
                        if body.relation_kind!='evidence_set':
                            raise DomainError('INPUT_INVALID','成员主体/人员/产品冲突，需先核对字段',422)
                        group_fields[field]=None
                        field_conflicts.append(f'成员{label}字段不一致，证据集保留各成员原值，组级{label}不合并，需人工核对关系。')
                    elif body.relation_kind=='evidence_set' and len(values)==1:
                        # 证据集不是同一份文件：只有一个成员写了某个字段时，
                        # 不能把它提升为整组字段（例如仅一张发票写了产品型号，
                        # 或仅一张荣誉证书写了个人姓名）。保留成员原值，组级
                        # 字段留空并提示人工核对，避免把局部信息当成整组结论。
                        group_fields[field]=None
                        field_conflicts.append(f'组级{label}字段仅来自部分成员，证据集不将其提升为组字段，需人工核对关系。')
                    else:
                        group_fields[field]=values[0] if values else None
                chosen=next((r for r in rows if r['id']==body.canonical_member_id),None)
                evidence_rows=[chosen] if chosen else rows
                pins={fid:pin for r in rows for fid,pin in r['provenance_json']['pins'].items()}
                group_id=new_id('MAT')
                item={'title':body.title,'material_type':body.material_type,'labels':list(dict.fromkeys([body.material_type]+[t for r in rows for t in r['labels_json']])),
                    'file_ids':list(dict.fromkeys(f for r in rows for f in r['file_ids_json'])),
                    'source_block_ids':list(dict.fromkeys(b for r in rows for b in r['source_block_ids_json'])),
                    'visual_asset_ids':list(dict.fromkeys(a for r in rows for a in r['visual_asset_ids_json'])),
                    'facts':[dict(deepcopy(f),fact_id=new_id('FCT')) for r in evidence_rows for f in r['facts_json']],
                    **group_fields,
                    'extraction_job_id':None,'supersedes_material_id':prior['id'] if prior else None,'extraction_state':'needs_review','artifact_state':'current',
                    'questions':list(dict.fromkeys([q for r in rows for q in r['questions_json']]+field_conflicts)),
                    'relation_kind':body.relation_kind,'canonical_member_id':body.canonical_member_id,
                    'group_members':[{'material_id':r['id'],'role':roles.get(r['id']) or ('canonical' if r['id']==body.canonical_member_id else 'duplicate_view' if chosen else 'supporting')} for r in rows],
                    'provenance':{'origin_kind':'manual_group','pins':pins,'actor':actor,'reason':body.reason,'created_at':now(),
                        'member_bindings':[{'material_id':r['id'],'content_hash':r['content_hash']} for r in rows],
                        'evidence_unit_ids':deepcopy(chosen['provenance_json']['evidence_unit_ids']) if chosen else [group_id],
                        'leaf_material_ids':sorted(set.union(*units)),
                        'counting_policy':'canonical_only' if chosen else 'members_require_business_deduplication',
                        'call':{'is_simulated':any(r['provenance_json'].get('call',{}).get('is_simulated',False) for r in rows)}}}
                retired=self._retire(conn,pid,[prior['id']]) if prior else []
                item['provenance']['invalidation']=self._invalidate(conn,p,ids+retired,'manual_group')
                return self._insert(conn,pid,item,group_id)
            return perform_once(c,pid,'material-group',key,{'body':body.model_dump(mode='json'),'actor':actor},create)

    def evidence_units(self,pid,material_ids):
        """Future S08 must use current real usable artifacts and non-overlapping leaves."""
        with self.db.transaction() as c:
            rows=[self._current(c,mid,pid) for mid in material_ids]
            leaves=set();units=[]
            for row in rows:
                provenance=row['provenance_json']
                if row['extraction_state']!='usable' or provenance.get('call',{}).get('is_simulated',True):
                    raise DomainError('INPUT_NOT_READY','未知/模拟/待复核材料不能作为正式可用证据')
                current=set(provenance['leaf_material_ids'])
                if leaves & current:raise DomainError('INPUT_INVALID','证据单位重叠，不能重复计数',422)
                leaves |= current;units.extend(provenance['evidence_unit_ids'])
            selected=set(material_ids)
            for relation in c.execute(select(materials).where(materials.c.project_id==pid,materials.c.relation_kind=='duplicate_views',materials.c.artifact_state=='current')).mappings():
                if self._valid(c,relation) and leaves & set(relation['provenance_json']['leaf_material_ids']) and relation['id'] not in selected:
                    raise DomainError('INPUT_NOT_READY','已有重复视图关系，须选择canonical关系产物，不能按截图计数')
            return list(dict.fromkeys(units))

from time import perf_counter
from dataclasses import dataclass
from typing import Protocol
from copy import deepcopy
import hashlib
import re
from pathlib import Path
from app.ai.contracts import parse_output, schema_validate, invalid, SCHEMA, response_schema
from app.ai.input import MultimodalMaterialInput, VisualAssetResolver
from app.ai import validators
from app.ai.model import MockModelAdapter, model_client, model_request
from app.services.common import DomainError, digest


class AIWorkflowPort(Protocol):
    def extract_requirements(self, blocks, context, scope): ...
    def extract_material_fields(self, multimodal_input: MultimodalMaterialInput): ...
    def evaluate_requirement(self, requirement, materials, rule_checks, coverage): ...


@dataclass(frozen=True)
class AIResult:
    payload: dict
    provider: str
    is_simulated: bool
    prompt_version: str
    schema_hash: str
    delivered_assets: tuple[tuple[str, str], ...]
    model_id: str
    model_version: str | None
    provider_run_id: str | None
    prompt_hash: str
    image_semantics_verified: bool = False
    diagnostics: tuple[dict, ...] = ()
    reference_protocol: str = "quote"
    reference_manifest_hash: str | None = None


class Workflow:
    def __init__(self, settings, evidence_context):
        self.settings, self.context = settings, evidence_context
        self._test_adapter = None

    @classmethod
    def for_testing(cls, settings, evidence_context, adapter):
        if settings.ai_provider != 'mock':
            raise ValueError('测试适配仅允许显式mock模式')
        instance = cls(settings, evidence_context)
        instance._test_adapter = adapter
        return instance

    def _invoke(self, operation, payload, schema, images=(), validate=None):
        """Call with fixed source/schema; at most two explicit format regenerations.

        Invalid JSON/schema/quotes/logic are NEVER normalized into accepted data.
        A real model may regenerate from the same inputs plus safe error paths.
        Each response is re-parsed and revalidated; no failed attempt publishes.
        Network failures are handled by transport policy, not this format loop.
        Diagnostics contain metadata and paths only, no private text or keys.
        """
        prompt = (Path(__file__).parent / 'prompts' / (operation + '.txt')).read_text()
        adapter = MockModelAdapter(self._test_adapter) if self.settings.ai_provider == 'mock' else model_client(self.settings)
        attempts = self.settings.ai_format_retries if self.settings.ai_provider == 'internal_model' else 0
        codec=None
        if operation in ('wf01','wf02') and self.settings.ai_provider=='internal_model' and getattr(self.settings,operation+'_reference_protocol')=='fragments_v1':
            from app.ai.fragments import FragmentReferences
            if operation=='wf01' and payload.get('phase')!='reconcile' and payload.get('context',{}).get('extraction_policy')=='semantic_v2_optional_context':
                from app.ai.fragments import CompactRequirementReferences
                codec=CompactRequirementReferences(self.context)
            else:codec=FragmentReferences(self.context)
            payload={**payload,**codec.payload()}
            prompt+='\n内部引用协议wf01.fragments.v1：source_refs只返回{\"fragment_key\":\"S...\"}，必须选择source_fragments中的实际键，不输出block_id/quote。每个条件完整关联其依据，跨窗口条件可选多个片段。完整原文用于理解，不能因窗口边界拆断逻辑、例外或遗漏条件。'
        if operation=='wf01' and payload.get('phase')=='reconcile' and self.settings.ai_provider=='internal_model' and self.settings.wf01_reconcile_protocol=='selection_v1':
            from app.ai.reconciliation import ReconciliationSelection
            codec=ReconciliationSelection(self.context,payload['candidates'])
            payload={**payload,**codec.payload()}
            prompt+='\n当前为wf01.reconcile-selection.v1，覆盖前面的输出格式：只返回groups，每组用member_keys选择输入candidate_key，operator为all或any，questions保留疑问。每个候选恰好出现一次；不返回candidates/conditions/source_refs，不重写条件或属性。不宜合并就分组各保留单一成员。合并时保留原候选逻辑子树，关系不清不要猜。'
        if codec and operation=='wf02':prompt+='\nWF02同样采用上述片段键协议：source_refs只选源片段键；视觉来源仍使用visual_refs/observation_key，不将视觉观察伪造为原文。ocr_block_ids保持真实OCR块ID，不使用片段键。'
        if operation=='wf01' and payload.get('context',{}).get('extraction_policy')=='semantic_v2_optional_context':
            prompt+='\ncategory只允许eligibility/disqualification/scoring/submission/delivery/unknown；commercial和supplier属于requirement_domain，不能放入category。处理方式另填handling_type。短键协议中processed_block_ids/unresolved_block_ids只能选blocks内的B键，source_refs只能选F片段键；每块恰有一个去向，所有原文完整保留。\n草稿上下文中的null表示未配置。只提取原文，不推测投标主体/拟派负责人，不把招标联系人作为投标负责人；截止时间只能保留原文日期条件与引用作为待确认内容，不从当前系统日期推断。输入保持完整页面/段落顺序，重复OCR原文仍逐块对账，不能因看似重复而把未读块标processed。'
        feedback=None; diagnostics=[]
        for attempt in range(attempts+1):
            body={**deepcopy(payload),'output_schema':codec.schema(schema) if codec else response_schema(schema)}
            if feedback:body['format_feedback']=feedback
            request=model_request(self.settings,operation,prompt,body,images)
            attempt_start=perf_counter()
            response=adapter.complete(request)
            network_seconds=round(perf_counter()-attempt_start,3)
            data=None
            try:
                data=parse_output(schema,response.text,codec.schema(schema) if codec else None)
                if codec:data=schema_validate(schema,codec.decode(data))
                if validate:data=validate(data)
            except DomainError as error:
                diagnostics.append({'attempt':attempt+1,'provider_run_id':response.provider_run_id,
                    'model_id':response.model_id,'network_seconds':network_seconds,'error_code':error.code,'message':error.message,**error.details})
                if error.code!='AI_OUTPUT_INVALID' or attempt==attempts:
                    raise DomainError(error.code,error.message,error.status,{'attempts':diagnostics}) from None
                repair={}
                # Give the model the exact already-allowed text at the rejected ref,
                # not a corrected answer. Only the model regenerates; all strict
                # quote/logic/schema validators still run on its new full response.
                try:
                    rejected=data
                    for part in error.details.get('path',[]):rejected=rejected[part]
                    block=self.context.blocks.get(rejected.get('block_id')) if isinstance(rejected,dict) else None
                    if block:
                        fragments=[x.strip() for x in re.split(r'\n|\\n',block['text']) if x.strip()]
                        repair={'reference_repair':{'block_id':block['block_id'],'original_text':block['text'],
                            'exact_quote_fragments':fragments,
                            'instruction':'quote必须逐字连续，不能拼接行或修正转义。可分开引用多条实际片段，但不能丢失原条件/例外。'}}
                except (TypeError,KeyError,IndexError):pass
                # Report all bad quotes in the rejected response, not just the
                # first validator failure. Otherwise a repair may fix one quote
                # while leaving another, wasting the bounded regeneration budget.
                # This supplies original input only; it never edits model output.
                repairs=[]
                def inspect_refs(value,path=()):
                    if isinstance(value,dict):
                        if isinstance(value.get('block_id'),str) and isinstance(value.get('quote'),str):
                            block=self.context.blocks.get(value['block_id'])
                            if block and value['quote'] not in block['text'] and len(repairs)<12:
                                repairs.append({'path':list(path),'block_id':block['block_id'],
                                    'original_text':block['text'],
                                    'exact_quote_fragments':[x.strip() for x in re.split(r'\n|\\n',block['text']) if x.strip()]})
                        for key,child in value.items():inspect_refs(child,(*path,key))
                    elif isinstance(value,list):
                        for index,child in enumerate(value):inspect_refs(child,(*path,index))
                inspect_refs(data)
                if repairs:repair['reference_repairs']=repairs
                feedback={'message':error.message,**error.details,**repair,
                    **({'previous_response':response.text} if len(response.text)<=50000 else {}),
                    'instruction':'重新生成完整JSON，保持来源和语义；逻辑叶子只能是字符串，每个条件键恰好一次；不得编造或删减引用以规避校验'}
                continue
            diagnostics.append({'attempt':attempt+1,'provider_run_id':response.provider_run_id,'model_id':response.model_id,'network_seconds':network_seconds,'elapsed_seconds':round(perf_counter()-attempt_start,3),'validated':True})
            self._last_request,self._last_response,self._diagnostics=request,response,diagnostics
            return data

    def _result(self, payload, images=()):
        self.context.assert_current()
        response = self._last_response
        return AIResult(deepcopy(payload), self.settings.ai_provider, self.settings.ai_provider == 'mock', 's05.1', digest(SCHEMA), tuple((i.asset_id, i.sha256) for i in images),
                        response.model_id, response.model_version, response.provider_run_id,
                        hashlib.sha256(self._last_request.prompt.encode()).hexdigest(), diagnostics=tuple(self._diagnostics),
                        reference_protocol=self._last_request.payload.get('reference_protocol','quote'),
                        reference_manifest_hash=digest(self._last_request.payload['source_fragments']) if 'source_fragments' in self._last_request.payload else None)

    def extract_requirements(self, blocks, context, scope):
        if {b['block_id']: b for b in blocks} != self.context.blocks or len(blocks) != len(self.context.blocks):
            invalid('要求输入不是允许来源完整集合')
        self.context.assert_current()
        data = self._invoke('wf01', {'blocks': blocks, 'context': context, 'scope': scope}, 'AIRequirementsResponse', validate=lambda d:validators.requirements(d,self.context))
        return self._result(data)

    def extract_material_fields(self, multimodal_input):
        request = multimodal_input
        request.validate(self.context)
        if self.settings.ai_provider != 'mock':
            # Check settings and the image capability before reading private bytes.
            from app.ai.capabilities import require_images
            # Validate required secrets/protocol first, without loading private bytes.
            if not getattr(self.settings.model_api_key,'get_secret_value',lambda:None)() or not self.settings.model_base_url or not (self.settings.wf02_model_id or self.settings.model_name):
                raise DomainError('AI_NOT_CONFIGURED','真实图像模型配置不完整，未回退mock',503)
            require_images(self.settings,self.settings.wf02_model_id or self.settings.model_name)
        resolver = VisualAssetResolver(self.context)
        if len(request.visual_assets) > 100:
            raise DomainError('AI_INPUT_LIMIT', '本地图像安全批次超过100张，未截断', 422)
        images, size = [], 0
        for asset in request.visual_assets:
            image = resolver.resolve(asset)
            size += len(image.content)
            if size > 50 * 1024 * 1024:
                raise DomainError('AI_INPUT_LIMIT', '本地图像安全批次超过50MB，未截断', 422)
            images.append(image)
        images = tuple(images)
        payload=request.payload()
        payload['asset_block_allowlist']={aid:[bid for bid,b in self.context.blocks.items() if b['file_id']==a['file_id'] and b['parse_job_id']==a['parse_job_id'] and b['page_index']==a['page_index']] for aid,a in self.context.assets.items()}
        payload['asset_ocr_allowlist']={aid:[bid for bid,b in self.context.blocks.items() if b['method']=='ocr' and b['file_id']==a['file_id'] and b['parse_job_id']==a['parse_job_id'] and b['page_index']==a['page_index']] for aid,a in self.context.assets.items()}
        validate=lambda d:validators.materials(d,self.context,request,[i.asset_id for i in images])
        data = self._invoke('wf02', payload, 'AIMaterialsResponse', images, validate=validate)
        chosen=(self._last_request,self._last_response);diagnostics=list(self._diagnostics)
        # A valid partial output is NOT an error. One optional whole-file review
        # lets the model reconsider unclassified context with the same images,
        # original blocks and strict codec/validators. The server never assigns
        # a block or deletes an unresolved page itself. If review fails or does
        # not improve coverage, retain the validated partial output and its run.
        for review in range(self.settings.material_coverage_retries):
            if not data['unclassified_block_ids']:break
            feedback={'unclassified_block_ids':data['unclassified_block_ids'],
                'previous_valid_partial':data,
                'instruction':'重新审阅完整原图和全部文字，区分该材料的页眉/声明/页码/重复上下文与真正不能归属的内容。只有确属候选上下文才由你列入source_block_ids；真实无法归属仍保留unclassified并在questions说明。不能为了完整率强塞或删掉字段/冲突。重新返回完整响应，遵守片段协议。'}
            try:
                revised=self._invoke('wf02',{**payload,'coverage_feedback':feedback},'AIMaterialsResponse',images,validate=validate)
                diagnostics.extend({**d,'coverage_review':review+1} for d in self._diagnostics)
                if (len(revised['unclassified_block_ids'])<len(data['unclassified_block_ids']) and
                    set(revised['unresolved_asset_ids'])<=set(data['unresolved_asset_ids']) and
                    len(revised['material_candidates'])>=len(data['material_candidates'])):
                    data=revised;chosen=(self._last_request,self._last_response)
            except DomainError as error:
                if error.code!='AI_OUTPUT_INVALID':raise
                diagnostics.extend({**d,'coverage_review':review+1} for d in error.details.get('attempts',[]))
        self._last_request,self._last_response=chosen;self._diagnostics=diagnostics
        return self._result(data, images)

    def reconcile_requirements(self, candidates, context, scope):
        """S06 bounded cross-chapter reconciliation; no new official IDs."""
        self.context.assert_current()
        def validate(data):
            # Run the existing semantic-preservation guard INSIDE regeneration,
            # not only after it. No invalid merge may publish; the model can
            # return original independent candidates when merging is unsafe.
            from app.services.requirement_pipeline import validate_reconciliation
            validators.requirements(data,self.context)
            validate_reconciliation(candidates,data['candidates'])
            return data
        data = self._invoke('wf01', {'phase':'reconcile', 'candidates':candidates,
            'blocks':list(self.context.blocks.values()), 'context':context, 'scope':scope}, 'AIRequirementsResponse', validate=validate)
        return self._result(data)

    def evaluate_requirement(self, requirement, materials, rule_checks, coverage):
        requirement = schema_validate('Requirement', requirement)
        materials = [schema_validate('Material', material) for material in materials]
        validators.check_inputs(self.context, requirement, materials)
        payload = {'requirement': requirement, 'materials': materials, 'rule_checks': rule_checks, 'coverage': coverage}
        data = self._invoke('wf03', payload, 'AICheckResponse', validate=lambda d:validators.check(d,self.context,requirement,materials,rule_checks,coverage))
        return self._result(data)

from dataclasses import dataclass
from typing import Protocol
from copy import deepcopy
import hashlib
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

    def _invoke(self, operation, payload, schema, images=()):
        # Business operation -> model communication request -> strict parsing.
        prompt = (Path(__file__).parent / 'prompts' / (operation + '.txt')).read_text()
        request = model_request(self.settings, operation, prompt, {**deepcopy(payload), 'output_schema':response_schema(schema)}, images)
        adapter = MockModelAdapter(self._test_adapter) if self.settings.ai_provider == 'mock' else model_client(self.settings)
        response = adapter.complete(request)
        data = parse_output(schema, response.text)
        self._last_request, self._last_response = request, response
        return data

    def _result(self, payload, images=()):
        self.context.assert_current()
        response = self._last_response
        return AIResult(deepcopy(payload), self.settings.ai_provider, self.settings.ai_provider == 'mock', 's05.1', digest(SCHEMA), tuple((i.asset_id, i.sha256) for i in images),
                        response.model_id, response.model_version, response.provider_run_id,
                        hashlib.sha256(self._last_request.prompt.encode()).hexdigest())

    def extract_requirements(self, blocks, context, scope):
        if {b['block_id']: b for b in blocks} != self.context.blocks or len(blocks) != len(self.context.blocks):
            invalid('要求输入不是允许来源完整集合')
        self.context.assert_current()
        data = self._invoke('wf01', {'blocks': blocks, 'context': context, 'scope': scope}, 'AIRequirementsResponse')
        return self._result(validators.requirements(data, self.context))

    def extract_material_fields(self, multimodal_input):
        request = multimodal_input
        request.validate(self.context)
        if self.settings.ai_provider != 'mock':
            # Check settings and the image capability before reading private bytes.
            self._invoke('wf02', request.payload(), 'AIMaterialsResponse')
        resolver = VisualAssetResolver(self.context)
        if len(request.visual_assets) > 100:
            raise DomainError('AI_INPUT_LIMIT', '本地mock图像批次超过100张，未截断', 422)
        images, size = [], 0
        for asset in request.visual_assets:
            image = resolver.resolve(asset)
            size += len(image.content)
            if size > 50 * 1024 * 1024:
                raise DomainError('AI_INPUT_LIMIT', '本地mock图像批次超过50MB，未截断', 422)
            images.append(image)
        images = tuple(images)
        data = self._invoke('wf02', request.payload(), 'AIMaterialsResponse', images)
        return self._result(validators.materials(data, self.context, request, [i.asset_id for i in images]), images)

    def reconcile_requirements(self, candidates, context, scope):
        """S06 bounded cross-chapter reconciliation; no new official IDs."""
        self.context.assert_current()
        data = self._invoke('wf01', {'phase':'reconcile', 'candidates':candidates,
            'blocks':list(self.context.blocks.values()), 'context':context, 'scope':scope}, 'AIRequirementsResponse')
        return self._result(validators.requirements(data, self.context))

    def evaluate_requirement(self, requirement, materials, rule_checks, coverage):
        requirement = schema_validate('Requirement', requirement)
        materials = [schema_validate('Material', material) for material in materials]
        validators.check_inputs(self.context, requirement, materials)
        payload = {'requirement': requirement, 'materials': materials, 'rule_checks': rule_checks, 'coverage': coverage}
        data = self._invoke('wf03', payload, 'AICheckResponse')
        return self._result(validators.check(data, self.context, requirement, materials, rule_checks, coverage))

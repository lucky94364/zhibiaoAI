"""Model communication boundary; business operations are orchestrated in port.py.

Official Chat Completions protocol selected by user, with a private base URL.
Real private connectivity and image capabilities still require S12 probes.
"""
from dataclasses import dataclass
from typing import Protocol
import json
import base64
from urllib.parse import urlsplit
import httpx
from app.ai.input import ResolvedImage
from app.services.common import DomainError
from app.ai.capabilities import require_images


@dataclass(frozen=True)
class ModelCapabilities:
    text_verified: bool = False
    image_verified: bool = False
    structured_output_verified: bool = False


@dataclass(frozen=True)
class ModelRequest:
    operation: str
    prompt: str
    payload: dict
    images: tuple[ResolvedImage, ...]
    model_id: str
    protocol: str
    timeout_seconds: int
    max_retries: int


@dataclass(frozen=True)
class ModelResponse:
    text: str
    model_id: str
    model_version: str | None = None
    provider_run_id: str | None = None


class ModelClient(Protocol):
    capabilities: ModelCapabilities
    def complete(self, request: ModelRequest) -> ModelResponse: ...


class UnconfiguredModelAdapter:
    capabilities = ModelCapabilities()

    def complete(self, request):
        raise DomainError('AI_NOT_CONFIGURED', '模型地址、密钥、ID或协议未配置；旧平台工作流路线已停用，未回退mock', 503)


class ChatCompletionsAdapter:
    """Official DeepSeek/Qwen Chat API; no SDK protocol or model-name guessing.

No redirects or environment proxies; never log credentials/input/response body.
Retry only connection failures and transient HTTP statuses (at most 4 attempts).
Read timeouts are not replayed, as the server may already have billed the call.
"""
    capabilities = ModelCapabilities()

    def __init__(self, settings, transport=None, *, allow_image_probe=False):
        self.settings, self.transport = settings, transport
        self.allow_image_probe = allow_image_probe

    def complete(self, request):
        settings = self.settings
        url = urlsplit(settings.model_base_url)
        if (request.protocol != 'openai_chat' or not request.model_id or not settings.model_api_key.get_secret_value()
                or url.scheme not in ('https', 'http') or not url.hostname or url.username or url.password or url.query or url.fragment):
            return UnconfiguredModelAdapter().complete(request)
        # A name is not evidence. Only this exact deployment probe may open image
        # transport; explicit probe/OCR clients remain isolated from WF02 semantics.
        if request.operation=='wf02' and not request.images:
            raise DomainError('AI_IMAGE_INPUT_UNAVAILABLE','WF02必须交付实际图像，未退为纯文本',503)
        if (request.images or request.operation=='wf02') and not self.allow_image_probe:
            require_images(settings,request.model_id)
        content = json.dumps(request.payload, ensure_ascii=False)
        if request.images:
            content = [{'type':'image_url', 'image_url':{'url':f'data:{image.mime_type};base64,' + base64.b64encode(image.content).decode('ascii')}} for image in request.images] + [{'type':'text','text':content}]
        body = {'model':request.model_id, 'stream':False,
                'max_tokens':settings.model_max_tokens, 'top_p':0.95, 'temperature':1,
                'messages':[{'role':'system','content':request.prompt},
                            {'role':'user','content':content}]}
        if settings.model_json_mode:
            body['response_format'] = {'type':'json_object'}
        if settings.model_enable_thinking is not None:
            body['chat_template_kwargs'] = {'enable_thinking':settings.model_enable_thinking}
            if settings.model_reasoning_effort:
                body['chat_template_kwargs']['reasoning_effort'] = settings.model_reasoning_effort
        headers = {'Authorization':'Bearer ' + settings.model_api_key.get_secret_value()}
        endpoint = settings.model_base_url.rstrip('/') + '/chat/completions'
        with httpx.Client(transport=self.transport, timeout=request.timeout_seconds, trust_env=False, follow_redirects=False) as client:
            for attempt in range(request.max_retries + 1):
                try:
                    with client.stream('POST', endpoint, headers=headers, json=body) as response:
                        if response.status_code in (429, 502, 503, 504) and attempt < request.max_retries:
                            continue
                        if response.status_code != 200:
                            raise DomainError('AI_UPSTREAM_FAILED', '模型服务返回错误，未采用模拟结果', 503, {'http_status':response.status_code})
                        raw = bytearray()
                        for chunk in response.iter_bytes(chunk_size=65536):
                            raw.extend(chunk)
                            if len(raw) > 2_100_000:
                                raise DomainError('AI_OUTPUT_INVALID', '模型响应超出大小限制', 422)
                    envelope = json.loads(raw)
                    choice = envelope['choices'][0]
                    text = choice['message']['content']
                    if choice['finish_reason'] != 'stop':
                        raise DomainError('AI_OUTPUT_INVALID','模型未完整结束，拒绝截断结果',422,{'finish_reason':choice['finish_reason'] if choice['finish_reason'] in ('length','content_filter','tool_calls') else 'other'})
                    if not isinstance(text,str) or not text.strip():raise ValueError('empty response')
                    # Values below come from the API envelope, not model JSON.
                    run_id = envelope.get('id')
                    version = envelope.get('model')
                    if not isinstance(run_id, str) or not isinstance(version, str):
                        raise ValueError('missing metadata')
                    return ModelResponse(text, request.model_id, version, run_id)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if attempt < request.max_retries:
                        continue
                    raise DomainError('AI_UPSTREAM_FAILED', '模型服务连接失败，重试已达上限', 503) from None
                except httpx.HTTPError:
                    raise DomainError('AI_UPSTREAM_FAILED', '模型请求失败或超时，未回退mock', 503) from None
                except (ValueError, KeyError, IndexError, TypeError, RecursionError):
                    raise DomainError('AI_OUTPUT_INVALID', '模型响应结构无效或未完整结束', 422) from None


def model_client(settings):
    return ChatCompletionsAdapter(settings) if settings.ai_provider == 'internal_model' else UnconfiguredModelAdapter()


class MockModelAdapter:
    capabilities = ModelCapabilities()  # mock never certifies real capabilities

    def __init__(self, fixture=None):
        from app.ai.mock import MockWorkflowAdapter
        self.adapter = fixture or MockWorkflowAdapter()

    def complete(self, request):
        return ModelResponse(self.adapter.invoke(request.operation, request.prompt, request.payload, request.images), 'mock-deterministic-s05.1')


def model_request(settings, operation, prompt, payload, images=()):
    model_id = getattr(settings, operation + '_model_id') or settings.model_name
    return ModelRequest(operation, prompt, payload, tuple(images), model_id,
                        settings.model_protocol, settings.ai_timeout_seconds, settings.ai_max_retries)

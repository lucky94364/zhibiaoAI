"""Local evidence gate for a specific deployed image endpoint.

A configured model name/flag is not proof. Only an explicit REAL probe artifact
bound to endpoint+protocol+ID, ordered distinct images, random codes and a blank
control can permit WF02 image transport. This does not certify business accuracy,
OCR fidelity, authenticity, or human confirmation of individual observations.
"""
import json
import re
from pathlib import Path
from app.services.common import digest, DomainError


def image_evidence(settings,model_id):
    if settings.ai_provider!='internal_model' or not getattr(settings.model_api_key,'get_secret_value',lambda:None)():return None
    if not model_id or not settings.model_base_url or settings.model_protocol!='openai_chat':return None
    path=settings.model_capability_file
    if not path:return None
    try:
        path=Path(path)
        if path.stat().st_size>32768:return None
        data=json.loads(path.read_text())
        if not isinstance(data,dict):return None
        expected=digest({'base_url':settings.model_base_url.rstrip('/'),'protocol':settings.model_protocol,'model_id':model_id})
        if (data.get('version')!=1 or data.get('is_simulated') is not False or data.get('binding')!=expected or data.get('model_id')!=model_id or
            not all(data.get(key) is True for key in ('image_delivery_verified','ordered_multi_image_verified','blank_control_verified')) or
            not isinstance(data.get('provider_run_id'),str) or not data['provider_run_id'] or
            len(data.get('image_sha256',[]))<3 or not all(isinstance(x,str) and re.fullmatch('[0-9a-f]{64}',x) for x in data['image_sha256'])):
            return None
        return data
    except (OSError,ValueError,TypeError,KeyError):return None


def require_images(settings,model_id):
    """Fail before loading private image bytes when the deployment lacks evidence."""
    if not image_evidence(settings,model_id):
        raise DomainError('AI_IMAGE_INPUT_UNAVAILABLE','所选部署无有效图像探针证据；未退为纯文本',503)

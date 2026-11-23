"""OCR dispatch independent of LLM communication and visual understanding.

MinerU2.5-Pro is a user-supplied candidate name, not a verified private API/model
ID. The user's concrete group example selects image Chat Completions instead
of public async file API; real OCR/page-coordinate acceptance remains S12.
"""
from typing import Protocol
from pathlib import Path
from app.ocr import tesseract
from app.services.common import DomainError


class OCRProvider(Protocol):
    def probe(self, settings) -> str | None: ...
    def recognize(self, path: Path, settings) -> list[dict]: ...


def probe(settings):
    return tesseract.probe(settings) if settings.ocr_provider == 'tesseract' else None


def recognize(path, settings):
    if settings.ocr_provider == 'tesseract':
        return tesseract.recognize(path, settings)
    raise DomainError('OCR_UNAVAILABLE', '所选OCR未验收；集团MinerU图像chat客户端已准备，文字准确性与坐标映射待验证，未回退其他provider', 503)


def orientation(path, settings):
    return tesseract.orientation(path, settings) if settings.ocr_provider == 'tesseract' else None

"""DOCX layout conversion seam.

Page numbers are meaningful only for a rendered PDF.  The rest of the parser
therefore depends on this small interface rather than on LibreOffice directly.
A deployment can replace :class:`LibreOfficeConverter` with another renderer,
or use a companion PDF supplied by the uploader, without changing extraction,
storage or citation code.

Contract:
* input is an immutable original path plus a temporary workspace;
* output is a PDF path and a stable description of how it was produced;
* failures raise ``ConversionError`` and never invent page numbers.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import Protocol

from app.parsers import word


class ConversionError(RuntimeError):
    """A layout PDF could not be produced or the supplied PDF is invalid."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ConversionResult:
    path: Path
    converter: str
    version: str
    origin: str
    source_sha256: str | None = None


class LayoutConverter(Protocol):
    name: str

    def convert(self, source: Path, suffix: str, directory: Path, settings) -> ConversionResult:
        ...


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ProvidedPdfConverter:
    """Use an uploaded frozen PDF as the page/layout truth.

    The uploader is responsible for rendering the Word file with the fonts and
    layout they want to compare.  We still validate the PDF signature and make a
    private copy inside the parse workspace so later uploads cannot move it.
    """

    name = "provided_pdf"

    def __init__(self, path: Path):
        self.path = Path(path)

    def convert(self, source: Path, suffix: str, directory: Path, settings) -> ConversionResult:
        if not self.path.is_file():
            raise ConversionError("PROVIDED_PDF_MISSING")
        with self.path.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ConversionError("PROVIDED_PDF_INVALID")
        target = Path(directory) / "frozen.pdf"
        target.write_bytes(self.path.read_bytes())
        return ConversionResult(target, self.name, "uploaded", "provided_pdf", _sha256(target))


class LibreOfficeConverter:
    """Default renderer; kept behind the same interface for future replacement."""

    name = "libreoffice"

    def __init__(self, info: dict):
        self.info = info

    def convert(self, source: Path, suffix: str, directory: Path, settings) -> ConversionResult:
        try:
            path, version = word.convert(source, suffix, directory, settings)
        except RuntimeError as error:
            code = str(error) or "CONVERSION_FAILED"
            raise ConversionError(code if code == "CONVERTER_UNAVAILABLE" else "CONVERSION_FAILED") from error
        except Exception as error:  # Keep the caller's failure classification small.
            raise ConversionError("CONVERSION_FAILED") from error
        return ConversionResult(path, self.name, version, "docx_conversion", _sha256(path))


class UnavailableConverter:
    """Explicit failure instead of a silent page-less fallback in AI evidence."""

    name = "unavailable"

    def convert(self, source: Path, suffix: str, directory: Path, settings) -> ConversionResult:
        raise ConversionError("CONVERTER_UNAVAILABLE")


def resolve_converter(settings, provided_pdf: Path | None = None) -> LayoutConverter:
    """Resolve the configured converter; a supplied PDF always takes precedence."""
    choice = getattr(settings, "layout_converter", "auto")
    if provided_pdf is not None:
        return ProvidedPdfConverter(provided_pdf)
    if choice == "none":
        return UnavailableConverter()
    if choice in ("auto", "libreoffice"):
        info = word.converter(settings)
        if info:
            return LibreOfficeConverter(info)
    return UnavailableConverter()


def converter_description(settings, provided_pdf: Path | None = None) -> dict:
    """Small, JSON-safe fingerprint included in the parse output/cache key."""
    if provided_pdf is not None:
        return {"name": "provided_pdf", "version": "uploaded", "available": True}
    choice = getattr(settings, "layout_converter", "auto")
    if choice == "none":
        return {"name": "none", "version": "", "available": False}
    if choice == "provided_pdf":
        # No companion PDF was supplied for this request; do not advertise a
        # converter that will not be used in the cache key.
        return {"name": "provided_pdf", "version": "missing", "available": False}
    info = word.converter(settings)
    return {
        "name": "libreoffice" if info else "unavailable",
        "version": info["version"] if info else "",
        "available": bool(info),
    }

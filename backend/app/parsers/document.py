"""S04 document parsing with page-bound Markdown evidence.

The citation truth is the frozen PDF page order (1..N).  Word footer labels and
Word's own saved page count are display-only.  A Word file can carry a companion
PDF (preferred when the deployment has no LibreOffice); otherwise the replaceable
converter in ``parsers.converters`` renders one.

Failure policy (user decision B): if no layout PDF can be obtained, the native
Word text is retained for viewing, but every such block has ``page_index=None``
and ``quality.role=fallback_view_only``.  It must never enter tender AI evidence.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from importlib.metadata import version as package_version
from pathlib import Path
from tempfile import TemporaryDirectory

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from app.ocr.provider import orientation, probe, recognize
from app.parsers.converters import ConversionError, converter_description, resolve_converter
from app.parsers.page_markdown import PageExtraction, extract_page, page_artifact, render_page_blocks
from app.parsers.word import font_fingerprint, native_docx
from app.services.common import digest, new_id

IMPLEMENTATION = 's04.2'
EXTRACTOR = f'docx_page_markdown/{IMPLEMENTATION}'


def put(storage, content, identity):
    staged, sha = storage.stage(io.BytesIO(content), max(len(content), 1))
    key = 'objects/' + digest({'identity': identity, 'sha256': sha})
    try:
        storage.publish(staged, key, sha)
    finally:
        staged.unlink(missing_ok=True)
    return key, sha


def _sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _version_map() -> dict:
    return {name: package_version(name) for name in ['pdfplumber', 'pypdfium2', 'Pillow', 'python-docx']}


def _native_chars(blocks: list[tuple[str, dict]]) -> set[str]:
    return set(re.findall(r'[\u4e00-\u9fff]', ''.join(text for text, _ in blocks)))


def _combined_markdown(title: str, pages: list[dict], source_name: str, converter: dict) -> str:
    """Combined human artifact; page comments are stable anchors for exports."""
    lines = [
        f'# {title}',
        '',
        f'> 来源文件：{source_name}',
        f'> 页码：冻结 PDF 物理页 1..{len(pages)}；页脚原印页码只作对照。',
        f'> 解析器：{EXTRACTOR}；版面转换：{converter.get("name", "unknown")} {converter.get("version", "")}'.rstrip(),
        '',
    ]
    for page in pages:
        lines += [
            f'## 第 {page["page"]} 页',
            f'<!-- page: {page["page"]} -->',
        ]
        if page.get('printed_label'):
            lines += [f'> 页脚原印：{page["printed_label"]}']
        lines += ['', render_page_blocks(page['blocks'], offset=1, notes=True).rstrip(), '']
    return '\n'.join(lines).rstrip() + '\n'


def _fallback_word_blocks(output: dict, native_blocks: list[tuple[str, dict]], row, job, artifact: str) -> None:
    """Decision B: keep text for viewing, explicitly exclude it from AI evidence."""
    for text, anchor in native_blocks:
        output['blocks'].append({
            'id': new_id('BLK'), 'project_id': row['project_id'], 'file_id': row['id'],
            'parse_job_id': job['id'], 'page_index': None, 'printed_page_label': None,
            'section': None, 'text': text, 'bbox_json': None, 'method': 'native_text',
            'quality_json': {'extractor': EXTRACTOR, 'role': 'fallback_view_only', 'page_bound': False},
            'page_image_key': None, 'document_artifact_id': artifact,
            'native_anchor_json': anchor, 'visual_asset_id': None,
        })


def parse_document(row, job, storage, settings, progress):
    """Parse one file; return the immutable output manifest.

    Called by the serial parse worker.  Side effects are object-storage writes
    and the returned output (the service inserts blocks and stores the manifest).
    A partial result is never presented as a page-bound success.
    """
    source = storage.download(row['storage_key'], row['sha256'])
    artifact = new_id('ART')
    output = {
        'document_artifact_id': artifact, 'file_id': row['id'], 'parse_job_id': job['id'],
        'visual_assets': [], 'page_manifest': [], 'asset_objects': {}, 'blocks': [],
        'issues': [], 'page_count': None, 'implementation': IMPLEMENTATION,
        'layout_pdf': None, 'markdown': None, 'page_markdown': [],
    }
    versions = _version_map()
    output['versions'] = versions
    models = {}
    for language in settings.ocr_languages.split('+'):
        model = settings.tessdata_dir / (language + '.traineddata')
        if model.is_file():
            with model.open('rb') as stream:
                models[language] = hashlib.file_digest(stream, 'sha256').hexdigest()
    provided_pdf = None
    if row.get('layout_storage_key'):
        provided_pdf = storage.download(row['layout_storage_key'], row['layout_sha256'])
    converter_info = converter_description(settings, provided_pdf)
    output['converter'] = converter_info
    output['cache_key'] = digest({
        'sha256': row['sha256'], 'layout_sha256': row.get('layout_sha256'),
        'implementation': IMPLEMENTATION, 'versions': versions, 'ocr_version': probe(settings),
        'models': models, 'converter': converter_info, 'fonts': font_fingerprint(settings),
        'config': settings.model_dump(mode='json', include={
            'ocr_provider', 'ocr_languages', 'render_scale', 'parse_timeout_seconds',
            'layout_converter',
        }),
    })

    with TemporaryDirectory(prefix='parse-', dir=settings.storage_dir) as temp:
        suffix = original_suffix = Path(row['original_name']).suffix.lower()
        document = pdf = None
        pdf_path: Path | None = None
        native_blocks: list[tuple[str, dict]] = []
        try:
            if suffix in ('.doc', '.docx'):
                if suffix == '.docx':
                    # Keep native text only for diagnostics/fallback, not as the
                    # primary page-bound evidence.  The frozen PDF is the truth.
                    native_blocks = native_docx(source)
                try:
                    converter = resolve_converter(settings, provided_pdf)
                    converted = converter.convert(source, suffix, Path(temp), settings)
                    pdf_path = converted.path
                    output['converter_version'] = converted.version
                    output['converter_origin'] = converted.origin
                    output['converter_name'] = converted.converter
                    if converted.origin == 'provided_pdf':
                        output['layout_pdf'] = {
                            'key': row['layout_storage_key'], 'sha256': row['layout_sha256'],
                            'name': row.get('layout_original_name'), 'origin': 'provided_pdf',
                            'converter': 'provided_pdf', 'version': 'uploaded',
                        }
                    else:
                        key, sha = put(storage, pdf_path.read_bytes(), artifact + ':layout-pdf')
                        output['layout_pdf'] = {
                            'key': key, 'sha256': sha, 'name': 'frozen.pdf',
                            'origin': converted.origin, 'converter': converted.converter,
                            'version': converted.version,
                        }
                    output['issues'].append('WORD_LAYOUT_REQUIRES_REVIEW: 冻结转换版需对照字体、字符与分页人工检查')
                    suffix = '.pdf'
                except ConversionError as error:
                    output['issues'].append(error.code)
                    output['issues'].append('PAGE_BOUND_PARSE_REQUIRED: 当前没有可信版面 PDF，原生文字仅供浏览，不进入招标提取')
                    _fallback_word_blocks(output, native_blocks, row, job, artifact)
                    output['parse_state'] = 'partial' if output['blocks'] else 'failed'
                    return output
            elif suffix == '.pdf':
                # A PDF is already the frozen layout truth; no copy is needed.
                pdf_path = source
                output['converter'] = {'name': 'original_pdf', 'version': '', 'available': True}
                output['converter_version'] = 'original_pdf'
                output['converter_origin'] = 'original_pdf'
                output['converter_name'] = 'original_pdf'
                output['layout_pdf'] = {
                    'key': row['storage_key'], 'sha256': row['sha256'],
                    'name': row['original_name'], 'origin': 'original_pdf',
                    'converter': 'original_pdf', 'version': 'original_pdf',
                }
            elif suffix in ('.png', '.jpg', '.jpeg'):
                pdf_path = None
            else:
                raise ValueError('FILE_UNSUPPORTED')

            if pdf_path is not None:
                document = pdfium.PdfDocument(str(pdf_path))
                pdf = pdfplumber.open(str(pdf_path))
                count = len(document)
            else:
                count = 1
            output['page_count'] = count
            docx_tables = []
            if original_suffix in ('.doc', '.docx'):
                # Only DOCX table text repair; the page order still comes from PDF.
                from app.parsers.page_markdown import load_docx_tables
                docx_tables = load_docx_tables(source)

            pages: list[dict] = []
            for index in range(count):
                page_no = index + 1
                manifest = {
                    'file_id': row['id'], 'parse_job_id': job['id'], 'page_index': page_no,
                    'asset_id': None, 'image_state': 'failed', 'ocr_state': 'not_configured',
                    'issues': [],
                }
                output['page_manifest'].append(manifest)
                progress({'planned': count, 'completed': index, 'page_index': page_no})
                extraction = PageExtraction(page_no, None, [], [], 0, 0)
                native_text = ''
                has_images = True
                if pdf:
                    try:
                        page = pdf.pages[index]
                        extraction = extract_page(page, page_no, docx_tables)
                        native_text = page.extract_text(layout=False) or ''
                        has_images = bool(page.images)
                        manifest['issues'].extend(extraction.warnings)
                        section = None
                        for block in extraction.blocks:
                            if block.kind == 'heading':
                                section = block.text
                            quality = {
                                'extractor': EXTRACTOR, 'role': 'primary_text',
                                'page_bound': True, 'block_kind': block.kind,
                            }
                            if block.kind == 'heading':
                                quality['heading_level'] = block.level
                            if block.kind == 'table':
                                quality['table_index'] = block.table_index
                                quality['continued_from_prev'] = block.continued
                            output['blocks'].append({
                                'id': new_id('BLK'), 'project_id': row['project_id'],
                                'file_id': row['id'], 'parse_job_id': job['id'],
                                'page_index': page_no,
                                'printed_page_label': extraction.printed_label,
                                'section': section, 'text': block.text,
                                'bbox_json': block.bbox, 'method': 'native_text',
                                'quality_json': quality, 'page_image_key': None,
                                'document_artifact_id': artifact,
                                'native_anchor_json': None, 'visual_asset_id': None,
                            })
                    except Exception as error:
                        manifest['issues'].append('NATIVE_EXTRACTION_FAILED:' + type(error).__name__)
                # Render the page image after text extraction; OCR is attached
                # later and is explicitly a supplement when primary text exists.
                try:
                    rotation = 0
                    transform = {'kind': 'frozen_pdf_render', 'scale': settings.render_scale,
                                 'coordinate_system': 'top_left_pixels', 'crop': None}
                    if document:
                        page = document[index]
                        bitmap = page.render(scale=settings.render_scale)
                        image = bitmap.to_pil().copy()
                        bitmap.close()
                        page.close()
                    else:
                        with Image.open(source) as original:
                            exif_orientation = original.getexif().get(274, 1)
                            original_size = original.size
                            image = ImageOps.exif_transpose(original).convert('RGB')
                        transform = {'kind': 'image', 'exif_orientation': exif_orientation,
                                     'original_size': list(original_size),
                                     'coordinate_system': 'top_left_pixels', 'crop': None}
                    image_path = Path(temp) / f'{page_no}.png'
                    image.save(image_path)
                    if probe(settings):
                        detected = orientation(image_path, settings)
                        if detected is not None:
                            rotation = detected
                            image = image.rotate(-rotation, expand=True)
                            image.save(image_path)
                        else:
                            manifest['issues'].append('ORIENTATION_UNCERTAIN')
                    transform['clockwise_rotation'] = rotation
                    key, sha = put(storage, image_path.read_bytes(), artifact + f':page:{page_no}')
                    asset = {
                        'asset_id': new_id('IMG'), 'file_id': row['id'], 'parse_job_id': job['id'],
                        'document_artifact_id': artifact, 'page_index': page_no, 'sha256': sha,
                        'width': image.width, 'height': image.height, 'rotation': rotation,
                        'source_transform': transform,
                    }
                    output['visual_assets'].append(asset)
                    output['asset_objects'][asset['asset_id']] = key
                    manifest.update(asset_id=asset['asset_id'], image_state='ready')
                    for block in output['blocks']:
                        if block['page_index'] == page_no:
                            block['page_image_key'] = key
                    if probe(settings):
                        try:
                            lines = recognize(image_path, settings)
                            manifest['ocr_state'] = 'succeeded' if lines else 'empty'
                            primary = any(b['page_index'] == page_no and b['quality_json'].get('role') == 'primary_text' for b in output['blocks'])
                            for line in lines:
                                output['blocks'].append({
                                    'id': new_id('BLK'), 'project_id': row['project_id'],
                                    'file_id': row['id'], 'parse_job_id': job['id'],
                                    'page_index': page_no,
                                    'printed_page_label': extraction.printed_label,
                                    'section': None, 'text': line['text'],
                                    'bbox_json': {'origin': 'top_left', 'unit': 'pixel',
                                                  'page_width': image.width, 'page_height': image.height,
                                                  'rotation': rotation, 'xyxy': line['box']},
                                    'method': 'ocr',
                                    'quality_json': {'engine': 'tesseract', 'confidence': line['confidence'],
                                                     'role': 'ocr_supplement' if primary else 'primary_ocr',
                                                     'page_bound': True},
                                    'page_image_key': key, 'document_artifact_id': artifact,
                                    'native_anchor_json': None, 'visual_asset_id': asset['asset_id'],
                                })
                        except Exception as error:
                            manifest['ocr_state'] = 'failed'
                            manifest['issues'].append('OCR_FAILED:' + type(error).__name__)
                    primary_text = any(b['page_index'] == page_no and b['quality_json'].get('role') == 'primary_text' for b in output['blocks'])
                    if not primary_text and manifest['ocr_state'] != 'succeeded' and (extraction.blocks or has_images):
                        # A truly blank page (no text layer, no images) is not a
                        # parse failure.  A page with pixels but no readable text
                        # remains a visible coverage gap.
                        manifest['issues'].append('TEXT_COVERAGE_UNRESOLVED')
                except Exception as error:
                    manifest['issues'].append('IMAGE_FAILED:' + type(error).__name__)

                if pdf_path is not None:
                    pages.append({
                        'page': page_no, 'printed_label': extraction.printed_label,
                        'blocks': extraction.blocks, 'warnings': extraction.warnings,
                        'chars': sum(len(block.text) for block in extraction.blocks),
                        'tables': extraction.table_count,
                    })

            if pdf_path is not None:
                # Page-level Markdown artifacts are stored even for empty pages
                # so every physical PDF page remains addressable.
                page_markdown = []
                for page in pages:
                    content = page_artifact(page['page'], page['printed_label'], page['blocks']).encode('utf-8')
                    key, sha = put(storage, content, artifact + f':markdown:{page["page"]}')
                    page_markdown.append({
                        'page_index': page['page'], 'printed_page_label': page['printed_label'],
                        'key': key, 'sha256': sha, 'chars': len(content.decode('utf-8')),
                        'tables': page['tables'],
                    })
                combined = _combined_markdown(Path(row['original_name']).stem, pages, row['original_name'], output['converter'])
                key, sha = put(storage, combined.encode('utf-8'), artifact + ':markdown')
                output['markdown'] = {'key': key, 'sha256': sha, 'chars': len(combined), 'pages': len(pages)}
                output['page_markdown'] = page_markdown

            unresolved = any(
                m['image_state'] != 'ready' or 'TEXT_COVERAGE_UNRESOLVED' in m['issues']
                or any('FAILED' in issue for issue in m['issues'])
                for m in output['page_manifest']
            )
            if native_blocks:
                native_chars = _native_chars(native_blocks)
                frozen_chars = set(re.findall(r'[\u4e00-\u9fff]', ''.join(
                    b['text'] for b in output['blocks']
                    if b['page_index'] is not None and b['method'] == 'native_text'
                )))
                if native_chars - frozen_chars:
                    output['issues'].append('WORD_GLYPH_MISMATCH: 原生中文与冻结PDF字符不一致，预览不可作为准确定位证明')
                    unresolved = True
            output['parse_state'] = 'partial' if unresolved else 'succeeded'
            if not count:
                output['parse_state'] = 'failed'
                output['issues'].append('NO_PAGES')
        except Exception as error:
            output['issues'].append('FILE_PARSE_FAILED:' + type(error).__name__)
            output['parse_state'] = 'failed'
        finally:
            if pdf:
                pdf.close()
            if document:
                document.close()
    return output

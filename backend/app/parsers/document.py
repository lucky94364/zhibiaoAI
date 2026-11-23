import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageOps
from app.ocr.tesseract import recognize, orientation, probe
from app.parsers.word import convert, native_docx, converter
from importlib.metadata import version as package_version
from app.services.common import digest, new_id

IMPLEMENTATION = 's04.1'


def put(storage, content, identity):
    staged, sha = storage.stage(io.BytesIO(content), max(len(content), 1))
    key = 'objects/' + digest({'identity': identity, 'sha256': sha})
    try:
        storage.publish(staged, key, sha)
    finally:
        staged.unlink(missing_ok=True)
    return key, sha


def parse_document(row, job, storage, settings, progress):
    source = storage.download(row['storage_key'], row['sha256'])
    artifact = new_id('ART')
    output = {'document_artifact_id': artifact, 'file_id': row['id'], 'parse_job_id': job['id'], 'visual_assets': [], 'page_manifest': [], 'asset_objects': {}, 'blocks': [], 'issues': [], 'page_count': None,
              'implementation': IMPLEMENTATION}
    versions = {name: package_version(name) for name in ['pdfplumber', 'pypdfium2', 'Pillow', 'python-docx']}
    models = {}
    for language in settings.ocr_languages.split('+'):
        model = settings.tessdata_dir / (language + '.traineddata')
        if model.is_file():
            with model.open('rb') as stream:
                models[language] = hashlib.file_digest(stream, 'sha256').hexdigest()
    output['versions'] = versions
    output['cache_key'] = digest({'sha256': row['sha256'], 'implementation': IMPLEMENTATION, 'versions': versions, 'ocr_version': probe(settings), 'models': models, 'converter': converter(settings), 'config': settings.model_dump(mode='json', include={'ocr_provider', 'ocr_languages', 'render_scale', 'parse_timeout_seconds'})})

    def block(text, page, method, box=None, quality=None, anchor=None, asset=None):
        output['blocks'].append({'id': new_id('BLK'), 'project_id': row['project_id'], 'file_id': row['id'], 'parse_job_id': job['id'], 'page_index': page, 'printed_page_label': None, 'section': None, 'text': text, 'bbox_json': box, 'method': method, 'quality_json': quality or {}, 'page_image_key': None, 'document_artifact_id': artifact, 'native_anchor_json': anchor, 'visual_asset_id': asset})
    with TemporaryDirectory(prefix='parse-', dir=settings.storage_dir) as temp:
        suffix = Path(row['original_name']).suffix.lower()
        document = None
        pdf = None
        try:
            if suffix in ('.doc', '.docx'):
                if suffix == '.docx':
                    for text, anchor in native_docx(source):
                        block(text, None, 'native_text', anchor=anchor)
                try:
                    source, version = convert(source, suffix, temp, settings)
                    output['converter_version'] = version
                    output['frozen_pdf_key'], output['frozen_pdf_sha256'] = put(storage, source.read_bytes(), artifact + ':pdf')
                    output['issues'].append('WORD_LAYOUT_REQUIRES_REVIEW: 冻结转换版需对照字体、字符与分页人工检查')
                    suffix = '.pdf'
                except Exception as error:
                    output['issues'].append('CONVERTER_UNAVAILABLE' if str(error) == 'CONVERTER_UNAVAILABLE' else 'CONVERSION_FAILED:' + type(error).__name__)
                    output['parse_state'] = 'partial' if output['blocks'] else 'failed'
                    return output
            if suffix == '.pdf':
                document = pdfium.PdfDocument(source)
                pdf = pdfplumber.open(source)
                count = len(document)
            elif suffix in ('.png', '.jpg', '.jpeg'):
                count = 1
            else:
                raise ValueError('FILE_UNSUPPORTED')
            output['page_count'] = count
            for index in range(count):
                page_no = index + 1
                manifest = {'file_id': row['id'], 'parse_job_id': job['id'], 'page_index': page_no, 'asset_id': None, 'image_state': 'failed', 'ocr_state': 'not_configured', 'issues': []}
                output['page_manifest'].append(manifest)
                progress({'planned': count, 'completed': index, 'page_index': page_no})
                native_text = ''
                has_images = True
                if pdf:
                    try:
                        page = pdf.pages[index]
                        native_text = page.extract_text(layout=False) or ''
                        has_images = bool(page.images)
                        if native_text.strip():
                            block(native_text, page_no, 'native_text', quality={'location': 'page', 'native_images_present': has_images})
                        for table in page.extract_tables():
                            block(json.dumps(table, ensure_ascii=False), page_no, 'native_text', quality={'kind': 'table', 'location': 'page'})
                    except Exception as error:
                        manifest['issues'].append('NATIVE_EXTRACTION_FAILED:' + type(error).__name__)
                try:
                    rotation = 0
                    transform = {'kind': 'frozen_pdf_render', 'scale': settings.render_scale, 'coordinate_system': 'top_left_pixels', 'crop': None}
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
                        transform = {'kind': 'image', 'exif_orientation': exif_orientation, 'original_size': list(original_size), 'coordinate_system': 'top_left_pixels', 'crop': None}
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
                    asset = {'asset_id': new_id('IMG'), 'file_id': row['id'], 'parse_job_id': job['id'], 'document_artifact_id': artifact, 'page_index': page_no, 'sha256': sha, 'width': image.width, 'height': image.height, 'rotation': rotation, 'source_transform': transform}
                    output['visual_assets'].append(asset)
                    output['asset_objects'][asset['asset_id']] = key
                    manifest.update(asset_id=asset['asset_id'], image_state='ready')
                    if probe(settings):
                        try:
                            lines = recognize(image_path, settings)
                            manifest['ocr_state'] = 'succeeded' if lines else 'empty'
                            for line in lines:
                                block(line['text'], page_no, 'ocr', {'origin': 'top_left', 'unit': 'pixel', 'page_width': image.width, 'page_height': image.height, 'rotation': rotation, 'xyxy': line['box']}, {'engine': 'tesseract', 'confidence': line['confidence']}, asset=asset['asset_id'])
                        except Exception as error:
                            manifest['ocr_state'] = 'failed'
                            manifest['issues'].append('OCR_FAILED:' + type(error).__name__)
                    if (not native_text.strip() or has_images) and manifest['ocr_state'] != 'succeeded':
                        manifest['issues'].append('TEXT_COVERAGE_UNRESOLVED')
                except Exception as error:
                    manifest['issues'].append('IMAGE_FAILED:' + type(error).__name__)
            unresolved = any(m['image_state'] != 'ready' or 'TEXT_COVERAGE_UNRESOLVED' in m['issues'] or any('FAILED' in issue for issue in m['issues']) for m in output['page_manifest'])
            if 'converter_version' in output:
                native_chars = set(re.findall(r'[\u4e00-\u9fff]', ''.join(b['text'] for b in output['blocks'] if b['native_anchor_json'])))
                frozen_chars = set(re.findall(r'[\u4e00-\u9fff]', ''.join(b['text'] for b in output['blocks'] if b['page_index'] is not None and b['method'] == 'native_text')))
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

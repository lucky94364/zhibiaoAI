import json
from sqlalchemy import select, update, insert
from app.models import files, source_blocks, jobs
from app.services.common import DomainError, digest
from app.services.supplement_guard import assert_stage
from app.services.files import FileService, file_view
from app.services.idempotency import perform_once
from app.tasks.store import JobStore
from app.parsers.document import parse_document, put


def block_view(row):
    return {'block_id': row['id'], 'file_id': row['file_id'], 'parse_job_id': row['parse_job_id'], 'page_index': row['page_index'], 'printed_page_label': row['printed_page_label'], 'section': row['section'], 'text': row['text'], 'method': row['method'], 'bbox': row['bbox_json'], 'quality': row['quality_json'], 'document_artifact_id': row['document_artifact_id'], 'native_anchor': row['native_anchor_json'], 'visual_asset_id': row['visual_asset_id']}


class ParseService:
    def __init__(self, database, settings):
        self.db, self.settings = database, settings
        self.files = FileService(database, settings)
        self.store = JobStore(database)

    def config_hash(self):
        """Bind parser/OCR configuration; old unsigned parses are not cache hits."""
        config=self.settings.model_dump(mode='json',include={k for k in type(self.settings).model_fields if any(x in k for x in ('ocr','mineru','word','converter','render','image')) and 'key' not in k})
        return digest({'parser':'s09.2','config':config})

    def request(self, file_id, body, key, actor, stage=None):
        with self.db.transaction() as connection:
            row = connection.execute(select(files).where(files.c.id == file_id)).mappings().first()
            if row is None:
                raise DomainError('RESOURCE_NOT_FOUND', '文件不存在', 404)
            if row['active_state']=='pending' and row['supplement_operation_id'] and not stage:raise DomainError('INPUT_NOT_READY','补材文件由操作编排，不能独立解析')
            payload = {'file_id': file_id, 'sha256': row['sha256'], 'layout_sha256': row.get('layout_sha256'), 'options': body, 'actor': actor,'parser_config_hash':self.config_hash()}
            if stage:payload['stage']=stage
            def create(conn):
                assert_stage(conn,{'project_id':row['project_id'],'input_json':payload},[file_id])
                accepted = self.store._enqueue(conn, row['project_id'], 'parse', payload, 'parse:' + key,parent=stage['parent_job_id'] if stage else None)
                conn.execute(update(files).where(files.c.id == file_id).values(current_parse_job_id=accepted['job_id'], parse_state='processing', error_json=None))
                return accepted
            return perform_once(connection, row['project_id'], 'parse', key, payload, create)

    def handle(self, job, progress):
        row = self.files.get_row(job['input_json']['file_id'])
        if row['project_id'] != job['project_id'] or row['sha256'] != job['input_json']['sha256'] or row.get('layout_sha256') != job['input_json'].get('layout_sha256'):
            raise DomainError('VERSION_CONFLICT', '解析输入已变化')
        output = parse_document(row, job, self.files.storage, self.settings, progress)
        output['manifest_key'], output['manifest_sha256'] = put(self.files.storage, json.dumps(output, ensure_ascii=False).encode(), output['document_artifact_id'] + ':manifest')
        with self.db.transaction() as connection:
            lease = connection.execute(select(jobs).where(jobs.c.id == job['id'], jobs.c.state == 'running', jobs.c.claim_token == job['claim_token'])).first()
            if not lease:
                raise DomainError('VERSION_CONFLICT', '解析任务领取权失效')
            assert_stage(connection,job,[row['id']])
            for block in output['blocks']:
                connection.execute(insert(source_blocks).values(**block))
            changed = connection.execute(update(files).where(files.c.id == row['id'], files.c.current_parse_job_id == job['id'], files.c.sha256 == row['sha256']).values(parse_state=output['parse_state'], page_count=output['page_count'], error_json=None if output['parse_state'] == 'succeeded' else {'code': 'FILE_PARSE_INCOMPLETE', 'message': '解析存在缺口', 'issues': output['issues']}))
            output['published_current'] = changed.rowcount == 1
            connection.execute(update(jobs).where(jobs.c.id == job['id']).values(output_json=output))
        if output['parse_state'] != 'succeeded':
            message = '解析存在缺口，可重试；已生成图像与原文保留'
            if any(str(issue).startswith('PAGE_BOUND_PARSE_REQUIRED') for issue in output.get('issues', [])):
                message = '该 Word 没有可用的冻结 PDF，原生文字仅供浏览；请上传 Word 及配套 PDF 后重新解析'
            output['_task_error'] = {'code': 'FILE_PARSE_INCOMPLETE', 'message': message}
        return output

    def detail(self, file_id, parse_job_id=None):
        row = self.files.get_row(file_id)
        selected = parse_job_id or row['current_parse_job_id']
        with self.db.engine.connect() as connection:
            job = connection.execute(select(jobs).where(jobs.c.id == selected, jobs.c.project_id == row['project_id'])).mappings().first() if selected else None
            if parse_job_id and (not job or job['kind'] != 'parse' or job['input_json'].get('file_id') != file_id):
                raise DomainError('RESOURCE_NOT_FOUND', '该文件的解析产物不存在', 404)
            output = job['output_json'] if job and job['output_json'] else {}
            blocks = [block_view(b) for b in connection.execute(select(source_blocks).where(source_blocks.c.file_id == file_id, source_blocks.c.parse_job_id == selected)).mappings()]
        markdown = output.get('markdown') or {}
        layout = output.get('layout_pdf') or {}
        artifacts = {
            'markdown': {'available': bool(markdown.get('key')), 'sha256': markdown.get('sha256'), 'chars': markdown.get('chars'), 'pages': markdown.get('pages')},
            'layout_pdf': {'available': bool(layout.get('key')), 'sha256': layout.get('sha256'), 'origin': layout.get('origin'), 'name': layout.get('name')},
            'markdown_pages': [{k: page.get(k) for k in ('page_index', 'printed_page_label', 'sha256', 'chars', 'tables')} for page in output.get('page_markdown', [])],
            'converter': output.get('converter') or {},
        }
        return {'file': file_view(row), 'blocks': blocks, 'issues': output.get('issues', []) + ([row['error_json']['message']] if row['error_json'] else []), 'visual_assets': output.get('visual_assets', []), 'page_manifest': output.get('page_manifest', []), 'artifacts': artifacts}

    def _selected_output(self, file_id, parse_job_id=None):
        row = self.files.get_row(file_id)
        selected = parse_job_id or row['current_parse_job_id']
        with self.db.engine.connect() as connection:
            job = connection.execute(select(jobs).where(jobs.c.id == selected, jobs.c.project_id == row['project_id'])).mappings().first() if selected else None
        if parse_job_id and (not job or job['kind'] != 'parse' or job['input_json'].get('file_id') != file_id):
            raise DomainError('RESOURCE_NOT_FOUND', '该文件的解析产物不存在', 404)
        return row, job, (job['output_json'] if job and job['output_json'] else {})

    def markdown(self, file_id, page_index=None, parse_job_id=None):
        """Return the human artifact only; source blocks remain the AI evidence."""
        row, job, output = self._selected_output(file_id, parse_job_id)
        if page_index is not None:
            item = next((page for page in output.get('page_markdown', []) if page.get('page_index') == page_index), None)
            if not item:
                raise DomainError('INPUT_NOT_READY', '该页 Markdown 未就绪', 409)
            return self.files.storage.download(item['key'], item['sha256'])
        item = output.get('markdown')
        if not item:
            raise DomainError('INPUT_NOT_READY', '该文件没有按页 Markdown，请先完成版面解析', 409)
        return self.files.storage.download(item['key'], item['sha256'])

    def layout_pdf(self, file_id, parse_job_id=None):
        """Serve the exact frozen PDF that defines the page numbers."""
        row, job, output = self._selected_output(file_id, parse_job_id)
        item = output.get('layout_pdf')
        if not item or not item.get('key'):
            raise DomainError('INPUT_NOT_READY', '该文件没有冻结版面 PDF', 409)
        return self.files.storage.download(item['key'], item['sha256'])

    def page(self, file_id, page_index, parse_job_id=None):
        detail = self.detail(file_id, parse_job_id)
        selected = parse_job_id or self.files.get_row(file_id)['current_parse_job_id']
        with self.db.engine.connect() as connection:
            job = connection.execute(select(jobs).where(jobs.c.id == selected)).mappings().first() if selected else None
        for asset in detail['visual_assets']:
            if asset['page_index'] == page_index:
                key = job['output_json']['asset_objects'][asset['asset_id']]
                return self.files.storage.download(key, asset['sha256'])
        raise DomainError('INPUT_NOT_READY', '该页图像未就绪，请检查逐页对账', 409)

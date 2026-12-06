from copy import deepcopy
from dataclasses import dataclass
import io
from PIL import Image
from sqlalchemy import select
from app.models import files, jobs, source_blocks, projects
from app.services.parsing import block_view
from app.services.common import DomainError
from app.storage.local import LocalStorage
from app.ai.contracts import schema_validate, invalid


@dataclass(frozen=True)
class ResolvedImage:
    asset_id: str
    sha256: str
    mime_type: str
    content: bytes


class EvidenceContext:
    """Backend-created allowlist, pinned to current files/parse versions and input revision."""
    def __init__(self, database, settings, project_id, file_ids, source_kind):
        if source_kind not in ('tender', 'material') or not file_ids or len(set(file_ids)) != len(file_ids):
            invalid('来源范围无效')
        self.db, self.settings, self.project_id = database, settings, project_id
        self.source_kind = source_kind
        self._blocks, self._assets, self._manifest, self._objects, self._pins = {}, {}, [], {}, {}
        with database.engine.connect() as connection:
            project = connection.execute(select(projects).where(projects.c.id == project_id)).mappings().first()
            if not project:
                invalid('项目不存在')
            self.revision = project['input_revision']
            for file_id in file_ids:
                row = connection.execute(select(files).where(files.c.id == file_id, files.c.project_id == project_id, files.c.source_kind == source_kind)).mappings().first()
                if not row or row['active_state'] in ('superseded', 'disabled'):
                    invalid('来源文件不属于允许的当前集合')
                job = connection.execute(select(jobs).where(jobs.c.id == row['current_parse_job_id'], jobs.c.project_id == project_id)).mappings().first()
                if not job or not job['output_json'] or job['input_json'].get('sha256') != row['sha256'] or job['state'] not in ('succeeded', 'failed'):
                    invalid('当前解析产物未就绪')
                self._pins[file_id] = (row['sha256'], row['current_parse_job_id'])
                output = job['output_json']
                for b in connection.execute(select(source_blocks).where(source_blocks.c.file_id == file_id, source_blocks.c.parse_job_id == job['id'], source_blocks.c.method.in_(['native_text','ocr']))).mappings():
                    block = block_view(b)
                    schema_validate('SourceBlock', block)
                    quality = block.get('quality') or {}
                    # Fallback text is view-only for every source: it has no
                    # page identity and must not become evidence by changing the
                    # source kind.  This does not delete historical rows.
                    if quality.get('role') == 'fallback_view_only':
                        continue
                    if source_kind == 'tender':
                        # Page identity is the tender citation key.  OCR
                        # supplements are not primary tender text; historical
                        # page-less blocks remain visible in the UI but are
                        # excluded from new AI input.
                        if block.get('page_index') is None or quality.get('role') == 'ocr_supplement':
                            continue
                    self._blocks[block['block_id']] = block
                for asset in output.get('visual_assets', []):
                    schema_validate('VisualAsset', asset)
                    if asset['file_id'] != file_id or asset['parse_job_id'] != job['id']:
                        invalid('解析资产归属无效')
                    self._assets[asset['asset_id']] = deepcopy(asset)
                    self._objects[asset['asset_id']] = output['asset_objects'][asset['asset_id']]
                self._manifest.extend(deepcopy(output.get('page_manifest', [])))
        if source_kind == 'tender' and not self._blocks:
            invalid('当前解析没有可定位到物理页的招标原文，请重新解析或补充冻结 PDF')

    @property
    def blocks(self):
        return deepcopy(self._blocks)

    @property
    def assets(self):
        return deepcopy(self._assets)

    def assert_current(self):
        with self.db.engine.connect() as connection:
            revision = connection.execute(select(projects.c.input_revision).where(projects.c.id == self.project_id)).scalar()
            if revision != self.revision:
                invalid('输入版本已变化')
            for file_id, pin in self._pins.items():
                row = connection.execute(select(files).where(files.c.id == file_id, files.c.project_id == self.project_id)).mappings().first()
                if not row or (row['sha256'], row['current_parse_job_id']) != pin or row['active_state'] in ('superseded', 'disabled'):
                    invalid('来源版本已过期')

    def batch(self, block_ids):
        return EvidenceBatch(self, block_ids)


class EvidenceBatch:
    """A bounded allowlist under one immutable global extraction snapshot.

    Every currentness check still checks ALL global file pins and input revision.
    This does not relax Workflow's complete-set validation for this batch.
    """
    def __init__(self, parent, block_ids):
        if parent.source_kind != 'tender' or len(set(block_ids)) != len(block_ids) or not set(block_ids) <= set(parent._blocks):
            invalid('招标批次允许集无效')
        self.parent, self.block_ids = parent, tuple(block_ids)
        self.source_kind = parent.source_kind

    @property
    def blocks(self):
        # The parent allowlist is immutable after construction. Copy only this
        # batch, rather than the entire 1,500-block document on each validation
        # access. assert_current still checks every global pin and input version.
        return {bid:deepcopy(self.parent._blocks[bid]) for bid in self.block_ids}

    def assert_current(self):
        self.parent.assert_current()


@dataclass(frozen=True)
class MultimodalMaterialInput:
    prompt_version: str
    material_types: tuple[str, ...]
    field_definitions: dict
    blocks: tuple[dict, ...]
    visual_assets: tuple[dict, ...]
    page_manifest: tuple[dict, ...]
    package: dict | None = None

    @classmethod
    def from_context(cls, context, field_definitions, material_types, package=None):
        return cls('s05.1', tuple(material_types), deepcopy(field_definitions), tuple(context.blocks.values()), tuple(context.assets.values()), tuple(deepcopy(context._manifest)), deepcopy(package) if package else None)

    def payload(self):
        return deepcopy({'prompt_version': self.prompt_version, 'material_types': list(self.material_types), 'field_definitions': self.field_definitions, 'blocks': list(self.blocks), 'visual_assets': list(self.visual_assets), 'page_manifest': list(self.page_manifest), 'package': self.package})

    def validate(self, context):
        data = schema_validate('MultimodalMaterialInput', self.payload())
        context.assert_current()
        if context.source_kind != 'material' or self.prompt_version != 's05.1':
            invalid('材料输入/提示词版本不匹配')
        blocks = {b['block_id']: b for b in data['blocks']}
        assets = {a['asset_id']: a for a in data['visual_assets']}
        if len(blocks) != len(data['blocks']) or len(assets) != len(data['visual_assets']) or blocks != context.blocks or assets != context.assets or data['page_manifest'] != context._manifest:
            invalid('输入不是当前受控来源/资产完整集合')
        for page in self.page_manifest:
            schema_validate('MaterialPageManifest', page)
            if page['file_id'] not in context._pins or page['parse_job_id'] != context._pins[page['file_id']][1]:
                invalid('页面属于旧版本或外来输入')
            if page['image_state'] == 'ready' and page['asset_id'] not in assets:
                invalid('页面图像缺失')
        return data


class VisualAssetResolver:
    def __init__(self, context):
        self.context = context
        self.storage = LocalStorage(context.settings.storage_dir)

    def resolve(self, asset):
        self.context.assert_current()
        if self.context.assets.get(asset.get('asset_id')) != asset:
            invalid('图像不属于本次当前输入')
        if not any(p['asset_id'] == asset['asset_id'] and p['image_state'] == 'ready' for p in self.context._manifest):
            invalid('图像未准备好')
        path = self.storage.download(self.context._objects[asset['asset_id']], asset['sha256'])
        content = path.read_bytes()
        with Image.open(io.BytesIO(content)) as image:
            image.load()
            if image.size != (asset['width'], asset['height']) or image.format != 'PNG':
                invalid('图像尺寸/格式与清单不符')
        return ResolvedImage(asset['asset_id'], asset['sha256'], 'image/png', content)

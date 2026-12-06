"""Read-only evidence-manifest prototype for one checklist item.

Why this exists
---------------
Material groups answer "these files are related".  A bid checklist also needs
"this is project 1's contract + acceptance, that is project 2's" and a count.
This module therefore projects a small JSON plan *above* current materials:
requirement (checklist item) -> instance/project -> material role -> material
IDs -> files/facts.  It does not create a manifest table, alter materials,
invalidate input, or feed WF03 yet.

Safety
------
- Every referenced material must be current in the same project.
- A logical node may contain several page-level atomics (a contract document),
  but leaf materials cannot overlap inside one manifest.
- Missing required roles are warnings, not fabricated evidence and not
  eligibility failures; c02 is a commercial scoring item.
- The returned manifest is a preview, not a submitted verification result.
"""
from collections import defaultdict
from app.schemas.manifests import (
    EvidenceManifest, ManifestEvidence, ManifestInstance, ManifestIssue,
    ManifestQuantity, ManifestSummary, EvidenceManifestPreview,
    ResolvedManifestMaterial, ResolvedManifestInstance,
)
from app.services.checklist import ChecklistService
from app.services.materials import MaterialService

C02_REQUIRED_ROLES = ('contract',)
C02_FULL_SCORE_ROLES = ('contract', 'acceptance')
EXPECTED_TYPES = {
    'contract': {'performance_contract', 'performance_package'},
    'invoice': {'invoice'},
    'acceptance': {'performance_acceptance'},
    'announcement': {'award_notice'},
}


class EvidenceManifestService:
    def __init__(self, database, settings):
        self.db = database
        self.settings = settings

    def _materials(self, project_id: str) -> list[dict]:
        return MaterialService(self.db, self.settings).list(project_id, False)['items']

    def _checklist_item(self, project_id: str, item_key: str) -> dict | None:
        projection = ChecklistService(self.db, self.settings).project(project_id)
        return next((item for item in projection.get('items', []) if item['item_key'] == item_key), None)

    def build_c02(self, project_id: str) -> EvidenceManifest:
        """Build a c02 preview from current performance packages.

        Package group members already carry controlled roles.  We promote those
        role bindings into a manifest: contract pages become one logical contract
        document, while invoice/acceptance/announcement stay separate material
        nodes.  This deliberately does not require new groups or data writes.
        """
        item = self._checklist_item(project_id, 'c02')
        groups = [
            row for row in self._materials(project_id)
            if row.get('relation_kind') != 'atomic'
            and row.get('artifact_state', 'current') == 'current'
            and row.get('material_type') == 'performance_package'
        ]
        instances = []
        notes = [
            'c02 是商务评分项，不是资格门槛；数量下限只作提示，不直接判不通过。',
            '合同多页在本清单中合并为一个合同文档节点，发票/验收报告/中标公告各自独立。',
            '评审依据写明“合同+验收报告”才能拿满分；只提供合同时该项按原文得 1 分，合同业绩仍然成立，验收报告不是资格门槛。',
        ]
        for index, group in enumerate(groups, start=1):
            by_role = defaultdict(list)
            for member in group.get('group_members') or []:
                if member.get('role') in ('contract', 'invoice', 'acceptance', 'announcement'):
                    by_role[member['role']].append(member['material_id'])
            materials = []
            if by_role['contract']:
                materials.append(ManifestEvidence(role='contract', required=True,
                    material_ids=by_role['contract'], note='多页合同按同一文档节点归并'))
            if by_role['invoice']:
                materials.append(ManifestEvidence(role='invoice', required=False,
                    material_ids=by_role['invoice']))
            if by_role['acceptance']:
                # Optional for full score: a contract-only project is still a
                # countable performance, but earns 1 point instead of 2.
                materials.append(ManifestEvidence(role='acceptance', required=False,
                    material_ids=by_role['acceptance'],
                    note='仅影响该项满分；缺失不否定合同业绩'))
            if by_role['announcement']:
                materials.append(ManifestEvidence(role='announcement', required=False,
                    material_ids=by_role['announcement']))
            if not materials:
                notes.append(f'业绩包“{group["title"]}”没有可识别的合同/发票/验收/公告角色，未纳入。')
                continue
            instances.append(ManifestInstance(
                instance_key=f'c02-p{index}', title=group['title'], materials=materials))
        return EvidenceManifest(
            checklist_item_key='c02',
            requirement_ids=list(item.get('requirement_ids', [])) if item else [],
            purpose='commercial',
            quantity=ManifestQuantity(min=2, max=3, score_each=2, score_max=6),
            instances=instances,
            notes=notes,
        )

    def validate(self, project_id: str, manifest: EvidenceManifest) -> EvidenceManifestPreview:
        """Validate a preview against current materials and resolve its leaves."""
        material_rows = self._materials(project_id)
        material_map = {row['material_id']: row for row in material_rows}
        issues: list[ManifestIssue] = []
        if manifest.checklist_item_key != 'c02':
            issues.append(ManifestIssue(code='UNSUPPORTED_ITEM', severity='error',
                message='当前原型只支持 c02（近三年同类业绩）'))
        item = self._checklist_item(project_id, manifest.checklist_item_key)
        if item is None:
            issues.append(ManifestIssue(code='CHECKLIST_ITEM_MISSING', severity='error',
                message='当前发布要求中没有该清单项，manifest 不应视为可用'))
        elif not manifest.requirement_ids:
            issues.append(ManifestIssue(code='REQUIREMENT_IDS_MISSING', severity='warning',
                message='manifest 未列 requirement_ids，无法追溯对应原文'))
        if manifest.quantity.min > manifest.quantity.max:
            issues.append(ManifestIssue(code='QUANTITY_INVALID', severity='error',
                message='quantity.min 不能大于 quantity.max'))
        count = len(manifest.instances)
        if count < manifest.quantity.min:
            issues.append(ManifestIssue(code='BELOW_QUANTITY', severity='warning',
                message=f'当前 {count} 个项目实例，少于提示下限 {manifest.quantity.min}；评分项不直接判资格失败'))
        if count > manifest.quantity.max:
            issues.append(ManifestIssue(code='ABOVE_QUANTITY', severity='warning',
                message=f'当前 {count} 个项目实例，超过提示上限 {manifest.quantity.max}'))

        seen_instance_keys: set[str] = set()
        used_leaf_ids: dict[str, str] = {}
        resolved: list[ResolvedManifestInstance] = []
        referenced_material_ids: set[str] = set()
        referenced_file_ids: set[str] = set()
        referenced_fact_count = 0
        for instance_index, instance in enumerate(manifest.instances):
            base = f'instances[{instance_index}]'
            if instance.instance_key in seen_instance_keys:
                issues.append(ManifestIssue(code='DUPLICATE_INSTANCE_KEY', severity='error',
                    message=f'项目实例 {instance.instance_key} 重复', path=base))
            seen_instance_keys.add(instance.instance_key)
            resolved_materials = []
            leaf_ids = []
            roles_present = set()
            for material_index, evidence in enumerate(instance.materials):
                path = f'{base}.materials[{material_index}]'
                roles_present.add(evidence.role)
                if len(set(evidence.material_ids)) != len(evidence.material_ids):
                    issues.append(ManifestIssue(code='DUPLICATE_MATERIAL', severity='error',
                        message='同一材料节点内 material_ids 重复', path=path))
                resolved_titles = []
                types = []
                file_ids = []
                facts = 0
                for material_id in evidence.material_ids:
                    row = material_map.get(material_id)
                    if row is None:
                        issues.append(ManifestIssue(code='MATERIAL_NOT_CURRENT', severity='error',
                            message=f'材料 {material_id} 不是当前项目有效材料', path=path))
                        continue
                    referenced_material_ids.add(material_id)
                    leaf = row.get('provenance', {}).get('leaf_material_ids') or [material_id]
                    for leaf_id in leaf:
                        prior = used_leaf_ids.get(leaf_id)
                        if prior is not None:
                            issues.append(ManifestIssue(code='OVERLAPPING_EVIDENCE', severity='error',
                                message=f'证据叶子 {leaf_id} 已在 {prior} 中出现，不能重复计入同一清单',
                                path=path))
                        else:
                            used_leaf_ids[leaf_id] = instance.instance_key
                        leaf_ids.append(leaf_id)
                    resolved_titles.append(row.get('title') or material_id)
                    types.append(row.get('material_type') or 'unknown')
                    file_ids.extend(row.get('file_ids') or [])
                    facts += len(row.get('facts') or [])
                    expected = EXPECTED_TYPES.get(evidence.role)
                    if expected and row.get('material_type') not in expected:
                        issues.append(ManifestIssue(code='ROLE_TYPE_MISMATCH', severity='warning',
                            message=f'{row.get("title") or material_id} 的材料类型 {row.get("material_type")} 与角色 {evidence.role} 不一致，需人工确认',
                            path=path))
                resolved_materials.append(ResolvedManifestMaterial(
                    role=evidence.role, required=evidence.required,
                    material_ids=evidence.material_ids, titles=resolved_titles,
                    material_types=types, file_ids=sorted(set(file_ids)),
                    fact_count=facts,
                    extraction_state=material_map.get(evidence.material_ids[0], {}).get('extraction_state', 'unknown'),
                ))
            missing_roles = [role for role in C02_REQUIRED_ROLES if role not in roles_present]
            for role in missing_roles:
                issues.append(ManifestIssue(code='MISSING_REQUIRED_ROLE', severity='warning',
                    message=f'项目实例 {instance.instance_key} 缺少 {role}；无法证明该项目业绩，需人工核对',
                    path=base))
            for material in resolved_materials:
                referenced_file_ids.update(material.file_ids)
                referenced_fact_count += material.fact_count
            has_full = all(role in roles_present for role in C02_FULL_SCORE_ROLES)
            has_contract = 'contract' in roles_present
            if has_full:
                score_state, score_points = 'full', 2.0
                score_note = '合同+验收报告齐全，按原文每项 2 分'
            elif has_contract:
                score_state, score_points = 'partial', 1.0
                score_note = '只有合同，按原文每项 1 分；验收报告只影响满分，合同业绩仍然成立'
            else:
                score_state, score_points = 'none', 0.0
                score_note = '未识别到合同，按原文该项不计分'
            resolved.append(ResolvedManifestInstance(
                instance_key=instance.instance_key, title=instance.title,
                materials=resolved_materials, missing_required_roles=missing_roles,
                leaf_material_ids=sorted(set(leaf_ids)),
                score_state=score_state, score_points=score_points,
                score_note=score_note,
            ))
        # A package group is a container, not an extra evidence leaf.  If a
        # contract page inside it is cited, do not report the container itself
        # as an unrelated material merely because the manifest cites the page.
        referenced_leaves = set(used_leaf_ids)
        unreferenced = []
        for material_id, row in material_map.items():
            if material_id in referenced_material_ids:
                continue
            leaves = set((row.get('provenance') or {}).get('leaf_material_ids') or [material_id])
            if row.get('relation_kind') != 'atomic' and leaves & referenced_leaves:
                continue
            unreferenced.append(material_id)
        return EvidenceManifestPreview(
            project_id=project_id,
            schema_version=manifest.schema_version,
            checklist_item_key=manifest.checklist_item_key,
            valid=not any(issue.severity == 'error' for issue in issues),
            issues=issues,
            manifest=manifest,
            instances=resolved,
            summary=ManifestSummary(
                instances=len(resolved), materials=len(referenced_material_ids),
                files=len(referenced_file_ids), facts=referenced_fact_count,
                missing_required_roles=sum(len(x.missing_required_roles) for x in resolved),
                score_points=min(
                    sum(x.score_points or 0 for x in resolved),
                    manifest.quantity.score_max or sum(x.score_points or 0 for x in resolved),
                ) if manifest.quantity.score_max is not None else None,
                score_max=manifest.quantity.score_max,
            ),
            unreferenced_current_material_ids=unreferenced,
        )

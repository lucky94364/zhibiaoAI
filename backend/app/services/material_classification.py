"""Read-only inventory classification across all checklist items.

Input: current materials plus the published checklist projection.
Output: each checklist item's candidate material *nodes* and buckets for
materials that are useful but not tied to a required item.

The service is deliberately conservative:
- package groups are displayed as one node with ``member_count`` pages/leaves;
- one node may appear under two items when the same document proves both (for
  example a tax+social mixed group), but each list is still a candidate list;
- a checklist item with no candidate is ``missing`` (needs a human check), not
  a verified absence;
- c02 accepts contract-only projects: acceptance only affects the score, not
  whether the project counts as a performance.
"""
from collections import defaultdict
from app.schemas.material_classification import (
    ClassifiedMaterialNode, ChecklistItemCoverage, ClassificationSummary,
    MaterialBucket, MaterialClassificationPreview,
)
from app.services.checklist import ChecklistService
from app.services.materials import MaterialService

# A material type can be relevant to more than one item.  These are display
# rules only; they do not claim that the item's evidence is complete.
ITEM_TYPE_RULES = {
    'q01': {'business_license'},
    'q02': {'financial_report', 'bank_credit_proof'},
    'q04': {'tax_payment_proof'},
    'q05': {'social_security_proof'},
    'q07': {'credit_query'},
    'q08': {'credit_query'},
    'c02': {'performance_package'},
}
BUCKET_RULES = {
    'personnel_certificate': 'personnel',
    'qualification_certificate': 'honors',
    'id_card': 'identity',
    'commercial_response': 'commercial',
    'commitment': 'commitment',
    'performance_contract': 'performance_unpackaged',
    'performance_acceptance': 'performance_unpackaged',
    'invoice': 'performance_unpackaged',
    'award_notice': 'performance_unpackaged',
}
BUCKET_DEFS = {
    'personnel': (
        '人员资格与身份材料',
        '本项目 q11/q12 为不适用；证书和身份证作为人员能力/身份备用材料，不能替代清单要求的项目经理、技术负责人或法定代表人证明。',
    ),
    'honors': (
        '信用/荣誉证书（非清单必备）',
        'AAA 信用、诚信等证书不属于 q01-q09 的法定资格证明，也不自动加分；仅供评审参考。',
    ),
    'identity': (
        '人员身份证明',
        '身份证只能证明个人身份；未确认法定代表人或授权代表时，不强行绑定 q01。',
    ),
    'commercial': (
        '报价与商务附件',
        '报价清单/附件不是“商务响应/偏离表”，不能单独证明付款方式或质保期响应。',
    ),
    'commitment': (
        '承诺/声明类材料',
        '承诺或声明可辅助 q03/q06 等，但当前没有绑定具体清单项，不自动视为满足。',
    ),
    'performance_unpackaged': (
        '未成组的业绩材料',
        '未归入任何业绩包，无法确定项目实例；需人工归组，不能直接计入 c02。',
    ),
    'other': (
        '其他未归类材料',
        '当前规则无法归类，需人工确认。',
    ),
}
ITEM_NOTES = {
    'q01': '已关联营业执照；法定代表人身份证明/授权书及身份证尚未确认，不能仅凭营业执照判定完整满足。',
    'q02': '已关联银行资信证明，它是清单列明的“财务报告或银行资信证明”之一；未提供财务报告不一定构成缺口，需按采购文件确认替代关系。',
    'q04': '已关联纳税凭证；是否覆盖采购要求的时间段、税种和主体，仍需人工核对。',
    'q05': '社保凭证与纳税证明在同一个混合组中，已同时关联；需核对缴纳月份和主体。',
    'q07': '已关联信用查询材料组；其中含查询入口、异常名录、严重失信和执行信息，是否覆盖“失信被执行人”要核对具体页面。',
    'q08': '已关联信用查询材料组中的重大税收违法页面；需核对查询主体和日期。',
    'q09': '现有信用材料未包含“政府采购严重违法失信行为记录名单”查询页面，暂不归入，不能用其他信用截图替代。',
    'c02': '3 个业绩包已归类；验收报告只影响每项 1→2 分，不影响合同业绩成立，也不是资格门槛。',
    'q03': '尚无设备与专业技术能力自述/承诺函，不能把现有人员证书强行当作该资格证明。',
    'q06': '尚无无重大违法记录承诺/声明，其他信用截图不能替代该资格项。',
    'c01': '尚无投标文件目录、签章及装订材料，不能把报价清单当作投标文件完整性证明。',
    'c03': '尚无售后服务方案，材料清单里也没有可直接替代的文件。',
    'c04': '尚无付款方式响应/偏离表；报价清单不是商务响应表。',
    'c05': '尚无质保期响应/偏离表；报价清单不是商务响应表。',
}


class MaterialClassificationService:
    def __init__(self, database, settings):
        self.db = database
        self.settings = settings

    def _materials(self, project_id: str) -> list[dict]:
        rows = MaterialService(self.db, self.settings).list(project_id, False)['items']
        return [row for row in rows if row.get('artifact_state', 'current') == 'current']

    def _items(self, project_id: str) -> list[dict]:
        return ChecklistService(self.db, self.settings).project(project_id).get('items', [])

    @staticmethod
    def _member_ids(row: dict) -> list[str]:
        provenance = row.get('provenance') or {}
        leaves = [str(x) for x in (provenance.get('leaf_material_ids') or [])]
        if leaves:
            return leaves
        return [str(x.get('material_id')) for x in (row.get('group_members') or []) if x.get('material_id')]

    @classmethod
    def _node(cls, row: dict) -> ClassifiedMaterialNode:
        is_group = row.get('relation_kind', 'atomic') != 'atomic'
        members = cls._member_ids(row) if is_group else [row['material_id']]
        return ClassifiedMaterialNode(
            material_id=row['material_id'],
            title=row.get('title') or row['material_id'],
            material_type=row.get('material_type') or 'unknown',
            relation_kind=row.get('relation_kind') or 'atomic',
            member_count=max(1, len(members)),
            file_count=len(row.get('file_ids') or []),
            fact_count=len(row.get('facts') or []),
        )

    @classmethod
    def _top_nodes(cls, rows: list[dict]) -> list[dict]:
        """Return package/group nodes plus atomic leaves not covered by a group."""
        groups = [row for row in rows if row.get('relation_kind', 'atomic') != 'atomic']
        covered = set()
        for group in groups:
            covered.update(cls._member_ids(group))
        atoms = [
            row for row in rows
            if row.get('relation_kind', 'atomic') == 'atomic'
            and row['material_id'] not in covered
        ]
        return groups + atoms

    @classmethod
    def _member_types(cls, row: dict, material_map: dict[str, dict]) -> set[str]:
        return {
            (material_map.get(mid) or {}).get('material_type') or 'unknown'
            for mid in cls._member_ids(row)
        }

    def build(self, project_id: str) -> MaterialClassificationPreview:
        rows = self._materials(project_id)
        checklist_items = self._items(project_id)
        item_keys = {item['item_key'] for item in checklist_items}
        material_map = {row['material_id']: row for row in rows}
        nodes = self._top_nodes(rows)
        by_item: dict[str, list[ClassifiedMaterialNode]] = defaultdict(list)
        buckets: dict[str, list[ClassifiedMaterialNode]] = defaultdict(list)
        unclassified: list[str] = []

        for row in nodes:
            node = self._node(row)
            material_type = node.material_type
            added = False
            for item_key, types in ITEM_TYPE_RULES.items():
                if material_type in types and item_key in item_keys:
                    by_item[item_key].append(node)
                    added = True
            # A mixed tax+social package proves both q04 and q05; keep one node
            # in each list but do not duplicate it in a generic bucket.
            if material_type == 'tax_payment_proof' and 'q05' in item_keys and (
                'social_security_proof' in self._member_types(row, material_map)
                or '社保' in node.title
            ):
                by_item['q05'].append(node)
                added = True
            bucket = BUCKET_RULES.get(material_type)
            if bucket:
                buckets[bucket].append(node)
                added = True
            if not added:
                unclassified.append(node.material_id)

        items = []
        for item in checklist_items:
            key = item['item_key']
            materials = by_item.get(key, [])
            if item.get('status') == 'not_applicable':
                state = 'not_applicable'
            elif materials:
                state = 'linked'
            else:
                state = 'missing'
            default = (
                '清单判定为不适用，不将现有证书强行归入。'
                if state == 'not_applicable'
                else '已有关联材料节点；是否满足仍需核验，不是自动通过。'
                if state == 'linked'
                else '尚无当前材料可直接归入；可能是未上传或提取遗漏，不等于已确认缺失。'
            )
            items.append(ChecklistItemCoverage(
                checklist_item_key=key,
                item_no=item.get('item_no') or key,
                stage=item.get('stage') or 'qualification',
                title=item.get('title') or key,
                status=item.get('status') or 'needs_review',
                evidence_required=list(item.get('evidence_required') or []),
                coverage_state=state,
                materials=materials,
                note=ITEM_NOTES.get(key, default),
            ))

        other_buckets = [
            MaterialBucket(bucket_key=key, title=BUCKET_DEFS[key][0],
                           note=BUCKET_DEFS[key][1], materials=buckets[key])
            for key in BUCKET_DEFS
            if buckets[key]
        ]
        if unclassified:
            other_buckets.append(MaterialBucket(
                bucket_key='other', title=BUCKET_DEFS['other'][0],
                note=BUCKET_DEFS['other'][1],
                materials=[self._node(material_map[mid]) for mid in unclassified],
            ))

        linked_ids = {node.material_id for item in items for node in item.materials}
        other_ids = {node.material_id for bucket in other_buckets for node in bucket.materials}
        unclassified_ids = sorted(set(unclassified))
        return MaterialClassificationPreview(
            project_id=project_id,
            items=items,
            other_buckets=other_buckets,
            unclassified_material_ids=unclassified_ids,
            summary=ClassificationSummary(
                items=len(items),
                linked_items=sum(1 for item in items if item.coverage_state == 'linked'),
                missing_items=sum(1 for item in items if item.coverage_state == 'missing'),
                not_applicable_items=sum(1 for item in items if item.coverage_state == 'not_applicable'),
                current_materials=len(rows),
                represented_nodes=len(nodes),
                linked_nodes=len(linked_ids),
                other_nodes=len(other_ids),
                unclassified_nodes=len(unclassified_ids),
            ),
        )

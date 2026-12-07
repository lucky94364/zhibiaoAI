"""Two-class requirement board: material checks plus bid attention.

The board is a read model over the current published requirements.  It does not
create requirements, reviews, checks or another version.  Material items come
only from the fixed common catalog; every other published requirement becomes a
bid-attention row.  That precedence is intentional: one clause must not appear
in both classes merely because it contains a material-looking word.

The board is also the export source.  Excel output therefore reflects exactly
what the reviewer saw at export time, including the "待复核" state and physical
PDF page references.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from datetime import datetime
from io import BytesIO
import re
from typing import Any, Iterable

from app.services.material_catalog import CATALOG_VERSION, MATERIAL_CATALOG, MaterialRequirement

PROFILE_VERSION = "requirement_board_v1"
TECHNICAL_RE = re.compile(r"技术参数|技术评审|技术分|实施方案|技术方案|投标产品|现场述标|技术文件|技术要求")
REVIEW_LABEL = {"confirmed": "已确认", "pending": "待复核", "stale": "需重新复核"}


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _conditions(requirement: dict) -> list[str]:
    return [
        _text(condition.get("description"))
        for condition in requirement.get("conditions") or []
        if isinstance(condition, dict) and _text(condition.get("description"))
    ]


def _matches(requirement: dict, entry: MaterialRequirement) -> bool:
    """Match a catalog entry against the requirement title and conditions.

    There is intentionally no domain/category gate.  The 1207 dataset contains
    qualification material under a heading called "商务部分"; using the model's
    domain label to decide material relevance would hide exactly those rows.
    The catalog's specific patterns and exclusions are the guardrail instead.
    """
    title = _text(requirement.get("title"))
    haystack = title
    if entry.use_conditions:
        haystack += " " + " ".join(_conditions(requirement))
    if any(re.search(pattern, haystack) for pattern in entry.excludes):
        return False
    return any(re.search(pattern, haystack) for pattern in entry.patterns)


def _reference_key(ref: dict) -> tuple[str, str]:
    return (_text(ref.get("block_id")), _text(ref.get("quote")))


def _refs(requirement: dict) -> Iterable[dict]:
    for ref in requirement.get("source_refs") or []:
        if isinstance(ref, dict):
            yield ref
    for condition in requirement.get("conditions") or []:
        if isinstance(condition, dict):
            for ref in condition.get("source_refs") or []:
                if isinstance(ref, dict):
                    yield ref


def _clean_ref(ref: dict, requirement_id: str | None) -> dict:
    return {
        "block_id": _text(ref.get("block_id")),
        "quote": _text(ref.get("quote")),
        "file_id": ref.get("file_id"),
        "parse_job_id": ref.get("parse_job_id"),
        "page_index": ref.get("page_index"),
        "printed_page_label": ref.get("printed_page_label"),
        "source_method": ref.get("source_method"),
        "requirement_id": requirement_id,
    }


def _source_refs(requirements: list[dict]) -> list[dict]:
    result: OrderedDict[tuple[str, str], dict] = OrderedDict()
    for requirement in requirements:
        requirement_id = _text(requirement.get("requirement_id")) or None
        for ref in _refs(requirement):
            key = _reference_key(ref)
            if not key[0] or not key[1]:
                continue
            result.setdefault(key, _clean_ref(ref, requirement_id))
    return list(result.values())


def _evidence(requirements: list[dict], entry: MaterialRequirement) -> list[str]:
    values: list[str] = []
    for requirement in requirements:
        for value in requirement.get("proof_forms") or []:
            value = _text(value).strip()
            if value and value not in values:
                values.append(value)
    if entry.evidence_keywords:
        specific = [
            value for value in values
            if any(keyword in value for keyword in entry.evidence_keywords)
        ]
        if specific:
            values = specific
    # The catalog baseline is a preparation hint, not a new requirement source.
    return values[:8] or list(entry.evidence)


def _review_state(requirements: list[dict]) -> str:
    states = [r.get("review_state") for r in requirements if r.get("review_state")]
    if "stale" in states:
        return "stale"
    if states and all(state == "confirmed" for state in states):
        return "confirmed"
    return "pending"


def _questions(requirements: list[dict]) -> list[str]:
    result: list[str] = []
    for requirement in requirements:
        for ambiguity in requirement.get("ambiguities") or []:
            if ambiguity and ambiguity not in result:
                result.append(_text(ambiguity))
    return result[:12]


def _attach_verification(item: dict, matrix: dict | None) -> None:
    """Attach the existing WF03 state without creating or promoting a check."""
    if matrix is None:
        item["verification"] = None
        return
    by_requirement = {row.get("requirement_id"): row for row in matrix.get("items", [])}
    rows = [by_requirement[rid] for rid in item.get("requirement_ids", []) if rid in by_requirement]
    results = [{
        "requirement_id": row.get("requirement_id"),
        "check_state": (row.get("result") or {}).get("check_state"),
        "validity": row.get("validity", "pending"),
        "action_state": row.get("action_state", "ready_for_review"),
        "review_state": row.get("review_state", "pending"),
        "check_id": (row.get("result") or {}).get("check_id"),
    } for row in rows]
    states = [row["check_state"] for row in results]
    validities = [row["validity"] for row in results]
    if not results:
        status, note = "not_verified", "尚未形成当前核验结果"
    elif len(results) < len(item.get("requirement_ids", [])):
        # A material row may aggregate several requirements.  One supported
        # check is not enough to call the whole row supported; missing siblings
        # keep it in the review queue rather than overstating the result.
        status, note = "needs_review", "部分关联要求尚无当前核验结果"
    elif any(value != "current" for value in validities):
        status, note = "needs_review", "存在过期/待重检的核验结果"
    elif "contradicted" in states:
        status, note = "contradicted", "至少一条要求明确不满足"
    elif "partial" in states:
        status, note = "partial", "至少一条要求仅部分满足"
    elif "missing" in states:
        status, note = "missing", "至少一条要求缺少证明"
    elif any(state == "needs_review" for state in states):
        status, note = "needs_review", "至少一条要求仍待复核"
    elif all(state == "supported" for state in states):
        status, note = "supported", "当前全部关联要求已支持"
    else:
        status, note = "not_verified", "部分要求尚无可用结论"
    counts = {
        key: sum(1 for row in results if row["check_state"] == key)
        for key in ("supported", "partial", "missing", "contradicted", "needs_review")
    }
    item["verification"] = {"status": status, "requirement_results": results, "counts": counts, "note": note}


def _attention_kind(requirement: dict) -> str:
    title = _text(requirement.get("title"))
    if TECHNICAL_RE.search(title):
        return "technical"
    if requirement.get("category") == "submission":
        return "procedural"
    return "commercial"


def _relevant_conditions(requirement: dict, entry: MaterialRequirement) -> list[str]:
    """Keep only the conditions this catalog row is about.

    WF01 may publish one broad "资格审查" clause whose conditions cover tax,
    social security and credit at once.  Copying every condition into every
    material row would make each row look identical and hide what the reviewer
    actually needs to collect.  If no condition matches, the whole clause is
    still the safest fallback; we never invent a narrower requirement.
    """
    conditions = _conditions(requirement)
    matched = [
        text for text in conditions
        if any(re.search(pattern, text) for pattern in entry.patterns)
    ]
    return matched or conditions


def _material_item(
    entry: MaterialRequirement,
    requirements: list[dict],
    item_no: str,
    matrix: dict | None,
) -> dict:
    refs = _source_refs(requirements)
    project_parts: list[str] = []
    for requirement in requirements:
        title = _text(requirement.get("title")).strip()
        if title and title not in project_parts:
            project_parts.append(title)
        for condition in _relevant_conditions(requirement, entry):
            if condition not in project_parts:
                project_parts.append(condition)
    item = {
        "item_key": entry.item_key,
        "item_no": item_no,
        "catalog_code": entry.catalog_code,
        "stage": entry.stage,
        "title": entry.title,
        "standard_content": entry.standard_content,
        "project_content": "；".join(project_parts)[:2000],
        "requirement_text": "；".join(ref["quote"] for ref in refs[:3])[:1500],
        "evidence_required": _evidence(requirements, entry),
        "source_refs": refs,
        "requirement_ids": list(dict.fromkeys(
            _text(requirement.get("requirement_id"))
            for requirement in requirements
            if _text(requirement.get("requirement_id"))
        )),
        "review_state": _review_state(requirements),
        "status": "matched",
        "questions": _questions(requirements),
    }
    _attach_verification(item, matrix)
    return item


def project_requirement_board(
    project_id: str,
    requirements: list[dict],
    matrix: dict | None = None,
) -> dict:
    """Project current requirements into material and attention rows.

    Material catalog precedence is the deduplication rule agreed with the user.
    A requirement that matches at least one catalog entry is not repeated as an
    attention row.  If one requirement covers several catalog entries, all of
    them point back to the same requirement; this preserves traceability and
    avoids the board pretending those sub-requirements are independently
    extracted clauses.
    """
    if not requirements:
        return {
            "project_id": project_id,
            "profile_version": PROFILE_VERSION,
            "catalog_version": CATALOG_VERSION,
            "status": "no_requirements",
            "scope": {
                "material_catalog_version": CATALOG_VERSION,
                "selection_mode": "fixed_catalog_match_v1",
                "note": "材料核验要求来自固定通用目录；其余已发布要求进入投标注意事项",
            },
            "material_items": [],
            "attention_items": [],
            "summary": {
                "requirements_total": 0,
                "material_items": 0,
                "material_requirements": 0,
                "attention_items": 0,
                "attention_requirements": 0,
                "material_all_confirmed": 0,
                "material_pending": 0,
                "attention_all_confirmed": 0,
                "attention_pending": 0,
            },
        }

    buckets: dict[str, list[dict]] = {entry.item_key: [] for entry in MATERIAL_CATALOG}
    for requirement in requirements:
        for entry in MATERIAL_CATALOG:
            if _matches(requirement, entry):
                buckets[entry.item_key].append(requirement)

    material_items: list[dict] = []
    matched_ids: set[str] = set()
    for index, entry in enumerate(MATERIAL_CATALOG, start=1):
        linked = buckets[entry.item_key]
        if not linked:
            continue
        material_items.append(_material_item(entry, linked, f"材料-{index:02d}", matrix))
        matched_ids.update(
            _text(requirement.get("requirement_id"))
            for requirement in linked
            if _text(requirement.get("requirement_id"))
        )

    attention_items: list[dict] = []
    for requirement in requirements:
        requirement_id = _text(requirement.get("requirement_id"))
        if not requirement_id or requirement_id in matched_ids:
            continue
        refs = _source_refs([requirement])
        attention_items.append({
            "item_key": f"attention:{requirement_id}",
            "item_no": f"注意-{len(attention_items) + 1:02d}",
            "title": _text(requirement.get("title")),
            "content": "；".join(_conditions(requirement))[:1500],
            "attention_kind": _attention_kind(requirement),
            "category": _text(requirement.get("category")),
            "requirement_domain": _text(requirement.get("requirement_domain")),
            "source_refs": refs,
            "requirement_ids": [requirement_id],
            "review_state": _review_state([requirement]),
            "questions": _questions([requirement]),
        })

    return {
        "project_id": project_id,
        "profile_version": PROFILE_VERSION,
        "catalog_version": CATALOG_VERSION,
        "status": "projected",
        "scope": {
            "material_catalog_version": CATALOG_VERSION,
            "selection_mode": "fixed_catalog_match_v1",
            "note": "材料核验要求来自固定通用目录；其余已发布要求进入投标注意事项",
        },
        "material_items": material_items,
        "attention_items": attention_items,
        "summary": {
            "requirements_total": len(requirements),
            "material_items": len(material_items),
            "material_requirements": len(matched_ids),
            "attention_items": len(attention_items),
            "attention_requirements": len(attention_items),
            "material_all_confirmed": sum(1 for item in material_items if item["review_state"] == "confirmed"),
            "material_pending": sum(1 for item in material_items if item["review_state"] != "confirmed"),
            "attention_all_confirmed": sum(1 for item in attention_items if item["review_state"] == "confirmed"),
            "attention_pending": sum(1 for item in attention_items if item["review_state"] != "confirmed"),
        },
    }


class RequirementBoardService:
    """Read-only board projection and workbook export; no DB writes."""

    def __init__(self, database, settings):
        self.db = database
        self.settings = settings

    def project(self, project_id: str) -> dict:
        from app.services.requirements import RequirementService
        from app.services.verifications import VerificationService
        listing = RequirementService(self.db, self.settings).list(project_id)
        matrix = VerificationService(self.db, self.settings).matrix(project_id)
        return project_requirement_board(project_id, listing["items"], matrix=matrix)

    def export(self, project_id: str, body) -> tuple[bytes, str]:
        """Build a two-sheet Excel snapshot with explicit pending markers.

        The export is generated from the same projection as the page.  It never
        re-runs extraction or verification and never writes an export record;
        the caller gets a snapshot of what was visible at request time.
        """
        board = self.project(project_id)
        material = {item["item_key"]: item for item in board["material_items"]}
        attention = {item["item_key"]: item for item in board["attention_items"]}
        if body.all_items:
            selected_material = list(board["material_items"])
            selected_attention = list(board["attention_items"])
        else:
            # Keep caller order but never emit the same row twice when a client
            # sends duplicate keys.
            material_keys = list(dict.fromkeys(body.material_keys))
            attention_keys = list(dict.fromkeys(body.attention_keys))
            selected_material = [material[key] for key in material_keys if key in material]
            selected_attention = [attention[key] for key in attention_keys if key in attention]
        if not selected_material and not selected_attention:
            from app.services.common import DomainError
            raise DomainError("EXPORT_EMPTY", "没有可导出的要求", 422)

        from app.models import projects
        from sqlalchemy import select
        with self.db.engine.connect() as connection:
            project = connection.execute(select(projects).where(projects.c.id == project_id)).mappings().first()
        project_name = project["name"] if project else project_id

        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        header_fill = PatternFill("solid", fgColor="1F4E78")
        header_font = Font(color="FFFFFF", bold=True)
        pending_fill = PatternFill("solid", fgColor="FFF2CC")
        wrap = Alignment(wrap_text=True, vertical="top")

        material_sheet = workbook.active
        material_sheet.title = "材料核验要求"
        material_headers = [
            "序号", "目录编码", "审查项", "通用要求", "本项目要求", "需准备材料",
            "原文页码", "原文摘录", "复核状态", "核验状态", "备注",
        ]
        material_sheet.append(material_headers)
        for index, item in enumerate(selected_material, start=1):
            refs = item.get("source_refs") or []
            pages = _distinct_page_numbers(refs)
            status = REVIEW_LABEL.get(item["review_state"], "待复核")
            verification = (item.get("verification") or {}).get("status") or "not_verified"
            material_sheet.append([
                index, item["catalog_code"], item["title"], item["standard_content"],
                item["project_content"], "；".join(item["evidence_required"]),
                pages, _distinct_quotes(refs), status, _verification_label(verification),
                "；".join(item.get("questions") or []),
            ])
            if item["review_state"] != "confirmed":
                for cell in material_sheet[material_sheet.max_row]:
                    cell.fill = pending_fill

        attention_sheet = workbook.create_sheet("投标注意事项")
        attention_headers = [
            "序号", "事项", "本项目要求", "类别", "原文页码", "原文摘录", "复核状态", "备注",
        ]
        attention_sheet.append(attention_headers)
        for index, item in enumerate(selected_attention, start=1):
            refs = item.get("source_refs") or []
            pages = _distinct_page_numbers(refs)
            status = REVIEW_LABEL.get(item["review_state"], "待复核")
            attention_sheet.append([
                index, item["title"], item["content"], _attention_label(item.get("attention_kind")),
                pages, _distinct_quotes(refs),
                status, "；".join(item.get("questions") or []),
            ])
            if item["review_state"] != "confirmed":
                for cell in attention_sheet[attention_sheet.max_row]:
                    cell.fill = pending_fill

        note_sheet = workbook.create_sheet("说明")
        note_sheet.append(["项目", project_name])
        note_sheet.append(["导出时间", datetime.now().astimezone().isoformat(timespec="seconds")])
        note_sheet.append(["材料目录版本", board["catalog_version"]])
        note_sheet.append(["选择方式", "固定通用目录匹配；其余要求进入投标注意事项"])
        note_sheet.append(["复核状态", "待复核表示尚未完成人工确认，不代表材料缺失或资格不通过"])
        note_sheet.append(["核验状态", "核验结果仅来自当前已形成的核对记录，不替代最终投标决策"])
        note_sheet.append(["来源页码", "页码为物理 PDF 页序；页脚原印仅在页面中辅助识别"])

        for sheet in (material_sheet, attention_sheet):
            for cell in sheet[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            for row in sheet.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment = wrap
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            widths = [8, 14, 22, 34, 42, 34, 12, 42, 12, 14, 30] if sheet is material_sheet else [8, 26, 46, 14, 12, 42, 12, 30]
            for index, width in enumerate(widths, start=1):
                sheet.column_dimensions[get_column_letter(index)].width = width
        note_sheet.column_dimensions["A"].width = 16
        note_sheet.column_dimensions["B"].width = 88

        stream = BytesIO()
        workbook.save(stream)
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", _text(project_name))[:80] or project_id
        filename = f"{safe_name}-要求清单-{datetime.now().strftime('%Y%m%d')}.xlsx"
        return stream.getvalue(), filename


def _distinct_page_numbers(refs: list[dict]) -> str:
    """Printable physical page list without repeating a block's page label."""
    pages: list[str] = []
    for ref in refs:
        page = ref.get("page_index")
        if page is not None and str(page) not in pages:
            pages.append(str(page))
    return "、".join(pages)


def _distinct_quotes(refs: list[dict]) -> str:
    """Quote cells can contain the same block twice through two requirement links."""
    quotes: list[str] = []
    for ref in refs:
        quote = _text(ref.get("quote")).strip()
        if quote and quote not in quotes:
            quotes.append(quote)
    return "；".join(quotes)


def _verification_label(value: str) -> str:
    return {
        "supported": "已支持", "partial": "部分支持", "missing": "缺少证明",
        "contradicted": "不满足", "needs_review": "待复核", "not_verified": "未核验",
        "not_applicable": "不适用",
    }.get(value, value)


def _attention_label(value: str | None) -> str:
    return {"technical": "技术/方案", "procedural": "程序/递交", "commercial": "商务/其他"}.get(value or "", "其他")

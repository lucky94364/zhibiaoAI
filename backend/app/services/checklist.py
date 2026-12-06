"""Read-only checklist projection for qualification and commercial review.

Business intent
---------------
The published requirement rows are clause-level evidence.  A reviewer,
however, works with a checklist item such as "缴税记录" or "近三年业绩".
This module performs a deterministic, read-only projection of the current
published clauses into the agreed qualification + commercial checklist.

It intentionally does not create tables, versions, IDs or verification
results.  Every checklist item keeps the requirement IDs and source refs that
produced it.  Technical review is out of scope for the 2026-12-05 acceptance
version (user decision); technical clauses are reported as excluded instead of
being silently dropped.  The profile is a baseline for review, not a claim of
model accuracy.
"""
from __future__ import annotations

import re
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import Any, Iterable

PROFILE_VERSION = "checklist_projection_v1"
TECHNICAL_RE = re.compile(r"技术参数|技术评审|技术分|实施方案|技术方案|投标产品|现场述标|技术文件")
GENERIC_EVIDENCE = {
    "资格证明材料", "证明材料", "投标文件", "相关证明材料", "其他材料",
    "投标文件（质保期响应）", "投标文件(质保期响应)",
}


@dataclass(frozen=True)
class Slot:
    """One baseline checklist item and its deterministic matching rules."""

    key: str
    stage: str
    title: str
    review_content: str
    patterns: tuple[str, ...]
    evidence: tuple[str, ...]
    use_conditions: bool = True
    score_mode: str = "none"
    evidence_keywords: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()


QUALIFICATION_SLOTS = (
    Slot("q01", "qualification", "独立法人/主体资格",
         "在中华人民共和国境内合法注册或登记的独立法人（或对应主体资格）",
         ("独立法人", "合法注册", "营业执照", "企业法人", "事业单位法人", "执业许可证", "独立承担民事责任"),
         ("营业执照/事业单位法人证书/执业许可证（按主体类型）",),
         evidence_keywords=("营业执照", "法人证书", "执业许可", "身份证明")),
    Slot("q02", "qualification", "商业信誉与财务会计制度",
         "具有良好的商业信誉和健全的财务会计制度",
         ("商业信誉", "财务会计", "财务状况", "财务报告", "资信证明"),
         ("经审计的财务报告/银行资信证明",),
         evidence_keywords=("财务", "资信", "审计", "信誉")),
    Slot("q03", "qualification", "设备与专业技术能力",
         "具有履行合同所必需的设备和专业技术能力",
         ("设备和专业技术", "专业技术能力", "履行合同所必需", "自述材料"),
         ("设备和专业技术能力书面承诺或自述材料",),
         evidence_keywords=("设备", "专业", "自述", "承诺")),
    Slot("q04", "qualification", "依法缴纳税收",
         "有依法缴纳税收的良好记录",
         ("缴纳税收", "缴税", "税收凭证", "纳税证明", "税务登记证"),
         ("完税凭证/纳税证明（依法免税的提供证明）",),
         evidence_keywords=("税", "纳税", "完税", "缴税")),
    Slot("q05", "qualification", "依法缴纳社会保障资金",
         "有依法缴纳社会保障资金的良好记录",
         ("社会保障", "社会保险", "社保", "缴纳社会保障资金"),
         ("社保缴纳凭证/社保缴纳明细（依法免缴的提供证明）",),
         evidence_keywords=("社保", "社会保障", "社会保险", "缴纳明细")),
    Slot("q06", "qualification", "无重大违法记录",
         "参加采购活动前三年内，在经营活动中没有重大违法记录",
         ("重大违法记录", "重大违法"),
         ("无重大违法记录声明/承诺",),
         evidence_keywords=("违法", "承诺")),
    Slot("q07", "qualification", "失信被执行人",
         "未被列入失信被执行人名单",
         ("失信被执行人",),
         ("信用中国查询截图/声明",),
         evidence_keywords=("信用", "失信", "查询", "声明")),
    Slot("q08", "qualification", "重大税收违法",
         "不存在重大税收违法失信记录",
         ("重大税收违法",),
         ("信用中国查询截图/声明",),
         evidence_keywords=("信用", "税收", "查询", "声明")),
    Slot("q09", "qualification", "政府采购严重违法失信",
         "未被列入政府采购严重违法失信行为记录名单",
         ("政府采购严重违法", "严重违法失信"),
         ("中国政府采购网查询截图/声明",),
         evidence_keywords=("信用", "政府采购", "查询", "声明")),
    Slot("q10", "qualification", "市政工程承包资质",
         "投标人具有市政工程承包三级（或以上）资质",
         ("市政工程承包", "市政公用工程.*(承包|施工).*资质", "市政.*资质"),
         ("市政公用工程施工总承包资质证书（三级或以上）",),
         evidence_keywords=("市政", "资质")),
    Slot("q11", "qualification", "项目经理二级建造师（市政专业）",
         "项目经理具有市政工程专业二级建造师及以上资质",
         ("项目经理.*建造师", "建造师.*市政", "二级建造师"),
         ("项目经理建造师注册证书、开标前六个月内任一月社保证明",),
         evidence_keywords=("建造师", "项目经理", "社保")),
    Slot("q12", "qualification", "技术负责人中级及以上职称",
         "技术负责人具有中级及以上工程师职称",
         ("技术负责人.*(职称|中级|工程师)", "中级.*工程师职称", "工程师职称"),
         ("技术负责人职称证书、开标前六个月内任一月社保证明",),
         evidence_keywords=("职称", "技术负责人", "社保")),
    Slot("q13", "qualification", "安全生产许可证",
         "投标人具有有效的《安全生产许可证》",
         ("安全生产许可证",),
         ("安全生产许可证复印件（加盖公章）",),
         evidence_keywords=("安全生产许可证", "安全生产")),
)

COMMERCIAL_SLOTS = (
    Slot("c01", "commercial", "投标文件完整性与规范性",
         "投标文件完整、规范、清晰易辨认",
         ("投标文件.*完整", "完整性.*规范", "清晰易辨认", "投标文件编制"),
         ("投标文件完整目录、签章及装订材料",),
         use_conditions=False, score_mode="max",
         evidence_keywords=("投标文件", "目录", "签章", "装订")),
    Slot("c02", "commercial", "近三年同类业绩",
         "近三年同类项目业绩及证明材料",
         ("业绩", "同类.*(供货|项目)", "合同.*验收", "验收报告"),
         ("合同复印件/验收报告",),
         use_conditions=False, score_mode="max",
         evidence_keywords=("合同", "验收", "业绩")),
    Slot("c03", "commercial", "售后服务方案",
         "售后服务响应方案、巡检及质保期外维护方案",
         ("售后服务", "售后", "巡检", "质保期外"),
         ("售后服务方案/巡检方案",),
         use_conditions=False, score_mode="sum",
         evidence_keywords=("售后", "服务方案", "巡检")),
    Slot("c04", "commercial", "付款方式响应",
         "付款方式响应",
         ("付款方式", "付款", "货款", "发票"),
         ("商务响应/偏离表",),
         use_conditions=False, score_mode="max",
         evidence_keywords=("付款", "响应", "偏离", "发票")),
    Slot("c05", "commercial", "质保期响应",
         "质保期响应",
         ("质保期", "质保金", "质量保证期", "免费质保"),
         ("质保承诺/商务响应表",),
         use_conditions=False, score_mode="max",
         evidence_keywords=("质保", "商务响应", "偏离"),
         excludes=("付款方式",)),
)

SLOTS = QUALIFICATION_SLOTS + COMMERCIAL_SLOTS
MUNICIPAL_KEYS = {"q10", "q11", "q12", "q13"}


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _conditions(requirement: dict) -> list[str]:
    return [_text(c.get("description")) for c in requirement.get("conditions") or [] if isinstance(c, dict)]


def _matches(requirement: dict, slot: Slot) -> bool:
    """Apply the profile to one published requirement.

    Qualification uses title + condition descriptions because the model often
    emits one "basic qualification" clause containing six conditions.  The
    projection must be able to split that clause across checklist items.
    Commercial items use the title only; a condition mentioning "质保期" must
    not turn a payment clause into a warranty clause.
    """
    title = _text(requirement.get("title"))
    if TECHNICAL_RE.search(title):
        return False
    category = requirement.get("category")
    domain = requirement.get("requirement_domain")
    if slot.stage == "qualification":
        if domain != "supplier":
            return False
        if category not in ("eligibility", "disqualification"):
            return False
    else:
        if domain != "commercial" or category not in ("scoring", "delivery"):
            return False
    if any(re.search(pattern, title) for pattern in slot.excludes):
        return False
    haystack = title
    if slot.use_conditions:
        haystack += " " + " ".join(_conditions(requirement))
    return any(re.search(pattern, haystack) for pattern in slot.patterns)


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
    """Keep only fields accepted by the public checklist schema."""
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


def _evidence(requirements: list[dict], slot: Slot) -> list[str]:
    values = []
    for requirement in requirements:
        for value in requirement.get("proof_forms") or []:
            value = _text(value).strip()
            if value and value not in GENERIC_EVIDENCE and value not in values:
                values.append(value)
    if slot.evidence_keywords:
        specific = [
            value for value in values
            if any(keyword in value for keyword in slot.evidence_keywords)
        ]
        if specific:
            values = specific
    # A generic "资格证明材料" is less useful than the profile's concrete
    # baseline; the fallback is explicitly a checklist hint, not a new source.
    return values[:8] or list(slot.evidence)


def _score_candidates(requirements: list[dict]) -> list[dict]:
    """Collect point values with their source sentence; never invent a total."""
    result: list[dict] = []
    seen: set[float] = set()
    for requirement in requirements:
        parts = [_text(requirement.get("title"))] + _conditions(requirement)
        for part in parts:
            for sentence in re.split(r"[\n。；;]", part):
                if "分" not in sentence:
                    continue
                if "扣" in sentence and "满分" not in sentence:
                    continue
                for match in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*分", sentence):
                    if "扣" in sentence[max(0, match.start() - 8):match.start()]:
                        continue
                    try:
                        value = float(match.group(1))
                    except ValueError:
                        continue
                    if not 0 < value <= 100 or value in seen:
                        continue
                    seen.add(value)
                    result.append({"value": value, "text": sentence.strip()[:240]})
    return result[:8]


def _score(requirements: list[dict], slot: Slot) -> dict | None:
    if slot.score_mode == "none":
        return None
    candidates = _score_candidates(requirements)
    if not candidates:
        return {"points": None, "text": None, "candidates": []}
    values = sorted({candidate["value"] for candidate in candidates})
    # A single undisputed point value is safe to expose.  Multiple values are
    # shown as "source candidates" and left for human confirmation; summing
    # them would turn a checklist into a scoring table.
    points = values[0] if len(values) == 1 else None
    # The same sentence often appears in both the title and a condition; keep
    # the source excerpt readable without changing the candidate values.
    texts = list(dict.fromkeys(candidate["text"] for candidate in candidates))[:3]
    text = "；".join(texts)
    return {"points": points, "text": text, "candidates": candidates}


def _source_refs(requirements: list[dict]) -> list[dict]:
    result = OrderedDict()
    for requirement in requirements:
        requirement_id = _text(requirement.get("requirement_id"))
        for ref in _refs(requirement):
            key = _reference_key(ref)
            if not key[0] or not key[1]:
                continue
            if key not in result:
                result[key] = _clean_ref(ref, requirement_id)
    return list(result.values())


def _item(
    slot: Slot,
    requirements: list[dict],
    item_no: str,
    not_applicable: bool = False,
    not_applicable_ref: dict | None = None,
) -> dict:
    refs = _source_refs(requirements)
    if not requirements and not_applicable and not_applicable_ref:
        # The "无特定资格要求" sentence is itself the traceable basis for
        # marking a brother-project template row as not applicable.
        refs = [_clean_ref(not_applicable_ref, None)]
    questions = []
    if not requirements and not not_applicable:
        questions.append("当前已发布要求中未找到对应条款，需人工补充或确认")
    if not requirements and not_applicable:
        questions.append("招标文件明确“特定资格要求：无”，该兄弟项目模板项不适用；请人工确认")
    if refs and any(ref.get("page_index") is None for ref in refs):
        questions.append("部分来源缺少物理页，页码待解析回填")
    for requirement in requirements:
        for ambiguity in requirement.get("ambiguities") or []:
            if ambiguity and ambiguity not in questions:
                questions.append(_text(ambiguity))
    if requirements:
        status = "needs_review"
    elif not_applicable:
        status = "not_applicable"
    else:
        status = "missing"
    quotes = [ref["quote"] for ref in refs]
    return {
        "item_key": slot.key,
        "item_no": item_no,
        "stage": slot.stage,
        "title": slot.title,
        "review_content": slot.review_content,
        "requirement_text": "；".join(quotes[:3])[:1500],
        "evidence_required": _evidence(requirements, slot),
        "score": _score(requirements, slot),
        "source_refs": refs,
        "requirement_ids": list(dict.fromkeys(
            _text(r.get("requirement_id")) for r in requirements
            if _text(r.get("requirement_id"))
        )),
        "status": status,
        "questions": questions[:12],
    }


def _excluded_reason(requirement: dict, matched: bool) -> str:
    if matched:
        return "included"
    title = _text(requirement.get("title"))
    if TECHNICAL_RE.search(title):
        return "technical"
    category = requirement.get("category")
    domain = requirement.get("requirement_domain")
    if category == "submission":
        return "procedural"
    if (domain == "supplier" and category in ("eligibility", "disqualification")) or (
        domain == "commercial" and category in ("scoring", "delivery")
    ):
        return "unprojected"
    return "out_of_scope"


def _attach_verification(items: list[dict], matrix: dict) -> None:
    """Attach the current WF03 state to each checklist item without changing it.

    A checklist item can contain several clauses.  The projection is
    deliberately conservative: a stale/absent result or any needs-review clause
    keeps the whole item in review; only all-current supported clauses claim
    "supported".  This is a read model, not a new check or a confirmation.
    """
    by_requirement = {row.get("requirement_id"): row for row in matrix.get("items", [])}
    for item in items:
        if item.get("status") == "not_applicable":
            status, note = "not_applicable", "模板项不适用，不进行核验"
            results = []
        else:
            rows = [by_requirement[rid] for rid in item.get("requirement_ids", []) if rid in by_requirement]
            results = [{"requirement_id": row.get("requirement_id"),
                        "check_state": (row.get("result") or {}).get("check_state"),
                        "validity": row.get("validity", "pending"),
                        "action_state": row.get("action_state", "ready_for_review"),
                        "review_state": row.get("review_state", "pending"),
                        "check_id": (row.get("result") or {}).get("check_id")}
                       for row in rows]
            states = [r["check_state"] for r in results]
            validities = [r["validity"] for r in results]
            if not results:
                status, note = "not_verified", "尚未形成当前核验结果"
            elif any(v != "current" for v in validities):
                status, note = "needs_review", "存在过期/待重检的核验结果"
            elif "contradicted" in states:
                status, note = "contradicted", "至少一条要求明确不满足"
            elif "partial" in states:
                status, note = "partial", "至少一条要求仅部分满足"
            elif "missing" in states:
                status, note = "missing", "至少一条要求缺少证明"
            elif any(s == "needs_review" for s in states):
                status, note = "needs_review", "至少一条要求仍待复核"
            elif all(s == "supported" for s in states):
                status, note = "supported", "当前全部关联要求已支持"
            else:
                status, note = "not_verified", "部分要求尚无可用结论"
        counts = {key: sum(1 for r in results if r["check_state"] == key)
                  for key in ("supported", "partial", "missing", "contradicted", "needs_review")}
        item["verification"] = {"status": status, "requirement_results": results, "counts": counts, "note": note}


def project_checklist(
    project_id: str,
    requirements: list[dict],
    explicit_no_specific: bool = False,
    not_applicable_ref: dict | None = None,
    matrix: dict | None = None,
) -> dict:
    """Project current requirements into the 18-item baseline checklist.

    ``explicit_no_specific`` is true only when the current tender text says
    there are no special/other qualification requirements.  It turns the four
    municipal template rows into "不适用" instead of falsely reporting a
    missing requirement.  It never creates a page or a requirement.
    """
    if not requirements:
        return {
            "project_id": project_id,
            "profile_version": PROFILE_VERSION,
            "scope": {
                "stages": ["qualification", "commercial"],
                "technical_included": False,
                "note": "资格与商务评审；技术评审内容按本次决定暂不纳入",
            },
            "status": "no_requirements",
            "items": [],
            "groups": [],
            "excluded": [],
            "summary": {
                "requirements_total": 0,
                "included_requirements": 0,
                "checklist_items": 0,
                "missing_items": 0,
                "source_refs": 0,
                "technical_excluded": 0,
                "procedural_excluded": 0,
                "unprojected": 0,
                "not_applicable_items": 0,
            },
        }

    buckets: dict[str, list[dict]] = {slot.key: [] for slot in SLOTS}
    matched_ids: set[str] = set()
    for requirement in requirements:
        for slot in SLOTS:
            if _matches(requirement, slot):
                buckets[slot.key].append(requirement)
                requirement_id = _text(requirement.get("requirement_id"))
                if requirement_id:
                    matched_ids.add(requirement_id)

    items = []
    groups = []
    for stage, slots, group_title, prefix in (
        ("qualification", QUALIFICATION_SLOTS, "资格性审查", "资格"),
        ("commercial", COMMERCIAL_SLOTS, "商务审查", "商务"),
    ):
        stage_items = []
        for index, slot in enumerate(slots, start=1):
            item = _item(
                slot,
                buckets[slot.key],
                f"{prefix}-{index:02d}",
                not_applicable=bool(explicit_no_specific and slot.key in MUNICIPAL_KEYS),
                not_applicable_ref=not_applicable_ref,
            )
            items.append(item)
            stage_items.append(item)
        groups.append({"stage": stage, "title": group_title, "items": stage_items})

    excluded = []
    for requirement in requirements:
        requirement_id = _text(requirement.get("requirement_id"))
        if not requirement_id:
            continue
        matched = requirement_id in matched_ids
        reason = _excluded_reason(requirement, matched)
        if reason == "included":
            continue
        excluded.append({
            "requirement_id": requirement_id,
            "title": _text(requirement.get("title")),
            "category": _text(requirement.get("category")),
            "reason": reason,
        })

    if matrix is not None:
        _attach_verification(items, matrix)
    counts = Counter(item["reason"] for item in excluded)
    source_refs = sum(len(item["source_refs"]) for item in items)
    return {
        "project_id": project_id,
        "profile_version": PROFILE_VERSION,
        "scope": {
            "stages": ["qualification", "commercial"],
            "technical_included": False,
            "note": "资格与商务评审；技术评审内容按本次决定暂不纳入",
        },
        "status": "projected",
        "items": items,
        "groups": groups,
        "excluded": excluded,
        "summary": {
            "requirements_total": len(requirements),
            "included_requirements": len(matched_ids),
            "checklist_items": len(items),
            "missing_items": sum(1 for item in items if item["status"] == "missing"),
            "source_refs": source_refs,
            "technical_excluded": counts["technical"],
            "procedural_excluded": counts["procedural"],
            "unprojected": counts["unprojected"] + counts["out_of_scope"],
            "not_applicable_items": sum(1 for item in items if item["status"] == "not_applicable"),
            **{f"verification_{key}": sum(1 for item in items if (item.get("verification") or {}).get("status") == key)
               for key in ("supported","partial","missing","needs_review","contradicted","not_verified")},
        },
    }


class ChecklistService:
    """Read-only API service; it deliberately has no write methods."""

    def __init__(self, database, settings):
        self.db = database
        self.settings = settings

    def _no_specific_ref(self, project_id: str) -> dict | None:
        """Read the current tender block that explicitly says 无特定资格要求.

        This is intentionally a separate read-only query: the requirement
        projection cannot decide applicability from a missing match alone.
        Returning the block lets the four non-applicable template rows carry a
        real source instead of an unexplained judgment.
        """
        from sqlalchemy import select
        from app.models import files, source_blocks
        with self.db.engine.connect() as connection:
            parses = list(connection.execute(
                select(files.c.current_parse_job_id).where(
                    files.c.project_id == project_id,
                    files.c.source_kind == "tender",
                    files.c.current_parse_job_id.is_not(None),
                )
            ).scalars())
            if not parses:
                return None
            rows = connection.execute(
                select(source_blocks).where(
                    source_blocks.c.project_id == project_id,
                    source_blocks.c.parse_job_id.in_(parses),
                    source_blocks.c.text.like("%资格要求%"),
                )
            ).mappings()
            pattern = re.compile(
                r"(特定资格要求|其他资格要求)\s*[:：]?\s*无"
                r"|无\s*(特定|其他)?资格要求"
            )
            for row in rows:
                if pattern.search(row["text"] or ""):
                    return {
                        "block_id": row["id"],
                        "quote": row["text"],
                        "file_id": row["file_id"],
                        "parse_job_id": row["parse_job_id"],
                        "page_index": row["page_index"],
                        "printed_page_label": row["printed_page_label"],
                        "source_method": row["method"],
                    }
        return None

    def project(self, project_id: str) -> dict:
        # RequirementService.list already applies project visibility, current
        # extraction generation, review state and block-page enrichment.
        from app.services.requirements import RequirementService
        listing = RequirementService(self.db, self.settings).list(project_id)
        no_specific_ref = self._no_specific_ref(project_id)
        # Read-only current check matrix, if one exists.  A missing prior
        # verification produces not_verified rows; it never creates a check.
        from app.services.verifications import VerificationService
        matrix = VerificationService(self.db, self.settings).matrix(project_id)
        return project_checklist(
            project_id,
            listing["items"],
            explicit_no_specific=no_specific_ref is not None,
            not_applicable_ref=no_specific_ref,
            matrix=matrix,
        )

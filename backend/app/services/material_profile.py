"""Deterministic, read-only page profile for WF02 quality hints.

This module deliberately does not call an AI model and does not claim to
recognise a watermark from pixels.  It reads the already parsed pages and
reports observable facts: page labels, document anchors, missing pages,
likely watermark/text overlays in OCR or native text, low-text pages, and
safe duplicate hints (exact bytes or a close visual layout plus close text).

The profile is a navigation and quality aid.  It never creates a material,
never changes a fact, and never turns a hint into a citation.  A suspected
watermark or a duplicate hint still requires the existing human confirmation
and grouping actions.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image
from sqlalchemy import select

from app.models import files, jobs, source_blocks
from app.services.common import DomainError, now
from app.storage.local import LocalStorage

PROFILE_PROTOCOL = "material_page_profile_v1"

PAGE_PATTERNS = (
    re.compile(r"第\s*(\d{1,3})\s*[页頁]"),
    re.compile(r"(?<!\d)(\d{1,3})\s*/\s*(\d{1,3})(?!\d)"),
    re.compile(r"(?<![\d-])[-—–]\s*(\d{1,3})\s*[-—–](?![\d-])"),
    re.compile(r"^\s*(\d{1,3})\s*$"),
)
DOC_KEY_PATTERNS = (
    ("合同编号", re.compile(r"(?:合同编号|合同编码|合同号)\s*[:：]?\s*([A-Za-z0-9_\-/]{3,})")),
    ("项目编号", re.compile(r"(?:项目编号|项目编码|招标编号|采购编号)\s*[:：]?\s*([A-Za-z0-9_\-/]{3,})")),
    ("证书编号", re.compile(r"(?:证书编号|证书号|编号)\s*[:：]?\s*([A-Za-z0-9_\-/]{4,})")),
)
WATERMARK_TERMS = (
    "扫描全能王", "camscanner", "watermark", "水印", "仅供", "项目专用",
    "内部资料", "样本", "样张", "复印无效", "再次复印", "投标专用",
)
DOC_TYPES = (
    ("performance_contract", ("合同", "协议书", "采购合同")),
    ("performance_acceptance", ("验收", "验收报告", "验收单")),
    ("invoice", ("发票", "增值税", "电子发票")),
    ("award_notice", ("中标", "成交", "结果公告", "公示")),
    ("credit_query", ("信用中国", "执行信息", "严重违法", "查询结果")),
    ("business_license", ("营业执照", "统一社会信用代码")),
    ("personnel_certificate", ("证书", "职称", "建造师", "身份证")),
    ("tax_payment_proof", ("完税", "税收", "纳税")),
    ("social_security_proof", ("社会保险", "社保", "养老保险")),
    ("financial_report", ("审计报告", "财务报告", "资产负债表")),
)


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _normalise(value: str) -> str:
    return re.sub(r"\s+", "", value).lower()


def _bigrams(value: str) -> set[str]:
    value = _normalise(value)
    return {value[i:i + 2] for i in range(max(0, len(value) - 1))}


def _similarity(left: str, right: str) -> float:
    """Cheap character-bigram Jaccard, capped to avoid quadratic page text costs."""
    a, b = _bigrams(left[:5000]), _bigrams(right[:5000])
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _dhash(path: Path) -> tuple[int, tuple[int, int]] | None:
    try:
        with Image.open(path) as image:
            image.load()
            size = image.size
            grey = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = list(grey.tobytes())
    except Exception:
        return None
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | int(pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return bits, size


def _page_label(text: str) -> tuple[str | None, int | None]:
    """Extract a printed page label without confusing amounts/dates.

    Only the last few short lines and common page forms are considered.  The
    physical PDF page remains the citation authority; this is display-only.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    candidates = lines[-4:]
    for line in reversed(candidates):
        if len(line) > 40:
            continue
        for index, pattern in enumerate(PAGE_PATTERNS):
            match = pattern.search(line)
            if not match:
                continue
            page = int(match.group(1))
            total = int(match.group(2)) if index == 1 and match.lastindex and match.lastindex >= 2 else None
            if total is None:
                total_match = re.search(r"共\s*(\d{1,3})\s*[页頁]", line)
                total = int(total_match.group(1)) if total_match else None
            if 1 <= page <= 999 and (total is None or page <= total <= 999):
                return (f"{page}/{total}" if total else str(page)), total
    return None, None


def _doc_key(text: str) -> tuple[str | None, str | None]:
    for kind, pattern in DOC_KEY_PATTERNS:
        match = pattern.search(text)
        if match:
            return kind, match.group(1)
    return None, None


def _doc_type(text: str) -> str | None:
    for kind, terms in DOC_TYPES:
        if any(term.lower() in text.lower() for term in terms):
            return kind
    return None


def _watermark_hints(text: str) -> list[str]:
    low = text.lower()
    return [term for term in WATERMARK_TERMS if term in low]


def _file_rows(db, project_id: str, file_ids: list[str] | None):
    with db.engine.connect() as connection:
        query = select(files).where(files.c.project_id == project_id, files.c.source_kind == "material")
        if file_ids:
            query = query.where(files.c.id.in_(file_ids))
        rows = list(connection.execute(query.order_by(files.c.id)).mappings())
    if file_ids and len(rows) != len(set(file_ids)):
        raise DomainError("RESOURCE_NOT_FOUND", "页级画像包含不存在或非材料文件", 404)
    return rows


def _group_candidates(output_files: list[dict], duplicates: list[dict]) -> list[dict]:
    """Deterministic cross-file group hints, never an automatic group.

    Only two signals are used: the same explicit document number, or a
    complete page sequence with one agreed total and document type.  Both are
    suggestions; a reviewer still has to create a material group, and a
    failed/absent page label never proves a document is complete.
    """
    candidates: list[dict] = []
    index: dict[tuple, int] = {}
    by_file = {item["file_id"]: item for item in output_files}

    def add(relation: str, entries: list[tuple[dict, dict]], reason: str) -> None:
        file_ids = sorted({file_item["file_id"] for file_item, _ in entries})
        if len(file_ids) < 2:
            return
        key = (relation, tuple(file_ids))
        if key in index:
            candidate = candidates[index[key]]
            if reason not in candidate["reason"]:
                candidate["reason"] += "；" + reason
            known = {(m["file_id"], m["page_index"]) for m in candidate["members"]}
            for file_item, page in entries:
                member_key = (file_item["file_id"], page["page_index"])
                if member_key not in known:
                    candidate["members"].append(_group_member(file_item, page))
            return
        members, known = [], set()
        for file_item, page in entries:
            member_key = (file_item["file_id"], page["page_index"])
            if member_key not in known:
                known.add(member_key)
                members.append(_group_member(file_item, page))
        index[key] = len(candidates)
        candidates.append({"relation_hint": relation, "file_ids": file_ids,
            "members": members, "reason": reason, "confirmed": False})

    # 1) An explicit contract/project/certificate number is a strong textual
    # anchor.  A repeated generic word such as "编号" is still only a hint.
    anchors = defaultdict(list)
    for file_item in output_files:
        for page in file_item["pages"]:
            kind, value = page.get("doc_key_kind"), page.get("doc_key")
            if kind and value:
                anchors[(kind, value)].append((file_item, page))
    for (kind, value), entries in anchors.items():
        add("same_document", entries, f"{kind}一致：{value}")

    # 2) A complete page sequence with identical total/type can indicate the
    # same document split across files.  Missing labels never trigger this.
    sequences = defaultdict(list)
    for file_item in output_files:
        pages = [page for page in file_item["pages"] if page.get("printed_page_no")]
        if not pages:
            continue
        totals = {page.get("printed_page_total") for page in pages}
        types = {page.get("likely_doc_type") for page in pages}
        if len(totals) != 1 or None in totals or len(types) != 1 or None in types:
            continue
        numbers = []
        for page in pages:
            try:
                numbers.append(int(str(page["printed_page_no"]).split("/")[0]))
            except (TypeError, ValueError):
                continue
        if numbers:
            sequences[(next(iter(types)), next(iter(totals)))].append((file_item, pages, numbers))
    for (doc_type, total), group in sequences.items():
        if len(group) < 2:
            continue
        numbers = [number for _, _, values in group for number in values]
        # Overlapping page numbers usually mean separate documents that merely
        # share a template; do not merge them into one sequence hint.
        if sorted(numbers) != list(range(1, total + 1)):
            continue
        entries = [(file_item, page) for file_item, pages, _ in group for page in pages]
        add("same_document", entries, f"页码 1-{total} 连续且均为 {doc_type}")

    # 3) A duplicate hint is a duplicate-view group hint, never a deletion.
    for duplicate in duplicates:
        entries = []
        for side in ("left", "right"):
            page = duplicate.get(side) or {}
            file_item = by_file.get(page.get("file_id"))
            if file_item:
                entries.append((file_item, page))
        add("duplicate_views", entries, duplicate.get("reason") or "疑似重复视图")
    return candidates[:20]


def _group_member(file_item: dict, page: dict) -> dict:
    return {"file_id": file_item["file_id"], "original_name": file_item["original_name"],
            "page_index": page["page_index"], "printed_page_no": page.get("printed_page_no")}


def build_page_profile(db, settings, project_id: str, file_ids: list[str] | None = None) -> dict:
    """Return a bounded page profile; no write and no model call."""
    rows = _file_rows(db, project_id, file_ids)
    storage = LocalStorage(settings.storage_dir)
    output_files, all_pages, questions = [], [], []
    # A single file cannot have a cross-file duplicate; skip decoding its image
    # just to compute a hash.  Width/height still come from the frozen manifest.
    compare_images = len(rows) > 1
    for row in rows:
        fid = row["id"]
        job = None
        with db.engine.connect() as connection:
            if row["current_parse_job_id"]:
                job = connection.execute(select(jobs).where(jobs.c.id == row["current_parse_job_id"], jobs.c.project_id == project_id)).mappings().first()
            blocks = list(connection.execute(select(source_blocks).where(
                source_blocks.c.file_id == fid,
                source_blocks.c.parse_job_id == row["current_parse_job_id"],
                source_blocks.c.method.in_(("native_text", "ocr")),
            )).mappings()) if row["current_parse_job_id"] else []
        if not job or not job["output_json"]:
            questions.append(f"{row['original_name']} 尚未完成解析，无法生成页级画像")
            output_files.append({"file_id": fid, "original_name": row["original_name"], "page_count": row["page_count"], "pages": [], "questions": ["尚未解析"]})
            continue
        output = job["output_json"]
        manifest = {p["page_index"]: p for p in output.get("page_manifest", []) if p.get("file_id") == fid}
        texts = defaultdict(list)
        for block in blocks:
            texts[block["page_index"]].append(_text(block["text"]))
        pages = []
        for page_index in sorted(manifest):
            page = manifest[page_index]
            text = "\n".join(texts.get(page_index, []))
            label, total = _page_label(text)
            key_kind, key = _doc_key(text)
            hints = _watermark_hints(text)
            asset = next((a for a in output.get("visual_assets", []) if a.get("asset_id") == page.get("asset_id")), None)
            page_item = {"file_id": fid, "page_index": page_index, "asset_id": page.get("asset_id"),
                "image_state": page.get("image_state"), "ocr_state": page.get("ocr_state"),
                "text_chars": len(text), "printed_page_no": label, "printed_page_total": total,
                "doc_key_kind": key_kind, "doc_key": key, "likely_doc_type": _doc_type(text),
                "watermark_hints": hints, "watermark_suspected": bool(hints),
                "low_text": len(text) < 12, "_text": text[:5000], "questions": []}
            if page.get("image_state") != "ready":
                page_item["questions"].append("页面图像缺失，不能凭文字代替看图")
            if len(text) < 12:
                page_item["questions"].append("本页可读文字很少；可能是空白、图片版或解析缺口，需看图")
            if hints:
                page_item["questions"].append("检测到疑似水印/样张字样；水印不是事实来源，需确认是否遮挡字段")
            if asset:
                page_item["width_height"] = (asset.get("width"), asset.get("height"))
            if compare_images and asset and page.get("image_state") == "ready":
                obj = (output.get("asset_objects") or {}).get(page["asset_id"])
                if obj:
                    try:
                        path = storage.download(obj, asset["sha256"])
                        hashed = _dhash(path)
                        if hashed:
                            page_item["dhash"], page_item["width_height"] = hashed
                    except Exception:
                        page_item["questions"].append("页面图像对象不可读，无法计算重复提示")
            pages.append(page_item)
            all_pages.append(page_item)
        output_files.append({"file_id": fid, "original_name": row["original_name"], "page_count": row["page_count"], "pages": pages,
                             "questions": list(dict.fromkeys(q for p in pages for q in p["questions"]))})
    # Page continuity is based only on printed labels, never on filenames.
    continuity = []
    for file_item in output_files:
        labels = [(p["page_index"], p["printed_page_no"], p["printed_page_total"]) for p in file_item["pages"] if p["printed_page_no"]]
        numbers = []
        totals = []
        for _, label, total in labels:
            try:
                numbers.append(int(str(label).split("/")[0]))
            except ValueError:
                continue
            if total:
                totals.append(total)
        if not numbers:
            continuity.append({"file_id": file_item["file_id"], "labels": [], "missing": [], "duplicate_pages": [], "note": "未识别到印刷页码；不能据此判断缺页"})
            continue
        expected_max = max(totals) if totals else max(numbers)
        missing = [n for n in range(1, expected_max + 1) if n not in set(numbers)]
        duplicate = [n for n, count in Counter(numbers).items() if count > 1]
        cross_file_possible = len(file_item["pages"]) == 1 and numbers and numbers[0] > 1
        question = ""
        if cross_file_possible:
            # A single page labelled "6" is not proof that pages 1-5 are missing
            # from the project: it may be one physical file inside a package.
            question = "单页文件显示为第%d页，可能属于跨文件文档；请用材料包/组补齐并核对，不能据此直接判定缺页" % numbers[0]
        elif missing:
            question = "印刷页码存在缺口，疑似缺页；请对照原件，不得以已上传页面代替全文"
        if duplicate:
            question = (question + "；" if question else "") + "印刷页码重复，可能重复截图或装订错页"
        continuity.append({"file_id": file_item["file_id"], "labels": [x[1] for x in labels], "missing": missing,
                           "duplicate_pages": duplicate, "cross_file_possible": bool(cross_file_possible),
                           "question": question})
    # Exact duplicates are safe to flag.  Near duplicates require both a close
    # visual layout and close page text so similar certificate templates do not
    # become false duplicate claims.
    exact, near = [], []
    for i, left in enumerate(all_pages):
        for right in all_pages[i + 1:]:
            if (left["file_id"], left["page_index"]) >= (right["file_id"], right["page_index"]):
                continue
            if left.get("asset_id") and left.get("asset_id") == right.get("asset_id"):
                exact.append({"left": left, "right": right, "reason": "同一图像资产"})
                continue
            if "dhash" not in left or "dhash" not in right:
                continue
            distance = (left["dhash"] ^ right["dhash"]).bit_count()
            lw, lh = left.get("width_height", (0, 0))
            rw, rh = right.get("width_height", (0, 0))
            if not lw or not rw:
                continue
            aspect_delta = abs((lw / lh) - (rw / rh))
            text_similarity = _similarity(_page_text(all_pages, left), _page_text(all_pages, right))
            if distance <= 4 and aspect_delta <= 0.02 and text_similarity >= 0.90:
                near.append({"left": left, "right": right, "dhash_distance": distance,
                             "text_similarity": round(text_similarity, 3),
                             "reason": "版式与文字高度接近；仅是重复提示，需人工确认"})
    group_candidates = _group_candidates(output_files, exact + near)
    quality_summary = {
        "pages": len(all_pages),
        "low_text_pages": sum(1 for page in all_pages if page.get("low_text")),
        "missing_image_pages": sum(1 for page in all_pages if page.get("image_state") != "ready"),
        "watermark_suspected_pages": sum(1 for page in all_pages if page.get("watermark_suspected")),
    }
    for page in all_pages:
        page.pop("_text", None)
    return {"protocol": PROFILE_PROTOCOL, "generated_at": now(), "files": output_files,
            "continuity": continuity, "duplicate_candidates": exact + near,
            "exact_duplicate_count": len(exact), "near_duplicate_count": len(near),
            "group_candidates": group_candidates, "group_candidate_count": len(group_candidates),
            "quality_summary": quality_summary,
            "watermark_page_count": quality_summary["watermark_suspected_pages"],
            "questions": questions,
            "note": "页级画像只根据当前解析文字/图像计算；水印字样、缺页、重复和分组均是提示，不是事实、自动删除或自动建组依据。"}


def _page_text(all_pages: list[dict], page: dict) -> str:
    # The compact page item intentionally omits full text; use document key and
    # labels as a stable secondary signal rather than storing a second copy.
    return page.get("_text", "")

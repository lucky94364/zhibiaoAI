"""Turn a frozen PDF into page-bound Markdown and source blocks.

This is the production port of the approved offline spike.  It deliberately
knows nothing about LibreOffice, databases or HTTP: the caller supplies a PDF
whose physical page 1..N is the citation truth, plus optional DOCX tables used
to repair glyph-damaged table text.

Invariants:
* page numbers come only from PDF page order, never from Word footer fields;
* a table region is cut out once, so text does not appear in both a paragraph
  and a table block;
* uncertain cross-page tables are kept as page text rather than guessed;
* editorial notes are never put into ``PageBlock.text`` (the AI evidence).
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

VERSION = "0.3.0"

# 页脚常见形式：27 / 第 27 页 / 第 27 页 共 36 页 / 27/36
PAGE_NUMBER_ONLY = re.compile(r"^\s*(\d{1,4})\s*$")
PAGE_LABEL = re.compile(
    r"^\s*第\s*(\d{1,4})\s*页(?:\s*[，,／/]?\s*共\s*\d+\s*页)?\s*$"
)
PAGE_FRACTION = re.compile(r"^\s*(\d{1,4})\s*[/／]\s*\d{1,4}\s*$")

CHAPTER_HEADING = re.compile(r"^第[一二三四五六七八九十百0-9]+[章部分]")
CN_SECTION_HEADING = re.compile(r"^[一二三四五六七八九十百]+、")
NUMBERED_ITEM = re.compile(r"^\d+(?:\.\d+){0,3}[、.．]\s*")
PAREN_ITEM = re.compile(r"^[（(]\d+[）)]")
SENTENCE_END = ("。", "！", "？", "；")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def docx_pages_attr(path: Path | None) -> int | None:
    """读取 docProps/app.xml 里 Word 上次保存的页数，仅作为对照，不当作真值。"""
    if not path:
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            app = archive.read("docProps/app.xml").decode("utf-8", "ignore")
        match = re.search(r"<Pages>(\d+)</Pages>", app)
        return int(match.group(1)) if match else None
    except (OSError, KeyError, zipfile.BadZipFile, ValueError):
        return None


# CJK 部首补充区（U+2E80..U+2EFF）在 Python 的 NFKC 里不会还原，
# 但标书里确实出现了“⻓、⻆、⻔、⻚”等。这里只列常用、低歧义的映射。
CJK_RADICAL_MAP = {
    "⺟": "母", "⺠": "民", "⺩": "王", "⺮": "竹", "⺰": "纟",
    "⺳": "网", "⺶": "羊", "⺷": "羊", "⺹": "老", "⺼": "月",
    "⺾": "艹", "⺿": "艹", "⻀": "艹", "⻁": "虎", "⻂": "衤",
    "⻃": "西", "⻄": "西", "⻅": "见", "⻆": "角", "⻈": "讠",
    "⻉": "贝", "⻊": "足", "⻋": "车", "⻌": "辶", "⻍": "辶",
    "⻎": "辶", "⻏": "阝", "⻐": "钅", "⻑": "长", "⻒": "长",
    "⻓": "长", "⻔": "门", "⻕": "阝", "⻖": "阝", "⻗": "雨",
    "⻘": "青", "⻙": "韦", "⻚": "页", "⻛": "风", "⻜": "飞",
    "⻝": "食", "⻞": "饣", "⻟": "饣", "⻠": "马", "⻡": "鱼",
    "⻢": "马", "⻣": "骨", "⻤": "鬼", "⻥": "鱼", "⻦": "鸟",
    "⻧": "卤", "⻨": "麦", "⻩": "黄", "⻪": "黾", "⻫": "齐",
    "⻬": "齐", "⻭": "齿", "⻮": "齿", "⻯": "龙", "⻰": "龙",
    "⻱": "龟", "⻲": "龟", "⻳": "龟",
}


def repair_compat(text: str) -> str:
    """把源文档里的康熙部首/兼容汉字还原为常用汉字。

    这份标书的部分表格文字是从 PDF 复制/OCR 来的，正文里混入了
    “⾯、⽣、⼈、⼼、⽹、⻓”等康熙部首。它们肉眼像汉字，但检索和
    模型理解都会当成另一个字。这里只对这些区段做 NFKC 或显式映射，
    不动中文全角标点（NFKC 会把“，”变成“,”）。
    """
    output: list[str] = []
    for char in text:
        code = ord(char)
        if char in CJK_RADICAL_MAP:
            output.append(CJK_RADICAL_MAP[char])
        elif 0x2F00 <= code <= 0x2FDF or 0xF900 <= code <= 0xFAFF:
            output.append(unicodedata.normalize("NFKC", char))
        else:
            output.append(char)
    return "".join(output)


def normalize_line(line: str) -> str:
    line = repair_compat(line)
    line = line.replace("\u00a0", " ").replace("\u3000", " ")
    line = re.sub(r"[\t ]+", " ", line).strip()
    return line


def footer_value(line: str) -> str | None:
    """识别页脚页码，返回原印数字；识别不到返回 None。"""
    text = line.strip()
    for pattern in (PAGE_NUMBER_ONLY, PAGE_LABEL, PAGE_FRACTION):
        match = pattern.match(text)
        if match:
            return match.group(1)
    return None


def strip_footer(lines: list[str]) -> tuple[list[str], str | None]:
    """剥掉页眉/页脚页码；返回剩余行和原印页码。"""
    printed_label = None
    # 页脚可能重复两行（例如空白页 31 / 31），全部剥掉，只记一个标签。
    while lines:
        value = footer_value(lines[-1])
        if value is None:
            break
        printed_label = printed_label or value
        lines.pop()

    # 少数文档页码在页眉第一行；同样不作为正文。
    while lines:
        value = footer_value(lines[0])
        if value is None:
            break
        printed_label = printed_label or value
        lines.pop(0)

    return lines, printed_label


def compat_radical_count(page) -> int:
    """统计 PDF 文字层里的康熙部首/兼容汉字数量，用于质量告警。"""
    raw = page.extract_text(x_tolerance=1.5, y_tolerance=3) or ""
    return sum(
        1
        for char in raw
        if 0x2E80 <= ord(char) <= 0x2FDF or 0xF900 <= ord(char) <= 0xFAFF
    )


def extract_page_lines(page) -> tuple[list[str], str | None]:
    """抽一页文字，剥掉页脚页码；页码单独返回，不混进正文。"""
    raw = page.extract_text(x_tolerance=1.5, y_tolerance=3) or ""
    lines = [normalize_line(line) for line in raw.splitlines()]
    lines = [line for line in lines if line]
    return strip_footer(lines)


def region_lines(region) -> list[str]:
    """从裁切区域抽文字；用于把表格区域从正文中切出去。"""
    raw = region.extract_text(x_tolerance=1.5, y_tolerance=3) or ""
    return [line for line in (normalize_line(item) for item in raw.splitlines()) if line]


def cell_text(value) -> str:
    """表格单元格转 Markdown 安全文本；换行保留为 <br>。"""
    if value is None:
        return ""
    text = repair_compat(str(value)).replace("\r", "")
    text = text.replace("\n", "<br>")
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text.replace("|", r"\|")


def load_docx_tables(path: Path | None) -> list[list[list[str]]]:
    """读取 DOCX 原生表格；用于修正 PDF 文字层把部首映射错的情况。"""
    if not path or not path.is_file():
        return []
    try:
        from docx import Document

        document = Document(str(path))
        tables: list[list[list[str]]] = []
        for table in document.tables:
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            tables.append(rows)
        return tables
    except Exception:
        return []


def compare_text(value) -> str:
    """表格匹配时忽略空白和换行，保留文字本身。"""
    text = repair_compat(str(value or ""))
    return re.sub(r"\s+", "", text)


def header_key(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    return "|".join(cell for cell in (compare_text(item) for item in rows[0]) if cell)


def compact_pdf_rows(rows: list[list[str]]) -> list[list[str]]:
    """压掉完全空行和纵向合并产生的重复单值行，便于和 DOCX 行对齐。"""
    cleaned: list[list[str]] = []
    for row in rows:
        cells = [cell_text(item) for item in row]
        if not any(cells):
            continue
        filled = [cell for cell in cells if cell]
        if len(filled) == 1 and cleaned and filled[0] in cleaned[-1]:
            continue
        # pdfplumber sometimes exposes the previous page's trailing sentence as
        # a one-cell row.  It is not a data row and must not shift the DOCX
        # row offset (the scoring table is a real, reproducible example).
        if len(filled) == 1 and len(filled[0]) <= 12 and filled[0].endswith(SENTENCE_END):
            continue
        cleaned.append(cells)
    return cleaned


def bigrams(value) -> set[str]:
    """用于跨页表格匹配的二字符片段；含部首的片段跳过，避免占位符干扰。"""
    text = re.sub(r"\s+", "", str(value or ""))
    result: set[str] = set()
    for index in range(len(text) - 1):
        pair = text[index : index + 2]
        if any(0x2E80 <= ord(char) <= 0x2FDF for char in pair):
            continue
        result.add(pair)
    return result


def bigram_score(pdf_text, docx_text) -> float:
    pdf_pairs = bigrams(pdf_text)
    if not pdf_pairs:
        return 0.0
    return len(pdf_pairs & bigrams(docx_text)) / len(pdf_pairs)


def plain_cell(value) -> str:
    return re.sub(r"\s+", "", repair_compat(str(value or "")).replace("<br>", ""))


def row_score(pdf_row: list[str], docx_row: list[str]) -> int:
    """Score a PDF row against one DOCX row without accepting short substrings.

    ``5分`` is contained in ``35分``; treating that as a match silently shifted
    the scoring table to the wrong row.  Exact short cells are therefore
    required, while long prose may still be a legitimate PDF line-wrap variant.
    """
    score = 0
    for left, right in zip(pdf_row, docx_row):
        left, right = plain_cell(left), plain_cell(right)
        if not left or not right:
            continue
        if left == right:
            score += 2
        elif min(len(left), len(right)) >= 4 and (left in right or right in left):
            score += 1
    return score


def find_docx_table(
    pdf_rows: list[list[str]],
    docx_tables: list[list[list[str]]],
    continuation: bool = False,
) -> tuple[list[list[str]], int] | None:
    """先按表头精确匹配；跨页/无表头表再按前两行的二字符重合度找行偏移。

    跨页长表在 PDF 里会被切成多段，且第二段没有表头。这里不重建 DOCX
    的行高，只用“前两行文字”确定它在 DOCX 表里的起始行，再整行搬用
    DOCX 单元格文字；因此分页边界行可能重复，但不会丢字或把部首当正文。
    """
    compact = compact_pdf_rows(pdf_rows)
    if len(compact) < 2:
        return None

    if not continuation:
        key = header_key(compact)
        if not key or len(compact) < 2:
            return None
        best: tuple[int, list[list[str]], int] | None = None
        for table in docx_tables:
            if not table or header_key(table) != key:
                continue
            for row_index in range(1, len(table)):
                score = row_score(compact[1], table[row_index])
                if score and (best is None or score > best[0]):
                    # offset is the DOCX row matching the first data row, not
                    # the header row.  This handles a table slice that starts
                    # in the middle of a long DOCX table (page 19 scoring rows).
                    best = (score, table, row_index)
        if best:
            return best[1], best[2]
    if not continuation:
        # 有表头但无法精确匹配时，保留 PDF 原文；不做猜测性整表替换。
        return None

    probe_rows = compact[:2]
    probe = " ".join(cell for row in probe_rows for cell in row)
    pdf_cols = len(compact[0])
    best_offset: tuple[float, list[list[str]], int] | None = None
    for table in docx_tables:
        if not table or len(table[0]) != pdf_cols or len(table) < len(compact):
            continue
        for offset in range(0, len(table) - len(compact) + 1):
            target = " ".join(
                cell for row in table[offset : offset + len(probe_rows)] for cell in row
            )
            score = bigram_score(probe, target)
            if best_offset is None or score > best_offset[0]:
                best_offset = (score, table, offset)
    if best_offset and best_offset[0] >= 0.6:
        return best_offset[1], best_offset[2]
    return None


def continuation_rows_candidate(table, page_height: float) -> list[list[str]] | None:
    """跨页表可能没有表头；只接管占据半页以上、列数合理的长表。"""
    rows = table.extract()
    if not rows or len(rows) < 3:
        return None
    cols = len(rows[0])
    if cols < 2 or cols > 8:
        return None
    bbox = table.bbox
    if bbox[3] - bbox[1] < page_height * 0.5:
        return None
    filled = sum(1 for row in rows for cell in row if cell and str(cell).strip())
    if filled < len(rows) * cols * 0.35:
        return None
    return rows


def apply_docx_table(
    pdf_rows: list[list[str]], docx_rows: list[list[str]], offset: int = 0,
    has_header: bool = True,
) -> list[list[str]]:
    """以 DOCX 表格文字为准，保留 PDF 的列宽；DOCX 没有的尾列清空。

    ``offset`` points at the DOCX row matching the first data row.  A
    continuation slice has no PDF header, so its first row is data.
    """
    compact = compact_pdf_rows(pdf_rows)
    # Header row (if present) plus every DOCX data row from ``offset`` onward.
    available = len(docx_rows) - offset + (1 if has_header else 0)
    if available <= 0:
        return []
    if len(compact) > available:
        compact = compact[:available]
    repaired: list[list[str]] = []
    for index, pdf_row in enumerate(compact):
        if has_header and index == 0:
            docx_index = 0
        else:
            docx_index = offset + (index - (1 if has_header else 0))
        docx_row = docx_rows[docx_index] if 0 <= docx_index < len(docx_rows) else []
        width = max(len(pdf_row), len(docx_row))
        new_row: list[str] = []
        for cell_index in range(width):
            if cell_index < len(docx_row):
                value = cell_text(docx_row[cell_index])
                if value:
                    new_row.append(value)
                elif cell_index < len(pdf_row):
                    new_row.append(cell_text(pdf_row[cell_index]))
                else:
                    new_row.append("")
            else:
                new_row.append("")
        repaired.append(new_row)
    return repaired


def table_rows_candidate(table) -> list[list[str]] | None:
    """只接管“能读成表”的表格，避免把日期栏、文本框误当表格。"""
    try:
        raw = table.extract()
    except Exception:
        return None
    if not raw or len(raw) < 2:
        return None
    cols = len(raw[0])
    if cols < 2 or cols > 8:
        return None
    if not (raw[0][0] or "").strip():
        return None

    bbox = table.bbox
    area = max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])
    if area < 8000:
        return None

    nonempty = sum(
        1 for row in raw for cell in row if cell is not None and str(cell).strip()
    )
    if nonempty / (len(raw) * cols) < 0.4:
        return None
    return raw


def normalize_table(rows: list[list[str]]) -> list[list[str]]:
    """清洗表格：合并跨行残留、丢掉重复值、去掉全空列。"""
    cleaned = [[cell_text(cell) for cell in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]

    merged: list[list[str]] = []
    for row in cleaned:
        filled = [index for index, cell in enumerate(row) if cell]
        if len(filled) == 1 and merged:
            index = filled[0]
            value = row[index]
            previous = merged[-1]
            # pdfplumber 对纵向合并单元格常会多吐一行同一个值；重复则丢弃。
            if value in previous:
                continue
            # 表头后的孤立句尾（如跨页表留下的“得分。”）不并进表头。
            if len(merged) == 1 and value.endswith(SENTENCE_END):
                continue
            target = max(i for i, cell in enumerate(previous) if cell)
            previous[target] = (previous[target] + " " + value).strip()
        else:
            merged.append(row)

    if not merged:
        return []
    width = max(len(row) for row in merged)
    for row in merged:
        row.extend([""] * (width - len(row)))
    keep = [index for index in range(width) if any(row[index] for row in merged)]
    return [[row[index] for index in keep] for row in merged]


def table_markdown(rows: list[list[str]], page_no: int, table_no: int) -> str:
    """把表格渲染成 Markdown；保留合并单元格造成的空位，不强行合并。"""
    normalized = normalize_table(rows)
    if len(normalized) < 2 or len(normalized[0]) < 2:
        return ""
    width = len(normalized[0])
    lines = [
        f"**表格 {table_no}（第 {page_no} 页）**",
        "",
        "| " + " | ".join(normalized[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def extract_blocks(
    page, page_no: int, docx_tables: list[list[list[str]]] | None = None
) -> tuple[list[tuple[str, str]], str | None]:
    """按页抽块；干净表格切成 Markdown 表，其余文本保留在原文顺序。"""
    tables: list[tuple[tuple[float, float, float, float], list[list[str]], bool]] = []
    for table in page.find_tables():
        rows = table_rows_candidate(table)
        continuation = False
        if not rows:
            rows = continuation_rows_candidate(table, float(page.height))
            continuation = True
        if not rows:
            continue
        if docx_tables:
            match = find_docx_table(rows, docx_tables, continuation=continuation)
            if match:
                docx_rows, offset = match
                rows = apply_docx_table(rows, docx_rows, offset, has_header=not continuation)
                if continuation and docx_rows:
                    # 跨页续表没有表头，补 DOCX 原表头，保证 Markdown 表可读。
                    rows = [[cell_text(cell) for cell in docx_rows[0]]] + rows
            elif continuation:
                # 跨页表没有可信的 DOCX 对齐结果时宁可保留原文，不生成错表。
                continue
        elif continuation:
            continue
        tables.append((table.bbox, rows, continuation))
    tables.sort(key=lambda item: item[0][1])

    if not tables:
        lines, label = extract_page_lines(page)
        return build_blocks(lines), label

    # 页脚标签仍从整页取；正文按表格 bbox 切成上/中/下三段，避免重复。
    _, label = extract_page_lines(page)
    blocks: list[tuple[str, str]] = []
    cursor = 0.0
    table_no = 0
    for bbox, rows, continuation in tables:
        top = max(0.0, bbox[1])
        bottom = min(float(page.height), bbox[3])
        if top - cursor > 1:
            blocks.extend(build_blocks(region_lines(page.crop((0, cursor, page.width, top)))))
        table_no += 1
        markdown = table_markdown(rows, page_no, table_no)
        if markdown:
            if continuation:
                markdown = (
                    "> 本页表格为跨页续表，按 DOCX 原表整行回填；"
                    "分页边界行可能重复。\n\n" + markdown
                )
            blocks.append(("raw", markdown))
        cursor = max(cursor, bottom)

    if cursor < float(page.height) - 1:
        lines = region_lines(page.crop((0, cursor, page.width, page.height)))
        lines, _ = strip_footer(lines)
        blocks.extend(build_blocks(lines))
    return blocks, label


def heading_level(line: str) -> int:
    """轻量标题识别：只做可读性分层，不假装还原 Word 样式。"""
    if CHAPTER_HEADING.match(line):
        return 2
    if CN_SECTION_HEADING.match(line):
        return 3
    match = NUMBERED_ITEM.match(line)
    if match and len(line) <= 24 and "：" not in line and not line.endswith(SENTENCE_END):
        return 4
    return 0


def join_text(parts: Iterable[str]) -> str:
    """合并 PDF 视觉换行：中文直接拼接，英文/数字之间补一个空格。"""
    parts = list(parts)
    if not parts:
        return ""
    text = parts[0]
    for part in parts[1:]:
        if re.search(r"[A-Za-z0-9]$", text) and re.match(r"[A-Za-z0-9]", part):
            text += " "
        text += part
    return text


def build_blocks(lines: list[str]) -> list[tuple[str, str]]:
    """把行合并成段落/标题；保持原文顺序，不做摘要或改写。"""
    blocks: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if buffer:
            text = join_text(buffer).strip()
            if text:
                blocks.append(("p", text))
            buffer = []

    for line in lines:
        level = heading_level(line)
        if level:
            flush()
            blocks.append((f"h{level}", line))
            continue

        # 编号条款和括号条款是新的语义单元，先结束上一段。
        if buffer and (NUMBERED_ITEM.match(line) or PAREN_ITEM.match(line)):
            flush()

        buffer.append(line)

        # 句末或“冒号引出下文”时收段；短元数据行（如“项目名称：…”）
        # 也单独成段，避免封面的三行信息被粘成一句。
        if line.endswith(SENTENCE_END) or line.endswith("："):
            flush()
        elif len(line) <= 60 and "：" in line:
            flush()

    flush()
    return blocks


def render_markdown(blocks: list[tuple[str, str]], offset: int = 0) -> str:
    """渲染成简单 Markdown；offset 用于合并版把标题层级整体下移一级。"""
    if not blocks:
        return "> 本页未提取到正文（可能为空白页，或仅含页脚）。\n"

    output: list[str] = []
    for kind, text in blocks:
        if kind.startswith("h"):
            level = min(6, int(kind[1]) + offset)
            output.append("#" * level + " " + text)
        elif kind == "raw":
            output.append(text)
        else:
            # 正文若恰好以 # 开头，避免被 Markdown 误认成标题。
            output.append("\\" + text if text.startswith("#") else text)
        output.append("")
    return "\n".join(output).strip() + "\n"


def page_markdown(
    page_no: int,
    label: str | None,
    blocks: list[tuple[str, str]],
    continued_from_prev: bool = False,
    continued_to_next: bool = False,
) -> str:
    """单页 Markdown：YAML front matter 明确物理页号，正文不混入页脚页码。"""
    front = [
        "---",
        f"page: {page_no}",
        f"printed_page_label: {json.dumps(label, ensure_ascii=False) if label else 'null'}",
        f"continued_from_prev: {str(continued_from_prev).lower()}",
        f"continued_to_next: {str(continued_to_next).lower()}",
        "---",
        "",
    ]
    return "\n".join(front) + render_markdown(blocks)




@dataclass(frozen=True)
class PageBlock:
    """One semantic unit of a page.

    ``kind`` is "paragraph", "heading" or "table"; ``level`` is meaningful only
    for headings.  Table captions/continuation notes are rendering concerns and
    must not leak into ``text`` used by AI citations.
    """

    kind: str
    text: str
    level: int = 0
    table_index: int | None = None
    continued: bool = False
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class PageExtraction:
    page_no: int
    printed_label: str | None
    blocks: list[PageBlock]
    warnings: list[str]
    compatible_radicals: int
    table_count: int


def extract_page(page, page_no: int, docx_tables: list[list[list[str]]] | None = None) -> PageExtraction:
    """Extract one PDF page into page-bound semantic blocks.

    The current implementation reuses the spike's table heuristics.  It keeps
    bbox as None until the table layout is normalised; page identity is still
    exact because it is the PDF page number.  A later bbox pass can fill the
    field without changing storage or AI contracts.
    """
    legacy_blocks, label = extract_blocks(page, page_no, docx_tables)
    blocks: list[PageBlock] = []
    table_no = 0
    for kind, text in legacy_blocks:
        if kind == "raw":
            table_no += 1
            continued = text.startswith("> 本页表格为跨页续表")
            if continued:
                # The spike put an editorial note before the table.  Strip it
                # from evidence text; page_markdown re-adds it for humans.
                text = text.split("\n\n", 1)[1] if "\n\n" in text else text
            lines = text.strip().splitlines()
            # The spike prefixed a bold table caption.  The source block is the
            # table itself; table_index lives in quality_json instead.
            if lines and lines[0].startswith("**表格 ") and len(lines) > 2 and lines[1] == "":
                lines = lines[2:]
            blocks.append(PageBlock("table", "\n".join(lines).strip(), table_index=table_no, continued=continued))
        elif kind.startswith("h"):
            blocks.append(PageBlock("heading", text.strip(), level=int(kind[1:])))
        else:
            blocks.append(PageBlock("paragraph", text.strip()))
    warnings: list[str] = []
    radicals = compat_radical_count(page)
    if radicals:
        warnings.append(f"PDF_COMPAT_RADICALS:{radicals}")
    if not any(block.text.strip() for block in blocks):
        warnings.append("EMPTY_PAGE")
    return PageExtraction(page_no, label, blocks, warnings, radicals, table_no)


def render_page_blocks(blocks: list[PageBlock], offset: int = 0, notes: bool = False) -> str:
    """Render blocks to Markdown, optionally adding human-only table notes."""
    if not blocks:
        return "> 本页未提取到正文（可能为空白页，或仅含页脚）。\n"
    output: list[str] = []
    for block in blocks:
        if block.kind == "heading":
            output.append("#" * min(6, block.level + offset) + " " + block.text)
        elif block.kind == "table":
            if notes and block.continued:
                output.append("> 本页表格为跨页续表；分页边界行可能重复。")
                output.append("")
            output.append(block.text)
        else:
            output.append("\\" + block.text if block.text.startswith("#") else block.text)
        output.append("")
    return "\n".join(output).strip() + "\n"


def page_artifact(page_no: int, label: str | None, blocks: list[PageBlock]) -> str:
    """A single-page Markdown artifact; front matter is for humans/tools, not AI."""
    front = [
        "---",
        f"page: {page_no}",
        f"printed_page_label: {json.dumps(label, ensure_ascii=False) if label else 'null'}",
        f"continued_from_prev: {str(any(block.continued for block in blocks)).lower()}",
        "---",
        "",
    ]
    return "\n".join(front) + render_page_blocks(blocks, notes=True)

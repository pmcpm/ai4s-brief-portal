from __future__ import annotations

import calendar
import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
import shutil
import subprocess

from pypdf import PdfReader

from ..config import settings
from .docx_history import (
    EXCLUDED_CATEGORIES,
    MAIN_CATEGORIES,
    OVERVIEW_PARAGRAPH_PREFIXES,
    OVERVIEW_TITLES,
    ParsedImage,
    ParsedIssue,
    ParsedItem,
    _field_value,
    _is_url,
    _normal_title,
    _parse_cover_metadata,
)
from .source_urls import join_source_urls, split_source_urls

CJK_RE = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")
ASCII_WORD_RE = re.compile(r"[A-Za-z0-9]")
BULLET_RE = re.compile(r"^[•⚫●▪■◆○·‣⁃\uf0b7\u2022\u25cf\u25aa\u25a0\u26ab\-*]\s*")
ITEM_HEAD_RE = re.compile(r"^(\d{1,3})\s*[.．、]\s*(.+)$")
TOC_DOTS_RE = re.compile(r"(?:\.\s*){3,}\d+\s*$")
PAGE_NUM_RE = re.compile(r"^[-—–\s]*\d{1,3}[-—–\s]*$")
BOLD_FONT_RE = re.compile(
    r"bold|simhei|heiti|yahei|stzhongsong|zhongsong|fzxbs|black|heavy|demi|semibold|medium|黑体|微软雅黑|华文中宋|小标宋|#E9#BB#91",
    re.I,
)
BODY_FONT_RE = re.compile(r"fangsong|simsun|songti|kaiti|kaisu|timesnewromanpsmt", re.I)


@dataclass
class _Span:
    x: float
    y: float
    size: float
    font: str
    text: str


@dataclass
class _PdfLine:
    page: int
    y: float
    x_start: float
    text: str
    font_size: float
    is_bold: bool
    is_body_font: bool
    body_left: float = 0.0


def _normalize_chars(value: str) -> str:
    return (
        value.replace("\r", "")
        .replace("\xad", "-")
        .replace("\u2011", "-")
        .replace("\u202f", " ")
        .replace("\u00a0", " ")
        .replace("\u3000", " ")
        .replace("**", "")
    )


def _smart_join(left: str, right: str) -> str:
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left
    last = left[-1]
    first = right[0]
    if last == "-" and ASCII_WORD_RE.match(first):
        # Preserve hyphenated English words/identifiers without inserting a space.
        return left + right
    if CJK_RE.match(last) or CJK_RE.match(first):
        return left + right
    if last in "（《「【([/:" or first in "）》」】)].,;:!?%":
        return left + right
    return left + " " + right


def _clean_cjk_spacing(text: str) -> str:
    text = _normalize_chars(text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    cjk = r"\u3400-\u9fff"
    # Remove stray spaces inserted by PDF kerning between CJK characters or CJK punctuation.
    text = re.sub(rf"(?<=[{cjk}]) (?=[{cjk}])", "", text)
    text = re.sub(rf"(?<=[{cjk}]) (?=[，。；：！？、）》」】])", "", text)
    text = re.sub(rf"(?<=[，。；：！？、（《「【]) (?=[{cjk}])", "", text)
    return text


def _is_bold_font(font_name: str, font_size: float) -> bool:
    if BOLD_FONT_RE.search(font_name):
        return True
    if font_size >= 13.4 and not BODY_FONT_RE.search(font_name):
        return True
    return False


def _extract_page_lines(page, page_number: int) -> list[_PdfLine]:
    spans: list[_Span] = []

    def visitor(text: str, cm, tm, font_dict, font_size):
        if not text:
            return
        cleaned = _normalize_chars(text)
        if not cleaned.strip():
            return
        try:
            # Compute user-space position so top-to-bottom ordering is consistent
            # across both Word-exported PDFs and XeLaTeX-generated PDFs.
            tx, ty = float(tm[4]), float(tm[5])
            ux = float(cm[0]) * tx + float(cm[2]) * ty + float(cm[4])
            uy = float(cm[1]) * tx + float(cm[3]) * ty + float(cm[5])
            scale_t = math.hypot(float(tm[0]), float(tm[1])) or 1.0
            scale_c = math.hypot(float(cm[0]), float(cm[1])) or 1.0
            eff_size = abs(float(font_size or 12.0)) * scale_t * scale_c
            if eff_size <= 0 or eff_size > 120:
                eff_size = abs(float(font_size or 12.0))
        except (TypeError, ValueError, IndexError):
            ux, uy, eff_size = 0.0, 0.0, 12.0
        font_name = ""
        if font_dict:
            try:
                font_name = str(font_dict.get("/BaseFont", "") or "")
            except Exception:
                font_name = ""
        spans.append(_Span(x=ux, y=uy, size=eff_size, font=font_name, text=cleaned))

    page.extract_text(visitor_text=visitor)
    if not spans:
        # Fallback to plain text extraction if visitor yields nothing.
        plain = page.extract_text() or ""
        lines = []
        for idx, raw_line in enumerate(plain.splitlines()):
            text = _clean_cjk_spacing(raw_line)
            if text:
                lines.append(_PdfLine(page=page_number, y=float(-idx * 14), x_start=0.0,
                                      text=text, font_size=12.0, is_bold=False, is_body_font=True))
        return lines

    # Group spans into visual lines by y coordinate (PDF y increases upward, so higher y is higher on page).
    spans.sort(key=lambda s: (-round(s.y, 1), s.x))
    groups: list[list[_Span]] = []
    for span in spans:
        if groups and abs(groups[-1][0].y - span.y) <= 3.2:
            groups[-1].append(span)
        else:
            groups.append([span])

    raw_lines: list[_PdfLine] = []
    for group in groups:
        group.sort(key=lambda s: s.x)
        y_avg = sum(s.y for s in group) / len(group)
        x_start = group[0].x
        joined = ""
        for idx, span in enumerate(group):
            part = span.text
            if idx == 0:
                joined = part
            else:
                prev = group[idx - 1]
                # Use gap or smart join between adjacent spans.
                joined = _smart_join(joined, part)
        text = _clean_cjk_spacing(joined)
        if not text:
            continue

        # Weight font properties by non-space character count.
        bold_chars = 0
        body_chars = 0
        total_chars = 0
        weighted_size = 0.0
        for span in group:
            n = len(span.text.strip())
            if not n:
                continue
            total_chars += n
            weighted_size += span.size * n
            if _is_bold_font(span.font, span.size):
                bold_chars += n
            if BODY_FONT_RE.search(span.font) and not BOLD_FONT_RE.search(span.font):
                body_chars += n
        avg_size = weighted_size / total_chars if total_chars else 12.0
        is_bold = (bold_chars / total_chars >= 0.45) if total_chars else False
        is_body_font = (body_chars / total_chars >= 0.45) and not is_bold if total_chars else True
        raw_lines.append(
            _PdfLine(
                page=page_number,
                y=y_avg,
                x_start=x_start,
                text=text,
                font_size=avg_size,
                is_bold=is_bold,
                is_body_font=is_body_font,
            )
        )

    # Strip standalone page numbers at the top or bottom of pages after cover.
    if page_number > 1 and raw_lines:
        if PAGE_NUM_RE.match(raw_lines[-1].text):
            raw_lines.pop()
        if raw_lines and PAGE_NUM_RE.match(raw_lines[0].text):
            raw_lines.pop(0)

    # Estimate body left margin for this page from non-bold body lines.
    body_xs = sorted(
        line.x_start
        for line in raw_lines
        if line.is_body_font and len(line.text) >= 12 and not _field_value(line.text, ("信息来源", "来源链接", "链接", "供稿人", "专利公开公告号"))
    )
    if body_xs:
        body_left = body_xs[0]
    else:
        body_left = min((line.x_start for line in raw_lines), default=0.0)
    for line in raw_lines:
        line.body_left = body_left

    return raw_lines


def _extract_pdf_lines(raw: bytes) -> tuple[list[_PdfLine], dict[int, list[ParsedImage]]]:
    try:
        reader = PdfReader(BytesIO(raw))
    except Exception as exc:
        raise ValueError("无法读取 PDF 文件") from exc
    if not reader.pages:
        raise ValueError("PDF 文件为空")

    all_lines: list[_PdfLine] = []
    page_images: dict[int, list[ParsedImage]] = {}
    for idx, page in enumerate(reader.pages, 1):
        all_lines.extend(_extract_page_lines(page, idx))
        imgs: list[ParsedImage] = []
        try:
            for img_idx, image_file in enumerate(page.images, 1):
                data = image_file.data
                if not data or len(data) < 512:
                    continue
                name = image_file.name or f"page-{idx}-img-{img_idx}.png"
                suffix = Path(name).suffix.lower()
                if suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}:
                    name = Path(name).stem + ".png"
                imgs.append(ParsedImage(relationship_id=f"p{idx}-{img_idx}", filename=name, data=data))
        except Exception:
            imgs = []
        if imgs:
            page_images[idx] = imgs
    return all_lines, page_images


def _extract_layout_lines(raw: bytes) -> list[_PdfLine]:
    """Use Poppler for PDFs whose embedded fonts lack a usable Unicode map."""
    executable = shutil.which("pdftotext")
    if not executable:
        return []
    try:
        result = subprocess.run(
            [executable, "-layout", "-enc", "UTF-8", "-", "-"],
            input=raw, capture_output=True, check=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    lines = []
    for page_number, page_text in enumerate(result.stdout.decode("utf-8", errors="replace").split("\f"), 1):
        page_lines = [(i, s) for i, s in enumerate(page_text.splitlines()) if s.strip()]
        if page_number > 1 and page_lines and PAGE_NUM_RE.fullmatch(page_lines[-1][1].strip()):
            page_lines.pop()
        if not page_lines:
            continue
        left = min(len(s) - len(s.lstrip()) for _, s in page_lines) * 5.0
        for index, raw_line in page_lines:
            start = (len(raw_line) - len(raw_line.lstrip())) * 5.0
            lines.append(_PdfLine(
                page=page_number, y=-index * 12.0, x_start=start, body_left=left,
                text=_clean_cjk_spacing(_normalize_chars(raw_line.strip())),
                font_size=12.0, is_bold=False, is_body_font=True,
            ))
    return lines


def _parse_pdf_dates(number: int, lines: list[_PdfLine]) -> tuple[date, date, str]:
    for line in lines[:25]:
        text = line.text
        matches = re.findall(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
        if matches:
            dates = []
            for match in matches:
                year, month, day = (int(part) for part in match)
                dates.append(date(year, month, min(day, calendar.monthrange(year, month)[1])))
            return dates[0], dates[-1], text
        compact = re.search(r"(20\d{2})(\d{2})(\d{2})", text)
        if compact:
            value = date(int(compact.group(1)), int(compact.group(2)), int(compact.group(3)))
            return value, value, text
    today = date.today()
    return today, today, ""


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _is_overview_heading(line: _PdfLine) -> bool:
    if TOC_DOTS_RE.search(line.text):
        return False
    compact = _compact(line.text)
    return compact in {_compact(t) for t in OVERVIEW_TITLES}


def _is_category_heading(line: _PdfLine) -> str | None:
    if TOC_DOTS_RE.search(line.text):
        return None
    compact = _compact(line.text).rstrip("：:")
    if compact in MAIN_CATEGORIES:
        # Avoid matching a sentence that just happens to equal a category name? Category names are 4-6 chars.
        if line.is_bold or line.font_size >= 13.0 or len(line.text.strip()) <= 8:
            return compact
    return None


def _is_excluded_heading(line: _PdfLine) -> bool:
    if TOC_DOTS_RE.search(line.text):
        return False
    compact = _compact(line.text).rstrip("：:")
    return compact in EXCLUDED_CATEGORIES


def _is_item_heading_start(line: _PdfLine, expected_num: int, next_is_body: bool = False) -> tuple[int, str] | None:
    if TOC_DOTS_RE.search(line.text):
        return None
    match = ITEM_HEAD_RE.match(line.text)
    if not match:
        return None
    num = int(match.group(1))
    rest = match.group(2).strip()
    if not rest:
        return None
    # Primary check: bold or larger heading font (standard in both Word and XeLaTeX briefs).
    if line.is_bold or line.font_size >= 13.0:
        return num, rest
    # Fallback for PDFs where bold font name wasn't recognized: must match expected sequential number
    # and not look like a regular indented paragraph.
    if num == expected_num and line.x_start <= line.body_left + 8.0 and len(rest) >= 4:
        return num, rest
    return None


def _is_url_continuation(text: str) -> bool:
    stripped = text.strip()
    if not stripped or CJK_RE.search(stripped):
        return False
    if " " in stripped:
        return False
    return bool(re.match(r"^[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+$", stripped))


def _is_figure_caption(line: _PdfLine) -> bool:
    text = line.text.strip()
    if not text:
        return False
    if re.match(r"^图(?:\s*\d+)?\s+\S", text) or re.match(r"^图\d+\s*\S", text):
        # Caption is usually shorter or smaller font, or ends with 示意图/图/流程等
        if line.font_size <= 11.4 or len(text) <= 80:
            return True
    return False


def _extract_highlights(lines: list[_PdfLine], toc_idx: int) -> list[str]:
    cover_end = toc_idx if toc_idx >= 0 else min(len(lines), 40)
    marker = next((i for i in range(cover_end) if _compact(lines[i].text) == "本期要目"), -1)
    if marker < 0:
        return []

    raw_hl_lines: list[_PdfLine] = []
    for line in lines[marker + 1:cover_end]:
        compact = _compact(line.text)
        if compact in {_compact(name) for name in settings.word_publishers} or compact == "目录":
            break
        if line.page > lines[marker].page and compact in {_compact(t) for t in OVERVIEW_TITLES}:
            break
        if line.text.strip():
            raw_hl_lines.append(line)

    if not raw_hl_lines:
        return []

    has_bullets = any(BULLET_RE.match(line.text) for line in raw_hl_lines)
    highlights: list[str] = []
    for line in raw_hl_lines:
        text = line.text.strip()
        if has_bullets:
            if BULLET_RE.match(text):
                cleaned = BULLET_RE.sub("", text).strip()
                if cleaned:
                    highlights.append(cleaned)
            elif highlights:
                highlights[-1] = _smart_join(highlights[-1], text)
            else:
                highlights.append(text)
        else:
            highlights.append(text)

    # Filter out stray single bullet characters or empty entries.
    return [h.strip() for h in highlights if h.strip()]


def parse_pdf(path: Path, *, raw: bytes | None = None, issue_number: int | None = None) -> ParsedIssue:
    data = raw if raw is not None else path.read_bytes()
    lines, page_images = _extract_pdf_lines(data)
    if not any(_is_overview_heading(line) or _is_category_heading(line) for line in lines):
        fallback = _extract_layout_lines(data)
        if fallback:
            lines = fallback

    cover_match = next(
        (re.search(r"第\s*(\d+)\s*期", line.text) for line in lines[:15] if re.search(r"第\s*(\d+)\s*期", line.text)),
        None,
    )
    file_match = re.search(r"第\s*(\d+)\s*期", path.name)
    if issue_number is not None:
        if cover_match and int(cover_match.group(1)) != issue_number:
            raise ValueError(f"PDF 封面期号（第{cover_match.group(1)}期）与当前期次（第{issue_number}期）不一致")
        number = issue_number
    elif cover_match:
        number = int(cover_match.group(1))
    elif file_match:
        number = int(file_match.group(1))
    else:
        raise ValueError(f"无法从 PDF 封面或文件名识别期号：{path.name}")

    period_start, period_end, display_date = _parse_pdf_dates(number, lines)
    all_texts = [line.text for line in lines]
    publishers, contacts = _parse_cover_metadata(all_texts)

    toc_idx = next((i for i, line in enumerate(lines) if _compact(line.text) == "目录"), -1)
    highlights = _extract_highlights(lines, toc_idx)

    # Find body start: first overview heading or main category heading after TOC (or after cover).
    search_start = toc_idx + 1 if toc_idx >= 0 else 0
    body_start = -1
    for i in range(search_start, len(lines)):
        if _is_overview_heading(lines[i]) or _is_category_heading(lines[i]):
            body_start = i
            break
    if body_start < 0:
        raise ValueError(f"第{number}期 PDF 未找到正文起点（动向概述或主栏目）")

    category_order: list[str] = []
    items: list[ParsedItem] = []
    overview_parts: list[str] = []
    product_intro_parts: list[str] = []
    product_statement_parts: list[str] = []
    warnings: list[str] = []

    mode = "body"
    current_category = ""
    current_item: ParsedItem | None = None
    expected_num = 1
    in_title = False
    source_section = False
    source_name_is_url = False
    page_image_queues: dict[int, list[ParsedImage]] = {p: list(imgs) for p, imgs in page_images.items()}
    body_lines = lines[body_start:]

    for idx, line in enumerate(body_lines):
        text = line.text.strip()
        if not text:
            continue
        compact = _compact(text).rstrip("：:")

        if _is_overview_heading(line):
            mode, current_category, current_item, in_title, source_section = "overview", "", None, False, False
            continue

        cat = _is_category_heading(line)
        if cat:
            mode, current_category, current_item, in_title, source_section = "body", cat, None, False, False
            expected_num = 1
            if cat not in category_order:
                category_order.append(cat)
            continue

        if _is_excluded_heading(line):
            mode, current_category, current_item, in_title, source_section = "excluded", "", None, False, False
            continue

        if compact == "产品简介":
            mode, current_category, current_item, in_title, source_section = "intro", "", None, False, False
            continue
        if compact == "产品声明":
            mode, current_category, current_item, in_title, source_section = "statement", "", None, False, False
            continue
        if compact == "编辑部":
            mode, current_category, current_item, in_title, source_section = "contacts", "", None, False, False
            continue

        if mode == "overview":
            if text in {"（请在此填入概述内容）", "(请在此填入概述内容)"}:
                continue
            starts_new = (
                not overview_parts
                or line.x_start > line.body_left + 12.0
                or any(text.startswith(prefix) for prefix in OVERVIEW_PARAGRAPH_PREFIXES)
            )
            if starts_new:
                overview_parts.append(text)
            else:
                overview_parts[-1] = _smart_join(overview_parts[-1], text)
            continue

        if mode == "intro":
            if not product_intro_parts or line.x_start > line.body_left + 12.0:
                product_intro_parts.append(text)
            else:
                product_intro_parts[-1] = _smart_join(product_intro_parts[-1], text)
            continue

        if mode == "statement":
            if not product_statement_parts or line.x_start > line.body_left + 12.0:
                product_statement_parts.append(text)
            else:
                product_statement_parts[-1] = _smart_join(product_statement_parts[-1], text)
            continue

        if mode != "body" or not current_category:
            continue

        # Check if this line starts a new numbered item.
        head = _is_item_heading_start(line, expected_num)
        if head is not None:
            num, title_text = head
            current_item = ParsedItem(category=current_category, title=title_text)
            items.append(current_item)
            expected_num = num + 1
            in_title = True
            source_section = False
            source_name_is_url = False
            continue

        if current_item is None:
            continue

        # Handle wrapped multi-line item titles.
        if in_title:
            is_meta = (
                _field_value(text, ("信息来源", "来源链接", "链接", "供稿人", "供稿人姓名", "专利公开公告号", "专利号", "论文来源")) is not None
                or text.startswith("（该论文于")
                or text.startswith("(该论文于")
            )
            if not is_meta and (line.is_bold or line.font_size >= 13.0):
                current_item.title = _smart_join(current_item.title, text)
                continue
            in_title = False

        # Figure caption line (optionally associate next image from the same page).
        if _is_figure_caption(line):
            queue = page_image_queues.get(line.page)
            if queue:
                img = queue.pop(0)
                current_item.images.append(
                    ParsedImage(
                        relationship_id=img.relationship_id,
                        filename=img.filename,
                        data=img.data,
                        caption=text,
                    )
                )
            elif current_item.images and not current_item.images[-1].caption:
                current_item.images[-1].caption = text
            continue

        # Metadata fields.
        value = _field_value(text, ("信息来源", "来源链接", "链接"))
        if value is not None:
            urls = split_source_urls(value)
            if urls:
                current_item.source_url = join_source_urls([current_item.source_url, *urls])
                if text.startswith("信息来源") and not current_item.source_name:
                    current_item.source_name = value
                    source_name_is_url = True
            elif not current_item.source_name and value:
                current_item.source_name = value
                source_name_is_url = False
            source_section = True
            continue

        if source_section and (_is_url(text) or _is_url_continuation(text)):
            if _is_url(text):
                urls = split_source_urls(text)
                if urls:
                    current_item.source_url = join_source_urls([current_item.source_url, *urls])
                    continue
            elif current_item.source_url:
                # Wrapped URL fragment (e.g. ".../foo-" + "bar" or ".../art.h" + "tml").
                existing_urls = split_source_urls(current_item.source_url)
                if existing_urls:
                    existing_urls[-1] = existing_urls[-1] + text.strip()
                    current_item.source_url = join_source_urls(existing_urls)
                    if source_name_is_url:
                        current_item.source_name = existing_urls[-1]
                    continue
        source_section = False
        source_name_is_url = False

        value = _field_value(text, ("供稿人", "供稿人姓名"))
        if value is not None:
            current_item.contributor = value
            continue

        value = _field_value(text, ("专利公开公告号", "专利授权公告号", "专利申请公布号", "专利号"))
        if value is not None:
            current_item.patent_number = value
            continue

        value = _field_value(text, ("专利来源",))
        if value is not None:
            current_item.patent_source = value
            continue

        value = _field_value(text, ("论文来源",))
        if value is not None:
            current_item.paper_venue = value
            continue

        # Body paragraph accumulation with first-line indent detection.
        if not current_item.content:
            current_item.content = text
        else:
            prev_para = current_item.content.rsplit("\n", 1)[-1]
            prev_is_paper_note = prev_para.startswith(("（该论文于", "(该论文于")) and prev_para.endswith(("）", ")"))
            curr_is_paper_note = text.startswith(("（该论文于", "(该论文于"))
            is_indented = line.x_start > line.body_left + 12.0
            if is_indented or prev_is_paper_note or curr_is_paper_note:
                current_item.content += "\n" + text
            else:
                # Join wrapped line onto current paragraph.
                head_part, sep, tail_part = current_item.content.rpartition("\n")
                joined_tail = _smart_join(tail_part, text)
                current_item.content = (head_part + sep + joined_tail) if sep else joined_tail

    if not category_order or not items:
        raise ValueError(f"第{number}期 PDF 没有解析到主栏目或条目")

    overview = "\n".join(overview_parts)
    return ParsedIssue(
        number=number,
        path=path,
        period_start=period_start,
        period_end=period_end,
        display_date_text=display_date,
        overview=overview,
        category_order=category_order,
        items=items,
        highlight_titles=highlights,
        product_intro="\n".join(product_intro_parts),
        product_statement="\n".join(product_statement_parts),
        publisher_names=publishers,
        editorial_contacts=contacts,
        warnings=warnings,
    )


def pdf_import_preview(
    raw: bytes,
    issue_number: int,
    items: list,
    categories: set[str],
    reserved_items: list | None = None,
) -> dict:
    """Parse a brief PDF and return reviewable highlights, overview, and item additions."""
    parsed = parse_pdf(Path("uploaded.pdf"), raw=raw, issue_number=issue_number)
    if not parsed.overview.strip():
        raise ValueError("未识别到动向概述，请检查 PDF 文档格式")
    if not parsed.highlight_titles or len(parsed.highlight_titles) > 10:
        raise ValueError(f"未识别到有效的本期要目，或要目超过 10 条（当前识别 {len(parsed.highlight_titles)} 条）")

    known = [(item, _normal_title(item.title)) for item in items]
    reserved = {_normal_title(item.title) for item in (reserved_items or [])}
    pdf_titles = Counter(_normal_title(row.title) for row in parsed.items)

    additions = []
    for index, row in enumerate(parsed.items):
        key = _normal_title(row.title)
        exact = [item for item, title in known if key and title == key]
        if exact:
            continue
        nearby = [
            item
            for item, title in known
            if key and title and SequenceMatcher(None, key, title).ratio() >= 0.88
        ]
        blocked = key in reserved or pdf_titles[key] > 1
        additions.append(
            {
                "index": index,
                "title": row.title,
                "category": row.category,
                "content": row.content,
                "source_name": row.source_name,
                "source_url": row.source_url,
                "contributor": row.contributor,
                "patent_number": row.patent_number,
                "paper_venue": row.paper_venue,
                "has_category": row.category in categories,
                "image_count": len(row.images),
                "blocked": blocked,
                "possible_duplicates": [{"id": item.id, "title": item.title} for item in nearby[:5]],
                "selected": not blocked and not nearby and row.category in categories,
            }
        )

    highlights = []
    for title in parsed.highlight_titles:
        key = _normal_title(title)
        exact_existing = [item for item in items if _normal_title(item.title) == key]
        partial_existing = [
            item
            for item in items
            if key and _normal_title(item.title) and (key in _normal_title(item.title) or _normal_title(item.title) in key)
        ]
        existing_candidates = exact_existing or partial_existing

        exact_pdf = [i for i, row in enumerate(parsed.items) if _normal_title(row.title) == key]
        partial_pdf = [
            i
            for i, row in enumerate(parsed.items)
            if key and _normal_title(row.title) and (key in _normal_title(row.title) or _normal_title(row.title) in key)
        ]
        close_pdf = [
            i
            for i, row in enumerate(parsed.items)
            if key and SequenceMatcher(None, key, _normal_title(row.title)).ratio() >= 0.90
        ]
        pdf_candidates = exact_pdf or partial_pdf or close_pdf
        highlights.append(
            {
                "title": title,
                "item_id": existing_candidates[0].id if len(existing_candidates) == 1 else None,
                "matches": len(existing_candidates),
                "word_index": pdf_candidates[0] if len(pdf_candidates) == 1 else None,
            }
        )

    category_counts = {cat: sum(1 for row in parsed.items if row.category == cat) for cat in parsed.category_order}
    return {
        "overview": parsed.overview,
        "highlights": highlights,
        "additions": additions,
        "category_counts": category_counts,
        "total_parsed": len(parsed.items),
        "warnings": parsed.warnings,
        "document_sha256": hashlib.sha256(raw).hexdigest(),
    }

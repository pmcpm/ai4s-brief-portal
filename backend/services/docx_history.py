from __future__ import annotations

import hashlib
from io import BytesIO
import calendar
import mimetypes
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Attachment, BriefItem, Issue, IssueHighlight
from .categories import normalized_config
from ..config import settings
from .source_urls import join_source_urls, split_source_urls


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V = "urn:schemas-microsoft-com:vml"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"w": W, "a": A, "r": R, "v": V}
MAIN_CATEGORIES = {
    "政策规划", "竞争对手动向", "竞争动向", "产业动态",
    "标准制定进展", "技术标准化", "技术动态", "研究进展",
}
EXCLUDED_CATEGORIES = {"其他技术动态", "其他研究进展", "其他科技进展"}
OVERVIEW_TITLES = {"科学基础大模型技术动向概述", "AI4Science技术动向概述", "动向概述"}
OVERVIEW_PARAGRAPH_PREFIXES = (
    "本期简报", "政策规划方面", "产业动态方面", "技术标准化方面", "技术动态方面", "研究进展方面",
)


@dataclass
class ParsedImage:
    relationship_id: str
    filename: str
    data: bytes
    caption: str = ""


@dataclass
class ParsedItem:
    category: str
    title: str
    content: str = ""
    source_name: str = ""
    source_url: str = ""
    contributor: str = ""
    patent_source: str = ""
    patent_number: str = ""
    paper_venue: str = ""
    images: list[ParsedImage] = field(default_factory=list)


@dataclass
class ParsedIssue:
    number: int
    path: Path
    period_start: date
    period_end: date
    display_date_text: str
    overview: str
    category_order: list[str]
    items: list[ParsedItem]
    highlight_titles: list[str]
    product_intro: str
    product_statement: str
    publisher_names: list[str]
    editorial_contacts: list[dict]
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        matched = _match_highlights(self.highlight_titles, self.items)
        return {
            "number": self.number,
            "filename": self.path.name,
            "categories": {c: sum(i.category == c for i in self.items) for c in self.category_order},
            "items": len(self.items),
            "images": sum(len(i.images) for i in self.items),
            "highlights": len(self.highlight_titles),
            "matched_highlights": len(matched),
            "warnings": self.warnings,
        }


@dataclass
class _Paragraph:
    text: str
    style_name: str
    image_ids: list[str]
    hyperlink_urls: list[str] = field(default_factory=list)


def _clean(value: str) -> str:
    value = value.replace("\u3000", " ").replace("**", "")
    return re.sub(r"[ \t]+", " ", value).strip()


def normalize_overview_text(value: str) -> str:
    """Repair hard wraps and OCR-like spaces while retaining real paragraphs."""
    raw_lines = [re.sub(r"[ \t\u3000]+", " ", line).strip() for line in value.replace("\r", "").split("\n")]
    joined = "".join(line for line in raw_lines if line)
    prefix_pattern = "|".join(re.escape(prefix) for prefix in OVERVIEW_PARAGRAPH_PREFIXES[1:])
    paragraphs = [part for part in re.split(rf"(?={prefix_pattern})", joined) if part]
    cleaned = []
    cjk = r"\u3400-\u9fff"
    for paragraph in paragraphs:
        paragraph = re.sub(rf"(?<=[{cjk}])\s+(?=[{cjk}])", "", paragraph)
        paragraph = re.sub(rf"(?<=[{cjk}])\s+(?=[A-Za-z0-9])", "", paragraph)
        paragraph = re.sub(rf"(?<=[A-Za-z0-9])\s+(?=[{cjk}])", "", paragraph)
        paragraph = re.sub(r"\s{2,}", " ", paragraph).strip()
        cleaned.append(paragraph)
    return "\n".join(cleaned)


def _supplemental_overview(path: Path, number: int) -> str:
    if number != 24:
        return ""
    candidates = (path.parent / "24期动向概述.txt", path.parent.parent / "24期动向概述.txt")
    source = next((candidate for candidate in candidates if candidate.is_file()), None)
    return normalize_overview_text(source.read_text(encoding="utf-8-sig")) if source else ""


def _normal_title(value: str) -> str:
    value = re.sub(r"^\s*\d+[.．、]\s*", "", _clean(value))
    value = re.sub(r"\s+", "", value).lower()
    return re.sub(r"[，。；：、,.!?！？:;（）()《》\[\]【】\-—–]", "", value)


def _style_names(zf: ZipFile) -> dict[str, str]:
    root = ET.fromstring(zf.read("word/styles.xml"))
    names = {}
    for style in root.findall("w:style", NS):
        style_id = style.get(f"{{{W}}}styleId", "")
        name = style.find("w:name", NS)
        names[style_id] = name.get(f"{{{W}}}val", "") if name is not None else ""
    return names


def _relationships(zf: ZipFile) -> dict[str, str]:
    root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
    return {
        rel.get("Id", ""): str(PurePosixPath("word") / rel.get("Target", ""))
        for rel in root.findall(f"{{{PR}}}Relationship")
        if rel.get("Target")
    }


def _paragraphs(zf: ZipFile) -> tuple[list[_Paragraph], dict[str, str]]:
    styles = _style_names(zf)
    rels = _relationships(zf)
    rel_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
    external = {rel.get("Id", ""): rel.get("Target", "")
                for rel in rel_root.findall(f"{{{PR}}}Relationship")
                if rel.get("TargetMode", "").lower() == "external"}
    root = ET.fromstring(zf.read("word/document.xml"))
    result = []
    for paragraph in root.findall(".//w:body/w:p", NS):
        text = _clean("".join(node.text or "" for node in paragraph.findall(".//w:t", NS)))
        style = paragraph.find("./w:pPr/w:pStyle", NS)
        style_id = style.get(f"{{{W}}}val", "") if style is not None else ""
        image_ids = [node.get(f"{{{R}}}embed", "") for node in paragraph.findall(".//a:blip", NS)]
        image_ids.extend(node.get(f"{{{R}}}id", "") for node in paragraph.findall(".//v:imagedata", NS))
        urls = [external.get(node.get(f"{{{R}}}id", ""), "") for node in paragraph.findall('.//w:hyperlink', NS)]
        result.append(_Paragraph(text, styles.get(style_id, style_id), [x for x in image_ids if x], [x for x in urls if x]))
    return result, rels


def _parse_dates(number: int, paragraphs: list[_Paragraph]) -> tuple[date, date, str]:
    for paragraph in paragraphs[:20]:
        text = paragraph.text
        matches = re.findall(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
        if matches:
            dates = []
            for match in matches:
                year, month, day = (int(part) for part in match)
                # Some historical covers use a nominal half-month end such as
                # Preserve the printed text while normalizing an invalid day.
                dates.append(date(year, month, min(day, calendar.monthrange(year, month)[1])))
            display = text + (f"（总第{number}期）" if number == 1 and "第" not in text else "")
            return dates[0], dates[-1], display
        compact = re.search(r"(20\d{2})(\d{2})(\d{2})", text)
        if compact:
            value = date(int(compact.group(1)), int(compact.group(2)), int(compact.group(3)))
            return value, value, text
    raise ValueError(f"第{number}期未找到封面日期")


def _field_value(text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        match = re.match(rf"^{label}\s*[：:]\s*(.*)$", text)
        if match:
            return match.group(1).strip()
    return None


def _is_url(value: str) -> bool:
    return bool(re.match(r"https?://", value, re.I))


def _is_heading(style_name: str, level: int) -> bool:
    compact = style_name.lower().replace(" ", "")
    return compact.startswith(f"heading{level}")


def _parse_cover_metadata(texts: list[str]) -> tuple[list[str], list[dict]]:
    publishers = [name for name in settings.word_publishers if name in texts]
    contacts: list[dict] = []
    for text in texts:
        match = re.fullmatch(r"(联系人|单位|电话)\s*[：:]\s*(.+)", text)
        if not match:
            continue
        label, value = match.groups()
        if label == "联系人":
            contacts.append({"name": value.strip(), "organization": "", "phone": ""})
        elif contacts:
            contacts[-1]["organization" if label == "单位" else "phone"] = value.strip()
    return publishers, contacts


def parse_docx(path: Path, *, raw: bytes | None = None, issue_number: int | None = None) -> ParsedIssue:
    number_match = re.search(r"第(\d+)期", path.name)
    if not number_match and issue_number is None:
        raise ValueError(f"无法从文件名识别期号：{path.name}")
    number = issue_number if issue_number is not None else int(number_match.group(1))
    with ZipFile(BytesIO(raw) if raw is not None else path) as zf:
        paragraphs, relationships = _paragraphs(zf)
        period_start, period_end, display_date = _parse_dates(number, paragraphs)
        texts = [p.text for p in paragraphs if p.text]
        publishers, contacts = _parse_cover_metadata(texts)

        toc_start = next((i for i, p in enumerate(paragraphs) if p.text.replace(" ", "") == "目录"), -1)
        body_start = next((i for i, p in enumerate(paragraphs) if i > toc_start and (
            _is_heading(p.style_name, 1) or p.text in OVERVIEW_TITLES
        )), -1)
        if body_start < 0:
            raise ValueError(f"第{number}期未找到正文起点")

        highlights = []
        marker = next((i for i, p in enumerate(paragraphs[:toc_start]) if p.text == "本期要目"), -1)
        if marker >= 0:
            for paragraph in paragraphs[marker + 1:toc_start]:
                if paragraph.text in settings.word_publishers:
                    break
                if paragraph.text:
                    highlights.append(paragraph.text)

        category_order: list[str] = []
        items: list[ParsedItem] = []
        overview_parts: list[str] = []
        product_intro_parts: list[str] = []
        product_statement_parts: list[str] = []
        mode = "body"
        current_category = ""
        current_item: ParsedItem | None = None
        pending_images: list[ParsedImage] = []
        warnings: list[str] = []
        source_section = False

        for paragraph in paragraphs[body_start:]:
            text = paragraph.text
            heading1 = _is_heading(paragraph.style_name, 1)
            heading2 = _is_heading(paragraph.style_name, 2)
            if text in OVERVIEW_TITLES:
                mode, current_category, current_item = "overview", "", None
                continue
            if text.rstrip("：:") in MAIN_CATEGORIES and (heading1 or not current_category):
                mode, current_category, current_item = "body", text.rstrip("：:"), None
                if current_category not in category_order:
                    category_order.append(current_category)
                continue
            if text.rstrip("：:") in EXCLUDED_CATEGORIES:
                mode, current_category, current_item = "excluded", "", None
                continue
            if text.rstrip("：:") == "产品简介":
                mode, current_category, current_item = "intro", "", None
                continue
            if text.rstrip("：:") == "产品声明":
                mode, current_category, current_item = "statement", "", None
                continue
            if mode == "overview":
                if text and text not in {"（请在此填入概述内容）", "(请在此填入概述内容)"}:
                    overview_parts.append(text)
                continue
            if mode == "intro":
                if text:
                    product_intro_parts.append(text)
                continue
            if mode == "statement":
                if text:
                    product_statement_parts.append(text)
                continue
            if mode != "body" or not current_category:
                continue
            if heading2 and text:
                title = re.sub(r"^\s*\d+[.．、]\s*", "", text).strip()
                current_item = ParsedItem(category=current_category, title=title)
                items.append(current_item)
                pending_images = []
                source_section = False
                continue
            if current_item is None:
                continue
            if paragraph.image_ids:
                for relationship_id in paragraph.image_ids:
                    target = relationships.get(relationship_id)
                    if not target or target not in zf.namelist():
                        warnings.append(f"图片关系无法读取：{relationship_id}")
                        continue
                    pending_images.append(ParsedImage(relationship_id, PurePosixPath(target).name, zf.read(target)))
                current_item.images.extend(pending_images)
                pending_images = []
            if not text:
                continue
            if re.match(r"^图\s*\d+", text) and current_item.images:
                current_item.images[-1].caption = text
                continue
            value = _field_value(text, ("信息来源", "来源链接", "链接"))
            if value is not None:
                urls = split_source_urls(value) + paragraph.hyperlink_urls
                if urls:
                    current_item.source_url = join_source_urls([current_item.source_url, *urls])
                    if text.startswith("信息来源") and not current_item.source_name:
                        current_item.source_name = value
                elif not current_item.source_name and value:
                    current_item.source_name = value
                source_section = True
                continue
            if source_section and (_is_url(text) or paragraph.hyperlink_urls):
                urls = split_source_urls(text) + paragraph.hyperlink_urls
                if urls:
                    current_item.source_url = join_source_urls([current_item.source_url, *urls])
                    continue
            source_section = False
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
            current_item.content += ("\n" if current_item.content else "") + text

    if not category_order or not items:
        raise ValueError(f"第{number}期没有解析到主栏目或条目")
    overview = "\n".join(overview_parts)
    if not overview and raw is None:
        overview = _supplemental_overview(path, number)
    return ParsedIssue(
        number=number, path=path.resolve(), period_start=period_start, period_end=period_end,
        display_date_text=display_date, overview=overview, category_order=category_order,
        items=items, highlight_titles=highlights, product_intro="\n".join(product_intro_parts),
        product_statement="\n".join(product_statement_parts), publisher_names=publishers,
        editorial_contacts=contacts, warnings=warnings,
    )


def parse_history(directory: Path) -> list[ParsedIssue]:
    files = list(directory.glob("*.docx"))
    parsed = [parse_docx(path) for path in files]
    parsed.sort(key=lambda issue: issue.number)
    numbers = [issue.number for issue in parsed]
    if numbers != list(range(1, 25)):
        raise ValueError(f"历史DOCX期号不完整：{numbers}")
    return parsed


def _match_highlights(titles: list[str], items: list[ParsedItem]) -> list[int]:
    normalized = [_normal_title(item.title) for item in items]
    matches = []
    for title in titles:
        target = _normal_title(title)
        exact = next((i for i, value in enumerate(normalized) if value == target), None)
        if exact is None:
            exact = next((i for i, value in enumerate(normalized) if target in value or value in target), None)
        if exact is not None and exact not in matches:
            matches.append(exact)
    return matches


def import_parsed_issue(session: Session, parsed: ParsedIssue) -> Issue:
    settings.ensure_dirs()
    issue = session.scalar(select(Issue).where(Issue.number == parsed.number))
    if issue is None:
        issue = Issue(
            number=parsed.number, period_start=parsed.period_start, period_end=parsed.period_end,
            source_start=parsed.period_start, source_end=parsed.period_end,
        )
        session.add(issue)
        session.flush()
    for item in session.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id)).all():
        item.is_active = False

    document_target = settings.documents_dir / f"issue-{parsed.number}.docx"
    shutil.copy2(parsed.path, document_target)
    issue.period_start, issue.period_end = parsed.period_start, parsed.period_end
    issue.source_start, issue.source_end = parsed.period_start, parsed.period_end
    issue.overview = parsed.overview
    issue.overview_source = "legacy"
    issue.category_order = parsed.category_order
    issue.category_config = normalized_config(parsed.category_order)
    category_keys = {entry["name"]: entry["key"] for entry in issue.category_config}
    issue.source_kind = "docx"
    issue.source_document_path = str(document_target.resolve())
    issue.source_document_name = parsed.path.name
    issue.display_date_text = parsed.display_date_text
    issue.publisher_names = parsed.publisher_names
    issue.editorial_contacts = parsed.editorial_contacts
    issue.product_intro = parsed.product_intro
    issue.product_statement = parsed.product_statement
    issue.status = "published"
    issue.published_at = issue.published_at or datetime.utcnow()

    db_items: list[BriefItem] = []
    base_time = datetime.combine(parsed.period_end, datetime.min.time())
    for position, parsed_item in enumerate(parsed.items, 1):
        record_id = f"docx-{parsed.number}-{position}"
        item = session.scalar(select(BriefItem).where(BriefItem.feishu_record_id == record_id))
        values = {
            "issue_id": issue.id, "dynamic_id": record_id, "category": parsed_item.category,
            "category_key": category_keys.get(parsed_item.category, ""),
            "classification_source": "docx", "source_kind": "docx", "title": parsed_item.title,
            "content": parsed_item.content, "source_name": parsed_item.source_name,
            "source_url": parsed_item.source_url, "contributor": parsed_item.contributor,
            "patent_source": parsed_item.patent_source, "patent_number": parsed_item.patent_number,
            "paper_venue": parsed_item.paper_venue, "submitted_at": base_time + timedelta(seconds=position),
            "feishu_updated_at": None, "is_active": True,
        }
        if item is None:
            item = BriefItem(feishu_record_id=record_id, **values)
            session.add(item)
            session.flush()
        else:
            protected = set(item.manual_overrides or [])
            for key, value in values.items():
                if key not in protected:
                    setattr(item, key, value)
            if item.manual_deleted:
                item.is_active = False
        db_items.append(item)
        existing = {a.file_token: a for a in item.attachments}
        seen_tokens = set()
        item_dir = settings.attachments_dir / f"issue-{parsed.number}" / f"item-{position}"
        item_dir.mkdir(parents=True, exist_ok=True)
        for image_index, image in enumerate(parsed_item.images, 1):
            digest = hashlib.sha256(image.data).hexdigest()
            token = f"docx-{parsed.number}-{position}-{image.relationship_id}-{digest[:12]}"
            seen_tokens.add(token)
            suffix = Path(image.filename).suffix.lower() or ".png"
            target = item_dir / f"image-{image_index}{suffix}"
            target.write_bytes(image.data)
            mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            attachment = existing.get(token)
            if attachment is None:
                attachment = Attachment(item_id=item.id, file_token=token, filename=image.filename)
                session.add(attachment)
            attachment.local_path = str(target.resolve())
            attachment.mime_type = mime
            attachment.sha256 = digest
            attachment.caption = image.caption
        for token, attachment in existing.items():
            if token.startswith("docx-") and token not in seen_tokens:
                session.delete(attachment)

    session.execute(delete(IssueHighlight).where(IssueHighlight.issue_id == issue.id))
    for position, item_index in enumerate(_match_highlights(parsed.highlight_titles, parsed.items), 1):
        session.add(IssueHighlight(issue_id=issue.id, item_id=db_items[item_index].id, position=position))
    session.flush()
    return issue


def import_history(session: Session, directory: Path, dry_run: bool = False) -> list[dict]:
    parsed_issues = parse_history(directory)
    summaries = [issue.summary() for issue in parsed_issues]
    bad = [s for s in summaries if s["highlights"] and s["matched_highlights"] < max(1, s["highlights"] // 2)]
    if bad:
        raise ValueError("要目匹配率过低：" + ", ".join(f"第{x['number']}期" for x in bad))
    if not dry_run:
        for parsed in parsed_issues:
            import_parsed_issue(session, parsed)
    return summaries

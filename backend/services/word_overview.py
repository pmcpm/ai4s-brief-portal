from io import BytesIO
from pathlib import Path
from difflib import SequenceMatcher
import hashlib
import re
from collections import Counter
from zipfile import BadZipFile, ZipFile

from ..config import settings
from .docx_history import MAIN_CATEGORIES, EXCLUDED_CATEGORIES, OVERVIEW_TITLES, _normal_title, _paragraphs, parse_docx


def parse_word_overview(raw: bytes, items: list) -> dict:
    """Extract cover highlights and the body overview without altering records."""
    try:
        with ZipFile(BytesIO(raw)) as doc:
            if sum(info.file_size for info in doc.infolist()) > 60 * 1024 * 1024:
                raise ValueError("Word 解压后超过 60MB")
            paragraphs, _ = _paragraphs(doc)
    except (BadZipFile, KeyError) as exc:
        raise ValueError("无法读取 DOCX 文件") from exc
    toc = next((i for i, p in enumerate(paragraphs) if p.text.replace(' ', '') == '目录'), -1)
    marker = next((i for i, p in enumerate(paragraphs[:toc if toc >= 0 else len(paragraphs)]) if p.text == '本期要目'), -1)
    if toc < 0 or marker < 0:
        raise ValueError("未找到本期要目或目录，请检查文档格式")
    titles = []
    for p in paragraphs[marker + 1:toc]:
        if p.text in settings.word_publishers:
            break
        if p.text:
            titles.append(p.text)
    if not titles or len(titles) > 10:
        raise ValueError("未识别到有效的本期要目，或要目超过 10 条")
    start = next((i for i, p in enumerate(paragraphs[toc + 1:], toc + 1) if p.text in OVERVIEW_TITLES), -1)
    if start < 0:
        raise ValueError("未找到正文中的动向概述")
    parts = []
    for p in paragraphs[start + 1:]:
        if p.text.rstrip('：:') in MAIN_CATEGORIES | EXCLUDED_CATEGORIES | {'产品简介', '产品声明'}:
            break
        if p.text and p.text not in {'（请在此填入概述内容）', '(请在此填入概述内容)'}:
            parts.append(p.text)
    if not parts:
        raise ValueError("动向概述为空，请检查文档")
    matches = []
    for title in titles:
        key = _normal_title(title)
        exact = [item for item in items if _normal_title(item.title) == key]
        partial = [item for item in items if key and _normal_title(item.title) and (key in _normal_title(item.title) or _normal_title(item.title) in key)]
        candidates = exact or partial
        matches.append({'title': title, 'item_id': candidates[0].id if len(candidates) == 1 else None,
                        'matches': len(candidates)})
    return {'overview': '\n'.join(parts), 'highlights': matches}


def verify_word_issue(raw: bytes, issue_number: int) -> None:
    with ZipFile(BytesIO(raw)) as document:
        paragraphs, _ = _paragraphs(document)
    cover = next((re.search(r'第\s*(\d+)\s*期', p.text) for p in paragraphs[:10]
                  if re.search(r'第\s*(\d+)\s*期', p.text)), None)
    if cover and int(cover.group(1)) != issue_number:
        raise ValueError('Word 封面期号与当前期次不一致')


def word_import_preview(raw: bytes, issue_number: int, items: list, categories: set[str], reserved_items: list | None = None) -> dict:
    """Return reviewable proposed additions without writing the document or data."""
    base = parse_word_overview(raw, items)
    verify_word_issue(raw, issue_number)
    parsed = parse_docx(Path('uploaded.docx'), raw=raw, issue_number=issue_number)
    known = [(item, _normal_title(item.title)) for item in items]
    reserved = {_normal_title(item.title) for item in (reserved_items or [])}
    word_titles = Counter(_normal_title(row.title) for row in parsed.items)
    additions = []
    for index, row in enumerate(parsed.items):
        key = _normal_title(row.title)
        exact = [item for item, title in known if key and title == key]
        if exact:
            continue
        nearby = [item for item, title in known if key and title and SequenceMatcher(None, key, title).ratio() >= .88]
        blocked = key in reserved or word_titles[key] > 1
        additions.append({'index': index, 'title': row.title, 'category': row.category,
                          'has_category': row.category in categories, 'image_count': len(row.images),
                          'blocked': blocked,
                          'possible_duplicates': [{'id': item.id, 'title': item.title} for item in nearby[:5]],
                          'selected': not blocked and not nearby and row.category in categories})
    for h in base['highlights']:
        key = _normal_title(h['title'])
        exact = [i for i, row in enumerate(parsed.items) if _normal_title(row.title) == key]
        partial = [i for i, row in enumerate(parsed.items) if key and _normal_title(row.title)
                   and (key in _normal_title(row.title) or _normal_title(row.title) in key)]
        close = [i for i, row in enumerate(parsed.items) if key and
                 SequenceMatcher(None, key, _normal_title(row.title)).ratio() >= .90]
        candidates = exact or partial or close
        h['word_index'] = candidates[0] if len(candidates) == 1 else None
    base['additions'] = additions
    base['document_sha256'] = hashlib.sha256(raw).hexdigest()
    return base

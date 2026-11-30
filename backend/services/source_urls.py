"""Parse multiple source URLs without changing the existing database schema."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

_START = re.compile(r'(?<![?=&])https?://', re.IGNORECASE)
_MAX_SOURCE_LENGTH = 2000


def split_source_urls(value: str) -> list[str]:
    text = value or ''
    starts = list(_START.finditer(text))
    result: list[str] = []
    for i, match in enumerate(starts):
        part = text[match.start():starts[i + 1].start() if i + 1 < len(starts) else len(text)]
        part = re.split(r'[\s；<>"\']', part, maxsplit=1)[0].rstrip(';，,。')
        semicolon = part.find(';')
        if semicolon >= 0 and ('?' not in part or part.index('?') > semicolon):
            part = part[:semicolon]
        try:
            parsed = urlsplit(part)
            if parsed.scheme.lower() not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
                continue
        except ValueError:
            continue
        if part not in result:
            result.append(part)
    return result


def join_source_urls(urls: list[str]) -> str:
    values = list(dict.fromkeys(url for value in urls for url in split_source_urls(value)))
    result = '\n'.join(values)
    if len(result) > _MAX_SOURCE_LENGTH:
        raise ValueError('来源链接总长度不能超过 2000 字符')
    return result


def validate_source_urls(value: str) -> str:
    urls = split_source_urls(value)
    remainder = value
    for url in sorted(urls, key=len, reverse=True):
        remainder = remainder.replace(url, '')
    if value and (not urls or re.sub(r'[\s;；,，。]', '', remainder)):
        raise ValueError('来源链接包含无效内容，请逐条检查')
    return join_source_urls(urls)

from __future__ import annotations

import re


_TERMINAL_PUNCTUATION = set("。！？；：.!?;:…")
_CLOSING_MARKS = set("”’）》】」』)]}")


def ensure_paragraph_punctuation(value: str) -> str:
    """Add a Chinese full stop when a submitted paragraph has no terminator."""
    paragraph = value.strip()
    if not paragraph:
        return ""
    index = len(paragraph) - 1
    while index >= 0 and paragraph[index] in _CLOSING_MARKS:
        index -= 1
    if index >= 0 and paragraph[index] in _TERMINAL_PUNCTUATION:
        return paragraph
    return paragraph + "。"


def body_paragraphs(value: str) -> list[str]:
    """Preserve explicit Feishu line breaks as paragraphs and repair punctuation."""
    normalized = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\u2028", "\n").replace("\u2029", "\n")
    return [
        ensure_paragraph_punctuation(re.sub(r"[ \t\u3000]+", " ", line).strip())
        for line in normalized.split("\n")
        if line.strip()
    ]


def normalize_body_content(value: str) -> str:
    return "\n".join(body_paragraphs(value))

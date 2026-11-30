from __future__ import annotations

import re

import httpx

from ..config import settings
from .model_config import post_chat

CATEGORIES = ("政策规划", "产业动态", "技术标准化", "技术动态", "研究进展")


def classify(title: str, content: str, categories: tuple[str, ...] | list[str] | None = None) -> str | None:
    allowed = tuple(categories or CATEGORIES)
    prompt = "请将下列科学基础大模型快报严格分类为以下一个类别：" + "、".join(allowed)
    try:
        data, _ = post_chat({
            "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [
                {"role": "system", "content": prompt + "。只输出类别名称。"},
                {"role": "user", "content": f"标题：{title}\n正文：{content[:3000]}"},
            ],
        }, timeout=90)
    except RuntimeError:
        return None
    answer = data["choices"][0]["message"]["content"].strip()
    for category in allowed:
        if re.search(re.escape(category), answer):
            return category
    return None

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import BriefItem, Issue
from .categories import normalized_config
from .ai_endpoints import allowed_ai_endpoint
from .model_config import post_chat

STYLE_GUIDANCE = """风格要求：总起句概括本期覆盖范围；随后每个栏目使用一个连续段落，先概括总体趋势，再选取代表性事件或成果，并在输入提供依据时写出关键数据、机构及意义判断。条目较多时可提高代表性项目、论文、专利或标准的信息密度，但不要逐条罗列。"""


def build_system_prompt(category_order: list[str]) -> str:
    names = "、".join(category_order)
    transitions = "；".join(f"“{name}方面，……”" for name in category_order)
    return f"""你是《科学基础大模型技术动向简报》的资深编辑。请根据用户提供的本期快报条目，撰写“动向概述”，而不是逐条摘要。
只能使用输入中出现的事实，不得补充外部知识、猜测因果或创造数字。相同事件合并，同一机构的相关成果可归纳为主线。优先选择有战略意义或明确数据支撑的代表性内容。
本期栏目按顺序为：{names}。只能使用这些栏目名称，不得增加、删除、改名或改变顺序。
输出一个严格 JSON 对象，不要 Markdown 代码块或任何解释文字，格式为：
{{"opening":"本期总起句","sections":[{{"category":"栏目名称","overview":"该栏目连续段落","supporting_item_ids":[1,2]}}]}}
opening 用一句话说明本期覆盖的栏目和科学基础大模型主题；sections 必须按上述顺序且每个栏目恰好一段。各段分别使用 {transitions} 的形式衔接。不要写链接、项目符号、小标题或输入之外的事实。
{STYLE_GUIDANCE}"""


class OverviewError(RuntimeError):
    pass


def _extract_json(content: str) -> dict:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise OverviewError("Qwen未返回JSON对象")
    try:
        value = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise OverviewError(f"Qwen JSON解析失败：{exc.msg}") from exc
    if not isinstance(value, dict):
        raise OverviewError("Qwen返回结果不是JSON对象")
    return value


def _item_score(item: BriefItem) -> tuple[int, int, int, int]:
    text = f"{item.title} {item.content}"
    facts = len(re.findall(r"\d+(?:\.\d+)?\s*(?:%|亿|万|万余|亿美元|万元|倍|项|家|篇|条|参数|年)", text))
    identifiers = sum(bool(getattr(item, field, "")) for field in ("paper_english_title", "paper_venue", "paper_institution", "patent_number", "source_name"))
    return facts, identifiers, min(len(item.content or ""), 1800), -item.id


def _truncate(text: str, limit: int = 1400) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    # Keep both the framing and conclusion/data-heavy tail.
    head = int(limit * 0.72)
    return text[:head] + "……" + text[-(limit - head - 1):]


def build_payload(issue: Issue, items: list[BriefItem]) -> tuple[dict, dict[str, list[int]]]:
    configured = [entry["name"] for entry in normalized_config(issue.category_config or issue.category_order)]
    populated = {item.category for item in items}
    order = [category for category in configured if category in populated]
    if not order:
        order = list(dict.fromkeys(item.category for item in items if item.category != "待分类"))
    grouped: dict[str, list[BriefItem]] = defaultdict(list)
    for item in items:
        if item.category in order:
            grouped[item.category].append(item)
    selected: dict[str, list[BriefItem]] = {}
    for category in order:
        rows = sorted(grouped[category], key=_item_score, reverse=True)
        limit = 25 if len(rows) >= 30 else (20 if len(rows) >= 12 else max(3, len(rows)))
        selected[category] = rows[:limit]
    def make_item(item: BriefItem) -> dict:
        return {
            "id": item.id, "category": item.category, "title": item.title,
            "content": _truncate(item.content), "source_name": item.source_name,
            "source_url": item.source_url, "contributor": item.contributor,
            "patent_number": item.patent_number, "paper_english_title": item.paper_english_title,
            "paper_publish_time": item.paper_publish_time, "paper_institution": item.paper_institution,
            "paper_venue": item.paper_venue,
            "submitted_at": item.submitted_at.isoformat() if item.submitted_at else None,
        }
    payload = {
        "issue_number": issue.number,
        "period_start": issue.period_start.isoformat(), "period_end": issue.period_end.isoformat(),
        "category_order": order,
        "categories": [{"category": category, "item_count": len(grouped[category]),
                        "selected_item_count": len(selected[category]),
                        "items": [make_item(i) for i in selected[category]]} for category in order],
    }
    return payload, {c: [i.id for i in selected[c]] for c in order}


def validate_result(result: dict, category_order: list[str], valid_ids: set[int]) -> tuple[str, dict[str, list[int]]]:
    opening = result.get("opening")
    sections = result.get("sections")
    if not isinstance(opening, str) or not 20 <= len(opening) <= 180:
        raise OverviewError("opening长度不合格")
    if not isinstance(sections, list) or [s.get("category") for s in sections] != category_order:
        raise OverviewError("栏目顺序或栏目数量不合格")
    paragraphs: list[str] = []
    support: dict[str, list[int]] = {}
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get("overview"), str):
            raise OverviewError("栏目段落格式不合格")
        paragraph = re.sub(r"^#+\s*|[`*_]", "", section["overview"]).strip()
        if len(paragraph) < 50:
            raise OverviewError(f"{section.get('category')}段落过短")
        ids = section.get("supporting_item_ids", [])
        if not isinstance(ids, list) or any(not isinstance(i, int) or i not in valid_ids for i in ids):
            raise OverviewError(f"{section.get('category')}支撑条目ID无效")
        paragraphs.append(paragraph)
        support[section["category"]] = ids
    text = "\n".join([opening.strip(), *paragraphs])
    if len(text) < 500 or len(text) > 6000:
        raise OverviewError("概述总长度不合格")
    return text, support


def generate_overview(issue: Issue, items: list[BriefItem]) -> dict:
    payload, selected_ids = build_payload(issue, items)
    if not payload["category_order"]:
        raise OverviewError("本期没有可用于生成概述的已分类条目")
    valid_ids = {item["id"] for category in payload["categories"] for item in category["items"]}
    user_prompt = "请严格按照要求返回JSON。以下是本期输入数据：\n" + json.dumps(payload, ensure_ascii=False)
    request_payload = {"messages": [{"role": "system", "content": build_system_prompt(payload["category_order"])},
                            {"role": "user", "content": user_prompt}],
              "stream": False, "temperature": 0.15, "max_tokens": 8000,
              "chat_template_kwargs": {"enable_thinking": False}}
    try:
        data, _ = post_chat(request_payload, timeout=settings.qwen_timeout_seconds)
    except RuntimeError as exc:
        raise OverviewError(str(exc)) from exc
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise OverviewError("Qwen响应缺少choices.message.content") from exc
    result = _extract_json(content)
    overview, support = validate_result(result, payload["category_order"], valid_ids)
    return {"overview": overview, "supporting_items": support, "selected_items": selected_ids,
            "raw_length": len(content), "input_stats": {"items": sum(len(c["items"]) for c in payload["categories"]),
                                                           "characters": len(user_prompt)}}


def apply_generation(issue: Issue, generated: dict, *, candidate: bool) -> None:
    if candidate:
        issue.overview_candidate = generated["overview"]
        issue.overview_candidate_supporting_items = generated["supporting_items"]
    else:
        issue.overview = generated["overview"]
        issue.overview_supporting_items = generated["supporting_items"]
        issue.overview_source = "qwen"
        issue.overview_generated_at = datetime.utcnow()
        issue.overview_generation_error = ""

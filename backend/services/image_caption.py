from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

from ..config import settings
from .model_config import chat_endpoint, llm_configs


def fallback_image_caption(title: str) -> str:
    """Produce a useful caption without copying an entire brief headline."""
    match = re.search(r"《([^》]{2,100})》", title or "")
    subject = match.group(1).strip() if match else re.sub(
        r"^(?:.+?)(?:公开专利|发布|发表|推出)", "", title or ""
    ).strip(" ：:，,。")
    subject = subject or "本条快报相关内容"
    return f"{subject[:80]}示意图"


def _clean_caption(value: str, title: str) -> str:
    caption = str(value or "").strip().strip("`\"'“”")
    caption = re.sub(r"^(?:图片?题注|题注|图名)\s*[：:]\s*", "", caption)
    caption = caption.splitlines()[0].strip().rstrip("。") if caption else ""
    if not caption or len(caption) > 100:
        return fallback_image_caption(title)
    return caption


def generate_image_caption(title: str, content: str, image_path: str | Path) -> str:
    """Ask the configured Qwen vision model for a concise content-aware caption."""
    path = Path(image_path)
    providers = llm_configs()
    if not path.is_file() or not providers:
        return fallback_image_caption(title)
    prompt = (
        "请结合图片本身、快报标题和正文，为图片生成一个准确简洁的中文题注。"
        "只输出题注，不要编号，不要引号，不要句号，不要直接照抄整条快报标题；"
        "优先说明图中展示的方法、系统、流程或对象，控制在50个汉字以内。\n"
        f"快报标题：{title}\n快报正文：{(content or '')[:2000]}"
    )
    for provider in providers:
        try:
            with path.open("rb") as image, httpx.Client(timeout=settings.qwen_timeout_seconds) as client:
                response = client.post(
                chat_endpoint(provider.base_url),
                headers={"Authorization": f"Bearer {provider.api_key}"} if provider.api_key else {},
                data={
                    "model": provider.model,
                    "messages": json.dumps([{"role": "user", "content": prompt}], ensure_ascii=False),
                    "enable_thinking": "false",
                },
                files={"file": (path.name, image)},
            )
                response.raise_for_status()
                value = response.json()["choices"][0]["message"].get("content", "")
                return _clean_caption(value, title)
        except Exception:
            continue
    # Caption generation must never make attachment import or PDF publishing fail.
    return fallback_image_caption(title)

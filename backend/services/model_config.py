from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, perf_counter
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import AIModelConfig

SLOTS = ("llm_primary", "llm_fallback", "embedding")
_cache: tuple[float, dict[str, "RuntimeModelConfig"]] | None = None


@dataclass(frozen=True)
class RuntimeModelConfig:
    slot: str
    base_url: str
    api_key: str
    model: str
    enabled: bool = True


def _env_defaults() -> dict[str, RuntimeModelConfig]:
    return {
        "llm_primary": RuntimeModelConfig("llm_primary", settings.llm_base_url, settings.llm_api_key,
                                           settings.llm_model, True),
        "llm_fallback": RuntimeModelConfig("llm_fallback", settings.qwen_base_url, settings.qwen_api_key,
                                            settings.qwen_model, True),
        "embedding": RuntimeModelConfig("embedding", settings.embedding_base_url, settings.embedding_api_key,
                                         settings.embedding_model, True),
    }


def seed_model_configs(session: Session) -> None:
    defaults = _env_defaults()
    for slot in SLOTS:
        if session.get(AIModelConfig, slot) is None:
            value = defaults[slot]
            session.add(AIModelConfig(slot=slot, base_url=value.base_url, api_key=value.api_key,
                                      model=value.model, enabled=value.enabled))
    session.flush()


def invalidate_model_config_cache() -> None:
    global _cache
    _cache = None


def runtime_configs() -> dict[str, RuntimeModelConfig]:
    global _cache
    now = monotonic()
    if _cache and now - _cache[0] < 5:
        return _cache[1]
    values = _env_defaults()
    # Tests use one shared in-memory SQLite connection. Opening a second
    # session here would interfere with the caller's transaction.
    if settings.database_url in {"sqlite:///:memory:", "sqlite+pysqlite:///:memory:"}:
        return values
    try:
        with SessionLocal() as session:
            for row in session.query(AIModelConfig).all():
                values[row.slot] = RuntimeModelConfig(row.slot, row.base_url or "", row.api_key or "",
                                                       row.model or "", bool(row.enabled))
    except SQLAlchemyError:
        pass
    _cache = (now, values)
    return values


def llm_configs() -> list[RuntimeModelConfig]:
    result: list[RuntimeModelConfig] = []
    seen: set[tuple[str, str]] = set()
    for slot in ("llm_primary", "llm_fallback"):
        cfg = runtime_configs()[slot]
        identity = (cfg.base_url.rstrip("/"), cfg.model)
        if cfg.enabled and all((cfg.base_url, cfg.model)) and valid_model_endpoint(cfg.base_url) and identity not in seen:
            result.append(cfg)
            seen.add(identity)
    return result


def embedding_config() -> RuntimeModelConfig:
    return runtime_configs()["embedding"]


def valid_model_endpoint(url: str) -> bool:
    """Accept any network provider while still rejecting malformed/non-HTTP URLs."""
    try:
        parsed = urlsplit((url or "").strip())
        return parsed.scheme.lower() in {"http", "https"} and bool(parsed.hostname)
    except ValueError:
        return False


def chat_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions"


def embedding_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/embeddings"):
        return base
    return base + "/embeddings" if base.endswith("/v1") else base + "/v1/embeddings"


class ChatOutputError(ValueError):
    """An unusable model response, with a message safe to show in the admin UI."""


def post_chat(
    payload: dict[str, Any], *, timeout: float | None = None,
    parse_response: Callable[[dict], dict] | None = None,
    prefer_json: bool = False,
    retry_invalid_message: str = "",
) -> tuple[dict, RuntimeModelConfig]:
    last_error: Exception | None = None
    failures: list[str] = []
    configs = iter(llm_configs())
    retry_config: RuntimeModelConfig | None = None
    while True:
        cfg = next(configs, None)
        repairing = cfg is None
        if repairing:
            if retry_config is None:
                break
            cfg, retry_config = retry_config, None

        slot = f"{cfg.slot}（格式重试）" if repairing else cfg.slot
        request_payload = dict(payload)
        request_payload["model"] = cfg.model
        request_payload.setdefault("chat_template_kwargs", {"enable_thinking": False})
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        if repairing:
            request_payload["messages"] = [
                *request_payload["messages"],
                {"role": "user", "content": retry_invalid_message},
            ]
        try:
            endpoint = chat_endpoint(cfg.base_url)
            request_timeout = timeout or settings.qwen_timeout_seconds
            if prefer_json:
                request_payload["response_format"] = {"type": "json_object"}
            response = httpx.post(endpoint, headers=headers, json=request_payload, timeout=request_timeout)
            if prefer_json and response.status_code in {400, 422}:
                # Some OpenAI-compatible providers reject the optional JSON response format.
                request_payload.pop("response_format")
                response = httpx.post(endpoint, headers=headers, json=request_payload, timeout=request_timeout)
            response.raise_for_status()
            body = response.json()
            return (parse_response(body) if parse_response else body), cfg
        except ChatOutputError as exc:
            last_error = exc
            failures.append(f"{slot}：{exc}")
            if retry_invalid_message and not repairing:
                retry_config = cfg
        except (httpx.HTTPError, ValueError) as exc:
            last_error = exc
            if parse_response:
                if isinstance(exc, httpx.HTTPStatusError):
                    detail = f"接口 HTTP {exc.response.status_code}"
                elif isinstance(exc, httpx.HTTPError):
                    detail = f"接口请求失败（{type(exc).__name__}）"
                else:
                    detail = "接口响应不是合法 JSON"
                failures.append(f"{slot}：{detail}")
    if parse_response:
        raise RuntimeError("快报模型未返回可用结果：" + ("，".join(failures) or "未配置可用模型")) from last_error
    raise RuntimeError(f"主模型和备用模型均调用失败：{type(last_error).__name__ if last_error else '未配置'}") from last_error


def masked_key(value: str) -> str:
    if not value:
        return ""
    return "••••••••" + value[-4:] if len(value) > 4 else "••••••••"


def public_config(row: AIModelConfig) -> dict:
    return {"slot": row.slot, "base_url": row.base_url or "", "model": row.model or "",
            "enabled": bool(row.enabled), "has_api_key": bool(row.api_key),
            "api_key_masked": masked_key(row.api_key or ""),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None}


def test_config(cfg: RuntimeModelConfig) -> dict:
    if not cfg.enabled:
        raise ValueError("该配置未启用")
    if not valid_model_endpoint(cfg.base_url):
        raise ValueError("Base URL 必须是合法的 HTTP 或 HTTPS 地址")
    started = perf_counter()
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    if cfg.slot == "embedding":
        response = httpx.post(embedding_endpoint(cfg.base_url), headers=headers,
                              json={"model": cfg.model, "input": "模型连接测试", "encoding_format": "float"},
                              timeout=settings.qwen_timeout_seconds)
        response.raise_for_status()
        body = response.json()
        dimension = len(body["data"][0]["embedding"])
        return {"ok": True, "latency_ms": round((perf_counter() - started) * 1000),
                "response_model": body.get("model", ""), "dimension": dimension}
    response = httpx.post(chat_endpoint(cfg.base_url), headers=headers, json={
        "model": cfg.model, "messages": [{"role": "user", "content": "仅回复 OK"}],
        "temperature": 0, "max_tokens": 16, "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }, timeout=settings.qwen_timeout_seconds)
    response.raise_for_status()
    body = response.json()
    content = str(body["choices"][0]["message"].get("content", "")).strip()
    if not content:
        raise ValueError("模型返回内容为空")
    return {"ok": True, "latency_ms": round((perf_counter() - started) * 1000),
            "response_model": body.get("model", ""), "preview": content[:80]}

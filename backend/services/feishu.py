from __future__ import annotations

import hashlib
import mimetypes
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import httpx

from ..config import settings
from .source_urls import join_source_urls, split_source_urls

CN_TZ = timezone(timedelta(hours=8))


def _rich_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_rich_text(part) for part in value)
    if isinstance(value, dict):
        return str(value.get("text") or value.get("name") or "")
    return str(value)


def rich_text(value: Any) -> str:
    # Feishu may represent a manual line break as its own rich-text segment.
    # Only trim the complete field: trimming every segment used to erase those
    # newlines and join two intended paragraphs into one.
    return _rich_text(value).strip()


def url_value(value: Any) -> tuple[str, str]:
    if isinstance(value, str):
        urls = split_source_urls(value)
        return "", join_source_urls(urls) if urls else value
    parts = value if isinstance(value, list) else [value]
    labels, candidates = [], []
    for part in parts:
        if isinstance(part, dict):
            labels.append(str(part.get("text") or part.get("name") or ""))
            candidates.append(str(part.get("link") or ""))
        elif part is not None:
            labels.append(str(part))
    label = "".join(labels)
    candidates.extend([label, *labels])
    return label, join_source_urls(candidates)


def timestamp(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    return datetime.fromtimestamp(int(value) / 1000, tz=CN_TZ).replace(tzinfo=None)


class FeishuClient:
    base_url = "https://open.feishu.cn/open-apis"

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=60, follow_redirects=True)
        self._token = ""

    def authenticate(self) -> str:
        if not settings.feishu_app_id or not settings.feishu_app_secret:
            raise RuntimeError("缺少 FEISHU_APP_ID 或 FEISHU_APP_SECRET")
        response = self.client.post(
            f"{self.base_url}/auth/v3/tenant_access_token/internal",
            json={"app_id": settings.feishu_app_id, "app_secret": settings.feishu_app_secret},
        )
        response.raise_for_status()
        data = response.json()
        if data.get("code") != 0:
            raise RuntimeError(f"飞书鉴权失败：{data.get('msg')}")
        self._token = data["tenant_access_token"]
        return self._token

    @property
    def headers(self) -> dict[str, str]:
        if not self._token:
            self.authenticate()
        return {"Authorization": f"Bearer {self._token}"}

    def records(self) -> list[dict]:
        if not settings.feishu_app_token or not settings.feishu_table_id:
            raise RuntimeError("缺少飞书多维表格配置")
        url = (
            f"{self.base_url}/bitable/v1/apps/{settings.feishu_app_token}"
            f"/tables/{settings.feishu_table_id}/records/search"
        )
        items, page_token = [], None
        while True:
            params: dict[str, Any] = {"page_size": 500}
            if page_token:
                params["page_token"] = page_token
            response = self.client.post(url, headers=self.headers, params=params, json={})
            response.raise_for_status()
            payload = response.json()
            if payload.get("code") != 0:
                raise RuntimeError(f"读取飞书记录失败：{payload.get('msg')}")
            items.extend(payload.get("data", {}).get("items", []))
            if not payload.get("data", {}).get("has_more"):
                return items
            page_token = payload["data"]["page_token"]

    def create_record(self, fields: dict[str, Any]) -> dict:
        if not settings.feishu_app_token or not settings.feishu_table_id:
            raise RuntimeError("缺少飞书多维表格配置")
        url = (
            f"{self.base_url}/bitable/v1/apps/{settings.feishu_app_token}"
            f"/tables/{settings.feishu_table_id}/records"
        )
        response = self.client.post(url, headers={**self.headers, "Content-Type": "application/json"}, json={"fields": fields})
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise RuntimeError(f"新增飞书记录失败：{payload.get('msg')}")
        return payload.get("data", {}).get("record") or {}

    def record(self, record_id: str) -> dict:
        if not settings.feishu_app_token or not settings.feishu_table_id:
            raise RuntimeError("缺少飞书多维表格配置")
        url = (
            f"{self.base_url}/bitable/v1/apps/{settings.feishu_app_token}"
            f"/tables/{settings.feishu_table_id}/records/{record_id}"
        )
        response = self.client.get(url, headers=self.headers)
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise RuntimeError(f"读取飞书记录失败：{payload.get('msg')}")
        return payload.get("data", {}).get("record") or {}

    def update_record(self, record_id: str, fields: dict[str, Any]) -> dict:
        if not settings.feishu_app_token or not settings.feishu_table_id:
            raise RuntimeError("缺少飞书多维表格配置")
        url = (
            f"{self.base_url}/bitable/v1/apps/{settings.feishu_app_token}"
            f"/tables/{settings.feishu_table_id}/records/{record_id}"
        )
        response = self.client.put(url, headers={**self.headers, "Content-Type": "application/json"}, json={"fields": fields})
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise RuntimeError(f"更新飞书记录失败：{payload.get('msg')}")
        return payload.get("data", {}).get("record") or {}

    def download_attachment(self, attachment: dict, target_dir: Path) -> tuple[str, str, str]:
        target_dir.mkdir(parents=True, exist_ok=True)
        token = attachment.get("file_token", "")
        filename = Path(attachment.get("name") or token or "attachment.bin").name
        lookup_url = attachment.get("tmp_url")
        if lookup_url:
            lookup = self.client.get(lookup_url, headers=self.headers)
        else:
            lookup = self.client.get(
                f"{self.base_url}/drive/v1/medias/batch_get_tmp_download_url",
                headers=self.headers,
                params={"file_tokens": token},
            )
        lookup.raise_for_status()
        lookup_payload = lookup.json()
        if lookup_payload.get("code") != 0:
            raise RuntimeError(f"获取附件临时下载地址失败：{lookup_payload.get('msg')}")
        entries = lookup_payload.get("data", {}).get("tmp_download_urls", [])
        download_url = next((entry.get("tmp_download_url") for entry in entries if entry.get("file_token") == token), None)
        if not download_url:
            raise RuntimeError("飞书未返回附件临时下载地址")
        response = self.client.get(download_url)
        response.raise_for_status()
        content = response.content
        digest = hashlib.sha256(content).hexdigest()
        path = target_dir / f"{digest[:12]}_{filename}"
        path.write_bytes(content)
        mime = response.headers.get("content-type") or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return str(path), digest, mime

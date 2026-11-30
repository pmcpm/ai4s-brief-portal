from __future__ import annotations

from urllib.parse import quote

from ..base import Adapter, CollectorError, date_text, flatten, text
from ..client import Client

API = "http://zspt.hunandex.com/api"
SOURCE_PAGE = "http://zspt.hunandex.com/notice"
PAGE_SIZE = 100
HEADERS = {"platform": "admin"}


class HunanAdapter(Adapter):
    code = "hunan"
    name = "湖南省"
    source_page = SOURCE_PAGE
    detail_workers = 2

    def key(self, row: dict) -> str:
        return text(row.get("registerNo"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = client.get_json(f"{API}/register/pageCert?pageNum=1&pageSize={PAGE_SIZE}", headers=HEADERS)
        if not first.get("success"):
            raise CollectorError("湖南列表接口失败")
        total = int(first.get("totalRecords") or 0)
        pages = int(first.get("totalPages") or 0)
        rows = list(first.get("data") or [])
        for page in range(2, pages + 1):
            body = client.get_json(f"{API}/register/pageCert?pageNum={page}&pageSize={PAGE_SIZE}", headers=HEADERS)
            rows.extend(body.get("data") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"湖南列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = client.get_json(f"{API}/register/detail/{quote(self.key(row))}", headers=HEADERS)
        if not body.get("success"):
            raise CollectorError("湖南详情接口失败")
        detail = body.get("data")
        return detail if isinstance(detail, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        raw = flatten("列表", row, {})
        if detail is not None:
            flatten("详情", detail, raw)
        raw.update({
            "登记号": self.key(row),
            "证书编号": text(row.get("certNo")),
            "数据名称": text(row.get("registerName")),
            "登记主体": text(row.get("subjectName")),
            "证书状态": text(row.get("certStatus")),
            "证书发布日期": date_text(row.get("publishDate")),
            "详情页": f"{SOURCE_PAGE}?registerNo={quote(self.key(row))}",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

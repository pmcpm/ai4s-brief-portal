from __future__ import annotations

from ..base import Adapter, CollectorError, flatten, text, collect_incremental
from ..client import Client

ORIGIN = "https://webs.bjidex.com"
API = f"{ORIGIN}/api/dstp/data-asset-server/web/intellectual-property-info"
SOURCE_PAGE = f"{ORIGIN}/sys-bsc-home/#/bscConsole/intellectualProperty/infoPublicity?action=2"
PAGE_SIZE = 100
HEADERS = {"Origin": ORIGIN, "Referer": f"{ORIGIN}/"}


class BeijingAdapter(Adapter):
    code = "beijing"
    name = "北京市"
    source_page = SOURCE_PAGE
    detail_workers = 3
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("id"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = client.post_json(f"{API}/publicInformation",
                                 {"state": "2", "pageNum": 1, "pageSize": PAGE_SIZE}, headers=HEADERS)
        if first.get("code") != 200:
            raise CollectorError(f"北京列表接口异常：{first.get('code')}")
        data = first.get("data") or {}
        total = int((data.get("pageInfo") or {}).get("total") or 0)
        rows = list(data.get("list") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = client.post_json(f"{API}/publicInformation",
                                        {"state": "2", "pageNum": page, "pageSize": PAGE_SIZE}, headers=HEADERS)
                return (body.get("data") or {}).get("list") or []
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        for page in range(2, pages + 1):
            body = client.post_json(f"{API}/publicInformation",
                                    {"state": "2", "pageNum": page, "pageSize": PAGE_SIZE}, headers=HEADERS)
            rows.extend((body.get("data") or {}).get("list") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"北京列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = client.get_json(f"{API}/info", params={"id": self.key(row)}, headers=HEADERS)
        if body.get("code") != 200:
            raise CollectorError(f"北京详情接口异常：{body.get('code')}")
        detail = body.get("data")
        return detail if isinstance(detail, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        raw = flatten("列表", row, {})
        if detail is not None:
            flatten("详情", detail, raw)
        detail = detail or {}
        raw.update({
            "source_id": self.key(row),
            "证书编号": text(detail.get("certificateCode") or row.get("certificateCode")),
            "登记编号": text(detail.get("code") or row.get("code")),
            "数据集合名称": text(detail.get("name") or row.get("name")),
            "登记主体": text(row.get("regName") or detail.get("tenantName")),
            "登记日期": text(detail.get("checkTime") or row.get("checkTime")),
            "状态": text(row.get("stateName") or detail.get("stateName")),
            "数据来源": text(detail.get("sourceName")),
            "所属行业": text(detail.get("industry")),
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

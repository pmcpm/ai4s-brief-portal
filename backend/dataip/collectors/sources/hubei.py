from __future__ import annotations

from ..base import Adapter, CollectorError, flatten, text, collect_incremental
from ..client import Client

ROOT = "https://dpr.hubei-data.com"
LIST_API = f"{ROOT}/v2/order/filterPublicNotice"
DETAIL_API = f"{ROOT}/v2/order/publicNoticeDetail"
SOURCE_PAGE = f"{ROOT}/publicity"
PAGE_SIZE = 100
KIND = {10: "企业数据登记", 20: "公共数据登记", 30: "他项权利登记", 40: "数据资产登记", 50: "国家数据产权登记"}
STATE = {10: "草稿", 15: "待受理", 20: "已受理驳回", 30: "待审查", 45: "待公示", 50: "公示中",
         55: "公示挂起", 60: "已异议终止", 65: "待制证", 70: "待发证", 75: "已完成", 80: "已作废"}


class HubeiAdapter(Adapter):
    code = "hubei"
    name = "湖北省"
    source_page = SOURCE_PAGE
    detail_workers = 2
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("id"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        def page_body(page: int):
            return {"filter": {"reg_kinds": [10, 20, 30, 50]}, "page": {"page": page, "per_page": PAGE_SIZE}}

        first = client.post_json(LIST_API, page_body(1), headers={"Accept": "application/json"})
        meta = first.get("page") or {}
        total = int(meta.get("total_record") or 0)
        pages = int(meta.get("total_page") or 0)
        rows = list(first.get("list") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = client.post_json(LIST_API, page_body(page), headers={"Accept": "application/json"})
                return body.get("list") or []
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        for page in range(2, pages + 1):
            body = client.post_json(LIST_API, page_body(page), headers={"Accept": "application/json"})
            rows.extend(body.get("list") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"湖北列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = client.post_json(DETAIL_API, {"id": self.key(row)}, headers={"Accept": "application/json"})
        detail = body.get("body")
        return detail if isinstance(detail, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        list_body = row.get("body") if isinstance(row.get("body"), dict) else {}
        detail = detail or {}
        user = detail.get("user_info") if isinstance(detail.get("user_info"), dict) else {}
        raw = flatten("列表", row, {})
        if detail:
            flatten("详情", detail, raw)
        raw.update({
            "source_id": self.key(row),
            "申请流水号": text(detail.get("code") or list_body.get("code")),
            "登记数据名称": text(detail.get("name") or list_body.get("name")),
            "登记主体": text(user.get("name") or detail.get("company_name") or list_body.get("company_name")),
            "登记类型": KIND.get(detail.get("reg_kind") or list_body.get("reg_kind"), ""),
            "公告状态": STATE.get(detail.get("state") or list_body.get("order_state"), ""),
            "公告开始时间": text(detail.get("verify_time") or list_body.get("verify_time")),
            "公告结束时间": text(detail.get("public_notice_time") or list_body.get("public_notice_time")),
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

from __future__ import annotations

from ..base import Adapter, CollectorError, flatten, text
from ..client import Client

ORIGIN = "http://data.snippc.com"
API = f"{ORIGIN}/prod-api/system/tCertRegist/listApp"
SOURCE_PAGE = f"{ORIGIN}/registrationPublicity"
PAGE_SIZE = 100
STATUSES = (("8", "证书公告"), ("10", "撤销公告"))
HEADERS = {"Accept": "application/json", "Referer": SOURCE_PAGE}


class ShaanxiAdapter(Adapter):
    code = "shaanxi"
    name = "陕西省"
    source_page = SOURCE_PAGE
    supports_detail = False

    def key(self, row: dict) -> str:
        return f"{row.get('_status')}:{row.get('id')}"

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        rows: list[dict] = []
        total = 0
        for status, notice in STATUSES:
            first = client.get_json(
                f"{API}?pageNum=1&pageSize={PAGE_SIZE}&certStatusList={status}", headers=HEADERS)
            current_total = int(first.get("total") or 0)
            page_rows = list(first.get("rows") or [])
            pages = max(1, (current_total + PAGE_SIZE - 1) // PAGE_SIZE)
            for page in range(2, pages + 1):
                body = client.get_json(
                    f"{API}?pageNum={page}&pageSize={PAGE_SIZE}&certStatusList={status}", headers=HEADERS)
                page_rows.extend(body.get("rows") or [])
            unique = {str(row.get("id")) for row in page_rows}
            if not limit and len(unique) != current_total:
                raise CollectorError(f"陕西{notice}校验失败：接口 {current_total}，唯一 {len(unique)}")
            for row in page_rows:
                row = dict(row)
                row["_status"] = status
                row["_notice"] = notice
                rows.append(row)
            total += current_total
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        return rows, total

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        raw = flatten("详情", row, {})
        holder = (row.get("registrantInfoFirst") or row.get("submitUserName")
                  or row.get("applicantName") or row.get("registrantName") or "")
        raw.update({
            "source_id": self.key(row),
            "数据知识产权名称": text(row.get("name")),
            "登记主体": text(holder),
            "数据登记申请号": text(row.get("registApplyNumber")),
            "证书编号": text(row.get("certificateNo")),
            "证书号码": text(row.get("certificateNumber")),
            "公告类型": text(row.get("_notice")),
            "公告状态": text(row.get("_notice")),
            "公告开始时间": text(row.get("pubStartTime")),
            "公告结束时间": text(row.get("pubEndTime")),
            "详情页链接": f"{SOURCE_PAGE}?id={row.get('id')}",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

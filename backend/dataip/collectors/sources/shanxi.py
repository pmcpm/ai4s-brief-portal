from __future__ import annotations

from urllib.parse import quote

from ..base import Adapter, CollectorError, flatten, text
from ..client import Client

API = "https://zwfwpt.sxzwfw.gov.cn:10012/ZSCQAPI"
LIST_API = f"{API}/declaration/licenses/list"
DETAIL_API = f"{API}/declaration/licenses/detail"
SOURCE_PAGE = "https://zwfwpt.sxzwfw.gov.cn:10012/licenses"
PAGE_SIZE = 1000
HEADERS = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}


class ShanxiAdapter(Adapter):
    code = "shanxi"
    name = "山西省"
    source_page = SOURCE_PAGE
    detail_workers = 2

    def key(self, row: dict) -> str:
        raw = text(row.get("licenseId"))
        return raw if raw.startswith("'") else "'" + raw

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        payload = {"current": 1, "size": PAGE_SIZE, "searchStr": ""}
        first = client.post_json(LIST_API, payload, headers=HEADERS)
        if first.get("code") != 200:
            raise CollectorError(f"山西列表接口异常：{first.get('code')}")
        data = first.get("data") or {}
        total = int(data.get("totalNum") or 0)
        rows = list(data.get("list") or [])
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        for page in range(2, pages + 1):
            body = client.post_json(LIST_API, {"current": page, "size": PAGE_SIZE, "searchStr": ""}, headers=HEADERS)
            rows.extend((body.get("data") or {}).get("list") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"山西列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        code = text(row.get("licenseCode"))
        if not code:
            return None
        body = client.get_json(f"{DETAIL_API}?licenseCode={quote(code)}", headers=HEADERS)
        if body.get("code") != 200:
            raise CollectorError(f"山西详情接口异常：{body.get('code')}")
        detail = body.get("data")
        return detail if isinstance(detail, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        detail = detail or {}
        raw = flatten("列表", row, {})
        if detail:
            flatten("详情", detail, raw)
        state = detail.get("licenseState", row.get("licenseState"))
        code = text(row.get("licenseCode") or detail.get("licenseCode"))
        raw.update({
            "license_id": self.key(row),
            "证书编号": code,
            "登记号": text(detail.get("registrationNum")),
            "数据知识产权名称": text(detail.get("intellectualProName") or row.get("intellectualProName")),
            "登记主体": text(detail.get("registrationSubject") or row.get("applicantName")),
            "申请人": text(detail.get("applicantName") or row.get("applicantName")),
            "申请日期": text(detail.get("applicantDate") or row.get("applicantDate")),
            "登记日期": text(detail.get("certificateDate") or row.get("certificateDate")),
            "证书状态代码": text(state),
            "证书状态": "已签章" if str(state) == "1" else "未知",
            "详情页URL": f"{SOURCE_PAGE}Details?licenseCode={quote(code)}",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

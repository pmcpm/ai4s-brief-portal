from __future__ import annotations

from ..base import Adapter, CollectorError, flatten, text, collect_incremental
from ..client import Client

API = "https://ip.ah-amr.cn:10091/api-registration/v1/registrationApplicationForm"
DETAIL_PAGE = "https://ip.ah-amr.cn:10087/registerAnnouncementDetail"
PAGE_SIZE = 100
HEADERS = {"Authorization": "Basic d2ViYXBwOjEyMzQ1Ng==", "Accept": "application/json"}


class AnhuiAdapter(Adapter):
    code = "anhui"
    name = "安徽省"
    source_page = "https://ip.ah-amr.cn:10087/registerAnnouncement"
    detail_workers = 2
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("baseId"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = client.get_json(f"{API}/proclamationListPageNew?pageNum=1&pageSize={PAGE_SIZE}", headers=HEADERS)
        if first.get("code") != 0:
            raise CollectorError(f"安徽列表接口异常：{first.get('code')}")
        obj = first.get("obj") or {}
        total = int(obj.get("totalCount") or 0)
        rows = list(obj.get("content") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = client.get_json(f"{API}/proclamationListPageNew?pageNum={page}&pageSize={PAGE_SIZE}", headers=HEADERS)
                return (body.get("obj") or {}).get("content") or []
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        for page in range(2, pages + 1):
            body = client.get_json(f"{API}/proclamationListPageNew?pageNum={page}&pageSize={PAGE_SIZE}", headers=HEADERS)
            rows.extend((body.get("obj") or {}).get("content") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"安徽列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = client.get_json(f"{API}/info/{self.key(row)}", headers=HEADERS)
        if body.get("code") != 0:
            raise CollectorError(f"安徽详情接口异常：{body.get('code')}")
        detail = body.get("obj")
        return detail if isinstance(detail, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        detail = dict(detail or {})
        detail.pop("detailsAll", None)
        cert = detail.get("certInfo") if isinstance(detail.get("certInfo"), dict) else {}
        raw = flatten("列表", row, {})
        if detail:
            flatten("详情", detail, raw)
        raw.update({
            "source_id": self.key(row),
            "登记编号": text(detail.get("registerCode") or row.get("registerCode")),
            "证书编号": text(cert.get("certificateNumber")),
            "数据知识产权名称": text(detail.get("dataName") or row.get("dataName")),
            "申请主体": text(detail.get("creatorName") or row.get("creatorName")),
            "登记状态": text(row.get("stateText") or "登记成功"),
            "登记日期": text(cert.get("issuingTime") or detail.get("issuingTime") or ""),
            "登记有效期止": text(cert.get("validityPeriodTime")),
            "所属行业": text(detail.get("industry")),
            "详情页链接": f"{DETAIL_PAGE}?id={self.key(row)}&state=2",
            "当前可见": "是",
            "来源页面": self.source_page,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

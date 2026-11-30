from __future__ import annotations

import time

from ..base import Adapter, CollectorError, date_text, flatten, text, collect_incremental
from ..client import Client

BASE = "https://www.zjip.org.cn"
LIST_API = f"{BASE}/v1/system/noticeList"
DETAIL_API = f"{BASE}/v1/system/noticeDetail"
SOURCE_PAGE = f"{BASE}/"
PAGE_SIZE = 100
HEADERS = {"Accept": "application/json", "Referer": SOURCE_PAGE,
           "User-Agent": "Mozilla/5.0 (compatible; ZhejiangPublicDataResearch/1.0)"}


class ZhejiangAdapter(Adapter):
    code = "zhejiang"
    name = "浙江省"
    source_page = SOURCE_PAGE
    detail_workers = 3
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("id"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        def page_data(page: int) -> dict:
            body = client.get_json(f"{LIST_API}?page={page}&pageSize={PAGE_SIZE}&opsList=3%2C4%2C10", headers=HEADERS)
            if body.get("code") != 0:
                raise CollectorError(f"浙江列表接口异常：{body.get('code')}")
            return body.get("data") or {}

        first = page_data(1)
        total = int(first.get("totalSize") or 0)
        first_rows = list(first.get("elements") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            return collect_incremental(self, first_rows, lambda page: page_data(page).get("elements") or [],
                                       total, PAGE_SIZE)

        collected: dict[str, dict] = {}
        no_progress = 0
        for _ in range(1, 6):
            data = page_data(1)
            total = max(total, int(data.get("totalSize") or 0))
            pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            before = len(collected)
            for row in data.get("elements") or []:
                collected[self.key(row)] = row
            for page in range(2, pages + 1):
                for row in page_data(page).get("elements") or []:
                    collected[self.key(row)] = row
                if limit and len(collected) >= limit:
                    break
                time.sleep(0.04)
            gained = len(collected) - before
            if limit or len(collected) >= total:
                break
            no_progress = no_progress + 1 if gained == 0 else 0
            if no_progress >= 2:
                break
        rows = list(collected.values())
        if limit:
            rows = rows[:limit]
        if not limit and len(collected) != total:
            raise CollectorError(f"浙江列表校验失败：接口 {total}，多轮并集 {len(collected)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = client.get_json(f"{DETAIL_API}?noticeId={self.key(row)}", headers=HEADERS)
        if body.get("code") != 0:
            raise CollectorError(f"浙江详情接口异常：{body.get('code')}")
        data = body.get("data")
        return data if isinstance(data, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        detail = detail or {}
        reg = detail.get("regDetailVO") if isinstance(detail.get("regDetailVO"), dict) else {}
        raw = flatten("列表", row, {})
        if reg:
            flatten("详情", reg, raw)
        raw.update({
            "source_id": self.key(row),
            "登记编号": text(reg.get("dataRegNo") or row.get("dataRegNo")),
            "全国登记号": text(reg.get("nationalRegNo")),
            "证书编号": text(reg.get("nationalCertificateNo")),
            "数据知识产权名称": text(reg.get("dataRegName") or row.get("dataRegName")),
            "申请人": text(reg.get("userSubject") or row.get("dataUserName")),
            "申请时间": date_text(reg.get("dataRegApplyTime") or row.get("dataApplyTime")),
            "登记日期": date_text(reg.get("nationalAuthDate") or reg.get("dataRegAuditTime") or detail.get("dataAuditTime")),
            "登记有效期止": date_text(reg.get("dataRegAuditEndTime")),
            "更新时间": date_text(reg.get("updateTime") or row.get("updateTime")),
            "所属行业": text(reg.get("dataRegIndustry")),
            "行业细类": text(reg.get("dataRegIndustryCategories")),
            "数据来源": text(reg.get("dataRegOrigin")),
            "数据格式": text(reg.get("dataRegFormat")),
            "数据规模": text(reg.get("dataRegNums") or reg.get("dataScale")),
            "数据单位": text(reg.get("dataUnit")),
            "更新频次": text(reg.get("dataRegUpdateRate")),
            "应用场景": text(reg.get("dataRegDesc")),
            "页面显示状态": text(row.get("dataRegOpName")),
            "详情页URL": f"{BASE}/home/announce/trends/{self.key(row)}",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

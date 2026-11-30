from __future__ import annotations

from ..base import Adapter, CollectorError, date_text, flatten, text, collect_incremental
from ..client import Client

BASE = "https://sjdj.sist.org.cn"
API = f"{BASE}/dev-api/business/cert"
SOURCE_PAGE = "https://sjdj.sist.org.cn/cqdj/#/zscx"
PAGE_SIZE = 100
HEADERS = {"Accept": "application/json, text/plain, */*", "Referer": f"{BASE}/cqdj/", "Origin": BASE}


class ShenzhenAdapter(Adapter):
    code = "shenzhen"
    name = "广东省深圳市"
    source_page = SOURCE_PAGE
    supports_detail = False
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("id"))

    def business_key(self, row: dict) -> str:
        return text(row.get("certNo"))

    def legacy_business_key(self, raw: dict) -> str:
        return text(raw.get("证书编号"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = client.get_json(f"{API}/certList?pageNum=1&pageSize={PAGE_SIZE}", headers=HEADERS)
        total = int(first.get("total") or 0)
        rows = list(first.get("rows") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = client.get_json(f"{API}/certList?pageNum={page}&pageSize={PAGE_SIZE}", headers=HEADERS)
                return body.get("rows") or []
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        for page in range(2, pages + 1):
            body = client.get_json(f"{API}/certList?pageNum={page}&pageSize={PAGE_SIZE}", headers=HEADERS)
            rows.extend(body.get("rows") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"深圳列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        regist = row.get("tdataRegistVo") if isinstance(row.get("tdataRegistVo"), dict) else {}
        org = regist.get("orgBo") if isinstance(regist.get("orgBo"), dict) else {}
        personal = regist.get("personalBo") if isinstance(regist.get("personalBo"), dict) else {}
        raw = flatten("列表", {k: v for k, v in row.items() if k != "tdataRegistVo"}, {})
        if regist:
            flatten("详情", regist, raw)
        holder = text(row.get("companyName") or org.get("name") or personal.get("name"))
        scale = text(regist.get("structureScale"))
        unit = text(regist.get("structureScaleUnit"))
        raw.update({
            "source_id": self.key(row),
            "证书编号": text(row.get("certNo")),
            "数据登记号": text(regist.get("code") or regist.get("registNo")),
            "数据名称": text(regist.get("name")),
            "登记主体": holder,
            "登记日期": date_text(regist.get("registDate") or row.get("certIssuDate")),
            "证书状态": "有效" if int(row.get("enable") or 0) == 1 else "失效",
            "数据来源": text(regist.get("sourceType")),
            "数据格式": text(regist.get("dataFormat")),
            "数据规模": f"{scale}{unit}" if scale else "",
            "更新频率": text(regist.get("updateRate")),
            "数据简介": text(regist.get("dataContentDesc") or regist.get("applicationScope")),
            "应用场景": text(regist.get("applicationScope")),
            "处理规则": text(regist.get("dealRulesDetail") or regist.get("dealRules")),
            "存证平台": text(regist.get("storePlatform")),
            "公示开始时间": date_text(regist.get("publicityStartTime")),
            "公示结束时间": date_text(regist.get("publicityEndTime")),
            "证书有效期至": date_text(regist.get("validUntil") or row.get("certInvalidDate")),
            "所属行业": text(regist.get("nationalIndustry")),
            "详情页URL": f"https://sjdj.sist.org.cn/cqdj/#/zsxq?id={self.key(row)}",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

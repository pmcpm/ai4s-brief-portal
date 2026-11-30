from __future__ import annotations

import json

from ..base import Adapter, CollectorError, flatten, text
from ..client import Client

URL = "https://sjdj.sipa.sh.gov.cn/cnipaUser/pub/home/registerAnnounce"
PAGE_SIZE = 30
PRODUCT_TYPES = {"2": "数据加工产品", "3": "数据技术算法（数据应用场景）", "4": "数据加工集合"}


class ShanghaiAdapter(Adapter):
    code = "shanghai"
    name = "上海市"
    source_page = "https://sjdj.sipa.sh.gov.cn/#/home/view/publicNotice"
    supports_detail = False

    def key(self, row: dict) -> str:
        return text(row.get("applicationMainRecordId"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        page = 1
        rows: list[dict] = []
        total = None
        while True:
            payload = {"data": json.dumps({"pNum": page, "pSize": PAGE_SIZE})}
            body = client.post_form(URL, payload)
            if body.get("code") != "E0" or not isinstance(body.get("data", {}).get("list"), list):
                raise CollectorError("上海接口响应异常")
            data = body["data"]
            current_total = int(data.get("total") or 0)
            if total is None:
                total = current_total
            elif current_total != total:
                raise CollectorError("上海分页过程中总数发生变化")
            rows.extend(data["list"])
            if len(rows) >= (limit or total):
                break
            if len(data["list"]) == 0:
                raise CollectorError("上海分页出现空页")
            page += 1
            if page > 1000:
                raise CollectorError("上海分页异常")
        if limit:
            rows = rows[:limit]
        unique = {text(row.get("applicationMainRecordId")) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"上海列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, int(total or 0)

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        raw = dict(row)
        visible = text(row.get("当前可见") or "是")
        raw.update({
            "source_id": self.key(row),
            "数据名称": text(row.get("dataProductNameZh")),
            "申请人名称": text(row.get("applicantPeopleNameZh")),
            "登记主体": text(row.get("applicantPeopleNameZh")),
            "公示开始日期": text(row.get("publicityStartDateStr")),
            "公示结束日期": text(row.get("publicityEndDateStr")),
            "登记日期": text(row.get("publicityStartDateStr")),
            "状态": "登记公示",
            "当前可见": "是" if visible.lower() not in ("否", "false", "0", "不可见") else "否",
            "产品类型": PRODUCT_TYPES.get(str(row.get("dataProductType", "")), ""),
            "来源页面": self.source_page,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

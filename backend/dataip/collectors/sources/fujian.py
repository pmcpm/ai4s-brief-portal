from __future__ import annotations

from ..base import Adapter, CollectorError, flatten, text, collect_incremental
from ..client import Client

BASE = "http://175.42.33.217:40241"
LIST_API = f"{BASE}/api/biz/home/open/registerPage"
DETAIL_API = f"{BASE}/api/biz/home/open/registerDetail"
SOURCE_PAGE = f"{BASE}/home2"
PAGE_SIZE = 100


class FujianAdapter(Adapter):
    code = "fujian"
    name = "福建省"
    source_page = SOURCE_PAGE
    detail_workers = 3
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("id"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = client.get_json(f"{LIST_API}?current=1&size={PAGE_SIZE}&sortField=applyDate&sortOrder=DESCEND")
        data = first.get("data") or {}
        total = int(data.get("total") or 0)
        pages = int(data.get("pages") or 0)
        rows = list(data.get("records") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = client.get_json(f"{LIST_API}?current={page}&size={PAGE_SIZE}&sortField=applyDate&sortOrder=DESCEND")
                return (body.get("data") or {}).get("records") or []
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        for page in range(2, pages + 1):
            body = client.get_json(f"{LIST_API}?current={page}&size={PAGE_SIZE}&sortField=applyDate&sortOrder=DESCEND")
            rows.extend((body.get("data") or {}).get("records") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"福建列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = client.get_json(f"{DETAIL_API}?id={self.key(row)}")
        if body.get("code") != 200:
            raise CollectorError(f"福建详情接口异常：{body.get('code')}")
        detail = body.get("data")
        return detail if isinstance(detail, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        detail = detail or {}
        data = detail.get("data") if isinstance(detail.get("data"), dict) else {}
        cert = detail.get("cert") if isinstance(detail.get("cert"), dict) else {}
        evidence = detail.get("evidence") if isinstance(detail.get("evidence"), dict) else {}
        subjects = detail.get("subjects") if isinstance(detail.get("subjects"), list) else []
        subject_name = ""
        if subjects and isinstance(subjects[0], dict):
            subject_name = text(subjects[0].get("subjectName"))
        raw = flatten("列表", row, {})
        for key, value in detail.items():
            if key == "data":
                flatten("数据", value, raw)
            elif key == "cert":
                flatten("证书", value, raw)
            elif key == "evidence":
                flatten("存证", value, raw)
            elif key == "subjects":
                continue
            elif isinstance(value, dict):
                flatten(f"案件.{key}", value, raw)
            else:
                raw[f"案件.{key}"] = "" if value is None else value
        raw.update({
            "source_id": self.key(row),
            "登记号": text(cert.get("regNo") or row.get("certNo")),
            "数据名称": text(row.get("dataName") or data.get("dataName")),
            "登记主体": text(row.get("subjectName") or subject_name),
            "登记编号": text(cert.get("regNo") or row.get("certNo")),
            "证书编号": text(cert.get("certificateNo") or cert.get("regNo")),
            "登记日期": text(cert.get("authDate") or row.get("registerDate")),
            "页面显示状态": "登记成功",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

from __future__ import annotations

from ..base import Adapter, CollectorError, date_text, flatten, text, collect_incremental
from ..client import Client
from .encrypted import decrypt_envelope

BASE = "https://dataip.hebamr.cn"
API = f"{BASE}/data-api"
SOURCE_PAGE = f"{BASE}/#/infoPublic"
PAGE_SIZE = 100


class HebeiAdapter(Adapter):
    code = "hebei"
    name = "河北省"
    source_page = SOURCE_PAGE
    detail_workers = 3
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("fannouncementid"))

    def business_key(self, row: dict) -> str:
        parts = [text(row.get("fentityno")), text(row.get("fentityname")),
                 text(row.get("fapplyname")), text(row.get("fRegisterdate"))]
        return "|".join(parts) if parts[0] and parts[1] else ""

    def legacy_business_key(self, raw: dict) -> str:
        parts = [text(raw.get("登记编号")), text(raw.get("名称")),
                 text(raw.get("登记主体")), text(raw.get("登记日期"))]
        return "|".join(parts) if parts[0] and parts[1] else ""

    def _get(self, client: Client, url: str) -> dict:
        response = client.get_response(url, headers={"Accept": "application/json,text/plain,*/*"})
        decoded = decrypt_envelope(response.text, response.headers.get("encrypt-key"), key_file_variable="DATAIP_HEBEI_KEY_FILE")
        if isinstance(decoded, dict) and "data" in decoded and ("success" in decoded or "code" in decoded):
            return decoded.get("data") or {}
        return decoded

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = self._get(client, f"{API}/publicity/announcement/list?pageNum=1&pageSize={PAGE_SIZE}&isCorrigendum=false")
        total = int(first.get("Total") or 0)
        rows = list(first.get("Rows") or [])
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = self._get(client, f"{API}/publicity/announcement/list?pageNum={page}&pageSize={PAGE_SIZE}&isCorrigendum=false")
                return body.get("Rows") or []
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        for page in range(2, pages + 1):
            body = self._get(client, f"{API}/publicity/announcement/list?pageNum={page}&pageSize={PAGE_SIZE}&isCorrigendum=false")
            rows.extend(body.get("Rows") or [])
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"河北列表校验失败：接口 {total}，唯一 {len(unique)}")
        return rows, total

    def fetch_detail(self, client: Client, row: dict) -> dict | None:
        body = self._get(client, f"{API}/publicity/announcement/detailInfo?fannouncementid={self.key(row)}")
        return body if isinstance(body, dict) else None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        detail = detail or {}
        public = detail.get("ipDataPublicity") if isinstance(detail.get("ipDataPublicity"), dict) else {}
        list_public = row.get("ipDataPublicity") if isinstance(row.get("ipDataPublicity"), dict) else {}
        raw = flatten("列表", row, {})
        if detail:
            flatten("详情", detail, raw)
        raw.update({
            "source_id": self.key(row),
            "登记编号": text(detail.get("FRegisterno") or row.get("fentityno") or public.get("FEntityno")),
            "公示编号": text(row.get("fpublicityno") or public.get("FPublicityno")),
            "名称": text(detail.get("FDataname") or row.get("fentityname")),
            "公告类型": text(row.get("ftype") or public.get("FType")),
            "证书类型": text(list_public.get("ftype") or public.get("FType") or "登记"),
            "登记主体": text(detail.get("FApplyname") or row.get("fapplyname")),
            "登记日期": date_text(public.get("FRegisterdate") or row.get("fRegisterdate")),
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

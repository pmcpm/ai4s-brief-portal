from __future__ import annotations

import math
import re
from urllib.parse import quote

from lxml import html

from ..base import Adapter, CollectorError, flatten, text, collect_incremental
from ..client import Client

BASE = "https://data.gpic.gd.cn"
LIST_URL = f"{BASE}/dataStorage/credential.jhtml"
SOURCE_PAGE = LIST_URL
PAGE_SIZE = 10
HEADERS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/140.0 Safari/537.36"),
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Referer": LIST_URL}


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def parse_list(body: str) -> tuple[list[dict], int | None]:
    document = html.fromstring(body.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
    rows: list[dict] = []
    for tr in document.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' z-table ')]//table//tr"):
        cells = tr.xpath("./td")
        if len(cells) < 5:
            continue
        hrefs = cells[0].xpath(".//a[@href]")
        href = hrefs[0].get("href", "") if hrefs else ""
        match = re.search(r"[?&]no=(\d+)", href)
        cert_no = match.group(1) if match else _clean(" ".join(cells[0].itertext()))
        if not cert_no:
            continue
        rows.append({
            "platform_certificate_no": cert_no,
            "registration_name": _clean(" ".join(cells[1].itertext())),
            "registration_subject": _clean(" ".join(cells[2].itertext())),
            "registration_date": _clean(" ".join(cells[3].itertext())),
            "certificate_status": _clean(" ".join(cells[4].itertext())),
            "detail_url": f"{BASE}/dataStorage/credentialInfo.jhtml?no={quote(cert_no)}",
        })
    total_match = re.search(r"var\s+totalCount\s*=\s*(\d+)\s*;", body)
    return rows, int(total_match.group(1)) if total_match else None


class GuangdongAdapter(Adapter):
    code = "guangdong"
    name = "广东省"
    source_page = SOURCE_PAGE
    supports_detail = False
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("platform_certificate_no"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        first = client.get_text(LIST_URL, headers=HEADERS)
        rows, total = parse_list(first)
        if total is None:
            raise CollectorError("广东列表页未找到 totalCount")
        if self.list_mode == "incremental" and self.known_keys and not limit:
            def page_rows(page: int):
                body = client.get_text(f"{LIST_URL}?pageNumber={page}", headers=HEADERS)
                return parse_list(body)[0]
            return collect_incremental(self, rows, page_rows, total, PAGE_SIZE)
        pages = max(1, math.ceil(total / PAGE_SIZE))
        if limit:
            pages = min(pages, math.ceil(limit / PAGE_SIZE))
        for page in range(2, pages + 1):
            body = client.get_text(f"{LIST_URL}?pageNumber={page}", headers=HEADERS)
            page_rows, _ = parse_list(body)
            rows.extend(page_rows)
        if limit:
            rows = rows[:limit]
        unique = {self.key(row) for row in rows}
        if not limit and len(unique) != total:
            raise CollectorError(f"广东列表校验失败：页面总数 {total}，唯一 {len(unique)}")
        return rows, total

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        raw = flatten("列表", row, {})
        raw.update({
            "平台证书编号": self.key(row),
            "登记编号": self.key(row),
            "登记名称": text(row.get("registration_name")),
            "登记主体": text(row.get("registration_subject")),
            "登记日期": text(row.get("registration_date")),
            "证书状态": text(row.get("certificate_status")),
            "详情页": text(row.get("detail_url")),
            "列表来源页": SOURCE_PAGE,
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

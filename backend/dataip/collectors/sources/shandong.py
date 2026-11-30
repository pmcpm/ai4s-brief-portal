from __future__ import annotations

import re
from urllib.parse import quote

from lxml import html

from ..base import Adapter, CollectorError, flatten, text, collect_incremental
from ..client import Client

BASE = "https://sddip.com"
SOURCE_PAGE = f"{BASE}/evidence/xxcx"
STATUSES = {"10": "登记公告", "26": "注销公告", "14": "撤销公告"}
PAGE_SIZE = 10
HEADERS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/140.0 Safari/537.36"),
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Referer": SOURCE_PAGE, "X-Requested-With": "XMLHttpRequest"}


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _cards(fragment: str, status: str) -> list[dict]:
    root = html.fromstring(f"<main>{fragment}</main>", parser=html.HTMLParser(encoding="utf-8"))
    rows: list[dict] = []
    for card in root.xpath("//div[contains(concat(' ',normalize-space(@class),' '),' li ')][contains(@onclick,'infoClick')]"):
        match = re.search(r"infoClick\(['\"]([^'\"]+)", card.get("onclick") or "")
        if not match:
            continue
        source_id = match.group(1)
        names = card.xpath(".//span[contains(concat(' ',normalize-space(@class),' '),' name ')]")
        tops = card.xpath(".//div[contains(concat(' ',normalize-space(@class),' '),' top ')]/span[not(contains(@class,'name'))]")
        values: dict[str, str] = {}
        state = ""
        for paragraph in card.xpath(".//p"):
            line = _clean(" ".join(paragraph.itertext()))
            if "：" in line:
                key, value = line.split("：", 1)
                values[_clean(key)] = _clean(value)
            elif line:
                state = line
        rows.append({
            "source_id": source_id,
            "status_code": status,
            "announcement_type": STATUSES[status],
            "title": _clean(" ".join(names[0].itertext())) if names else "",
            "condition": _clean(" ".join(tops[0].itertext())) if tops else "",
            "reg_no": values.get("登记号", ""),
            "issue_date": values.get("发证日期", ""),
            "subject": values.get("登记主体", ""),
            "card_state": state,
        })
    return rows


def _total(fragment: str) -> int:
    match = re.search(r"dataTotal:\s*(\d+)", fragment)
    if not match:
        raise CollectorError("山东列表页未找到 dataTotal")
    return int(match.group(1))


class ShandongAdapter(Adapter):
    code = "shandong"
    name = "山东省"
    source_page = SOURCE_PAGE
    supports_detail = False
    list_mode = "incremental"

    def key(self, row: dict) -> str:
        return text(row.get("source_id"))

    def fetch_list(self, client: Client, limit: int | None = None) -> tuple[list[dict], int]:
        rows: list[dict] = []
        total = 0
        for status in STATUSES:
            collected: dict[str, dict] = {}
            expected = 0
            incremental_used = False
            for _ in range(1, 8):
                first = client.get_text(f"{BASE}/infoPublicCert/{status}?page=1&size={PAGE_SIZE}", headers=HEADERS)
                expected = max(expected, _total(first))
                first_cards = _cards(first, status)
                if self.list_mode == "incremental" and self.known_keys and not limit:
                    def page_rows(page: int):
                        body = client.get_text(f"{BASE}/infoPublicCert/{status}?page={page}&size={PAGE_SIZE}", headers=HEADERS)
                        return _cards(body, status)
                    part, _ = collect_incremental(self, first_cards, page_rows, expected, PAGE_SIZE)
                    collected.update({card["source_id"]: card for card in part})
                    incremental_used = True
                    break
                for card in first_cards:
                    collected[card["source_id"]] = card
                pages = max(1, (expected + PAGE_SIZE - 1) // PAGE_SIZE)
                for page in range(2, pages + 1):
                    body = client.get_text(f"{BASE}/infoPublicCert/{status}?page={page}&size={PAGE_SIZE}", headers=HEADERS)
                    for card in _cards(body, status):
                        collected[card["source_id"]] = card
                if limit and len(collected) >= limit:
                    break
                if len(collected) >= expected:
                    break
            if not incremental_used and not limit and len(collected) != expected:
                raise CollectorError(f"山东{STATUSES[status]}列表校验失败：页面总数 {expected}，唯一 {len(collected)}")
            rows.extend(collected.values())
            total += expected
            if limit and len(rows) >= limit:
                break
        if limit:
            rows = rows[:limit]
        return rows, total

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now) -> dict:
        raw = flatten("列表", row, {})
        raw.update({
            "source_id": self.key(row),
            "登记号": text(row.get("reg_no")),
            "数据名称": text(row.get("title")),
            "登记主体": text(row.get("subject")),
            "发证日期": text(row.get("issue_date")),
            "当前公告类型": text(row.get("announcement_type")),
            "历史公告类型": text(row.get("announcement_type")),
            "详情URL": f"{BASE}/djgg/publicDetails/{quote(self.key(row))}",
            "当前可见": "是",
            "来源页面": SOURCE_PAGE,
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
            "最后出现时间": now.isoformat(),
        })
        return raw

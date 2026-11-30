"""Collect the two public lists on Tianjin's consolidated data-IP platform."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from itertools import islice
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..base import Adapter, CollectorError, flatten, text

ROOT = "https://dipr.tjipe.cn/tjDataCheck/dataStorage/"
ORIGIN = "https://dipr.tjipe.cn"
LIST_NAMES = {"notice": "notice", "certificate": "credential"}
ID_PARAMS = {"notice": "id", "certificate": "no"}
ID_FIELDS = {"notice": "天津公示编号", "certificate": "天津证书编号"}
DAY = re.compile(r"20\d{2}-\d{2}-\d{2}")
IDENTIFIER = re.compile(r"[A-Za-z0-9-]{1,80}")
EMPTY = {"", "-", "—", "无", "暂无", "未填写"}


def clean(value):
    value = text(value)
    return "" if value in EMPTY else value


def comparison(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", clean(value))).casefold()


def detail_url(kind, number):
    return ROOT + LIST_NAMES[kind] + "Info.jhtml?" + urlencode({ID_PARAMS[kind]: number})


def parse_reference(href, kind):
    parsed = urlsplit(urljoin(ROOT, href or ""))
    expected = urlsplit(ROOT + LIST_NAMES[kind] + "Info.jhtml")
    query = parse_qsl(parsed.query)
    if (parsed.scheme, parsed.netloc, parsed.path) != (expected.scheme, expected.netloc, expected.path):
        raise CollectorError("天津列表含非本站详情链接")
    if len(query) != 1 or query[0][0] != ID_PARAMS[kind] or not IDENTIFIER.fullmatch(query[0][1]):
        raise CollectorError("天津列表详情标识无效")
    return query[0][1]


def _label(node):
    return node.get_text(" ", strip=True).rstrip("：:").strip()


def _valid_day(value):
    try:
        return bool(DAY.fullmatch(value) and date.fromisoformat(value))
    except ValueError:
        return False


def parse_listing(document, kind, page):
    soup = BeautifulSoup(document, "lxml")
    metadata = {}
    for key in ("totalCount", "pageSize", "currentPage"):
        matches = re.findall(rf"\bvar\s+{key}\s*=\s*(\d+)\s*;", document)
        if len(matches) != 1:
            raise CollectorError("天津列表缺少分页信息")
        metadata[key] = int(matches[0])
    total, size, current = (metadata[k] for k in ("totalCount", "pageSize", "currentPage"))
    if current != page or not 1 <= size <= 100:
        raise CollectorError(f"天津列表分页异常（请求第 {page} 页，返回第 {current} 页）")
    rows = []
    if kind == "certificate":
        for item in soup.select("form#listForm .z-table table tr"):
            cells = item.find_all("td", recursive=False)
            if not cells:
                continue
            links = [cell.find("a", href=True) for cell in cells[:2]]
            if len(cells) != 5 or not all(links):
                raise CollectorError("天津证书列表列结构变化")
            number = parse_reference(links[0]["href"], kind)
            number_text, title, holder, day, status = [c.get_text(" ", strip=True) for c in cells]
            if number != number_text or number != parse_reference(links[1]["href"], kind):
                raise CollectorError("天津证书列表编号不一致")
            rows.append({"kind": kind, "number": number, "名称": title, "登记主体": holder,
                         "日期": day, "状态": status})
    else:
        for item in soup.select("form#listForm .table_top"):
            a = item.select_one('a[href*="noticeInfo.jhtml"]')
            if a is None:
                continue
            cells = item.select(".table_li")
            if len(cells) != 5:
                raise CollectorError("天津公示列表列结构变化")
            title, origin, holder, end, status = [c.get_text(" ", strip=True) for c in cells]
            rows.append({"kind": kind, "number": parse_reference(a["href"], kind), "名称": title,
                         "登记主体": holder, "数据来源": origin, "日期": end, "状态": status})
    if (len(rows) != max(0, min(size, total - (page - 1) * size))
            or any(not row["名称"] or not _valid_day(row["日期"]) for row in rows)):
        raise CollectorError(f"天津列表第 {page} 页行数或必填字段异常")
    return rows, total, size


def parse_detail(document, row):
    soup = BeautifulSoup(document, "lxml")
    result = {}
    for item in soup.select(".main .z-list1 > li"):
        label, value = item.select_one(".tit"), item.find("p", recursive=False)
        if label and value:
            result[_label(label)] = value.get_text("\n", strip=True)
    files = {}
    for block in soup.select(".main .z-tit2"):
        label, value = block.select_one(".tit"), block.select_one(".desc")
        if not label or not value:
            continue
        name = _label(label)
        result[name] = value.get_text("\n", strip=True)
        links = []
        for a in value.find_all("a", href=True):
            url = urlsplit(urljoin(ROOT, a["href"]))
            if (url.scheme, url.netloc, url.path) == ("https", "dipr.tjipe.cn", "/tjDataCheck/shop/file/download.jhtml"):
                links.append({"名称": a.get_text(" ", strip=True), "链接": url.geturl()})
        if links:
            files[name] = links
    for a in soup.select(".main a.upload_tit[href]"):
        url = urlsplit(urljoin(ROOT, a["href"]))
        if url.scheme == "https" and url.netloc == "dipr.tjipe.cn" and url.path.startswith("/tjDataCheck/upload/"):
            files.setdefault("证书文件", []).append({"名称": a.get_text(" ", strip=True), "链接": url.geturl()})
    if files:
        result["附件元数据"] = files
    timeline = [item.get_text(" ", strip=True) for item in soup.select(".main .z-list3 > li")]
    if timeline:
        result["数据状态历程"] = timeline
    if row["kind"] == "certificate":
        if clean(result.get("平台证书编号")) != row["number"] or clean(result.get("登记时间")) != row["日期"]:
            raise CollectorError("天津证书详情编号或登记日期与列表不符")
    else:
        dates = DAY.findall(text(result.get("公示时间")))
        if not clean(result.get("数据申请号")) or len(dates) != 2 or dates[1] != row["日期"]:
            raise CollectorError("天津公示详情缺少申请号或公示日期与列表不符")
    return result


class TianjinAdapter(Adapter):
    code = "tianjin"
    name = "天津市"
    source_page = ROOT + "notice.jhtml"
    allow_hide = False
    detail_workers = 3
    write_batch = 0  # Commit the validated two-list snapshot as one transaction.

    def __init__(self):
        self.prepare_existing([])

    def prepare_existing(self, records):
        self._records = {}
        self._public_ids = {}
        self._applications = defaultdict(set)
        self._old_pairs = defaultdict(list)
        self._details = {}
        for record in records:
            key = record.source_key
            raw = record.raw or {}
            self._records[key] = record
            for kind, field in ID_FIELDS.items():
                number = clean(raw.get(field))
                if number:
                    marker = (kind, number)
                    if marker in self._public_ids and self._public_ids[marker] != key:
                        raise CollectorError("天津库内存在重复的新平台标识")
                    self._public_ids[marker] = key
            app = comparison(raw.get("天津申请号"))
            if app:
                self._applications[app].add(key)
            if not raw.get("天津证书编号") and not raw.get("天津公示编号"):
                self._old_pairs[(comparison(record.title), comparison(record.holder))].append(record)

    def key(self, row):
        return row["key"]

    def _read_list(self, client, kind, keyword=""):
        def request(page):
            params = {"pageNumber": page}
            if keyword:
                params["keyword"] = keyword
            document = client.get_text(ROOT + LIST_NAMES[kind] + ".jhtml", params=params)
            return parse_listing(document, kind, page)

        first, total, size = request(1)
        rows = list(first)
        for page in range(2, (total + size - 1) // size + 1):
            more, check_total, check_size = request(page)
            if (check_total, check_size) != (total, size):
                raise CollectorError("天津列表翻页期间总数变化")
            rows.extend(more)
        return rows, total

    @staticmethod
    def _add_rows(result, rows):
        for row in rows:
            previous = result.setdefault(row["number"], row)
            if previous != row:
                raise CollectorError("天津列表同一编号的字段不一致")

    def _list_unique(self, client, kind):
        rows, total = self._read_list(client, kind)
        unique = {}
        self._add_rows(unique, rows)
        if len(unique) < total and kind == "certificate":
            # The unfiltered list orders on date alone. Date searches recover rows
            # from equal-date groups when those groups cross page boundaries.
            repeated = Counter(row["number"] for row in rows)
            affected = {row["日期"] for row in rows if repeated[row["number"]] > 1}
            for day in sorted(affected):
                found, _ = self._read_list(client, kind, day)
                self._add_rows(unique, (row for row in found if row["日期"] == day))
            if len(unique) < total:
                candidates = [row for row in unique.values() if row["日期"] in affected]
                keywords = dict.fromkeys(
                    keyword for row in candidates for keyword in (row["登记主体"], row["名称"][:2]) if keyword
                )
                for keyword in islice(keywords, 50):
                    found, _ = self._read_list(client, kind, keyword)
                    self._add_rows(unique, (row for row in found if row["日期"] in affected))
                    if len(unique) >= total:
                        break
        if len(unique) != total:
            raise CollectorError(f"天津{kind}列表不完整：源站 {total} 条，唯一编号 {len(unique)} 条")
        return list(unique.values())

    def _checked_list(self, client, kind):
        try:
            return self._list_unique(client, kind)
        except CollectorError:
            # The public list may change while its pages are being read.
            return self._list_unique(client, kind)

    def _fetch_one(self, client, row):
        return parse_detail(client.get_text(detail_url(row["kind"], row["number"])), row)

    def _detail_for_match(self, row):
        marker = (row["kind"], row["number"])
        if marker in self._details:
            return self._details[marker]
        key = self._public_ids.get(marker)
        if key is None:
            return {}
        raw = self._records[key].raw or {}
        return raw.get("天津新平台", {}).get(row["kind"], {}).get("详情", {})

    def _certificate_history(self, row, pair_count):
        pair = (comparison(row["名称"]), comparison(row["登记主体"]))
        historical = self._old_pairs.get(pair, [])
        if pair_count[pair] != 1 or len(historical) != 1:
            return None
        record = historical[0]
        raw = record.raw or {}
        detail = self._detail_for_match(row)
        proof = comparison(detail.get("证据指纹"))
        rule = comparison(detail.get("数据处理规则说明"))
        if ((proof and proof in {comparison(raw.get("详情.data_hash")), comparison(raw.get("列表.data_hash"))})
                or (len(rule) >= 10 and rule in {
                    comparison(raw.get("详情.data_algorithmic_rule")), comparison(raw.get("算法规则简要说明"))})
                or row["日期"] == str(record.registered_on)):
            return record.source_key
        return None

    def fetch_list(self, client, limit=None):
        rows = self._checked_list(client, "certificate") + self._checked_list(client, "notice")
        if not rows:
            raise CollectorError("天津证书和公示列表同时为空")
        total = len(rows)
        if limit:
            rows = rows[:limit]
        unmatched = [row for row in rows if (row["kind"], row["number"]) not in self._public_ids]
        with ThreadPoolExecutor(max_workers=self.detail_workers) as pool:
            for row, detail in zip(unmatched, pool.map(lambda row: self._fetch_one(client, row), unmatched)):
                self._details[(row["kind"], row["number"])] = detail

        certs, notices = defaultdict(list), defaultdict(list)
        for row in rows:
            app = comparison(self._detail_for_match(row).get("数据申请号"))
            if app:
                (certs if row["kind"] == "certificate" else notices)[app].append(row)
        for app in certs.keys() & notices.keys():
            if len(certs[app]) == len(notices[app]) == 1:
                certs[app][0]["notice"] = notices[app][0]
                notices[app][0]["merged"] = True

        pairs = Counter((comparison(row["名称"]), comparison(row["登记主体"]))
                        for row in rows if row["kind"] == "certificate")
        selected, used = [], set()
        for row in rows:
            if row.get("merged"):
                continue
            kind, number = row["kind"], row["number"]
            key = self._public_ids.get((kind, number))
            app = comparison(self._detail_for_match(row).get("数据申请号"))
            references = self._applications.get(app, set())
            if not key and kind == "certificate" and len(references) == 1 and len(certs[app]) == 1:
                candidate = next(iter(references))
                if not (self._records[candidate].raw or {}).get("天津证书编号"):
                    key = candidate
            if not key and kind == "certificate":
                key = self._certificate_history(row, pairs)
            if not key:
                key = f"dipr:{kind}:{number}"
            if key in used:
                raise CollectorError("天津新平台记录匹配到同一库内记录")
            used.add(key)
            selected.append({**row, "key": key})
        return selected, total if limit else len(selected)

    def fetch_detail(self, client, row):
        marker = (row["kind"], row["number"])
        detail = self._details.get(marker)
        if detail is None:
            detail = self._fetch_one(client, row)
        notice = row.get("notice")
        if notice:
            marker = ("notice", notice["number"])
            notice_detail = self._details.get(marker)
            if notice_detail is None:
                notice_detail = self._fetch_one(client, notice)
            return {**detail, "_notice_detail": notice_detail}
        return detail

    def build_raw(self, row, detail, old_raw, now):
        kind, number = row["kind"], row["number"]
        details = dict(detail or self._details.get((kind, number)) or {})
        notice_detail = details.pop("_notice_detail", None)
        old_snapshot = old_raw.get("天津新平台") or {}
        history = dict(old_snapshot)
        history[kind] = {
            "列表": {k: v for k, v in row.items() if k not in {"key", "notice"}},
            "详情": details or old_snapshot.get(kind, {}).get("详情", {}),
        }
        if row.get("notice"):
            notice = row["notice"]
            history["notice"] = {
                "列表": {k: v for k, v in notice.items() if k != "merged"},
                "详情": notice_detail or self._details.get(("notice", notice["number"]))
                         or old_snapshot.get("notice", {}).get("详情", {}),
            }
        certificate = history.get("certificate", {})
        notice = history.get("notice", {})
        primary = certificate or notice
        main = primary["列表"]
        data = primary["详情"]
        notice_data = notice.get("详情", {})
        fields = {key: value for key, value in old_raw.items() if key.startswith(("列表.", "详情."))}
        flatten("天津新平台可查询字段", data, fields)
        date_range = DAY.findall(text(notice_data.get("公示时间")))
        certificate_no = certificate.get("列表", {}).get("number", "")
        notice_no = notice.get("列表", {}).get("number", "")
        status = main["状态"]
        if certificate:
            status = "已登记" if status == "正常" else status
        else:
            status = "登记公示" if status == "正常" else status
        fields.update({
            "source_id": row["key"],
            "天津新平台": history,
            "天津证书编号": certificate_no,
            "天津公示编号": notice_no,
            "天津申请号": clean(data.get("数据申请号")) or clean(notice_data.get("数据申请号")),
            "证书编号": certificate_no,
            "登记状态": status,
            "证书状态": status if certificate else "",
            "数据知识产权名称": main["名称"],
            "登记主体": main["登记主体"],
            "登记日期": main["日期"] if certificate else "",
            "公告开始时间": date_range[0] if not certificate and date_range else "",
            "详情页面": detail_url(main["kind"], main["number"]),
            "来源页面": self.source_page,
            "当前可见": "是",
            "首次发现时间": old_raw.get("首次发现时间") or now.isoformat(),
        })
        allowed = {
            "登记编号": data.get("数据登记号"), "所属行业": data.get("数据所属行业分类"),
            "数据来源": data.get("数据来源") or main.get("数据来源"),
            "数据规模": data.get("数据规模"), "更新频次": data.get("数据更新频率"),
            "存证平台": data.get("所属区块链"),
            "详情.data_format": data.get("数据格式"),
            "详情.data_algorithmic_rule": data.get("数据处理规则说明"),
            "详情.data_applicability": data.get("应用场景描述"),
        }
        fields.update({key: clean(value) for key, value in allowed.items() if clean(value)})
        if date_range:
            fields["详情.data_publicity_date"], fields["详情.data_publicity_end_date"] = date_range
        if not old_snapshot:
            previous = {key: old_raw[key] for key, value in fields.items() if key in old_raw and old_raw[key] != value}
            if previous:
                fields["天津旧入口字段"] = previous
        return fields

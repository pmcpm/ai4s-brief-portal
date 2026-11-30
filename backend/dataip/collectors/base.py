"""Shared plumbing for the weekly data-IP collectors.

The collectors deliberately write through the existing ``dataip`` mapping and
models so that identity hashes, public-field projection and privacy filtering
stay in one place.  Incremental state lives in ``RegistryRecord.raw`` under the
reserved ``_collector`` key; no schema migration is required.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mapping import SOURCES, normalize_row
from ..models import RegistryRecord, RegistryRun, RegistrySource

COLLECTOR_KEY = "_collector"
DEFAULT_STALE_DAYS = 30
DEFAULT_DETAIL_BUDGET = 50
DEFAULT_WORKERS = 3
WRITE_BATCH = 200


class CollectorError(RuntimeError):
    """A source-level failure that should not be reported as a data change."""


def text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return str(value).strip()


def canonical(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): canonical(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [canonical(v) for v in value]
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return value


def stable_hash(value: Any) -> str:
    raw = json.dumps(canonical(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def identity_hash(code: str, key: str) -> str:
    return hashlib.sha256((code + "\\0" + key).encode("utf-8")).hexdigest()


def flatten(prefix: str, value: Any, out: dict[str, Any]) -> dict[str, Any]:
    """Flatten nested objects; lists are kept as canonical JSON strings."""
    if isinstance(value, dict):
        for key, child in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            flatten(name, child, out)
    elif isinstance(value, (list, tuple)):
        out[prefix] = json.dumps(canonical(value), ensure_ascii=False, separators=(",", ":"), default=str)
    else:
        out[prefix] = "" if value is None else value
    return out


def parse_moment(value: Any) -> datetime | None:
    """Parse ISO strings, millisecond/second timestamps and Excel serial dates."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is None else value.astimezone(timezone.utc).replace(tzinfo=None)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if 20000 < number < 80000:  # Excel serial date
            return datetime(1899, 12, 30) + timedelta(days=number)
        if number > 1e12:
            return datetime.fromtimestamp(number / 1000, tz=timezone.utc).replace(tzinfo=None)
        if number > 1e9:
            return datetime.fromtimestamp(number, tz=timezone.utc).replace(tzinfo=None)
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.isdigit():
        return parse_moment(int(raw))
    try:
        normalized = raw.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        return parsed.replace(tzinfo=None) if parsed.tzinfo is None else parsed.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    return None


def date_text(value: Any) -> str:
    parsed = parse_moment(value)
    return parsed.strftime("%Y-%m-%d") if parsed else text(value)


def join_url(base: str, path: str) -> str:
    return base.rstrip("/") + "/" + path.lstrip("/")


@dataclass
class Plan:
    row: dict
    key: str
    identity: str
    list_fp: str
    old: RegistryRecord | None
    old_raw: dict
    checked_at: datetime | None
    changed: bool
    fetch_detail: bool
    stale: bool = False
    rekeyed: bool = False


@dataclass
class SourceSummary:
    code: str
    name: str
    total: int = 0
    unique: int = 0
    existing: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    hidden: int = 0
    rekeyed: int = 0
    detail_fetched: int = 0
    detail_failed: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    status: str = "completed"
    dry_run: bool = False
    list_complete: bool = True

    def as_dict(self) -> dict:
        data = self.__dict__.copy()
        return data


class Adapter:
    code = ""
    name = ""
    source_page = ""
    supports_detail = True
    allow_hide = True
    detail_workers = DEFAULT_WORKERS
    write_batch = WRITE_BATCH
    list_mode = "full"  # "incremental" when the list is newest-first
    known_keys: set[str] = set()
    last_list_complete: bool = True

    def key(self, row: dict) -> str:
        raise NotImplementedError

    def business_key(self, row: dict) -> str:
        """Stable business identifier used to adopt legacy rows after an entry change."""
        return ""

    def legacy_business_key(self, raw: dict) -> str:
        """Extract the same business identifier from a previously stored raw record."""
        return ""

    def prepare_existing(self, records: list[RegistryRecord]) -> None:
        """Give adapters that join multiple public lists access to existing identities."""

    def fetch_list(self, client, limit: int | None = None) -> tuple[list[dict], int]:
        raise NotImplementedError

    def fetch_detail(self, client, row: dict) -> dict | None:
        return None

    def build_raw(self, row: dict, detail: dict | None, old_raw: dict, now: datetime) -> dict:
        """Return top-level canonical fields plus ``列表.*``/``详情.*`` keys."""
        raw: dict[str, Any] = {}
        flatten("列表", row, raw)
        if detail is not None:
            flatten("详情", detail, raw)
        raw["当前可见"] = "是"
        raw["来源页面"] = self.source_page
        raw["首次发现时间"] = old_raw.get("首次发现时间") or now.isoformat()
        raw["最后出现时间"] = now.isoformat()
        return raw


def _load_records(session: Session, source_id: int | None) -> list[RegistryRecord]:
    if source_id is None:
        return []
    return list(session.scalars(select(RegistryRecord).where(RegistryRecord.source_id == source_id)))


def _merge_raw(old_raw: dict, fresh: dict, detail_fetched: bool) -> dict:
    merged = dict(old_raw or {})
    for key in list(merged):
        if key.startswith("列表."):
            merged.pop(key, None)
        elif key.startswith("详情.") and detail_fetched:
            merged.pop(key, None)
    merged.update(fresh)
    return merged


def _build_plans(adapter: Adapter, rows: list[dict], records: list[RegistryRecord],
                 baseline: bool, force_detail: bool, stale_days: int,
                 legacy_map: dict[str, RegistryRecord] | None = None,
                 apply: bool = False) -> list[Plan]:
    by_hash = {record.identity_hash: record for record in records}
    used: set[int] = set()
    cutoff = datetime.utcnow() - timedelta(days=stale_days)
    plans: list[Plan] = []
    for row in rows:
        key = adapter.key(row)
        if not key:
            raise CollectorError("列表记录缺少来源主键")
        hashed = identity_hash(adapter.code, key)
        old = by_hash.get(hashed)
        rekeyed = False
        if old is None and legacy_map:
            business = adapter.business_key(row)
            candidate = legacy_map.get(business) if business else None
            if candidate is not None and id(candidate) not in used and hashed not in by_hash:
                used.add(id(candidate))
                old = candidate
                rekeyed = True
                if apply:
                    old.identity_hash = hashed
                    old.source_key = key[:255]
                by_hash[hashed] = old
                legacy_map.pop(business, None)
        old_raw = (old.raw or {}) if old and isinstance(old.raw, dict) else {}
        meta = old_raw.get(COLLECTOR_KEY) if isinstance(old_raw.get(COLLECTOR_KEY), dict) else {}
        list_fp = stable_hash(row)
        checked = parse_moment(meta.get("detail_checked_at") or old_raw.get("详情检查时间") or old_raw.get("采集时间"))
        changed = bool(old) and bool(meta) and meta.get("list_fp") != list_fp
        if old is None:
            fetch = True
        elif force_detail:
            fetch = True
        elif baseline:
            fetch = False
        elif changed:
            fetch = True
        elif checked is None or checked < cutoff:
            fetch = True
        else:
            fetch = False
        plans.append(Plan(row=row, key=key, identity=hashed, list_fp=list_fp, old=old, old_raw=old_raw,
                          checked_at=checked, changed=changed, fetch_detail=fetch and adapter.supports_detail,
                          stale=bool(old) and not changed and (checked is None or checked < cutoff),
                          rekeyed=rekeyed))
    return plans


def _select_detail_jobs(plans: list[Plan], budget: int) -> list[Plan]:
    priority = [plan for plan in plans if plan.fetch_detail and (plan.old is None or plan.changed)]
    priority_ids = {id(plan) for plan in priority}
    stale = sorted((plan for plan in plans if plan.fetch_detail and id(plan) not in priority_ids),
                   key=lambda plan: plan.checked_at or datetime.min)
    return priority + stale[:max(0, budget)]


def collect_incremental(adapter: Adapter, first_rows: list[dict], fetch_page, total: int,
                        page_size: int, max_pages: int = 60) -> tuple[list[dict], int]:
    """Walk a newest-first list until a page contains no unknown key.

    The stopping page is included so list-field edits on the boundary are still
    applied.  The caller must treat the result as an incomplete scan and skip
    the "not in list => invisible" step.
    """
    collected: dict[str, dict] = {}
    idle = 0
    page = 1
    rows = first_rows
    while True:
        fresh = 0
        for row in rows:
            key = adapter.key(row)
            if not key:
                continue
            if key not in adapter.known_keys and key not in collected:
                fresh += 1
            collected[key] = row
        idle = idle + 1 if fresh == 0 else 0
        if idle >= 1:
            break
        if len(rows) < page_size:
            break
        page += 1
        if page > max_pages:
            break
        rows = fetch_page(page)
        if not rows:
            break
    adapter.last_list_complete = False
    return list(collected.values()), total


def _fetch_details(adapter: Adapter, client, jobs: list[Plan], summary: SourceSummary) -> dict[str, dict]:
    fetched: dict[str, dict] = {}
    if not jobs:
        return fetched
    lock = threading.Lock()

    def work(plan: Plan):
        return plan, adapter.fetch_detail(client, plan.row)

    with ThreadPoolExecutor(max_workers=max(1, adapter.detail_workers)) as pool:
        future_map = {pool.submit(work, plan): plan for plan in jobs}
        for future in as_completed(future_map):
            plan = future_map[future]
            try:
                detail = future.result()[1]
            except Exception as exc:  # isolate one record; keep the weekly run alive
                with lock:
                    summary.detail_failed += 1
                    summary.errors.append(f"详情失败[{plan.key}]：{type(exc).__name__}")
                continue
            with lock:
                if detail is not None:
                    fetched[plan.identity] = detail
                    summary.detail_fetched += 1
                else:
                    summary.detail_failed += 1
                    summary.errors.append(f"详情为空[{plan.key}]")
    return fetched


def run_source(session: Session, adapter: Adapter, client, *, apply: bool = False,
               baseline: bool = False, limit: int | None = None,
               stale_days: int = DEFAULT_STALE_DAYS, detail_budget: int = DEFAULT_DETAIL_BUDGET,
               force_detail: bool = False, full_list: bool = False) -> SourceSummary:
    started = datetime.utcnow()
    summary = SourceSummary(code=adapter.code, name=adapter.name, dry_run=not apply)
    source = session.scalar(select(RegistrySource).where(RegistrySource.code == adapter.code))
    if source is not None and not source.enabled:
        raise CollectorError("来源已禁用")
    records = _load_records(session, source.id if source else None)
    summary.existing = len(records)
    adapter.known_keys = set() if full_list else {str(record.source_key) for record in records}
    adapter.last_list_complete = True
    adapter.prepare_existing(records)
    rows, total = adapter.fetch_list(client, limit=limit)
    keys = [adapter.key(row) for row in rows]
    if any(not key for key in keys):
        raise CollectorError("列表存在空主键")
    unique = len(set(keys))
    complete = bool(adapter.last_list_complete)
    summary.total = total
    summary.unique = unique
    summary.list_complete = complete
    if complete and not limit and unique != total:
        raise CollectorError(f"列表完整性校验失败：接口总数 {total}，唯一主键 {unique}")
    if not complete:
        summary.warnings.append("增量模式：本次只扫描到上次已知记录，未执行全量不可见标记")

    legacy_map: dict[str, RegistryRecord] = {}
    for record in records:
        business = adapter.legacy_business_key(record.raw or {})
        if business and business not in legacy_map:
            legacy_map[business] = record
    plans = _build_plans(adapter, rows, records, baseline, force_detail, stale_days,
                         legacy_map=legacy_map, apply=apply)
    summary.rekeyed = sum(1 for plan in plans if plan.rekeyed)
    jobs = _select_detail_jobs(plans, detail_budget)

    if not apply:
        summary.inserted = sum(1 for plan in plans if plan.old is None)
        summary.updated = sum(1 for plan in plans if plan.old is not None and plan.changed)
        summary.detail_fetched = len(jobs)
        summary.unchanged = summary.unique - summary.inserted - summary.updated
        matched = {id(plan.old) for plan in plans if plan.old is not None}
        summary.hidden = (sum(1 for record in records if id(record) not in matched and record.visible)
                          if complete and adapter.allow_hide else 0)
        if complete and not adapter.allow_hide:
            summary.warnings.append("该来源只提供有限公告，已禁用自动不可见标记")
        summary.status = "dry-run"
        return summary

    if source is None:
        name, parent = SOURCES[adapter.code]
        source = RegistrySource(code=adapter.code, name=name, parent=parent, enabled=True,
                                source_url=adapter.source_page)
        session.add(source)
        session.flush()

    fetched = _fetch_details(adapter, client, jobs, summary) if adapter.supports_detail else {}

    for index, plan in enumerate(plans, start=1):
        detail = fetched.get(plan.identity)
        fresh = adapter.build_raw(plan.row, detail, plan.old_raw, datetime.utcnow())
        merged = _merge_raw(plan.old_raw, fresh, detail is not None)
        meta = {
            "version": 1,
            "list_fp": plan.list_fp,
            "detail_fp": stable_hash(detail) if detail is not None else (plan.old_raw.get(COLLECTOR_KEY, {}) or {}).get("detail_fp", ""),
            "detail_checked_at": (datetime.utcnow().isoformat() if (detail is not None or not adapter.supports_detail)
                                  else (plan.old_raw.get(COLLECTOR_KEY, {}) or {}).get("detail_checked_at")),
            "detail_error": "",
        }
        if plan.old is None and plan.checked_at is None and baseline:
            meta["detail_checked_at"] = datetime.utcnow().isoformat()
        merged[COLLECTOR_KEY] = meta
        merged["列表指纹"] = plan.list_fp
        if meta["detail_fp"]:
            merged["详情指纹"] = meta["detail_fp"]
        if meta["detail_checked_at"]:
            merged["详情检查时间"] = meta["detail_checked_at"]

        kept_hidden = plan.old is not None and bool((plan.old.raw or {}).get("_dedupe"))
        if kept_hidden:
            merged["当前可见"] = "否"
        data = normalize_row(adapter.code, merged)
        if kept_hidden:
            # A previously collapsed duplicate must stay hidden even if it still
            # appears in the public list under its old source key.
            data["visible"] = False
        if plan.old is None:
            record = RegistryRecord(source_id=source.id, first_seen_at=datetime.utcnow(),
                                    last_seen_at=datetime.utcnow(), **data)
            session.add(record)
            summary.inserted += 1
        else:
            prior_hash = plan.old.content_hash
            for field_name, value in data.items():
                setattr(plan.old, field_name, value)
            plan.old.last_seen_at = datetime.utcnow()
            if data["content_hash"] != prior_hash:
                summary.updated += 1
            else:
                summary.unchanged += 1
        if adapter.write_batch and index % adapter.write_batch == 0:
            session.commit()

    seen = {plan.identity for plan in plans}
    hide_allowed = bool(adapter.allow_hide and complete and not baseline and not limit)
    if hide_allowed and len(records) >= 10 and total < len(records) * 0.8:
        hide_allowed = False
        summary.warnings.append(
            f"接口总数 {total} 明显少于库内 {len(records)} 条，已跳过不可见标记，请核对入口是否变更")
    if hide_allowed:
        for record in records:
            if record.identity_hash not in seen and record.visible:
                record.visible = False
                record.raw = dict(record.raw or {})
                record.raw["当前可见"] = "否"
                summary.hidden += 1

    session.flush()
    source.last_success_at = datetime.utcnow()
    run = RegistryRun(source_id=source.id, operation="weekly_collect", status="completed",
                      phase="finished", records_seen=len(rows), inserted=summary.inserted,
                      updated=summary.updated, failed=summary.detail_failed,
                      unavailable=summary.hidden, list_complete=True,
                      checkpoint=summary.as_dict(), started_at=started, finished_at=datetime.utcnow())
    session.add(run)
    session.commit()
    return summary


def record_failure(session: Session, adapter: Adapter, error: Exception, started: datetime) -> None:
    source = session.scalar(select(RegistrySource).where(RegistrySource.code == adapter.code))
    if source is None:
        return
    run = RegistryRun(source_id=source.id, operation="weekly_collect", status="failed",
                      phase="failed", error=str(error)[:1000], started_at=started,
                      finished_at=datetime.utcnow())
    session.add(run)
    session.commit()

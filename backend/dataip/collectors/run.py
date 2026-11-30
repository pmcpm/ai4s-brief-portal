"""Command line entry point for the weekly data-IP collectors.

Examples::

    python -m backend.dataip.collectors.run --list-sources
    python -m backend.dataip.collectors.run --source shanghai --dry-run
    python -m backend.dataip.collectors.run --baseline --apply
    python -m backend.dataip.collectors.run --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from ...db import SessionLocal
from ..mapping import SOURCES
from .base import DEFAULT_DETAIL_BUDGET, DEFAULT_STALE_DAYS, record_failure, run_source
from .client import Client
from .sources import ADAPTERS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="数据知识产权每周增量采集")
    parser.add_argument("--source", action="append", choices=sorted(SOURCES) + ["all"],
                        help="地区代码，可重复；默认全部已实现来源")
    parser.add_argument("--apply", action="store_true", help="写入数据库；默认仅 dry-run")
    parser.add_argument("--dry-run", action="store_true", help="只读对比，不写数据库（默认行为）")
    parser.add_argument("--baseline", action="store_true", help="首次基线：只为新记录抓详情，不隐藏历史记录")
    parser.add_argument("--limit", type=int, default=None, help="限量测试，不会隐藏记录")
    parser.add_argument("--stale-days", type=int, default=DEFAULT_STALE_DAYS, help="详情复查周期")
    parser.add_argument("--detail-budget", type=int, default=DEFAULT_DETAIL_BUDGET,
                        help="每次每个来源最多补抓的过期详情数")
    parser.add_argument("--force-detail", action="store_true", help="强制刷新全部详情")
    parser.add_argument("--full-list", action="store_true",
                        help="忽略增量断点，完整扫描列表（建议每月执行一次）")
    parser.add_argument("--list-sources", action="store_true", help="列出已实现与待实现来源")
    return parser


def selected_codes(values: list[str] | None) -> list[str]:
    if not values or "all" in values:
        return sorted(ADAPTERS)
    codes: list[str] = []
    for value in values:
        if value not in codes:
            codes.append(value)
    return codes


def main() -> int:
    args = build_parser().parse_args()
    if args.list_sources:
        for code in sorted(SOURCES):
            state = "ready" if code in ADAPTERS else "pending"
            print(f"{code:10s} {SOURCES[code][0]:8s} {state}")
        return 0

    codes = selected_codes(args.source)
    missing = [code for code in codes if code not in ADAPTERS]
    if missing:
        print(json.dumps({"status": "failed", "error": f"尚未实现的来源：{','.join(missing)}"}, ensure_ascii=False))
        return 2

    apply = bool(args.apply and not args.dry_run)
    failures = 0
    client = Client()
    try:
        for code in codes:
            adapter = ADAPTERS[code]
            started = datetime.utcnow()
            try:
                with SessionLocal() as session:
                    summary = run_source(
                        session,
                        adapter,
                        client,
                        apply=apply,
                        baseline=args.baseline,
                        limit=args.limit,
                        stale_days=args.stale_days,
                        detail_budget=args.detail_budget,
                        force_detail=args.force_detail,
                        full_list=args.full_list,
                    )
                payload = summary.as_dict()
                payload["list_total"] = summary.total
                print(json.dumps(payload, ensure_ascii=False), flush=True)
            except Exception as exc:  # keep other sources running
                failures += 1
                message = f"{type(exc).__name__}: {exc}"
                print(json.dumps({"code": code, "name": adapter.name, "status": "failed",
                                  "error": message}, ensure_ascii=False), flush=True)
                if apply:
                    try:
                        with SessionLocal() as session:
                            record_failure(session, adapter, exc, started)
                    except Exception:
                        pass
    finally:
        client.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

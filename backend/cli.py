from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from .calendar import historical_issue_periods
from .passwords import hash_password


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def main() -> None:
    parser = argparse.ArgumentParser(description="快报展示平台管理命令")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("import-issue", help="导入指定期次")
    one.add_argument("--issue-number", type=int, required=True)
    one.add_argument("--period-start", type=parse_date, required=True)
    one.add_argument("--period-end", type=parse_date, required=True)
    one.add_argument("--source-start", type=parse_date, required=True)
    one.add_argument("--source-end", type=parse_date, required=True)
    commands.add_parser("backfill-history", help="按展示周期回填第1至24期")
    password = commands.add_parser("hash-password", help="生成管理员密码哈希")
    password.add_argument("password")
    docx = commands.add_parser("import-docx-history", help="Import issues 1-24 from DOCX")
    docx.add_argument("--directory", type=Path, default=Path("1-24期快报"))
    docx.add_argument("--dry-run", action="store_true")
    pdf = commands.add_parser("generate-pdf", help="生成指定期次 PDF")
    pdf.add_argument("--issue-number", type=int, required=True)
    dedup = commands.add_parser("deduplicate", help="检查或执行指定期次去重")
    dedup.add_argument("--issue-number", type=int, required=True)
    dedup.add_argument("--dry-run", action="store_true")
    commands.add_parser("qwen-check", help="检查本地Qwen接口（不输出回答正文）")
    args = parser.parse_args()

    if args.command == "hash-password":
        print(hash_password(args.password))
        return
    from sqlalchemy import select

    from .db import init_db, session_scope
    from .models import Issue
    from .services.importer import import_issue
    from .services.pdf import generate_pdf
    from .services.dedup import deduplicate_issue, qwen_health, qwen_probe

    init_db()
    if args.command == "import-docx-history":
        from .services.docx_history import import_history
        directory = args.directory if args.directory.is_absolute() else Path.cwd() / args.directory
        with session_scope() as db:
            summaries = import_history(db, directory, dry_run=args.dry_run)
            if args.dry_run:
                db.rollback()
            for row in summaries:
                categories = "，".join(f"{name}:{count}" for name, count in row["categories"].items())
                print(f"第{row['number']}期 条目={row['items']} 图片={row['images']} "
                      f"要目={row['matched_highlights']}/{row['highlights']} 栏目=[{categories}]")
            print(f"{'检查' if args.dry_run else '导入'}完成：{len(summaries)}期")
    elif args.command == "qwen-check":
        health = qwen_health()
        print(f"Qwen健康检查：ok={health.get('ok', False)} status={health.get('status_code', '-')} error={health.get('error', '')}")
        probe = qwen_probe() if health.get("ok") else {"ok": False, "error": "health_unavailable"}
        print(f"Qwen回答测试：ok={probe.get('ok', False)} finish={probe.get('finish_reason', '-')} length={probe.get('answer_length', 0)} json_valid={probe.get('json_valid', False)} error={probe.get('error', '')}")
    elif args.command == "import-issue":
        with session_scope() as db:
            run = import_issue(db, issue_number=args.issue_number, period_start=args.period_start, period_end=args.period_end, source_start=args.source_start, source_end=args.source_end)
            print(f"导入完成：{run.imported_count} 条，待分类 {run.pending_count} 条")
    elif args.command == "backfill-history":
        from .services.feishu import FeishuClient

        api = FeishuClient()
        records = api.records()
        for number, start, end in historical_issue_periods():
            with session_scope() as db:
                run = import_issue(
                    db,
                    issue_number=number,
                    period_start=start,
                    period_end=end,
                    source_start=start,
                    source_end=end,
                    client=api,
                    records=records,
                )
                print(f"第 {number} 期：{run.imported_count} 条，待分类 {run.pending_count} 条")
    elif args.command == "generate-pdf":
        with session_scope() as db:
            issue = db.scalar(select(Issue).where(Issue.number == args.issue_number))
            if not issue:
                raise SystemExit("期次不存在")
            print(generate_pdf(db, issue))
    elif args.command == "deduplicate":
        with session_scope() as db:
            issue = db.scalar(select(Issue).where(Issue.number == args.issue_number))
            if not issue:
                raise SystemExit("期次不存在")
            result = deduplicate_issue(db, issue.id, dry_run=args.dry_run)
            if args.dry_run:
                db.rollback()
            print(f"候选 {result.candidate_count} 组，去重 {result.deduplicated_count} 条，待审核 {result.pending_count} 组，模型错误 {result.qwen_error or '无'}")


if __name__ == "__main__":
    main()

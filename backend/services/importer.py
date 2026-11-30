from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (Attachment, BriefItem, ImportRun, Issue, IssueHighlight,
                      WechatImportBatch, WechatImportCandidate)
from .classifier import classify
from .categories import category_key_map, global_category_config, issue_category_config
from .feishu import FeishuClient, rich_text, timestamp, url_value
from .dedup import deduplicate_issue
from .embeddings import ensure_embeddings
from .wechat_import import validate_month_period
from .image_caption import generate_image_caption
from .text_format import normalize_body_content


FIELD_MAP = {
    "dynamic_id": "动态ID",
    "title": "动态标题",
    "content": "动态内容",
    "contributor": "供稿人姓名",
    "patent_source": "专利来源",
    "patent_number": "专利公告号",
    "paper_language": "论文语言",
    "paper_type": "论文类型",
    "paper_english_title": "论文英文标题",
    "paper_publish_time": "论文发表时间",
    "paper_institution": "论文发表单位",
    "paper_venue": "论文来源会议/期刊/发布平台",
}


def _record_values(record: dict) -> dict:
    fields = record.get("fields", {})
    source_name, source_url = url_value(fields.get("信息来源"))
    values = {name: rich_text(fields.get(feishu_name)) for name, feishu_name in FIELD_MAP.items()}
    values.update(
        feishu_record_id=record["record_id"],
        category=rich_text(fields.get("动态类型")),
        source_name=source_name,
        source_url=source_url,
        submitted_at=timestamp(fields.get("提交时间")),
        feishu_updated_at=timestamp(fields.get("最后更新时间")),
        attachments=fields.get("附件") or [],
    )
    return values


def _default_highlights(session: Session, issue: Issue) -> None:
    if session.scalar(select(IssueHighlight.id).where(IssueHighlight.issue_id == issue.id).limit(1)):
        return
    position = 1
    for category in (entry["name"] for entry in issue_category_config(session, issue)):
        rows = session.scalars(
            select(BriefItem)
            .where(
                BriefItem.issue_id == issue.id,
                BriefItem.category == category,
                BriefItem.is_active.is_(True),
            )
            .order_by(BriefItem.submitted_at, BriefItem.id)
            .limit(2)
        ).all()
        for item in rows:
            session.add(IssueHighlight(issue_id=issue.id, item_id=item.id, position=position))
            position += 1
            if position > 10:
                return


def import_issue(
    session: Session,
    *,
    issue_number: int,
    period_start: date,
    period_end: date,
    source_start: date,
    source_end: date,
    dedup_mode: str = 'current',
    client: FeishuClient | None = None,
    records: list[dict] | None = None,
    run: ImportRun | None = None,
) -> ImportRun:
    if period_start > period_end or source_start > source_end:
        raise ValueError("开始日期不能晚于结束日期")
    validate_month_period(issue_number, period_start, period_end)
    if run is None:
        run = ImportRun(issue_number=issue_number, source_start=source_start, source_end=source_end)
        session.add(run)
        session.flush()
    run.status, run.progress_stage = "running", "fetching_feishu"
    run.source_start, run.source_end = source_start, source_end
    run.error, run.finished_at = "", None
    session.commit()
    issue = session.scalar(select(Issue).where(Issue.number == issue_number))
    if not issue:
        issue = Issue(
            number=issue_number,
            period_start=period_start,
            period_end=period_end,
            source_start=source_start,
            source_end=source_end,
        )
        session.add(issue)
        session.flush()
        issue.category_config = global_category_config(session)
        issue.category_order = [entry["name"] for entry in issue.category_config]
    else:
        issue.period_start, issue.period_end = period_start, period_end
        issue.source_start, issue.source_end = source_start, source_end

    api = client or FeishuClient()
    warnings: list[str] = []
    try:
        records = records if records is not None else api.records()
        run.fetched_count = len(records)
        run.progress_stage = "filtering"
        session.commit()
        selected_records = []
        start_dt, end_dt = datetime.combine(source_start, time.min), datetime.combine(source_end, time.max)
        for record in records:
            values = _record_values(record)
            if values["submitted_at"] and start_dt <= values["submitted_at"] <= end_dt:
                selected_records.append((record, values))

        # Records written by the公众号 bot have already been inserted into
        # this issue precisely by record_id. Do not process them a second time
        # during the ordinary Feishu window import.
        wechat_record_ids = set(session.scalars(
            select(WechatImportCandidate.feishu_record_id)
            .join(WechatImportBatch, WechatImportCandidate.batch_id == WechatImportBatch.id)
            .where(WechatImportBatch.issue_id == issue.id,
                   WechatImportCandidate.feishu_record_id != "")
        ))
        skipped_bot = sum(values["feishu_record_id"] in wechat_record_ids for _, values in selected_records)
        if skipped_bot:
            selected_records = [(record, values) for record, values in selected_records
                                if values["feishu_record_id"] not in wechat_record_ids]
            warnings.append(f"已跳过本期公众号机器人提交的产业动态 {skipped_bot} 条")

        run.progress_stage = "importing"
        run.progress_current = 0
        run.progress_total = len(selected_records)
        run.imported_count = 0
        run.warnings = warnings
        session.commit()

        config = issue_category_config(session, issue)
        allowed = [entry["name"] for entry in config]
        keys = category_key_map(session, issue)
        seen: set[str] = set()
        for index, (record, values) in enumerate(selected_records, start=1):
            record_id = values.pop("feishu_record_id")
            raw_attachments = values.pop("attachments")
            category = values["category"]
            classification_source = "feishu"
            if category not in allowed:
                original_category = category
                category = classify(values["title"], values["content"], allowed) or "待分类"
                classification_source = "llm" if category != "待分类" else "pending"
                if category == "待分类" and original_category:
                    warnings.append(f"飞书栏目“{original_category}”尚未在后台栏目配置中添加：{values['title']}")
            values["category"] = category
            values["content"] = normalize_body_content(values["content"])
            values["category_key"] = keys.get(category, "")
            values["classification_source"] = classification_source
            item = session.scalar(select(BriefItem).where(BriefItem.feishu_record_id == record_id))
            if not item:
                item = BriefItem(issue_id=issue.id, feishu_record_id=record_id, **values)
                session.add(item)
                session.flush()
            else:
                item.issue_id = issue.id
                protected = set(item.manual_overrides or [])
                for key, value in values.items():
                    if key not in protected and not (key == "category_key" and "category" in protected):
                        setattr(item, key, value)
                if not item.manual_deleted and not item.dedup_excluded:
                    item.is_active = True
            seen.add(record_id)
            for raw in raw_attachments if isinstance(raw_attachments, list) else [raw_attachments]:
                token = raw.get("file_token") if isinstance(raw, dict) else None
                if not token:
                    continue
                attachment = session.scalar(
                    select(Attachment).where(Attachment.item_id == item.id, Attachment.file_token == token)
                )
                if attachment and attachment.local_path and Path(attachment.local_path).exists():
                    if not attachment.caption and (attachment.mime_type or "").startswith("image/"):
                        attachment.caption = generate_image_caption(item.title, item.content, attachment.local_path)
                    continue
                try:
                    path, digest, mime = api.download_attachment(raw, settings.attachments_dir / str(issue.number))
                    if not attachment:
                        attachment = Attachment(item_id=item.id, file_token=token, filename=raw.get("name") or token)
                        session.add(attachment)
                    attachment.local_path, attachment.sha256, attachment.mime_type = path, digest, mime
                    if mime.startswith("image/"):
                        attachment.caption = generate_image_caption(item.title, item.content, path)
                except Exception as exc:
                    warnings.append(f"附件 {token} 下载失败：{exc}")
            run.progress_current = index
            run.imported_count = index
            run.warnings = warnings
            if index % 5 == 0 or index == len(selected_records):
                session.commit()

        old_items = session.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id)).all()
        for item in old_items:
            if item.feishu_record_id not in seen and item.source_kind == "feishu":
                item.is_active = False
        session.flush()
        run.progress_stage = "embedding"
        session.commit()
        active_items = session.scalars(select(BriefItem).where(
            BriefItem.issue_id == issue.id,
            BriefItem.is_active.is_(True),
            BriefItem.manual_deleted.is_(False),
        )).all()
        ensure_embeddings(session, active_items)
        session.commit()
        run.progress_stage = "deduplicating"
        session.commit()
        def report_dedup(stage: str, current: int, total: int) -> None:
            # Publish progress separately without committing partially applied
            # deduplication decisions in the main transaction.
            if session.get_bind().dialect.name != 'mysql':
                return
            with Session(bind=session.get_bind()) as progress_db:
                progress_run = progress_db.get(ImportRun, run.id)
                if progress_run and progress_run.status == 'running':
                    progress_run.progress_stage = stage
                    progress_run.progress_current = current
                    progress_run.progress_total = total
                    progress_db.commit()
        dedup = deduplicate_issue(session, issue.id, progress=report_dedup, mode=dedup_mode)
        run.deduplicated_count = dedup.deduplicated_count
        run.dedup_pending_count = dedup.pending_count
        run.dedup_error = dedup.qwen_error
        if dedup.qwen_error:
            warnings.append(f"Qwen去重裁决不可用：{dedup.qwen_error}")
        if issue.status == "published" and dedup.pending_count:
            raise RuntimeError(f"发现 {dedup.pending_count} 组待审核重复候选，已发布期次导入已回滚")
        _default_highlights(session, issue)
        run.imported_count = len(selected_records)
        run.pending_count = session.scalar(
            select(__import__("sqlalchemy").func.count(BriefItem.id)).where(
                BriefItem.issue_id == issue.id,
                BriefItem.category == "待分类",
                BriefItem.is_active.is_(True),
            )
        ) or 0
        run.warnings = warnings
        run.status = "done"
        run.progress_stage = "done"
        run.progress_current = run.progress_total
        run.finished_at = datetime.utcnow()
        session.flush()
        if issue.status == "published" and issue.number >= 24:
            from .pdf import generate_pdf
            try:
                generate_pdf(session, issue)
            except Exception as exc:
                issue.pdf_error = str(exc)
        return run
    except Exception as exc:
        run.status = "failed"
        run.progress_stage = "failed"
        run.error = str(exc)
        run.warnings = warnings
        run.finished_at = datetime.utcnow()
        session.flush()
        raise

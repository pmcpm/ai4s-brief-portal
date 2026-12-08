from __future__ import annotations

from datetime import datetime
from datetime import time, timedelta
from pathlib import Path
import mimetypes
import hashlib
import json
import os
import secrets
import uuid
from typing import Literal

import httpx

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..config import settings
from ..db import SessionLocal, get_db
from ..models import (AIModelConfig, Attachment, BriefItem, CategoryDefinition, DedupGroup, DedupMember, ImportRun, Issue,
                      IssueHighlight, WechatImportBatch, WechatImportCandidate, EmbeddingRun)
from ..schemas import (AttachmentEditIn, CategoryConfigIn, CategoryEditIn, DedupDecisionIn, HighlightsIn,
                       ImportIssueIn, IssueEditIn, ItemWriteIn, LoginIn, ITEM_EDIT_FIELDS,
                       ModelConfigIn, WechatCandidateEditIn, WechatWriteIn, WordOverviewApplyIn, WordImportApplyIn)
from ..passwords import verify_password
from ..security import create_session, require_admin, set_session_cookie
from ..serializers import issue_summary, item_dict
from ..services.categories import category_key_map, issue_category_config, global_category_config, category_name_for_key
from ..services.importer import import_issue
from ..services.pdf import generate_pdf
from ..services.dedup import apply_group_decision, restore_group, deduplicate_issue
from ..services.feishu import FeishuClient, timestamp
from ..services.wechat_import import parse_markdown_urls, process_batch, retry_candidate, validate_month_period
from ..services.overview import OverviewError, apply_generation, generate_overview
from ..services.embeddings import backfill_embeddings, embedding_status, ensure_embeddings, invalidate_embedding
from ..services.image_caption import generate_image_caption
from ..services.text_format import normalize_body_content
from ..services.word_overview import parse_word_overview, word_import_preview, verify_word_issue
from ..services.pdf_import import parse_pdf, pdf_import_preview
from ..services.docx_history import parse_docx, _normal_title
from ..services.model_config import (RuntimeModelConfig, SLOTS, invalidate_model_config_cache,
                                     embedding_config, public_config, test_config, valid_model_endpoint)

router = APIRouter(prefix="/api/admin", tags=["管理"])


def _candidate_dict(row: WechatImportCandidate) -> dict:
    return {
        "id": row.id, "mp_name": row.mp_name, "source_url": row.source_url,
        "canonical_url": row.canonical_url, "status": row.status,
        "article_title": row.article_title, "article_date": row.article_date,
        "clean_content": row.clean_content, "generated_title": row.generated_title,
        "generated_content": row.generated_content, "decision": row.decision,
        "ai4s_relevance": row.ai4s_relevance, "foundation_model_only": row.foundation_model_only,
        "judge_reason": row.judge_reason, "judge_evidence": row.judge_evidence or [],
        "selected": row.selected, "feishu_record_id": row.feishu_record_id,
        "brief_item_id": row.brief_item_id, "error": row.error,
    }


def _batch_dict(row: WechatImportBatch, include_candidates: bool = False) -> dict:
    result = {
        "id": row.id, "issue_number": row.issue.number, "filename": row.filename,
        "status": row.status, "total_count": row.total_count,
        "processed_count": row.processed_count, "keep_count": row.keep_count,
        "reject_count": row.reject_count, "error_count": row.error_count,
        "error": row.error, "created_at": row.created_at.isoformat(),
    }
    if include_candidates:
        result["candidates"] = [_candidate_dict(item) for item in sorted(row.candidates, key=lambda x: x.id)]
    return result

MAX_ATTACHMENT_SIZE = 20 * 1024 * 1024
ALLOWED_ATTACHMENT_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".pdf", ".doc", ".docx",
    ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md",
}
ALLOWED_ATTACHMENT_MIME_PREFIXES = ("image/", "text/plain", "text/markdown")
ALLOWED_ATTACHMENT_MIMES = {
    "application/pdf", "application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint", "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/octet-stream",
}


def regenerate_pdf(issue_id: int) -> None:
    with SessionLocal() as db:
        issue = db.get(Issue, issue_id)
        if not issue or issue.status != "published" or issue.number < 24:
            return
        try:
            generate_pdf(db, issue)
        except Exception as exc:
            issue.pdf_error = str(exc)
        db.commit()


def schedule_pdf(background: BackgroundTasks, issue: Issue) -> None:
    if issue.status == "published" and issue.number >= 24:
        background.add_task(regenerate_pdf, issue.id)


def rebuild_if_published(db: Session, issue: Issue) -> None:
    # PDF generation is intentionally deferred until the explicit publish action.
    # Editing/review endpoints only persist database changes.
    return


def get_issue(db: Session, number: int) -> Issue:
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if not issue:
        raise HTTPException(404, "期次不存在")
    return issue


def get_item(db: Session, item_id: int) -> BriefItem:
    item = db.get(BriefItem, item_id)
    if not item:
        raise HTTPException(404, "记录不存在")
    return item


@router.post("/login")
def login(body: LoginIn, response: Response):
    if body.username != settings.admin_username or not verify_password(body.password, settings.admin_password_hash):
        raise HTTPException(401, "用户名或密码错误")
    token, csrf = create_session(body.username)
    set_session_cookie(response, token)
    return {"ok": True, "csrf_token": csrf, "username": body.username}


@router.post("/logout")
def logout(response: Response, _: dict = Depends(require_admin)):
    response.delete_cookie("portal_session")
    return {"ok": True}


@router.get("/session")
def session_info(session: dict = Depends(require_admin)):
    return {"ok": True, "username": session["u"], "csrf_token": session["csrf"]}


@router.get("/issues")
def all_issues(_: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issues = db.scalars(select(Issue).order_by(Issue.number.desc())).all()
    result = []
    for issue in issues:
        row = issue_summary(issue)
        row["pending_count"] = db.scalar(select(func.count(BriefItem.id)).where(BriefItem.issue_id == issue.id, BriefItem.category == "待分类", BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))) or 0
        row["item_count"] = db.scalar(select(func.count(BriefItem.id)).where(BriefItem.issue_id == issue.id, BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))) or 0
        row["dedup_pending_count"] = db.scalar(select(func.count(DedupGroup.id)).where(
            DedupGroup.issue_id == issue.id, DedupGroup.status == "pending", DedupGroup.confidence >= 0.9
        )) or 0
        result.append(row)
    return {"items": result}


@router.post("/issues", status_code=201)
def create_draft_issue(
    body: ImportIssueIn, _: dict = Depends(require_admin), db: Session = Depends(get_db),
):
    try:
        validate_month_period(body.issue_number, body.period_start, body.period_end)
        if body.period_start > body.period_end or body.source_start > body.source_end:
            raise ValueError("开始日期不能晚于结束日期")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    issue = Issue(
        number=body.issue_number, period_start=body.period_start, period_end=body.period_end,
        source_start=body.source_start, source_end=body.source_end, status="draft",
        source_kind="manual",
    )
    db.add(issue)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if db.scalar(select(Issue.id).where(Issue.number == body.issue_number)) is not None:
            raise HTTPException(409, "期次已存在，请从期次审核选择") from exc
        raise
    return issue_summary(issue)


@router.get("/issues/{number}")
def admin_issue(number: int, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if not issue:
        raise HTTPException(404, "期次不存在")
    items = db.scalars(select(BriefItem).options(selectinload(BriefItem.attachments)).where(BriefItem.issue_id == issue.id, BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False)).order_by(BriefItem.submitted_at, BriefItem.id)).all()
    deleted_items = db.scalars(select(BriefItem).options(selectinload(BriefItem.attachments)).where(BriefItem.issue_id == issue.id, BriefItem.manual_deleted.is_(True)).order_by(BriefItem.submitted_at.desc(), BriefItem.id.desc())).all()
    highlights = db.scalars(select(IssueHighlight).where(IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)).all()
    config = issue_category_config(db, issue)
    payload = issue_summary(issue)
    payload["category_config"] = config
    payload["items"] = [item_dict(item) for item in items]
    payload["deleted_items"] = [item_dict(item) for item in deleted_items]
    payload["highlight_ids"] = [h.item_id for h in highlights]
    payload["category_editable"] = issue.number == db.scalar(select(func.max(Issue.number)))
    return payload


@router.put("/issues/{number}/categories")
def edit_categories(number: int, body: CategoryConfigIn, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    latest_number = db.scalar(select(func.max(Issue.number)))
    if issue.number != latest_number:
        raise HTTPException(409, "为保护历史期次，只能调整当前最新一期的栏目")
    old_config = issue_category_config(db, issue)
    old_by_key = {entry["key"]: entry for entry in old_config}
    names = [entry.name for entry in body.categories]
    if len(names) != len(set(names)):
        raise HTTPException(422, "栏目名称不能重复")
    submitted_keys = [entry.key for entry in body.categories if entry.key]
    if len(submitted_keys) != len(set(submitted_keys)):
        raise HTTPException(422, "栏目标识不能重复")
    if set(old_by_key) - set(submitted_keys):
        raise HTTPException(422, "暂不支持删除栏目")
    config: list[dict] = []
    for position, entry in enumerate(body.categories):
        key = entry.key
        if key:
            if key not in old_by_key:
                raise HTTPException(422, "栏目标识无效")
        else:
            key = f"custom-{uuid.uuid4().hex}"
        config.append({"key": key, "name": entry.name, "position": position})

    new_by_key = {entry["key"]: entry["name"] for entry in config}
    rename_by_name = {old["name"]: new_by_key[key]
                      for key, old in old_by_key.items() if old["name"] != new_by_key[key]}
    items = list(db.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id)))
    for item in items:
        if not item.category_key:
            item.category_key = next((key for key, value in old_by_key.items() if value["name"] == item.category), "")
        if item.category_key in new_by_key:
            item.category = new_by_key[item.category_key]
    groups = list(db.scalars(select(DedupGroup).where(DedupGroup.issue_id == issue.id)))
    group_ids = [group.id for group in groups]
    for group in groups:
        group.final_category = rename_by_name.get(group.final_category, group.final_category)
    if group_ids:
        for member in db.scalars(select(DedupMember).where(DedupMember.group_id.in_(group_ids))):
            member.original_category = rename_by_name.get(member.original_category, member.original_category)
    for attr in ("overview_supporting_items", "overview_candidate_supporting_items"):
        value = getattr(issue, attr) or {}
        setattr(issue, attr, {rename_by_name.get(key, key): ids for key, ids in value.items()})
    issue.category_config = config
    issue.category_order = names

    existing_definitions = {row.key: row for row in db.scalars(select(CategoryDefinition))}
    for position, entry in enumerate(config):
        row = existing_definitions.get(entry["key"])
        if row is None:
            row = CategoryDefinition(key=entry["key"], name=entry["name"], position=position)
            db.add(row)
        else:
            row.name, row.position = entry["name"], position
    db.commit()
    return {"ok": True, "category_config": config}


IMPORT_STAGE_LABELS = {
    "queued": "等待开始", "fetching_feishu": "正在读取飞书记录", "filtering": "正在筛选提交时间",
    "importing": "正在导入条目与附件", "embedding": "正在生成向量", "deduplicating": "正在检测重复",
    "dedup_intra": "正在复核本期重复候选", "dedup_cross": "正在检测跨期重复", "dedup_saving": "正在保存去重结果",
    "dedup_candidates": "正在生成本期候选", "dedup_cross_candidates": "正在生成跨期候选", "dedup_batch": "正在批量复核候选",
    "done": "导入完成", "failed": "导入失败",
}


def _import_run_dict(run: ImportRun) -> dict:
    stage = run.progress_stage or ("done" if run.status == "done" else run.status)
    if stage == "queued":
        percent = 0
    elif stage == "fetching_feishu":
        percent = 5
    elif stage == "filtering":
        percent = 12
    elif stage == "importing":
        ratio = (run.progress_current or 0) / max(run.progress_total or 0, 1)
        percent = 15 + round(45 * min(ratio, 1))
    elif stage == "embedding":
        percent = 70
    elif stage == "deduplicating":
        percent = 88
    elif stage in {"dedup_intra", "dedup_cross", "dedup_candidates", "dedup_cross_candidates", "dedup_batch"}:
        ratio = (run.progress_current or 0) / max(run.progress_total or 0, 1)
        start, span = (85, 14) if stage == 'dedup_batch' else (80, 5) if stage == 'dedup_cross_candidates' else (75, 5)
        percent = start + round(span * min(ratio, 1))
    elif stage == "dedup_saving":
        percent = 99
    elif stage == "done":
        percent = 100
    else:
        percent = 100 if run.status == "failed" else 0
    return {"id": run.id, "issue_number": run.issue_number, "status": run.status,
            "progress_stage": stage, "progress_label": IMPORT_STAGE_LABELS.get(stage, stage),
            "progress_percent": percent, "progress_current": run.progress_current,
            "progress_total": run.progress_total, "fetched_count": run.fetched_count,
            "imported_count": run.imported_count, "pending_count": run.pending_count,
            "deduplicated_count": run.deduplicated_count,
            "dedup_pending_count": run.dedup_pending_count, "dedup_error": run.dedup_error,
            "error": run.error, "warnings": run.warnings or [],
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None}


def _run_import_task(run_id: int, values: dict) -> None:
    with SessionLocal() as db:
        run = db.get(ImportRun, run_id)
        if not run:
            return
        try:
            import_issue(db, **values, run=run)
            db.commit()
            issue = db.scalar(select(Issue).where(Issue.number == values["issue_number"]))
            if issue and not issue.overview and issue.status != "published":
                _generate_overview_task(issue.id, False, run.id)
        except Exception as exc:
            db.rollback()
            run = db.get(ImportRun, run_id)
            if run:
                run.status, run.progress_stage = "failed", "failed"
                run.error = f"{type(exc).__name__}: {exc}"[:2000]
                run.finished_at = datetime.utcnow()
                db.commit()


@router.post("/imports")
def run_import(body: ImportIssueIn, background: BackgroundTasks, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        validate_month_period(body.issue_number, body.period_start, body.period_end)
        existing = db.scalar(select(ImportRun).where(
            ImportRun.issue_number == body.issue_number,
            ImportRun.status.in_(("queued", "running")),
        ).order_by(ImportRun.id.desc()))
        if existing:
            raise HTTPException(409, f"第 {body.issue_number} 期已有导入任务正在运行")
        run = ImportRun(issue_number=body.issue_number, source_start=body.source_start,
                        source_end=body.source_end, status="queued", progress_stage="queued")
        db.add(run)
        db.commit()
        background.add_task(_run_import_task, run.id, body.model_dump())
        return _import_run_dict(run)
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(502, str(exc))


@router.get("/imports")
def import_runs(_: dict = Depends(require_admin), db: Session = Depends(get_db)):
    runs = db.scalars(select(ImportRun).order_by(ImportRun.id.desc()).limit(100)).all()
    return {"items": [_import_run_dict(run) for run in runs]}


@router.get("/imports/{run_id}")
def import_run(run_id: int, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    run = db.get(ImportRun, run_id)
    if not run:
        raise HTTPException(404, "导入任务不存在")
    return _import_run_dict(run)


@router.get("/embeddings/status")
def get_embedding_status(_: dict = Depends(require_admin), db: Session = Depends(get_db)):
    return embedding_status(db)


@router.get("/model-configs")
def get_model_configs(_: dict = Depends(require_admin), db: Session = Depends(get_db)):
    return [public_config(db.get(AIModelConfig, slot)) for slot in SLOTS if db.get(AIModelConfig, slot)]


def _resolved_model_config(slot: str, body: ModelConfigIn, row: AIModelConfig) -> RuntimeModelConfig:
    if slot not in SLOTS:
        raise HTTPException(404, "未知模型配置")
    base_url = body.base_url.strip()
    if base_url and not valid_model_endpoint(base_url):
        raise HTTPException(400, "Base URL 必须是合法的 HTTP 或 HTTPS 地址")
    key = row.api_key if body.api_key is None or not body.api_key.strip() else body.api_key.strip()
    return RuntimeModelConfig(slot, base_url, key, body.model.strip(), body.enabled)


@router.put("/model-configs/{slot}")
def save_model_config(slot: str, body: ModelConfigIn, _: dict = Depends(require_admin),
                      db: Session = Depends(get_db)):
    row = db.get(AIModelConfig, slot)
    if not row:
        raise HTTPException(404, "未知模型配置")
    cfg = _resolved_model_config(slot, body, row)
    row.base_url, row.api_key, row.model, row.enabled = cfg.base_url, cfg.api_key, cfg.model, cfg.enabled
    db.commit()
    db.refresh(row)
    invalidate_model_config_cache()
    return public_config(row)


@router.post("/model-configs/{slot}/test")
def test_model_config(slot: str, body: ModelConfigIn, _: dict = Depends(require_admin),
                      db: Session = Depends(get_db)):
    row = db.get(AIModelConfig, slot)
    if not row:
        raise HTTPException(404, "未知模型配置")
    cfg = _resolved_model_config(slot, body, row)
    if not cfg.base_url or not cfg.model:
        raise HTTPException(400, "请填写 Base URL 和模型名")
    try:
        return test_config(cfg)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        raise HTTPException(502, f"真实调用失败{f'（HTTP {status}）' if status else ''}：{type(exc).__name__}") from exc


@router.post("/embeddings/backfill")
def start_embedding_backfill(background: BackgroundTasks, force: bool = False, failed_only: bool = False,
                             _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    running = db.scalar(select(EmbeddingRun).where(EmbeddingRun.status.in_(("queued", "running")))
                        .order_by(EmbeddingRun.id.desc()))
    if running:
        return {"id": running.id, "status": running.status, "already_running": True}
    run = EmbeddingRun(
        status="queued", issue_max=24, requested_model=embedding_config().model,
        dimension=settings.embedding_dimension,
    )
    db.add(run)
    db.commit()
    background.add_task(backfill_embeddings, run.id, force=force, failed_only=failed_only)
    return {"id": run.id, "status": run.status, "already_running": False}


@router.post("/issues/{number}/wechat-batches")
async def create_wechat_batch(
    number: int, background: BackgroundTasks, file: UploadFile = File(...),
    period_start: str = Form(...), period_end: str = Form(...),
    source_start: str = Form(...), source_end: str = Form(...),
    _: dict = Depends(require_admin), db: Session = Depends(get_db),
):
    from datetime import date
    raw = await file.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise HTTPException(413, "Markdown 文件不能超过 1MB")
    try:
        display_start, display_end = date.fromisoformat(period_start), date.fromisoformat(period_end)
        import_start, import_end = date.fromisoformat(source_start), date.fromisoformat(source_end)
        if import_start > import_end:
            raise ValueError("飞书提交开始日期不能晚于结束日期")
        validate_month_period(number, display_start, display_end)
        rows = parse_markdown_urls(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(422, str(exc))
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if issue and issue.status == "published":
        raise HTTPException(409, "不能向已发布期次创建公众号导入批次")
    if not issue:
        issue = Issue(number=number, period_start=display_start, period_end=display_end,
                      source_start=import_start, source_end=import_end)
        db.add(issue)
        db.flush()
        issue.category_config = global_category_config(db)
        issue.category_order = [entry["name"] for entry in issue.category_config]
    else:
        issue.period_start, issue.period_end = display_start, display_end
        issue.source_start, issue.source_end = import_start, import_end
    batch = WechatImportBatch(issue_id=issue.id, filename=Path(file.filename or "公众号链接.md").name,
                              total_count=len(rows), status="awaiting_confirmation")
    db.add(batch)
    db.flush()
    for row in rows:
        db.add(WechatImportCandidate(batch_id=batch.id, **row))
    db.commit()
    return _batch_dict(batch)


@router.post("/wechat-batches/{batch_id}/start")
def start_wechat_batch(batch_id: int, background: BackgroundTasks,
                       _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    batch = db.get(WechatImportBatch, batch_id)
    if not batch:
        raise HTTPException(404, "公众号导入批次不存在")
    queued = db.execute(update(WechatImportBatch).where(
        WechatImportBatch.id == batch_id,
        WechatImportBatch.status == "awaiting_confirmation",
    ).values(status="queued"))
    if not queued.rowcount:
        raise HTTPException(409, "该批次已经确认或开始处理")
    db.commit()
    background.add_task(process_batch, batch_id)
    return {"ok": True, "id": batch_id, "status": "queued"}


@router.get("/wechat-batches")
def wechat_batches(_: dict = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(WechatImportBatch).options(selectinload(WechatImportBatch.issue))
                      .order_by(WechatImportBatch.id.desc()).limit(100)).all()
    return {"items": [_batch_dict(row) for row in rows]}


@router.get("/wechat-batches/{batch_id}")
def wechat_batch(batch_id: int, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.scalar(select(WechatImportBatch).options(
        selectinload(WechatImportBatch.issue), selectinload(WechatImportBatch.candidates)
    ).where(WechatImportBatch.id == batch_id))
    if not row:
        raise HTTPException(404, "公众号导入批次不存在")
    return _batch_dict(row, True)


@router.put("/wechat-candidates/{candidate_id}")
def edit_wechat_candidate(candidate_id: int, body: WechatCandidateEditIn,
                          _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(WechatImportCandidate, candidate_id)
    if not row:
        raise HTTPException(404, "候选文章不存在")
    for key, value in body.model_dump(exclude_none=True).items():
        if key in {"generated_title", "generated_content"} and not str(value).strip():
            raise HTTPException(422, "快报标题和正文不能为空")
        if key == "generated_content":
            value = normalize_body_content(value)
        setattr(row, key, value.strip() if isinstance(value, str) else value)
    db.commit()
    return _candidate_dict(row)


@router.post("/wechat-candidates/{candidate_id}/retry")
def retry_wechat_candidate(candidate_id: int, background: BackgroundTasks,
                           _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(WechatImportCandidate, candidate_id)
    if not row:
        raise HTTPException(404, "候选文章不存在")
    queued = db.execute(update(WechatImportCandidate).where(
        WechatImportCandidate.id == candidate_id,
        WechatImportCandidate.status.in_(("ready", "error", "waiting_verification")),
        WechatImportCandidate.feishu_record_id == "",
    ).values(status="queued", error="", decision="", selected=False))
    if not queued.rowcount:
        raise HTTPException(409, "该文章已排队、正在处理或已写入飞书")
    batch_id = row.batch_id
    db.commit()
    background.add_task(retry_candidate, candidate_id, batch_id)
    return {"ok": True, "status": "queued"}


@router.post("/wechat-batches/{batch_id}/write-feishu")
def write_wechat_to_feishu(batch_id: int, body: WechatWriteIn, run_postprocess: bool = True,
                           _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    batch = db.scalar(select(WechatImportBatch).options(selectinload(WechatImportBatch.issue))
                      .where(WechatImportBatch.id == batch_id))
    if not batch:
        raise HTTPException(404, "公众号导入批次不存在")
    ids = set(body.candidate_ids)
    rows = list(db.scalars(select(WechatImportCandidate).where(
        WechatImportCandidate.batch_id == batch_id,
        WechatImportCandidate.id.in_(ids) if ids else WechatImportCandidate.selected.is_(True),
    ).order_by(WechatImportCandidate.id)))
    if not rows:
        raise HTTPException(422, "请至少选择一条候选文章")
    api = FeishuClient()
    industry = category_name_for_key(db, batch.issue, "industry") or "产业动态"
    results = []
    for row in rows:
        if row.decision != "keep" or not row.generated_title or not row.generated_content:
            results.append({"id": row.id, "ok": False, "error": "文章未通过 AI4S 判断或快报不完整"})
            continue
        try:
            record: dict = {}
            row.generated_content = normalize_body_content(row.generated_content)
            fields = {
                "动态类型": industry,
                "动态标题": row.generated_title,
                "动态内容": row.generated_content,
                "信息来源": {"text": f"微信公众号“{row.mp_name}”", "link": row.source_url},
            }
            if settings.feishu_wechat_contributor:
                fields["供稿人姓名"] = settings.feishu_wechat_contributor
            if not row.feishu_record_id:
                prior = db.scalar(select(WechatImportCandidate).where(
                    WechatImportCandidate.canonical_url == row.canonical_url,
                    WechatImportCandidate.feishu_record_id != "",
                    WechatImportCandidate.id != row.id,
                ).order_by(WechatImportCandidate.id.desc()))
                row.feishu_record_id = prior.feishu_record_id if prior else ""
                if not row.feishu_record_id:
                    record = api.create_record(fields)
                    row.feishu_record_id = record.get("record_id", "")
                    if row.feishu_record_id:
                        # Persist the idempotency key immediately. A later
                        # read/embedding failure must not create a duplicate.
                        db.commit()
                if not row.feishu_record_id:
                    raise RuntimeError("飞书未返回 record_id")
            else:
                record = api.update_record(row.feishu_record_id, fields)
            # Do not issue a second GET after a successful write. Feishu may
            # return no fields, and the local import time is a safe fallback.
            submitted = timestamp((record.get("fields") or {}).get("提交时间")) or datetime.utcnow()
            item = db.scalar(select(BriefItem).where(BriefItem.feishu_record_id == row.feishu_record_id))
            values = dict(issue_id=batch.issue_id, category=industry,
                          category_key=category_key_map(db, batch.issue).get(industry, "industry"),
                          classification_source="feishu", source_kind="wechat",
                          title=row.generated_title, content=row.generated_content,
                          source_name=f"微信公众号“{row.mp_name}”", source_url=row.source_url,
                          contributor=settings.feishu_wechat_contributor,
                          submitted_at=submitted, is_active=True, manual_deleted=False)
            if not item:
                item = BriefItem(feishu_record_id=row.feishu_record_id, **values)
                db.add(item)
                db.flush()
            else:
                for key, value in values.items():
                    if key not in set(item.manual_overrides or []):
                        setattr(item, key, value)
                if item.dedup_excluded:
                    item.is_active = False
            row.brief_item_id, row.status = item.id, "written"
            results.append({"id": row.id, "ok": True, "record_id": row.feishu_record_id,
                            "brief_item_id": item.id})
            db.commit()
        except Exception as exc:
            db.rollback()
            # Preserve a successfully-created record id for idempotent retry.
            persisted = db.get(WechatImportCandidate, row.id)
            if persisted and row.feishu_record_id and not persisted.feishu_record_id:
                persisted.feishu_record_id = row.feishu_record_id
                db.commit()
            results.append({"id": row.id, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
    dedup_pending_count = 0
    if run_postprocess:
        written_ids = [item.get("brief_item_id") for item in results if item.get("ok") and item.get("brief_item_id")]
        if written_ids:
            ensure_embeddings(db, db.scalars(select(BriefItem).where(BriefItem.id.in_(written_ids))).all())
        dedup = deduplicate_issue(db, batch.issue_id)
        dedup_pending_count = dedup.pending_count
        db.commit()
    return {"items": results, "dedup_pending_count": dedup_pending_count,
            "ok_count": sum(bool(item["ok"]) for item in results)}


def _finalize_wechat_feishu_task(batch_id: int) -> None:
    with SessionLocal() as db:
        batch = db.get(WechatImportBatch, batch_id)
        if not batch:
            return
        try:
            item_ids = list(db.scalars(select(WechatImportCandidate.brief_item_id).where(
                WechatImportCandidate.batch_id == batch_id,
                WechatImportCandidate.brief_item_id.is_not(None),
            )))
            if item_ids:
                ensure_embeddings(db, db.scalars(select(BriefItem).where(BriefItem.id.in_(item_ids))).all())
            # Persist vectors before the potentially long-running semantic
            # deduplication pass.
            db.commit()
            dedup = deduplicate_issue(db, batch.issue_id)
            batch = db.get(WechatImportBatch, batch_id)
            batch.status = "completed"
            batch.error = "" if not dedup.qwen_error else f"去重提示：{dedup.qwen_error}"
            db.commit()
        except Exception as exc:
            db.rollback()
            batch = db.get(WechatImportBatch, batch_id)
            if batch:
                batch.status = "completed_with_errors"
                batch.error = f"向量化/去重失败：{type(exc).__name__}: {exc}"[:2000]
                db.commit()


@router.post("/wechat-batches/{batch_id}/finalize-feishu")
def finalize_wechat_feishu(batch_id: int, background: BackgroundTasks,
                           _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    batch = db.get(WechatImportBatch, batch_id)
    if not batch:
        raise HTTPException(404, "公众号导入批次不存在")
    item_count = db.scalar(select(func.count(WechatImportCandidate.id)).where(
        WechatImportCandidate.batch_id == batch_id,
        WechatImportCandidate.brief_item_id.is_not(None),
    )) or 0
    batch.status = "postprocessing"
    db.commit()
    background.add_task(_finalize_wechat_feishu_task, batch_id)
    return {"ok": True, "status": "postprocessing", "item_count": item_count}


@router.get("/issues/{number}/dedup-groups")
def dedup_groups(number: int, offset: int = 0, limit: int = 20, include_low: bool = False,
                 _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if not issue:
        raise HTTPException(404, "期次不存在")
    if offset < 0 or limit < 1 or limit > 100:
        raise HTTPException(422, '分页参数无效')
    high_condition = or_(
        DedupGroup.confidence >= 0.9,
        (DedupGroup.decision_method == 'incomplete_scan') & (DedupGroup.status == 'pending'),
    )
    all_condition = or_(
        DedupGroup.confidence > 0.85,
        DedupGroup.decision_method == 'manual_required',
        (DedupGroup.decision_method == 'incomplete_scan') & (DedupGroup.status == 'pending'),
    )
    high_total = db.scalar(select(func.count(DedupGroup.id)).where(DedupGroup.issue_id == issue.id, high_condition)) or 0
    all_total = db.scalar(select(func.count(DedupGroup.id)).where(DedupGroup.issue_id == issue.id, all_condition)) or 0
    low_count = max(0, all_total - high_total)
    condition = all_condition if include_low else high_condition
    total = all_total if include_low else high_total
    groups = db.scalars(select(DedupGroup).options(
        selectinload(DedupGroup.members).selectinload(DedupMember.item)
    ).where(DedupGroup.issue_id == issue.id, condition)
      .order_by(DedupGroup.confidence.desc(), DedupGroup.id).offset(offset).limit(limit)).all()
    return {"total": total, "high_total": high_total, "low_count": low_count, "items": [{
        "id": group.id, "status": group.status, "master_item_id": group.master_item_id,
        "final_category": group.final_category, "decision_method": group.decision_method,
        "confidence": group.confidence, "evidence_codes": group.evidence_codes,
        "kept_item_ids": group.kept_item_ids or ([group.master_item_id] if group.master_item_id else []),
        "reason": group.reason, "model_version": group.model_version,
        "members": [{"item": item_dict(member.item), "role": member.role,
                     "original_category": member.original_category,
                     "historical": member.item.issue_id != issue.id} for member in group.members],
    } for group in groups]}


@router.post("/issues/{number}/dedup-rerun")
def rerun_dedup(number: int, mode: Literal['current','all'] = 'current', _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    running = db.scalar(select(ImportRun.id).where(ImportRun.issue_number == number,
                        ImportRun.status.in_(['queued','running'])).limit(1))
    if running:
        raise HTTPException(409, '本期导入仍在运行，请等待完成')
    fingerprint = hashlib.sha256(f'incomplete-scan:{issue.id}'.encode()).hexdigest()
    marker = db.scalar(select(DedupGroup).where(DedupGroup.issue_id == issue.id,
                                                 DedupGroup.fingerprint == fingerprint))
    if not marker:
        marker = DedupGroup(issue_id=issue.id, fingerprint=fingerprint)
        db.add(marker)
    marker.status='pending'; marker.decision_method='incomplete_scan'; marker.confidence=0.0
    marker.reason='重复检测正在进行或未完成，请重新检测'; marker.evidence_codes=[]; marker.kept_item_ids=[]
    db.commit()
    try:
        result = deduplicate_issue(db, issue.id, mode=mode)
        marker = db.get(DedupGroup, marker.id)
        marker.status = 'restored'
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, f'重复检测未完成：{type(exc).__name__}') from exc
    return {"ok": True, "candidate_count": result.candidate_count,
            "deduplicated_count": result.deduplicated_count,
            "pending_count": result.pending_count, "error": result.qwen_error}


@router.put("/dedup-groups/{group_id}")
def confirm_dedup(group_id: int, body: DedupDecisionIn, background: BackgroundTasks,
                  _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    group = db.get(DedupGroup, group_id)
    if not group:
        raise HTTPException(404, "去重组不存在")
    try:
        apply_group_decision(db, group, body.master_item_id, body.final_category, body.kept_item_ids)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    issue = db.get(Issue, group.issue_id)
    db.commit()
    if issue.status == "published" and issue.number >= 24:
        rebuild_if_published(db, issue)
    return {"ok": True}


@router.post("/dedup-groups/{group_id}/restore")
def restore_dedup(group_id: int, background: BackgroundTasks,
                  _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    group = db.get(DedupGroup, group_id)
    if not group:
        raise HTTPException(404, "去重组不存在")
    if group.decision_method == 'incomplete_scan':
        raise HTTPException(409, '重复检测未完成，请重新检测')
    issue = db.get(Issue, group.issue_id)
    restore_group(db, group)
    db.commit()
    if issue.status == "published" and issue.number >= 24:
        rebuild_if_published(db, issue)
    return {"ok": True}


@router.put("/issues/{number}")
def edit_issue(number: int, body: IssueEditIn, background: BackgroundTasks, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if not issue:
        raise HTTPException(404, "期次不存在")
    if body.overview is not None:
        issue.overview = body.overview
        issue.overview_source = "manual"
        issue.overview_generation_error = ""
    db.commit()
    rebuild_if_published(db, issue)
    return {"ok": True}


def _overview_items(db: Session, issue: Issue) -> list[BriefItem]:
    return db.scalars(select(BriefItem).where(
        BriefItem.issue_id == issue.id, BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False)
    ).order_by(BriefItem.submitted_at, BriefItem.id)).all()


def _generate_overview_task(issue_id: int, candidate: bool = False, run_id: int | None = None) -> None:
    with SessionLocal() as db:
        issue = db.get(Issue, issue_id)
        if not issue:
            return
        try:
            result = generate_overview(issue, _overview_items(db, issue))
            # Re-read under a row lock: generation may take long enough for an
            # editor to save a manual overview in another session meanwhile.
            issue = db.scalar(select(Issue).where(Issue.id == issue_id)
                              .with_for_update().execution_options(populate_existing=True))
            if not issue:
                return
            # Automatic generation never overwrites a manual overview.
            if candidate or issue.overview_source == "manual":
                apply_generation(issue, result, candidate=True)
            else:
                apply_generation(issue, result, candidate=False)
        except Exception as exc:
            issue.overview_generation_error = f"{type(exc).__name__}: {exc}"
            if run_id:
                run = db.get(ImportRun, run_id)
                if run:
                    run.warnings = [*(run.warnings or []), f"动向概述生成失败：{type(exc).__name__}"]
        db.commit()


@router.get("/issues/{number}/overview")
def overview_info(number: int, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    return {
        "number": issue.number, "overview": issue.overview, "source": issue.overview_source,
        "generated_at": issue.overview_generated_at.isoformat() if issue.overview_generated_at else None,
        "error": issue.overview_generation_error, "supporting_items": issue.overview_supporting_items or {},
        "candidate": issue.overview_candidate, "candidate_supporting_items": issue.overview_candidate_supporting_items or {},
    }


@router.post("/issues/{number}/word-preview")
async def word_preview(number: int, file: UploadFile = File(...),
                       _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    if Path(file.filename or '').suffix.lower() != '.docx':
        raise HTTPException(422, '请选择 DOCX 文件')
    raw = await file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(413, 'Word 文件不能超过 10MB')
    items = _overview_items(db, issue)
    reserved = list(db.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id,
                          or_(BriefItem.is_active.is_(False), BriefItem.manual_deleted.is_(True)))))
    try:
        result = word_import_preview(raw, number, items, set(category_key_map(db, issue)), reserved)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(422, f'无法解析 Word：{type(exc).__name__}') from exc
    result['previous_overview'] = issue.overview or ''
    result['previous_item_ids'] = list(db.scalars(select(IssueHighlight.item_id).where(
        IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)))
    return result


@router.post("/issues/{number}/word-apply")
def word_apply(number: int, body: WordOverviewApplyIn, _: dict = Depends(require_admin),
               db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number).with_for_update())
    if not issue:
        raise HTTPException(404, '期次不存在')
    existing = list(db.scalars(select(IssueHighlight.item_id).where(
        IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)))
    if (issue.overview or '') != body.previous_overview or existing != body.previous_item_ids:
        raise HTTPException(409, '期次内容已变化，请重新预览 Word')
    if not body.overview.strip() or len(set(body.item_ids)) != len(body.item_ids):
        raise HTTPException(422, '概述不能为空，要目不能重复')
    valid = set(db.scalars(select(BriefItem.id).where(
        BriefItem.issue_id == issue.id, BriefItem.id.in_(body.item_ids),
        BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))))
    if valid != set(body.item_ids):
        raise HTTPException(422, '要目包含不存在或已删除的条目')
    db.query(IssueHighlight).filter(IssueHighlight.issue_id == issue.id).delete()
    db.flush()
    for position, item_id in enumerate(body.item_ids, 1):
        db.add(IssueHighlight(issue_id=issue.id, item_id=item_id, position=position))
    issue.overview = body.overview
    issue.overview_source = 'manual'
    issue.overview_generation_error = ''
    db.commit()
    return {'ok': True}


def _index_word_items(item_ids: list[int]) -> None:
    with SessionLocal() as db:
        try:
            items = list(db.scalars(select(BriefItem).where(BriefItem.id.in_(item_ids))))
            ensure_embeddings(db, items)
            db.commit()
        except Exception:
            db.rollback()


@router.post('/issues/{number}/word-apply-file')
async def word_apply_file(number: int, background: BackgroundTasks, file: UploadFile = File(...),
                          payload: str = Form(...), _: dict = Depends(require_admin),
                          db: Session = Depends(get_db)):
    try:
        body = WordImportApplyIn.model_validate_json(payload)
    except ValueError as exc:
        raise HTTPException(422, '导入参数无效') from exc
    if Path(file.filename or '').suffix.lower() != '.docx':
        raise HTTPException(422, '请选择 DOCX 文件')
    raw = await file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(413, 'Word 文件不能超过 10MB')
    if hashlib.sha256(raw).hexdigest() != body.document_sha256:
        raise HTTPException(409, 'Word 文件与预览不一致，请重新预览')
    try:
        # Apply the same archive size and structural checks as preview.
        parse_word_overview(raw, [])
        verify_word_issue(raw, number)
        parsed = parse_docx(Path('uploaded.docx'), raw=raw, issue_number=number)
    except Exception as exc:
        raise HTTPException(422, f'无法解析 Word：{type(exc).__name__}') from exc
    issue = db.scalar(select(Issue).where(Issue.number == number).with_for_update())
    if not issue:
        raise HTTPException(404, '期次不存在')
    existing = list(db.scalars(select(IssueHighlight.item_id).where(
        IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)))
    if (issue.overview or '') != body.previous_overview or existing != body.previous_item_ids:
        raise HTTPException(409, '期次内容已变化，请重新预览 Word')
    if not body.overview.strip() or len(set(body.item_ids)) != len(body.item_ids):
        raise HTTPException(422, '概述不能为空，要目不能重复')
    indexes = body.new_indexes
    if len(set(indexes)) != len(indexes) or any(i < 0 or i >= len(parsed.items) for i in indexes):
        raise HTTPException(422, '新增条目选择无效')
    keys = category_key_map(db, issue)
    all_items = list(db.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id)))
    known_titles = {_normal_title(item.title) for item in all_items}
    proposed_titles = [_normal_title(parsed.items[i].title) for i in indexes]
    if len(set(proposed_titles)) != len(proposed_titles) or any(not t or t in known_titles for t in proposed_titles):
        raise HTTPException(409, '所选条目已存在或存在重复标题，请重新预览')
    if any(parsed.items[i].category not in keys for i in indexes):
        raise HTTPException(422, 'Word 栏目与本期栏目不匹配，请先检查栏目配置')
    active_ids = {item.id for item in all_items if item.is_active and not item.manual_deleted}
    if any((item_id > 0 and item_id not in active_ids) or
           (item_id <= 0 and -item_id - 1 not in indexes) for item_id in body.item_ids):
        raise HTTPException(422, '要目包含无效或未选择新增的条目')
    created_paths = []
    commit_started = False
    try:
        added = {}
        attachment_root = settings.attachments_dir.resolve()
        issue_dir = (attachment_root / str(issue.number)).resolve()
        if attachment_root not in issue_dir.parents:
            raise ValueError('附件目录越界')
        for index in indexes:
            row = parsed.items[index]
            item = BriefItem(issue_id=issue.id, feishu_record_id=f'word-{uuid.uuid4().hex}',
                source_kind='word', classification_source='word', category=row.category,
                category_key=keys[row.category], title=row.title, content=row.content,
                source_name=row.source_name[:500], source_url=row.source_url, contributor=row.contributor[:255],
                patent_source=row.patent_source[:255], patent_number=row.patent_number[:255],
                paper_venue=row.paper_venue, submitted_at=datetime.combine(issue.period_start, time.min)+timedelta(seconds=index))
            db.add(item); db.flush(); added[index] = item.id
            for picture in row.images:
                ext = Path(picture.filename).suffix.lower()
                mime = mimetypes.guess_type(picture.filename)[0] or ''
                if ext not in {'.png','.jpg','.jpeg','.gif','.webp','.bmp'} or not mime.startswith('image/'):
                    raise ValueError('Word 包含不支持的图片格式')
                if len(picture.data) > MAX_ATTACHMENT_SIZE:
                    raise ValueError('Word 图片超过 20MB')
                issue_dir.mkdir(parents=True, exist_ok=True)
                target = issue_dir / (uuid.uuid4().hex + ext)
                with target.open('xb') as stream:
                    created_paths.append(target); stream.write(picture.data)
                db.add(Attachment(item_id=item.id, file_token=f'word-{uuid.uuid4().hex}',
                    filename=Path(picture.filename).name, local_path=str(target),
                    sha256=hashlib.sha256(picture.data).hexdigest(), mime_type=mime, caption=picture.caption))
        ids = [item_id if item_id > 0 else added[-item_id-1] for item_id in body.item_ids]
        if len(set(ids)) != len(ids):
            raise ValueError('要目不能重复')
        db.query(IssueHighlight).filter(IssueHighlight.issue_id == issue.id).delete(); db.flush()
        for position, item_id in enumerate(ids, 1):
            db.add(IssueHighlight(issue_id=issue.id, item_id=item_id, position=position))
        issue.overview=body.overview; issue.overview_source='manual'; issue.overview_generation_error=''
        commit_started = True
        db.commit()
    except Exception as exc:
        db.rollback()
        # A failed commit may have reached the database. Preserve files when
        # its outcome is uncertain so committed attachments cannot be lost.
        if not commit_started:
            for target in created_paths:
                try: target.unlink(missing_ok=True)
                except OSError: pass
        raise HTTPException(422, f'Word 保存失败：{type(exc).__name__}: {exc}') from exc
    if added:
        background.add_task(_index_word_items, list(added.values()))
    return {'ok': True, 'added_count': len(added), 'item_ids': ids}


MAX_PDF_IMPORT_SIZE = 50 * 1024 * 1024


@router.post("/issues/{number}/pdf-preview")
async def pdf_preview(number: int, file: UploadFile = File(...),
                      _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    if Path(file.filename or "").suffix.lower() != ".pdf":
        raise HTTPException(422, '请选择 PDF 文件')
    raw = await file.read(MAX_PDF_IMPORT_SIZE + 1)
    if len(raw) > MAX_PDF_IMPORT_SIZE:
        raise HTTPException(413, 'PDF 文件不能超过 50MB')
    items = _overview_items(db, issue)
    reserved = list(db.scalars(select(BriefItem).where(
        BriefItem.issue_id == issue.id,
        or_(BriefItem.is_active.is_(False), BriefItem.manual_deleted.is_(True)),
    )))
    try:
        result = await run_in_threadpool(
            pdf_import_preview, raw, number, items, set(category_key_map(db, issue)), reserved
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(422, f'无法解析 PDF：{type(exc).__name__}') from exc
    result['previous_overview'] = issue.overview or ''
    result['previous_item_ids'] = list(db.scalars(select(IssueHighlight.item_id).where(
        IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)))
    return result


@router.post('/issues/{number}/pdf-apply-file')
async def pdf_apply_file(number: int, background: BackgroundTasks, file: UploadFile = File(...),
                         payload: str = Form(...), _: dict = Depends(require_admin),
                         db: Session = Depends(get_db)):
    try:
        body = WordImportApplyIn.model_validate_json(payload)
    except ValueError as exc:
        raise HTTPException(422, '导入参数无效') from exc
    if Path(file.filename or "").suffix.lower() != ".pdf":
        raise HTTPException(422, '请选择 PDF 文件')
    raw = await file.read(MAX_PDF_IMPORT_SIZE + 1)
    if len(raw) > MAX_PDF_IMPORT_SIZE:
        raise HTTPException(413, 'PDF 文件不能超过 50MB')
    if hashlib.sha256(raw).hexdigest() != body.document_sha256:
        raise HTTPException(409, 'PDF 文件与预览不一致，请重新预览')
    try:
        parsed = await run_in_threadpool(parse_pdf, Path('uploaded.pdf'), raw=raw, issue_number=number)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(422, f'无法解析 PDF：{type(exc).__name__}') from exc
    issue = db.scalar(select(Issue).where(Issue.number == number).with_for_update())
    if not issue:
        raise HTTPException(404, '期次不存在')
    existing = list(db.scalars(select(IssueHighlight.item_id).where(
        IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)))
    if (issue.overview or '') != body.previous_overview or existing != body.previous_item_ids:
        raise HTTPException(409, '期次内容已变化，请重新预览 PDF')
    if not body.overview.strip() or len(set(body.item_ids)) != len(body.item_ids):
        raise HTTPException(422, '概述不能为空，要目不能重复')
    indexes = body.new_indexes
    if len(set(indexes)) != len(indexes) or any(i < 0 or i >= len(parsed.items) for i in indexes):
        raise HTTPException(422, '新增条目选择无效')
    keys = category_key_map(db, issue)
    all_items = list(db.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id)))
    known_titles = {_normal_title(item.title) for item in all_items}
    proposed_titles = [_normal_title(parsed.items[i].title) for i in indexes]
    if len(set(proposed_titles)) != len(proposed_titles) or any(not t or t in known_titles for t in proposed_titles):
        raise HTTPException(409, '所选条目已存在或存在重复标题，请重新预览')
    if any(parsed.items[i].category not in keys for i in indexes):
        raise HTTPException(422, 'PDF 栏目与本期栏目不匹配，请先检查栏目配置')
    active_ids = {item.id for item in all_items if item.is_active and not item.manual_deleted}
    if any((item_id > 0 and item_id not in active_ids) or
           (item_id <= 0 and -item_id - 1 not in indexes) for item_id in body.item_ids):
        raise HTTPException(422, '要目包含无效或未选择新增的条目')
    created_paths = []
    commit_started = False
    try:
        added = {}
        attachment_root = settings.attachments_dir.resolve()
        issue_dir = (attachment_root / str(issue.number)).resolve()
        if attachment_root not in issue_dir.parents:
            raise ValueError('附件目录越界')
        for index in indexes:
            row = parsed.items[index]
            item = BriefItem(
                issue_id=issue.id, feishu_record_id=f'pdf-{uuid.uuid4().hex}',
                source_kind='pdf', classification_source='pdf', category=row.category,
                category_key=keys[row.category], title=row.title, content=row.content,
                source_name=row.source_name[:500], source_url=row.source_url, contributor=row.contributor[:255],
                patent_source=row.patent_source[:255], patent_number=row.patent_number[:255],
                paper_venue=row.paper_venue,
                submitted_at=datetime.combine(issue.period_start, time.min) + timedelta(seconds=index),
            )
            db.add(item)
            db.flush()
            added[index] = item.id
            for picture in row.images:
                ext = Path(picture.filename).suffix.lower()
                mime = mimetypes.guess_type(picture.filename)[0] or ''
                if ext not in {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'} or not mime.startswith('image/'):
                    continue
                if len(picture.data) > MAX_ATTACHMENT_SIZE:
                    continue
                issue_dir.mkdir(parents=True, exist_ok=True)
                target = issue_dir / (uuid.uuid4().hex + ext)
                with target.open('xb') as stream:
                    created_paths.append(target)
                    stream.write(picture.data)
                db.add(Attachment(
                    item_id=item.id, file_token=f'pdf-{uuid.uuid4().hex}',
                    filename=Path(picture.filename).name, local_path=str(target),
                    sha256=hashlib.sha256(picture.data).hexdigest(), mime_type=mime, caption=picture.caption,
                ))
        ids = [item_id if item_id > 0 else added[-item_id - 1] for item_id in body.item_ids]
        if len(set(ids)) != len(ids):
            raise ValueError('要目不能重复')
        db.query(IssueHighlight).filter(IssueHighlight.issue_id == issue.id).delete()
        db.flush()
        for position, item_id in enumerate(ids, 1):
            db.add(IssueHighlight(issue_id=issue.id, item_id=item_id, position=position))
        issue.overview = body.overview
        issue.overview_source = 'manual'
        issue.overview_generation_error = ''
        commit_started = True
        db.commit()
    except Exception as exc:
        db.rollback()
        if not commit_started:
            for target in created_paths:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    pass
        raise HTTPException(422, 'PDF 保存失败，请检查所选条目及附件') from exc
    if added:
        background.add_task(_index_word_items, list(added.values()))
    return {'ok': True, 'added_count': len(added), 'item_ids': ids}


@router.post("/issues/{number}/overview/generate")
def generate_overview_endpoint(number: int, background: BackgroundTasks,
                               _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    background.add_task(_generate_overview_task, issue.id, True if issue.overview_source == "manual" else False)
    issue.overview_generation_error = ""
    db.commit()
    return {"ok": True, "status": "queued"}


@router.post("/issues/{number}/overview/apply")
def apply_overview_endpoint(number: int, background: BackgroundTasks,
                            _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    if not issue.overview_candidate:
        raise HTTPException(409, "暂无可应用的概述候选")
    issue.overview = issue.overview_candidate
    issue.overview_supporting_items = issue.overview_candidate_supporting_items or {}
    issue.overview_source = "manual"
    issue.overview_generated_at = datetime.utcnow()
    issue.overview_candidate = ""
    issue.overview_candidate_supporting_items = {}
    db.commit()
    rebuild_if_published(db, issue)
    return {"ok": True}


@router.put("/items/{item_id}/category")
def edit_category(item_id: int, body: CategoryEditIn, background: BackgroundTasks, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    item = db.get(BriefItem, item_id)
    if not item:
        raise HTTPException(404, "记录不存在")
    issue = db.get(Issue, item.issue_id)
    keys = category_key_map(db, issue)
    if body.category not in keys:
        raise HTTPException(422, "无效栏目")
    item.category, item.category_key, item.classification_source = body.category, keys[body.category], "manual"
    item.manual_overrides = list(dict.fromkeys([*(item.manual_overrides or []), "category"]))
    db.commit()
    if issue.status == "published" and issue.number >= 24:
        rebuild_if_published(db, issue)
    return {"ok": True}


@router.post("/issues/{number}/items")
def create_item(number: int, body: ItemWriteIn, background: BackgroundTasks,
                _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = get_issue(db, number)
    values = body.model_dump()
    values["content"] = normalize_body_content(values["content"])
    keys = category_key_map(db, issue)
    if values["category"] not in keys:
        raise HTTPException(422, "无效栏目")
    values["category_key"] = keys[values["category"]]
    item = BriefItem(
        issue_id=issue.id,
        feishu_record_id=f"manual-{uuid.uuid4().hex}",
        source_kind="manual",
        classification_source="manual",
        manual_overrides=list(ITEM_EDIT_FIELDS),
        **values,
    )
    db.add(item)
    db.flush()
    ensure_embeddings(db, [item])
    db.commit()
    db.refresh(item)
    rebuild_if_published(db, issue)
    return item_dict(item)


@router.put("/items/{item_id}")
def edit_item(item_id: int, body: ItemWriteIn, background: BackgroundTasks,
              _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    item = get_item(db, item_id)
    if item.manual_deleted:
        raise HTTPException(409, "请先恢复已删除条目")
    issue = db.get(Issue, item.issue_id)
    keys = category_key_map(db, issue)
    if body.category not in keys:
        raise HTTPException(422, "无效栏目")
    changed = set(item.manual_overrides or [])
    values = body.model_dump()
    values["content"] = normalize_body_content(values["content"])
    for field, value in values.items():
        if getattr(item, field) != value:
            changed.add(field)
            setattr(item, field, value)
    item.manual_overrides = sorted(changed)
    item.category_key = keys[item.category]
    item.classification_source = "manual"
    invalidate_embedding(db, item.id)
    ensure_embeddings(db, [item])
    db.commit()
    rebuild_if_published(db, issue)
    return item_dict(item)


@router.delete("/items/{item_id}")
def delete_item(item_id: int, background: BackgroundTasks,
                _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    item = get_item(db, item_id)
    item.manual_deleted = True
    item.is_active = False
    db.query(IssueHighlight).filter(IssueHighlight.item_id == item.id).delete()
    issue = db.get(Issue, item.issue_id)
    db.commit()
    rebuild_if_published(db, issue)
    return {"ok": True}


@router.post("/items/{item_id}/restore")
def restore_item(item_id: int, background: BackgroundTasks,
                 _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    item = get_item(db, item_id)
    item.manual_deleted = False
    item.is_active = True
    issue = db.get(Issue, item.issue_id)
    ensure_embeddings(db, [item])
    db.commit()
    rebuild_if_published(db, issue)
    return {"ok": True}


@router.post("/items/{item_id}/attachments")
async def upload_attachment(item_id: int, background: BackgroundTasks, file: UploadFile = File(...),
                            _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    item = get_item(db, item_id)
    if item.manual_deleted:
        raise HTTPException(409, "不能向已删除条目上传附件")
    original_name = Path(file.filename or "").name
    suffix = Path(original_name).suffix.lower()
    if not original_name or suffix not in ALLOWED_ATTACHMENT_EXTENSIONS:
        raise HTTPException(422, "不支持的附件格式")
    destination_dir = settings.attachments_dir / str(item.issue.number)
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / f"manual-{uuid.uuid4().hex}{suffix}"
    size = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_ATTACHMENT_SIZE:
                    raise HTTPException(413, "附件不能超过 20MB")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    mime = file.content_type or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    if mime not in ALLOWED_ATTACHMENT_MIMES and not mime.startswith(ALLOWED_ATTACHMENT_MIME_PREFIXES):
        destination.unlink(missing_ok=True)
        raise HTTPException(422, "附件 MIME 类型与允许格式不符")
    attachment = Attachment(
        item_id=item.id, file_token=f"manual-{secrets.token_urlsafe(18)}", filename=original_name,
        mime_type=mime, local_path=str(destination), caption="",
    )
    if mime.startswith("image/"):
        attachment.caption = await run_in_threadpool(
            generate_image_caption, item.title, item.content, destination
        )
    db.add(attachment)
    issue = db.get(Issue, item.issue_id)
    db.commit()
    db.refresh(attachment)
    rebuild_if_published(db, issue)
    return {"id": attachment.id, "filename": attachment.filename, "mime_type": attachment.mime_type,
            "caption": attachment.caption, "url": f"/api/public/attachments/{attachment.id}"}


@router.put("/attachments/{attachment_id}")
def edit_attachment(attachment_id: int, body: AttachmentEditIn, background: BackgroundTasks,
                    _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    attachment = db.get(Attachment, attachment_id)
    if not attachment or attachment.is_deleted:
        raise HTTPException(404, "附件不存在")
    attachment.filename, attachment.caption = body.filename, body.caption
    item = db.get(BriefItem, attachment.item_id)
    issue = db.get(Issue, item.issue_id)
    db.commit()
    rebuild_if_published(db, issue)
    return {"ok": True}


@router.delete("/attachments/{attachment_id}")
def delete_attachment(attachment_id: int, background: BackgroundTasks,
                      _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    attachment = db.get(Attachment, attachment_id)
    if not attachment or attachment.is_deleted:
        raise HTTPException(404, "附件不存在")
    attachment.is_deleted = True
    item = db.get(BriefItem, attachment.item_id)
    issue = db.get(Issue, item.issue_id)
    db.commit()
    rebuild_if_published(db, issue)
    return {"ok": True}


@router.put("/issues/{number}/highlights")
def edit_highlights(number: int, body: HighlightsIn, background: BackgroundTasks, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number).with_for_update())
    if not issue:
        raise HTTPException(404, "期次不存在")
    unique_ids = list(dict.fromkeys(body.item_ids))
    valid = set(db.scalars(select(BriefItem.id).where(BriefItem.issue_id == issue.id, BriefItem.id.in_(unique_ids), BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))).all()) if unique_ids else set()
    if len(valid) != len(unique_ids):
        raise HTTPException(422, "要目包含无效记录")
    db.query(IssueHighlight).filter(IssueHighlight.issue_id == issue.id).delete()
    for position, item_id in enumerate(unique_ids, 1):
        db.add(IssueHighlight(issue_id=issue.id, item_id=item_id, position=position))
    db.commit()
    if issue.status == "published" and issue.number >= 24:
        rebuild_if_published(db, issue)
    return {"ok": True}


@router.post("/issues/{number}/publish")
def publish_issue(number: int, force: bool = False, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if not issue:
        raise HTTPException(404, "期次不存在")
    latest = db.scalar(select(ImportRun).where(ImportRun.issue_number == number).order_by(ImportRun.id.desc()).limit(1))
    if latest and not force and (latest.status in ('queued', 'running') or
                                (latest.status == 'failed' and '重复检测未完成' in (latest.error or ''))):
        raise HTTPException(409, '重复检测尚未完成，不能发布')
    pending = db.scalar(select(func.count(BriefItem.id)).where(BriefItem.issue_id == issue.id, BriefItem.category == "待分类", BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))) or 0
    if pending:
        raise HTTPException(409, f"仍有 {pending} 条待分类记录")
    dedup_pending = db.scalar(select(func.count(DedupGroup.id)).where(
        DedupGroup.issue_id == issue.id, DedupGroup.status == "pending", DedupGroup.confidence >= 0.9)) or 0
    if dedup_pending and not force:
        raise HTTPException(409, f"仍有 {dedup_pending} 组重复候选待审核")
    if not issue.overview and issue.number != 24:
        raise HTTPException(409, "请先填写本期概述")
    issue.status, issue.published_at = "published", datetime.utcnow()
    if issue.number >= 24:
        try:
            generate_pdf(db, issue)
        except Exception as exc:
            issue.pdf_error = str(exc)
            issue.status = "draft"
            issue.published_at = None
            db.commit()
            raise HTTPException(500, f"发布未完成，PDF 生成失败：{issue.pdf_error}")
    db.commit()
    return {"ok": True, "pdf_error": ""}


@router.post("/issues/{number}/pdf")
def rebuild_pdf(number: int, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number))
    if not issue:
        raise HTTPException(404, "期次不存在")
    if issue.number < 24:
        raise HTTPException(409, "历史第1至23期不在PDF生成范围内")
    try:
        path = generate_pdf(db, issue)
        db.commit()
        return {"ok": True, "path": str(path), "version": issue.pdf_version}
    except Exception as exc:
        issue.pdf_error = str(exc)
        db.commit()
        raise HTTPException(500, str(exc))

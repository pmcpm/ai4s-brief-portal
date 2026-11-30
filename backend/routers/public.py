from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..config import settings
from ..db import get_db
from ..models import Attachment, BriefItem, Issue, IssueHighlight
from ..serializers import issue_summary, item_dict
from ..services.categories import issue_category_config, nonempty_category_names

router = APIRouter(prefix="/api/public", tags=["公开"])


@router.get("/issues")
def list_issues(db: Session = Depends(get_db)):
    issues = db.scalars(select(Issue).where(Issue.status == "published").order_by(Issue.number.desc())).all()
    return {"items": [issue_summary(issue) for issue in issues]}


@router.get("/issues/latest")
def latest_issue(db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.status == "published").order_by(Issue.number.desc()).limit(1))
    if not issue:
        raise HTTPException(404, "暂无已发布期次")
    return issue_summary(issue)


@router.get("/issues/{number}")
def issue_detail(number: int, db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number, Issue.status == "published"))
    if not issue:
        raise HTTPException(404, "期次不存在或未发布")
    items = db.scalars(
        select(BriefItem)
        .options(selectinload(BriefItem.attachments))
        .where(BriefItem.issue_id == issue.id, BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))
        .order_by(BriefItem.submitted_at, BriefItem.id)
    ).all()
    highlights = db.scalars(
        select(IssueHighlight)
        .options(selectinload(IssueHighlight.item).selectinload(BriefItem.attachments))
        .where(IssueHighlight.issue_id == issue.id)
        .order_by(IssueHighlight.position)
    ).all()
    payload = issue_summary(issue)
    issue_category_config(db, issue)
    category_order = nonempty_category_names(db, issue, list(items))
    payload["category_order"] = category_order
    payload["counts"] = {category: sum(i.category == category for i in items) for category in category_order}
    payload["categories"] = {category: [item_dict(i) for i in items if i.category == category] for category in category_order}
    payload["highlights"] = [item_dict(h.item) for h in highlights if h.item.is_active and not h.item.manual_deleted]
    payload["total"] = len(items)
    return payload


@router.get("/attachments/{attachment_id}")
def attachment_file(attachment_id: int, db: Session = Depends(get_db)):
    attachment = db.get(Attachment, attachment_id)
    if not attachment or attachment.is_deleted or not Path(attachment.local_path).exists():
        raise HTTPException(404, "附件不存在")
    item_state = db.execute(
        select(Issue.status, BriefItem.is_active, BriefItem.manual_deleted).join(BriefItem, BriefItem.issue_id == Issue.id).where(BriefItem.id == attachment.item_id)
    )
    row = item_state.first()
    if not row or row[0] != "published" or not row[1] or row[2]:
        raise HTTPException(404, "附件不存在")
    return FileResponse(attachment.local_path, media_type=attachment.mime_type, filename=attachment.filename)


@router.get("/issues/{number}/pdf")
def issue_pdf(number: int, db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number, Issue.status == "published"))
    if not issue or not issue.pdf_path or not Path(issue.pdf_path).exists():
        raise HTTPException(404, "PDF 尚未生成")
    return FileResponse(issue.pdf_path, media_type="application/pdf", filename=Path(issue.pdf_path).name,
                        headers={"Cache-Control": "no-cache, must-revalidate"})


@router.get("/issues/{number}/document")
def issue_document(number: int, db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.number == number, Issue.status == "published"))
    if not issue or not issue.source_document_path:
        raise HTTPException(404, "原始文档不存在")
    source = Path(issue.source_document_path).resolve()
    documents_root = settings.documents_dir.resolve()
    if documents_root not in source.parents or not source.is_file():
        raise HTTPException(404, "原始文档不存在")
    return FileResponse(
        source, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=issue.source_document_name or source.name,
    )

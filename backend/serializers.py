from __future__ import annotations

from .models import BriefItem, Issue
from .services.categories import normalized_config
from .services.text_format import normalize_body_content
from .services.contacts import editorial_contacts


def item_dict(item: BriefItem) -> dict:
    return {
        "id": item.id,
        "feishu_record_id": item.feishu_record_id,
        "dynamic_id": item.dynamic_id,
        "category": item.category,
        "category_key": item.category_key,
        "title": item.title,
        "content": normalize_body_content(item.content),
        "source_name": item.source_name,
        "source_url": item.source_url,
        "contributor": item.contributor,
        "patent_source": item.patent_source,
        "patent_number": item.patent_number,
        "paper_language": item.paper_language,
        "paper_type": item.paper_type,
        "paper_english_title": item.paper_english_title,
        "paper_publish_time": item.paper_publish_time,
        "paper_institution": item.paper_institution,
        "paper_venue": item.paper_venue,
        "submitted_at": item.submitted_at.isoformat() if item.submitted_at else None,
        "source_kind": item.source_kind,
        "classification_source": item.classification_source,
        "manual_deleted": item.manual_deleted,
        "manual_overrides": item.manual_overrides or [],
        "dedup_excluded": item.dedup_excluded,
        "attachments": [
            {"id": a.id, "filename": a.filename, "mime_type": a.mime_type, "caption": a.caption,
             "url": f"/api/public/attachments/{a.id}"}
            for a in item.attachments
            if a.local_path and not a.is_deleted
        ],
    }


def issue_summary(issue: Issue) -> dict:
    return {
        "number": issue.number,
        "period_start": issue.period_start.isoformat(),
        "period_end": issue.period_end.isoformat(),
        "status": issue.status,
        "overview": issue.overview,
        "overview_source": issue.overview_source,
        "overview_generated_at": issue.overview_generated_at.isoformat() if issue.overview_generated_at else None,
        "overview_generation_error": issue.overview_generation_error,
        "overview_supporting_items": issue.overview_supporting_items or {},
        "overview_candidate": issue.overview_candidate,
        "overview_candidate_supporting_items": issue.overview_candidate_supporting_items or {},
        "published_at": issue.published_at.isoformat() if issue.published_at else None,
        "pdf_url": f"/api/public/issues/{issue.number}/pdf?v={issue.pdf_version}" if issue.pdf_path else None,
        "pdf_version": issue.pdf_version,
        "pdf_error": issue.pdf_error,
        "category_order": issue.category_order or [],
        "category_config": normalized_config(issue.category_config or issue.category_order or []),
        "source_kind": issue.source_kind,
        "display_date_text": issue.display_date_text,
        "publisher_names": issue.publisher_names or [],
        "editorial_contacts": editorial_contacts(issue),
        "product_intro": issue.product_intro,
        "product_statement": issue.product_statement,
        "source_document_url": (
            f"/api/public/issues/{issue.number}/document" if issue.source_document_path else None
        ),
    }

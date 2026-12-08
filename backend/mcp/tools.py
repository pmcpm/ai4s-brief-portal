from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from ..dataip.models import (
    RegistryDetail,
    RegistryRecord,
    RegistrySource,
    RegistrySourceDetail,
)
from ..models import (
    BriefItem,
    BriefItemEmbedding,
    CategoryDefinition,
    Issue,
    IssueHighlight,
)
from ..services.embeddings import EmbeddingUnavailable, decode_vector, request_embeddings
from .analytics import (
    _load_dynamic_institution_aliases,
    tool_app_export_data,
    tool_app_workbench_bootstrap,
    tool_app_workspace_state,
    tool_brief_semantic_landscape,
    tool_brief_temporal_trends,
    tool_dataip_holder_analytics,
    tool_dataip_province_industry_matrix,
    tool_dataip_province_trends,
    tool_dataip_schema_matrix,
    tool_open_ai4s_workbench,
)
from .normalization import (
    GB_INDUSTRY_SECTIONS,
    normalize_brief_source,
    normalize_industry_labels,
)
from .readonly_db import ALLOWED_SQL_TABLES, execute_readonly_sql
from .security import (
    query_vector_cache,
    sanitize_payload,
    semantic_global_limiter,
    semantic_token_limiter,
)

_DATE_RE = re.compile(r"(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})")


def _parse_date_str(value: Any) -> Optional[str]:
    if not value:
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    m = _DATE_RE.search(str(value))
    if not m:
        return None
    y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if 2018 <= y <= 2030 and 1 <= mo <= 12 and 1 <= da <= 31:
        return f"{y:04d}-{mo:02d}-{da:02d}"
    return None


def _resolve_source(session: Session, province: str) -> Optional[RegistrySource]:
    if not province:
        return None
    q = province.strip()
    sources = list(session.scalars(select(RegistrySource)))
    for s in sources:
        if s.code.lower() == q.lower() or s.name == q:
            return s
    for s in sources:
        if q in s.name or s.name.startswith(q):
            return s
    return None


def _effective_record_date(code: str, reg_on: Optional[date], raw: Any) -> Optional[str]:
    if reg_on is not None:
        return reg_on.isoformat()
    if code == "anhui" and isinstance(raw, dict):
        for k in ("详情.certInfo.issuingTime", "列表.issuingTime", "列表.publicityTime"):
            parsed = _parse_date_str(raw.get(k))
            if parsed:
                return parsed
    return None


# =====================================================================
# A. DataIP Tools (1 - 5)
# =====================================================================

def tool_dataip_overview(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    """Return overview for all 15 DataIP provinces including earliest/latest dates."""
    sources = list(session.scalars(select(RegistrySource).order_by(RegistrySource.id)))
    provinces_out = []
    total_records = 0

    for src in sources:
        cnt = int(
            session.scalar(
                select(func.count(RegistryRecord.id)).where(RegistryRecord.source_id == src.id)
            )
            or 0
        )
        total_records += cnt
        if src.code == "anhui":
            # Anhui stores most issuing dates inside raw['详情.certInfo.issuingTime']
            dates: List[str] = []
            rows = session.execute(
                select(RegistryRecord.registered_on, RegistryRecord.raw).where(
                    RegistryRecord.source_id == src.id
                )
            )
            for reg_on, raw_val in rows:
                d = _effective_record_date("anhui", reg_on, raw_val)
                if d:
                    dates.append(d)
            earliest = min(dates) if dates else None
            latest = max(dates) if dates else None
            dated_cnt = len(dates)
            distinct_days = len(set(dates))
            note = "已融合 raw.详情.certInfo.issuingTime 补全发证日期"
        else:
            agg = session.execute(
                select(
                    func.count(RegistryRecord.registered_on),
                    func.min(RegistryRecord.registered_on),
                    func.max(RegistryRecord.registered_on),
                    func.count(func.distinct(RegistryRecord.registered_on)),
                ).where(RegistryRecord.source_id == src.id)
            ).one()
            dated_cnt = int(agg[0] or 0)
            earliest = agg[1].isoformat() if agg[1] else None
            latest = agg[2].isoformat() if agg[2] else None
            distinct_days = int(agg[3] or 0)
            note = (
                "源站仅公开近期公示期数据，无历史归档"
                if src.code == "shanghai"
                else ""
            )

        provinces_out.append(
            {
                "code": src.code,
                "name": src.name,
                "parent": src.parent,
                "record_count": cnt,
                "dated_count": dated_cnt,
                "earliest_publish_date": earliest,
                "latest_publish_date": latest,
                "active_publish_days": distinct_days,
                "note": note,
            }
        )

    provinces_out.sort(key=lambda x: x["earliest_publish_date"] or "9999-99-99")
    return {
        "total_provinces": len(provinces_out),
        "total_records": total_records,
        "provinces": provinces_out,
    }


def tool_search_dataip_records(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    province = str(args.get("province") or "").strip()
    keyword = str(args.get("keyword") or "").strip()
    holder = str(args.get("holder") or "").strip()
    industry = str(args.get("industry") or "").strip()
    gb_industry = str(args.get("gb_industry") or "").strip().upper()
    status = str(args.get("status") or "").strip()
    date_from = _parse_date_str(args.get("date_from"))
    date_to = _parse_date_str(args.get("date_to"))
    limit = max(1, min(int(args.get("limit") or 20), 50))
    offset = max(0, int(args.get("offset") or 0))

    stmt = select(RegistryRecord, RegistrySource.code, RegistrySource.name).join(
        RegistrySource, RegistrySource.id == RegistryRecord.source_id
    )
    count_stmt = select(func.count(RegistryRecord.id)).join(
        RegistrySource, RegistrySource.id == RegistryRecord.source_id
    )

    filters = []
    if province:
        src = _resolve_source(session, province)
        if not src:
            return {"error": f"未找到匹配的省市：{province}", "items": [], "total": 0}
        filters.append(RegistryRecord.source_id == src.id)
    if keyword:
        like = f"%{keyword}%"
        filters.append(
            or_(
                RegistryRecord.title.like(like),
                RegistryRecord.registration_number.like(like),
                RegistryRecord.certificate_number.like(like),
                RegistryRecord.holder.like(like),
            )
        )
    if holder:
        filters.append(RegistryRecord.holder.like(f"%{holder}%"))
    if industry:
        filters.append(RegistryRecord.industry.like(f"%{industry}%"))
    if gb_industry and gb_industry in GB_INDUSTRY_SECTIONS:
        gb_name = GB_INDUSTRY_SECTIONS[gb_industry]
        # Match code-prefixed classes (e.g. 'C38 ...'), standard section name, and verified typos
        gb_conds = [
            RegistryRecord.industry.like(f"{gb_industry}__ %"),
            RegistryRecord.industry.like(f"%{gb_name}%"),
        ]
        if gb_industry == "I":
            gb_conds.append(RegistryRecord.industry.like("%信息传输、软件和信息技术服务%"))
        elif gb_industry == "L":
            gb_conds.append(RegistryRecord.industry.like("%租赁和商业服务业%"))
        filters.append(or_(*gb_conds))
    if status:
        filters.append(RegistryRecord.status.like(f"%{status}%"))
    if date_from:
        filters.append(RegistryRecord.registered_on >= date.fromisoformat(date_from))
    if date_to:
        filters.append(RegistryRecord.registered_on <= date.fromisoformat(date_to))

    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.execute(
        stmt.order_by(RegistryRecord.registered_on.desc(), RegistryRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    items = []
    for rec, code, name in rows:
        gb_labels = [f"{c} {n}" for c, n in normalize_industry_labels(rec.industry)]
        items.append(
            sanitize_payload(
                {
                    "id": rec.id,
                    "province_code": code,
                    "province_name": name,
                    "registration_number": rec.registration_number,
                    "certificate_number": rec.certificate_number,
                    "title": rec.title,
                    "holder": rec.holder,
                    "registered_on": _effective_record_date(code, rec.registered_on, rec.raw),
                    "industry": rec.industry,
                    "gb_industries": gb_labels,
                    "status": rec.status,
                    "visible": bool(rec.visible),
                }
            )
        )

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(items),
        "items": items,
    }


def tool_get_dataip_record_detail(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    record_id = args.get("record_id")
    reg_no = str(args.get("registration_number") or "").strip()
    detail_limit = max(1, min(int(args.get("detail_limit") or 30), 100))

    rec = None
    if record_id is not None:
        rec = session.get(RegistryRecord, int(record_id))
    elif reg_no:
        rec = session.scalar(
            select(RegistryRecord).where(
                or_(
                    RegistryRecord.registration_number == reg_no,
                    RegistryRecord.certificate_number == reg_no,
                )
            )
        )

    if rec is None:
        return {"error": "未找到对应的数据知识产权记录，请检查 record_id 或 registration_number"}

    src = session.get(RegistrySource, rec.source_id)
    code = src.code if src else ""
    name = src.name if src else ""

    # Provide sanitized raw summary (exclude _collector and redact all PII/secrets)
    raw_obj = rec.raw if isinstance(rec.raw, dict) else {}
    safe_raw = {}
    for k, v in raw_obj.items():
        if k == "_collector":
            continue
        if v is None or v == "":
            continue
        safe_raw[k] = sanitize_payload(v, key_name=k)

    # Fetch related details grouped by kind (excluding huge raw dumps if > 10KB per row)
    detail_rows = list(
        session.scalars(
            select(RegistryDetail)
            .where(RegistryDetail.record_id == rec.id)
            .order_by(RegistryDetail.kind, RegistryDetail.ordinal)
            .limit(detail_limit)
        )
    )
    details_by_kind: Dict[str, List[Any]] = {}
    for d in detail_rows:
        if d.kind == "原始详情":
            continue
        details_by_kind.setdefault(d.kind, []).append(sanitize_payload(d.fields))

    return {
        "id": rec.id,
        "province_code": code,
        "province_name": name,
        "registration_number": rec.registration_number,
        "certificate_number": rec.certificate_number,
        "title": rec.title,
        "holder": sanitize_payload(rec.holder),
        "registered_on": _effective_record_date(code, rec.registered_on, rec.raw),
        "industry": rec.industry,
        "status": rec.status,
        "source_url": rec.source_url,
        "visible": bool(rec.visible),
        "fields": safe_raw,
        "details": details_by_kind,
    }


def tool_aggregate_dataip_stats(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    group_by = str(args.get("group_by") or "province").strip().lower()
    province = str(args.get("province") or "").strip()
    date_from = _parse_date_str(args.get("date_from"))
    date_to = _parse_date_str(args.get("date_to"))
    top_n = max(1, min(int(args.get("top_n") or 30), 100))

    if group_by not in {"province", "month", "year", "industry", "holder", "status"}:
        return {
            "error": "group_by 仅支持：province, month, year, industry, holder, status"
        }

    src = _resolve_source(session, province) if province else None
    if province and not src:
        return {"error": f"未找到匹配的省市：{province}"}

    # For month/year when Anhui is included, compute effective date in Python for accuracy
    if group_by in {"month", "year"} and (src is None or src.code == "anhui"):
        stmt = select(
            RegistrySource.code, RegistryRecord.registered_on, RegistryRecord.raw
        ).join(RegistrySource, RegistrySource.id == RegistryRecord.source_id)
        if src is not None:
            stmt = stmt.where(RegistryRecord.source_id == src.id)
        counter: Counter = Counter()
        for code, reg_on, raw_val in session.execute(stmt):
            d = _effective_record_date(code, reg_on, raw_val if code == "anhui" else None)
            if not d:
                continue
            if date_from and d < date_from:
                continue
            if date_to and d > date_to:
                continue
            key = d[:7] if group_by == "month" else d[:4]
            counter[key] += 1
        buckets = [{"key": k, "count": v} for k, v in sorted(counter.items())]
        return {
            "group_by": group_by,
            "province": src.name if src else "全部省市",
            "total": sum(counter.values()),
            "buckets": buckets[-top_n:] if len(buckets) > top_n else buckets,
        }

    # Standard SQL aggregation for other dimensions
    if group_by == "province":
        col = RegistrySource.name
    elif group_by == "industry":
        col = RegistryRecord.industry
    elif group_by == "holder":
        col = RegistryRecord.holder
    elif group_by == "status":
        col = RegistryRecord.status
    elif group_by == "month":
        col = func.substr(func.cast(RegistryRecord.registered_on, RegistryRecord.status.type), 1, 7)
    else:
        col = func.substr(func.cast(RegistryRecord.registered_on, RegistryRecord.status.type), 1, 4)

    stmt = (
        select(col.label("k"), func.count(RegistryRecord.id).label("c"))
        .join(RegistrySource, RegistrySource.id == RegistryRecord.source_id)
    )
    if src is not None:
        stmt = stmt.where(RegistryRecord.source_id == src.id)
    if date_from:
        stmt = stmt.where(RegistryRecord.registered_on >= date.fromisoformat(date_from))
    if date_to:
        stmt = stmt.where(RegistryRecord.registered_on <= date.fromisoformat(date_to))

    if group_by in {"month", "year"}:
        stmt = stmt.where(RegistryRecord.registered_on.isnot(None)).group_by(col).order_by(col.asc())
    else:
        stmt = stmt.group_by(col).order_by(func.count(RegistryRecord.id).desc())

    rows = session.execute(stmt.limit(top_n)).all()
    buckets = [
        {"key": sanitize_payload(str(k) if k else "（空）"), "count": int(c)}
        for k, c in rows
    ]
    return {
        "group_by": group_by,
        "province": src.name if src else "全部省市",
        "returned": len(buckets),
        "buckets": buckets,
    }


def tool_get_province_schema(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    province = str(args.get("province") or "").strip()
    if not province:
        return {"error": "请指定 province（省市名称或代码，如 江苏省 / jiangsu）"}
    src = _resolve_source(session, province)
    if not src:
        return {"error": f"未找到匹配的省市：{province}"}

    # Prefer existing field dictionary in dataip_source_details if available
    dict_kind = None
    for candidate in ("字段字典", "数据字典"):
        cnt = session.scalar(
            select(func.count(RegistrySourceDetail.id)).where(
                RegistrySourceDetail.source_id == src.id,
                RegistrySourceDetail.kind == candidate,
            )
        )
        if cnt and (candidate == "字段字典" or src.code == "beijing"):
            dict_kind = candidate
            break

    if dict_kind:
        rows = list(
            session.scalars(
                select(RegistrySourceDetail.fields)
                .where(
                    RegistrySourceDetail.source_id == src.id,
                    RegistrySourceDetail.kind == dict_kind,
                )
                .order_by(RegistrySourceDetail.ordinal)
            )
        )
        fields = []
        for f in rows:
            if not isinstance(f, dict):
                continue
            if src.code == "beijing" and f.get("字典类型") != "字段":
                continue
            fields.append(sanitize_payload(f))
        return {
            "province_code": src.code,
            "province_name": src.name,
            "schema_source": f"现成字段字典(dataip_source_details.{dict_kind})",
            "field_count": len(fields),
            "fields": fields[:200],
        }

    # Otherwise summarize from up to 300 stored raw records
    raws = list(
        session.scalars(
            select(RegistryRecord.raw)
            .where(RegistryRecord.source_id == src.id)
            .limit(300)
        )
    )
    counts: Counter = Counter()
    for r in raws:
        if isinstance(r, dict):
            for k, v in r.items():
                if k == "_collector":
                    continue
                if v is not None and v != "":
                    counts[k] += 1
    scanned = max(len(raws), 1)
    fields = [
        {"field": k, "non_empty_in_sample": c, "sample_coverage": round(c / scanned, 3)}
        for k, c in counts.most_common(200)
    ]
    detail_kinds = [
        {"kind": k, "count": int(c)}
        for k, c in session.execute(
            select(RegistryDetail.kind, func.count(RegistryDetail.id))
            .join(RegistryRecord, RegistryRecord.id == RegistryDetail.record_id)
            .where(RegistryRecord.source_id == src.id)
            .group_by(RegistryDetail.kind)
        )
    ]
    return {
        "province_code": src.code,
        "province_name": src.name,
        "schema_source": "当前库实存主表字段抽样汇总",
        "scanned_records": len(raws),
        "field_count": len(fields),
        "fields": fields,
        "detail_kinds": detail_kinds,
    }


# =====================================================================
# B. Brief Library Tools (6 - 9, formal published data only)
# =====================================================================

def _formal_item_filters():
    return (
        Issue.status == "published",
        BriefItem.is_active == True,  # noqa: E712
        BriefItem.manual_deleted == False,  # noqa: E712
        BriefItem.dedup_excluded == False,  # noqa: E712
    )


def tool_list_brief_issues(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    limit = max(1, min(int(args.get("limit") or 30), 100))
    issues = list(
        session.scalars(
            select(Issue)
            .where(Issue.status == "published")
            .order_by(Issue.number.desc())
            .limit(limit)
        )
    )
    out = []
    for iss in issues:
        item_cnt = int(
            session.scalar(
                select(func.count(BriefItem.id)).where(
                    BriefItem.issue_id == iss.id,
                    BriefItem.is_active == True,  # noqa: E712
                    BriefItem.manual_deleted == False,  # noqa: E712
                    BriefItem.dedup_excluded == False,  # noqa: E712
                )
            )
            or 0
        )
        out.append(
            {
                "id": iss.id,
                "number": iss.number,
                "period_start": iss.period_start.isoformat() if iss.period_start else None,
                "period_end": iss.period_end.isoformat() if iss.period_end else None,
                "display_date_text": iss.display_date_text,
                "published_at": iss.published_at.isoformat() if iss.published_at else None,
                "item_count": item_cnt,
                "has_overview": bool((iss.overview or "").strip()),
                "overview_preview": (iss.overview or "").strip()[:180],
            }
        )
    return {"total_returned": len(out), "issues": out}


def tool_get_issue_overview(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    number = args.get("issue_number")
    issue_id = args.get("issue_id")

    stmt = select(Issue).where(Issue.status == "published")
    if issue_id is not None:
        stmt = stmt.where(Issue.id == int(issue_id))
    elif number is not None:
        stmt = stmt.where(Issue.number == int(number))
    else:
        stmt = stmt.order_by(Issue.number.desc())

    iss = session.scalar(stmt.limit(1))
    if iss is None:
        return {"error": "未找到对应的已发布快报期次"}

    cat_counts = [
        {"category": cat, "count": int(cnt)}
        for cat, cnt in session.execute(
            select(BriefItem.category, func.count(BriefItem.id))
            .where(
                BriefItem.issue_id == iss.id,
                BriefItem.is_active == True,  # noqa: E712
                BriefItem.manual_deleted == False,  # noqa: E712
                BriefItem.dedup_excluded == False,  # noqa: E712
            )
            .group_by(BriefItem.category)
            .order_by(func.count(BriefItem.id).desc())
        )
    ]

    highlights = []
    for hl, item in session.execute(
        select(IssueHighlight, BriefItem)
        .join(BriefItem, BriefItem.id == IssueHighlight.item_id)
        .where(
            IssueHighlight.issue_id == iss.id,
            BriefItem.is_active.is_(True),
            BriefItem.manual_deleted.is_(False),
        )
        .order_by(IssueHighlight.position.asc())
    ):
        highlights.append(
            {
                "position": hl.position,
                "item_id": item.id,
                "category": item.category,
                "title": item.title,
                "source_name": item.source_name,
                "source_url": item.source_url,
                "content_preview": (item.content or "")[:300],
            }
        )

    return {
        "issue_id": iss.id,
        "number": iss.number,
        "period_start": iss.period_start.isoformat() if iss.period_start else None,
        "period_end": iss.period_end.isoformat() if iss.period_end else None,
        "display_date_text": iss.display_date_text,
        "overview": iss.overview or "",
        "category_counts": cat_counts,
        "highlights": highlights,
    }


def tool_search_brief_items(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    keyword = str(args.get("keyword") or "").strip()
    issue_number = args.get("issue_number")
    category = str(args.get("category") or "").strip()
    institution = str(args.get("institution") or "").strip()
    date_from = _parse_date_str(args.get("date_from"))
    date_to = _parse_date_str(args.get("date_to"))
    limit = max(1, min(int(args.get("limit") or 20), 50))
    offset = max(0, int(args.get("offset") or 0))

    stmt = (
        select(BriefItem, Issue.number, Issue.period_start, Issue.period_end)
        .join(Issue, Issue.id == BriefItem.issue_id)
        .where(*_formal_item_filters())
    )
    count_stmt = (
        select(func.count(BriefItem.id))
        .join(Issue, Issue.id == BriefItem.issue_id)
        .where(*_formal_item_filters())
    )

    extra = []
    if issue_number is not None:
        extra.append(Issue.number == int(issue_number))
    if category:
        extra.append(BriefItem.category.like(f"%{category}%"))
    if institution:
        like_inst = f"%{institution}%"
        extra.append(
            or_(
                BriefItem.paper_institution.like(like_inst),
                BriefItem.source_name.like(like_inst),
                BriefItem.content.like(like_inst),
            )
        )
    if keyword:
        like_kw = f"%{keyword}%"
        extra.append(
            or_(
                BriefItem.title.like(like_kw),
                BriefItem.content.like(like_kw),
                BriefItem.paper_english_title.like(like_kw),
            )
        )
    if date_from:
        extra.append(Issue.period_end >= date.fromisoformat(date_from))
    if date_to:
        extra.append(Issue.period_start <= date.fromisoformat(date_to))

    if extra:
        stmt = stmt.where(*extra)
        count_stmt = count_stmt.where(*extra)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.execute(
        stmt.order_by(Issue.number.desc(), BriefItem.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    alias_map = _load_dynamic_institution_aliases(session)
    items = []
    for item, iss_num, p_start, p_end in rows:
        ns = normalize_brief_source(item.source_name, item.source_url, alias_map)
        items.append(
            sanitize_payload(
                {
                    "id": item.id,
                    "issue_number": iss_num,
                    "issue_period": f"{p_start}~{p_end}" if p_start and p_end else "",
                    "category": item.category,
                    "title": item.title,
                    "content": (item.content or "")[:800],
                    "source_name": item.source_name,
                    "normalized_source": ns["name"],
                    "source_channel": ns["channel"],
                    "source_url": item.source_url,
                    "paper_institution": item.paper_institution,
                    "paper_venue": item.paper_venue,
                    "paper_publish_time": item.paper_publish_time,
                }
            )
        )

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(items),
        "items": items,
    }


_SEMANTIC_MAX_QUERY_LEN = 200
_SEMANTIC_TOKEN_LIMIT_PER_MIN = 10
_SEMANTIC_GLOBAL_LIMIT_PER_MIN = 30


def tool_semantic_search_briefs(
    session: Session,
    args: Dict[str, Any],
    *,
    token_id: Optional[int] = None,
    owner_name: str = "",
) -> Dict[str, Any]:
    del owner_name
    query = str(args.get("query") or "").strip()[:_SEMANTIC_MAX_QUERY_LEN]
    if not query:
        return {"error": "请提供检索文本 query"}
    category = str(args.get("category") or "").strip()
    top_k = max(1, min(int(args.get("top_k") or 10), 30))

    cache_key = hashlib.sha256(query.lower().encode("utf-8")).hexdigest()
    cached = query_vector_cache.get(cache_key)
    cache_hit = False
    if cached is not None:
        q_blob, model_used = cached
        cache_hit = True
    else:
        tok_key = f"sem:tok:{token_id}" if token_id is not None else "sem:tok:anon"
        if not semantic_token_limiter.check_and_record(tok_key, _SEMANTIC_TOKEN_LIMIT_PER_MIN, 60):
            return {
                "error": "语义检索调用过于频繁，请稍后再试，或改用关键词检索。",
                "rate_limited": True,
                "items": [],
            }
        if not semantic_global_limiter.check_and_record("sem:global", _SEMANTIC_GLOBAL_LIMIT_PER_MIN, 60):
            return {
                "error": "当前语义检索服务并发较满，请稍后再试，或改用关键词检索。",
                "rate_limited": True,
                "items": [],
            }
        try:
            q_blobs, model_used = request_embeddings(
                [f"任务：检索相关的 AI4Science 技术动向快报。\n查询：{query}"]
            )
            q_blob = q_blobs[0]
            query_vector_cache.set(cache_key, q_blob, model_used)
        except (EmbeddingUnavailable, Exception):
            return {
                "error": "语义检索服务暂不可用，建议改用关键词检索。",
                "items": [],
            }

    q_vec = decode_vector(q_blob)
    if q_vec is None:
        return {"error": "查询向量解码失败", "items": []}

    stmt = (
        select(
            BriefItemEmbedding.item_id,
            BriefItemEmbedding.title_vector,
            BriefItemEmbedding.content_vector,
            BriefItemEmbedding.dimension,
            BriefItem.title,
            BriefItem.category,
            BriefItem.content,
            BriefItem.source_name,
            BriefItem.source_url,
            Issue.number,
        )
        .join(BriefItem, BriefItem.id == BriefItemEmbedding.item_id)
        .join(Issue, Issue.id == BriefItem.issue_id)
        .where(
            BriefItemEmbedding.status == "ready",
            *_formal_item_filters(),
        )
    )
    if category:
        stmt = stmt.where(BriefItem.category.like(f"%{category}%"))

    candidates = session.execute(stmt).all()
    if not candidates:
        return {"model": model_used, "cached": cache_hit, "total_indexed": 0, "items": []}

    scored = []
    for row in candidates:
        (
            item_id,
            t_blob,
            c_blob,
            dim,
            title,
            cat,
            content,
            src_name,
            src_url,
            iss_num,
        ) = row
        t_vec = decode_vector(t_blob, dim)
        c_vec = decode_vector(c_blob, dim)
        if t_vec is not None and t_vec.size != q_vec.size:
            t_vec = None
        if c_vec is not None and c_vec.size != q_vec.size:
            c_vec = None
        if t_vec is None and c_vec is None:
            continue
        if t_vec is not None and c_vec is not None:
            score = 0.4 * float(np.dot(q_vec, t_vec)) + 0.6 * float(np.dot(q_vec, c_vec))
        elif c_vec is not None:
            score = float(np.dot(q_vec, c_vec))
        else:
            score = float(np.dot(q_vec, t_vec))
        scored.append((score, item_id, iss_num, cat, title, content, src_name, src_url))

    scored.sort(key=lambda x: x[0], reverse=True)
    alias_map = _load_dynamic_institution_aliases(session)
    top_items = []
    for s, item_id, iss_num, cat, title, content, src_name, src_url in scored[:top_k]:
        ns = normalize_brief_source(src_name, src_url, alias_map)
        top_items.append(
            sanitize_payload(
                {
                    "score": round(s, 4),
                    "id": item_id,
                    "issue_number": iss_num,
                    "category": cat,
                    "title": title,
                    "content": (content or "")[:600],
                    "source_name": src_name,
                    "normalized_source": ns["name"],
                    "source_channel": ns["channel"],
                    "source_url": src_url,
                }
            )
        )

    return {
        "model": model_used,
        "cached": cache_hit,
        "total_indexed_candidates": len(scored),
        "returned": len(top_items),
        "items": top_items,
    }


# =====================================================================
# C. Advanced Read-Only SQL Tool (10)
# =====================================================================

def tool_run_readonly_sql(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    sql = str(args.get("sql") or "")
    limit = int(args.get("limit") or 100)
    return execute_readonly_sql(session, sql, limit=limit)


# =====================================================================
# Tool Registry (JSON Schemas + Handlers)
# =====================================================================

# =====================================================================
# MCP Apps UI Resource Metadata (SEP-1865 + Antigravity Entrypoints)
# =====================================================================

UI_MIME_TYPE = "text/html;profile=mcp-app"
UI_LITE_URI = "ui://ai4s/lite.html"
UI_WORKBENCH_URI = "ui://ai4s/workbench.html"

_META_UI_LITE = {"ui": {"resourceUri": UI_LITE_URI}}
_META_UI_WORKBENCH = {"ui": {"resourceUri": UI_WORKBENCH_URI}}
_META_UI_WORKBENCH_ENTRYPOINTS = {
    "ui": {"resourceUri": UI_WORKBENCH_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "AI4S 数据与快报"},
            {"type": "global", "title": "AI4S 数据与快报"},
        ]
    },
}
_META_APP_ONLY = {"ui": {"visibility": ["app"]}}

APP_RW_TOOLS = {"app_workspace_state"}
TOKEN_AWARE_TOOLS = {
    "app_workbench_bootstrap",
    "app_workspace_state",
    "semantic_search_briefs",
    "brief_semantic_landscape",
}

READONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "dataip_overview",
        "description": "获取数据知识产权库 15 个省市的总记录数、最早/最新发布日期（已补全安徽发证日期口径）与活跃发布天数概览。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "search_dataip_records",
        "description": "按省市、关键词、登记主体、行业（支持原始关键词或 GB/T 4754 门类代码 A-T）、状态和日期区间检索数据知识产权登记记录（只读，单次最多返回 50 条）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "province": {"type": "string", "description": "省市名称或代码，如 江苏省、浙江省、beijing"},
                "keyword": {"type": "string", "description": "检索关键词（匹配标题、登记号、证书号、主体）"},
                "holder": {"type": "string", "description": "登记主体名称关键词"},
                "industry": {"type": "string", "description": "原始所属行业关键词"},
                "gb_industry": {"type": "string", "description": "可选，国标 GB/T 4754 行业门类单字母代码（A-T，如 C 代表制造业、I 代表信息技术）"},
                "status": {"type": "string", "description": "证书或登记状态关键词"},
                "date_from": {"type": "string", "description": "起始日期 YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "截止日期 YYYY-MM-DD"},
                "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 50},
                "offset": {"type": "integer", "default": 0, "minimum": 0},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    {
        "name": "get_dataip_record_detail",
        "description": "获取单条数据知识产权记录的脱敏完整详情及关联明细（如主体信息、数据结构字段、存证、证书等）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "record_id": {"type": "integer", "description": "数据库记录 ID"},
                "registration_number": {"type": "string", "description": "登记编号或证书编号（与 record_id 二选一）"},
                "detail_limit": {"type": "integer", "default": 30, "minimum": 1, "maximum": 100},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    {
        "name": "aggregate_dataip_stats",
        "description": "对数据知识产权库进行多维分组聚合统计（支持按省市、月份、年份、行业、登记主体、状态汇总与排行）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "group_by": {
                    "type": "string",
                    "enum": ["province", "month", "year", "industry", "holder", "status"],
                    "default": "province",
                    "description": "分组维度",
                },
                "province": {"type": "string", "description": "可选，限定单个省市"},
                "date_from": {"type": "string", "description": "可选，起始日期 YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "可选，截止日期 YYYY-MM-DD"},
                "top_n": {"type": "integer", "default": 30, "minimum": 1, "maximum": 100},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "get_province_schema",
        "description": "查看指定省市数据知识产权的字段字典或当前库实存字段清单及覆盖率。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "province": {"type": "string", "description": "省市名称或代码，如 安徽省、shanghai"},
            },
            "required": ["province"],
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    {
        "name": "list_brief_issues",
        "description": "获取已正式发布的 AI4S 快报期次列表（含期号、覆盖周期、条目数与概述预览）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 30, "minimum": 1, "maximum": 100},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    {
        "name": "get_issue_overview",
        "description": "获取指定快报期次的完整“概述”章节原文、重点高亮条目及各分类条目分布（留空默认返回最新一期）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "issue_number": {"type": "integer", "description": "快报期号，如 27"},
                "issue_id": {"type": "integer", "description": "快报期次数据库 ID"},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    {
        "name": "search_brief_items",
        "description": "按期号、分类、机构、日期区间与关键词检索已正式收录的 AI4S 快报条目。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "标题或正文关键词"},
                "issue_number": {"type": "integer", "description": "限定期号"},
                "category": {"type": "string", "description": "限定分类名称"},
                "institution": {"type": "string", "description": "限定机构名称"},
                "date_from": {"type": "string", "description": "起始日期 YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "截止日期 YYYY-MM-DD"},
                "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 50},
                "offset": {"type": "integer", "default": 0, "minimum": 0},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    {
        "name": "semantic_search_briefs",
        "description": "使用现有 512 维向量索引对正式快报库进行语义相似度检索，适合跨期主题调研与综述召回。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "自然语言检索主题或问题"},
                "category": {"type": "string", "description": "可选，限定分类名称"},
                "top_k": {"type": "integer", "default": 10, "minimum": 1, "maximum": 30},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "run_readonly_sql",
        "description": (
            "执行受控只读 SQL（仅限单条 SELECT，白名单业务表：dataip_sources, dataip_records, dataip_details, "
            "dataip_source_details, issues, issue_highlights, brief_items, category_definitions；"
            "禁止查询 dataip_records.raw，自动强制 LIMIT<=200 并脱敏）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "单条只读 SELECT 语句"},
                "limit": {"type": "integer", "default": 100, "minimum": 1, "maximum": 200},
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_LITE,
    },
    # --- Workbench Launcher (Side Pane + Global Sidebar + Inline Fallback) ---
    {
        "name": "open_ai4s_workbench",
        "title": "AI4S 数据与快报工作台",
        "description": "打开交互式 AI4S 数据知识产权与科技快报可视化工作台（支持全国地图、多省趋势、省市×行业矩阵、主体画像、快报阅览、语义主题调研、只读 SQL 与调研篮）。所有参数均可选。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tab": {
                    "type": "string",
                    "enum": ["dataip", "brief", "sql", "basket"],
                    "default": "dataip",
                    "description": "初始打开的主标签页",
                },
                "subtab": {"type": "string", "description": "可选，子视图标识（如 map/trends/matrix/holders/schema/search 或 overview/trends/semantic/search）"},
                "province": {"type": "string", "description": "可选，聚焦省市名称或代码"},
                "issue_number": {"type": "integer", "description": "可选，定位的快报期号"},
                "query": {"type": "string", "description": "可选，初始检索关键词或语义主题"},
                "holder": {"type": "string", "description": "可选，聚焦的登记主体名称"},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH_ENTRYPOINTS,
    },
    # --- 6 Deep Analytical Tools ---
    {
        "name": "dataip_province_trends",
        "description": "多省市数据知识产权时间趋势（按月/季/年输出增量、累计序列及日期覆盖情况）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "provinces": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选，指定对比省市列表（代码或名称）；留空包含所有已接入省市",
                },
                "granularity": {
                    "type": "string",
                    "enum": ["month", "quarter", "year"],
                    "default": "month",
                    "description": "时间聚合粒度",
                },
                "date_from": {"type": "string", "description": "可选，起始日期 YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "可选，截止日期 YYYY-MM-DD"},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "dataip_province_industry_matrix",
        "description": "省市 × 行业交叉热力矩阵（支持按国标 GB/T 4754 20 门类动态归并并按多标签拆分计数，或切换原始行业值；严格区分未披露 N/A 与 0）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["normalized", "raw"],
                    "default": "normalized",
                    "description": "normalized=国标20门类动态归并（多标签拆分），raw=数据库原始值",
                },
                "top_n": {"type": "integer", "default": 20, "minimum": 5, "maximum": 30},
                "date_from": {"type": "string", "description": "可选，起始日期 YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "可选，截止日期 YYYY-MM-DD"},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "dataip_holder_analytics",
        "description": "数据知识产权登记主体集中度分析（CR5/CR10/CR20、长尾分布、头部主体排行，以及指定主体的跨省/行业/月度画像下钻）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "province": {"type": "string", "description": "可选，限定单个省市"},
                "holder": {"type": "string", "description": "可选，指定主体关键词以生成该主体的深度画像"},
                "top_n": {"type": "integer", "default": 20, "minimum": 5, "maximum": 50},
                "date_from": {"type": "string", "description": "可选，起始日期 YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "可选，截止日期 YYYY-MM-DD"},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "dataip_schema_matrix",
        "description": "15 省市数据知识产权公共字段覆盖率、现成字段字典状态及关联明细类型横向对比矩阵（面向数据治理与制度比较研究）。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "brief_temporal_trends",
        "description": "AI4S 快报跨期趋势分析：追踪 5 大分类演变、按三大渠道类型分组的规范化来源热度，以及论文一级研究机构统计（含单篇去重与覆盖期次标注）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel": {
                    "type": "string",
                    "description": "可选，限定来源渠道类型（全部 / 国内监测媒体与公众号 / 学术期刊与预印本 / 国内外政府与标准组织 / 其他与未标注）",
                },
                "top_n": {"type": "integer", "default": 15, "minimum": 5, "maximum": 30},
                "issue_from": {"type": "integer", "description": "可选，起始期号"},
                "issue_to": {"type": "integer", "description": "可选，截止期号"},
            },
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    {
        "name": "brief_semantic_landscape",
        "description": "基于 512 维向量语义检索生成跨期专题调研全景视图（召回结果 + 跨期热度时间轴 + 分类/渠道/来源分布），适合专题综述写作。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "自然语言调研主题或问题"},
                "category": {"type": "string", "description": "可选，限定快报分类"},
                "top_k": {"type": "integer", "default": 20, "minimum": 5, "maximum": 30},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_UI_WORKBENCH,
    },
    # --- 3 App-Only Tools (Hidden from Model) ---
    {
        "name": "app_workbench_bootstrap",
        "description": "仅前端工作台首屏初始化调用：一次性返回省市概览、期次目录、筛选枚举与当前 Token 个人调研篮/SQL 书签。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_APP_ONLY,
    },
    {
        "name": "app_export_data",
        "description": "仅前端调用的受控只读批量导出工具（支持 dataip_search / brief_search / readonly_sql 导出为 CSV 或 Markdown，上限 1000 条并自动脱敏）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["dataip_search", "brief_search", "readonly_sql"]},
                "format": {"type": "string", "enum": ["csv", "markdown"], "default": "csv"},
                "max_rows": {"type": "integer", "default": 500, "minimum": 1, "maximum": 1000},
                "province": {"type": "string"},
                "keyword": {"type": "string"},
                "holder": {"type": "string"},
                "industry": {"type": "string"},
                "status": {"type": "string"},
                "date_from": {"type": "string"},
                "date_to": {"type": "string"},
                "issue_number": {"type": "integer"},
                "category": {"type": "string"},
                "institution": {"type": "string"},
                "sql": {"type": "string"},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
        "annotations": READONLY_ANNOTATIONS,
        "_meta": _META_APP_ONLY,
    },
    {
        "name": "app_workspace_state",
        "description": "仅前端调用的个人状态持久化工具（按当前 Bearer Token 隔离读写调研篮书签与常用只读 SQL 书签，不触碰任何业务数据表）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "add_bookmark", "remove_bookmark", "clear_bookmarks", "save_sql", "delete_sql"],
                    "default": "list",
                },
                "id": {"type": "integer"},
                "item_type": {"type": "string", "enum": ["dataip", "brief", ""]},
                "ref_id": {"type": "integer"},
                "title": {"type": "string"},
                "subtitle": {"type": "string"},
                "note": {"type": "string"},
                "meta": {"type": "object"},
                "name": {"type": "string"},
                "sql_text": {"type": "string"},
                "description": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "_meta": _META_APP_ONLY,
    },
]

TOOL_HANDLERS: Dict[str, Callable[..., Dict[str, Any]]] = {
    "dataip_overview": tool_dataip_overview,
    "search_dataip_records": tool_search_dataip_records,
    "get_dataip_record_detail": tool_get_dataip_record_detail,
    "aggregate_dataip_stats": tool_aggregate_dataip_stats,
    "get_province_schema": tool_get_province_schema,
    "list_brief_issues": tool_list_brief_issues,
    "get_issue_overview": tool_get_issue_overview,
    "search_brief_items": tool_search_brief_items,
    "semantic_search_briefs": tool_semantic_search_briefs,
    "run_readonly_sql": tool_run_readonly_sql,
    "open_ai4s_workbench": tool_open_ai4s_workbench,
    "dataip_province_trends": tool_dataip_province_trends,
    "dataip_province_industry_matrix": tool_dataip_province_industry_matrix,
    "dataip_holder_analytics": tool_dataip_holder_analytics,
    "dataip_schema_matrix": tool_dataip_schema_matrix,
    "brief_temporal_trends": tool_brief_temporal_trends,
    "brief_semantic_landscape": tool_brief_semantic_landscape,
    "app_workbench_bootstrap": tool_app_workbench_bootstrap,
    "app_export_data": tool_app_export_data,
    "app_workspace_state": tool_app_workspace_state,
}


# =====================================================================
# Resources (2 Markdown Docs + 2 MCP App UI HTML Bundles)
# =====================================================================

_UI_BUNDLE_FILES: Dict[str, str] = {
    UI_LITE_URI: "lite.html",
    UI_WORKBENCH_URI: "workbench.html",
}

RESOURCE_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "uri": "ai4s://dataip/dictionary",
        "name": "数据知识产权15省字段字典与统计口径说明",
        "description": "汇总15个省市的数据知识产权统计口径、日期特殊说明（如安徽发证日期、上海近期公示）及公共字段定义。",
        "mimeType": "text/markdown",
    },
    {
        "uri": "ai4s://brief/schema",
        "name": "快报库与数据知识产权白名单表结构及分类清单",
        "description": "列出受控只读 SQL 允许访问的表结构、快报分类体系与监测机构清单。",
        "mimeType": "text/markdown",
    },
    {
        "uri": UI_LITE_URI,
        "name": "AI4S 轻量内联交互视图",
        "description": "用于表格检索、记录明细、快报阅览与只读 SQL 结果展示的轻量级 MCP App 单文件前端。",
        "mimeType": UI_MIME_TYPE,
        "_meta": {"ui": {"prefersBorder": False}},
    },
    {
        "uri": UI_WORKBENCH_URI,
        "name": "AI4S 数据与快报可视化工作台",
        "description": "内置科研简约风 ECharts 图表、中国省市热力地图、6 维深度分析与调研篮闭环的完整 MCP App 工作台。",
        "mimeType": UI_MIME_TYPE,
        "_meta": {"ui": {"prefersBorder": False}},
    },
]


def read_ui_resource(uri: str) -> Optional[Dict[str, Any]]:
    filename = _UI_BUNDLE_FILES.get(uri)
    if not filename:
        return None
    override_dir = os.environ.get("AI4S_MCP_APP_DIR", "").strip()
    candidates = []
    if override_dir:
        candidates.append(Path(override_dir) / filename)
    candidates.append(Path(__file__).resolve().parent / "ui_dist" / filename)

    html_text = ""
    for p in candidates:
        if p.is_file():
            html_text = p.read_text(encoding="utf-8")
            break
    if not html_text:
        html_text = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'><title>AI4S MCP App</title></head>"
            "<body style='font-family:system-ui,sans-serif;padding:16px'>"
            "<h3>AI4S MCP App 尚未构建</h3>"
            f"<p>未找到前端构建产物 <code>{filename}</code>，请在 <code>mcp-app</code> 执行 <code>npm run build</code>。</p>"
            "</body></html>"
        )
    return {
        "uri": uri,
        "mimeType": UI_MIME_TYPE,
        "text": html_text,
        "_meta": {"ui": {"prefersBorder": False}},
    }


def read_resource(session: Session, uri: str) -> Optional[Dict[str, Any]]:
    if uri == "ai4s://dataip/dictionary":
        ov = tool_dataip_overview(session, {})
        lines = [
            "# 数据知识产权 15 省字段与统计口径说明",
            "",
            "## 一、重要统计口径提示",
            "- **安徽省**：`dataip_records.registered_on` 仅含 32 条，其余 2,859 条的真实发证日期位于 `raw.详情.certInfo.issuingTime`；请优先调用 `dataip_overview` 和 `aggregate_dataip_stats` 获取融合后的准确日期统计。",
            "- **上海市**：源站仅公开当前/近期公示期数据（无历史归档），最早可观测日期以当前实例结果为准，跨省总量对比时须注明口径差异。",
            "- **隐私脱敏**：所有 MCP 工具保留自然人主体名称，但自动屏蔽手机号、身份证号、电子邮箱及认证凭据。",
            "",
            "## 二、公共核心字段（`dataip_records`）",
            "- `id`, `source_id`, `registration_number`（登记号）, `certificate_number`（证书号）, `title`（数据知识产权名称）, `holder`（登记主体）, `registered_on`（登记/发布日期）, `industry`（所属行业）, `status`（状态）, `visible`（当前可见性）",
            "- 如需查看单个省市的详细字段字典，请调用 `get_province_schema(province=...)`。",
            "",
            "## 三、当前 15 省市数据概览",
            "| 省市 | 代码 | 总记录数 | 最早发布日期 | 最新发布日期 | 备注 |",
            "| :--- | :--- | ---: | :---: | :---: | :--- |",
        ]
        for p in ov["provinces"]:
            lines.append(
                f"| {p['name']} | `{p['code']}` | {p['record_count']} | "
                f"{p['earliest_publish_date'] or '-'} | {p['latest_publish_date'] or '-'} | {p['note']} |"
            )
        return {"uri": uri, "mimeType": "text/markdown", "text": "\n".join(lines)}

    if uri == "ai4s://brief/schema":
        cats = list(session.scalars(select(CategoryDefinition).order_by(CategoryDefinition.position)))
        inst_names: List[str] = []
        try:
            for row in session.execute(text("SELECT * FROM institutions LIMIT 50")):
                vals = [str(v) for v in row if v is not None and not str(v).isdigit()]
                if vals:
                    inst_names.append(vals[0])
        except Exception:
            inst_names = []
        lines = [
            "# AI4S 平台只读白名单表结构与快报分类清单",
            "",
            "## 一、受控只读 SQL 白名单表",
            ", ".join(f"`{t}`" for t in sorted(ALLOWED_SQL_TABLES)),
            "",
            "### 1. 快报库核心表（仅查询正式发布数据）",
            "- `issues`：`id, number(期号), period_start, period_end, status('published'), overview(既有概述章节原文), display_date_text, published_at`",
            "- `issue_highlights`：`id, issue_id, item_id, position`（每期重点高亮）",
            "- `brief_items`：`id, issue_id, category, category_key, title, content, source_name, source_url, paper_institution, paper_venue, paper_publish_time, submitted_at, is_active, manual_deleted, dedup_excluded`",
            "  - **正式条目过滤条件**：`is_active = 1 AND manual_deleted = 0 AND dedup_excluded = 0` 且关联 `issues.status = 'published'`。",
            "- `category_definitions`：`key, name, position`",
            "",
            "### 2. 数据知识产权库核心表",
            "- `dataip_sources`：`id, code, name, parent, enabled`",
            "- `dataip_records`：`id, source_id, registration_number, certificate_number, title, holder, registered_on, status, industry, source_url, visible`（只读 SQL 禁止直接查 `raw` 列）",
            "- `dataip_details`：`id, record_id, kind, ordinal`",
            "- `dataip_source_details`：`id, source_id, kind, ordinal`",
            "",
            "## 二、快报分类体系",
        ]
        for c in cats:
            lines.append(f"- `{c.key}`：{c.name}")
        lines.append("")
        lines.append("## 三、监测机构清单")
        if inst_names:
            for inst_name in inst_names:
                lines.append(f"- {inst_name}")
        else:
            lines.append("- （可通过 `search_brief_items` / `run_readonly_sql` 按机构字段查询）")
        return {"uri": uri, "mimeType": "text/markdown", "text": "\n".join(lines)}

    return None


# =====================================================================
# Prompts (3, exact approved templates)
# =====================================================================

PROMPT_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "dataip_comparative_analysis",
        "description": "数据知识产权省际/行业对比分析（自动引导调用统计与检索工具输出研报）",
        "arguments": [
            {"name": "provinces", "description": "可选，省市列表（如 江苏、浙江、广东）", "required": False},
            {"name": "topic_or_industry", "description": "可选，关注行业或主题", "required": False},
            {"name": "date_range", "description": "可选，时间范围（如 2025-01 至 2026-11）", "required": False},
        ],
    },
    {
        "name": "brief_issue_summary",
        "description": "快报单期综述（直接采用该期已有的“概述”章节作为核心框架）",
        "arguments": [
            {"name": "issue_id_or_number", "description": "期次 ID 或期号，留空则取最新一期", "required": False},
        ],
    },
    {
        "name": "brief_topic_review",
        "description": "快报领域/主题跨期综述（双路召回历史快报条目并重构专题动向综述）",
        "arguments": [
            {"name": "topic", "description": "目标领域或主题（如 生物计算大模型、材料科学）", "required": True},
            {"name": "date_range", "description": "可选，时间范围", "required": False},
        ],
    },
]


def render_prompt(name: str, arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    args = arguments or {}
    if name == "dataip_comparative_analysis":
        provinces = str(args.get("provinces") or "全部重点省市").strip()
        topic = str(args.get("topic_or_industry") or "全行业").strip()
        date_range = str(args.get("date_range") or "全周期及近90天").strip()
        text_body = (
            f"你正在基于 AI4S 平台的数据知识产权数据库撰写一份严谨的对比分析报告"
            f"（目标省市：{provinces}；关注行业/主题：{topic}；时间范围：{date_range}）。请按以下步骤执行：\n"
            "1. 先读取资源 `ai4s://dataip/dictionary` 了解各省统计口径"
            "（特别注意：安徽省真实发证日期需按融合后的口径统计；上海市源站仅公开近期公示期数据，不可与有多年归档的省市直接做总量对比）。\n"
            "2. 调用 `dataip_overview` 与 `aggregate_dataip_stats` 获取目标省市在指定时间/行业范围内的总量、月度趋势与头部登记主体。\n"
            "3. 调用 `search_dataip_records` 抽查典型登记案例，如需更细维度交叉统计可使用 `run_readonly_sql`。\n"
            "4. 输出结构化分析报告，包含：**核心结论、省际/行业量化对比表、时间演变特征、代表性案例与数据口径说明**；"
            "所有数字必须来自工具返回值，严禁编造。"
        )
        return {
            "description": "数据知识产权省际/行业对比分析",
            "messages": [{"role": "user", "content": {"type": "text", "text": text_body}}],
        }

    if name == "brief_issue_summary":
        target = str(args.get("issue_id_or_number") or "最新一期").strip()
        text_body = (
            f"你正在基于 AI4S 快报库整理指定期次（{target}）的快报综述。请严格遵循以下逻辑：\n"
            "1. 调用 `list_brief_issues` 定位目标期次，再调用 `get_issue_overview` 获取该期**已有的“概述”章节原文**、重点高亮条目及分类统计。\n"
            "2. **主体综述必须直接以该期已有的“概述”章节为核心框架与权威表述**，不得擅自改写原意或抛弃已有概述另起炉灶。\n"
            "3. 若用户需要展开某类细节，再调用 `search_brief_items` 补充对应分类下的代表性条目标题、来源机构与要点。\n"
            "4. 输出时明确区分「本期概述（源自既有概述章节）」与「重点条目补充」，并标注期号与覆盖时间段。"
        )
        return {
            "description": "快报单期综述（采用已有概述章节）",
            "messages": [{"role": "user", "content": {"type": "text", "text": text_body}}],
        }

    if name == "brief_topic_review":
        topic = str(args.get("topic") or "").strip() or "指定科学领域"
        date_range = str(args.get("date_range") or "全部已发布期次").strip()
        text_body = (
            f"你正在基于 AI4S 快报库撰写一份面向特定领域/主题（主题：{topic}；时间范围：{date_range}）的跨期技术动向综述。"
            "请按以下步骤执行：\n"
            "1. 先读取资源 `ai4s://brief/schema` 了解快报分类体系与监测机构清单。\n"
            "2. **双路召回**：同时调用 `semantic_search_briefs`（语义检索）与 `search_brief_items`（关键词检索）收集该主题相关的历史快报条目，按期次/时间去重合并。\n"
            "3. 如需统计该主题在各期、各机构的分布趋势，可辅以 `run_readonly_sql` 汇总。\n"
            "4. 围绕该主题整合输出：**发展脉络与阶段性趋势、核心技术突破与代表模型/机构、关键落地进展、以及参考快报条目清单（注明期号与标题）**；"
            "所有事实须严格溯源至检索到的快报条目。"
        )
        return {
            "description": "快报领域/主题跨期综述",
            "messages": [{"role": "user", "content": {"type": "text", "text": text_body}}],
        }

    return None

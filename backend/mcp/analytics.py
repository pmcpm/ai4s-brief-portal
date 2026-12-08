from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.orm import Session

from ..dataip.models import (
    RegistryDetail,
    RegistryRecord,
    RegistrySource,
    RegistrySourceDetail,
)
from ..models import BriefItem, CategoryDefinition, Issue
from .models import McpSqlBookmark, McpUserBookmark
from .normalization import (
    BRIEF_CHANNELS,
    GB_INDUSTRY_SECTIONS,
    GB_SECTION_ORDER,
    build_institution_alias_map,
    extract_paper_institutions,
    normalize_brief_source,
    normalize_industry_labels,
)
from .readonly_db import execute_readonly_sql, validate_readonly_sql
from .security import sanitize_payload

MAX_BOOKMARKS_PER_TOKEN = 200
MAX_SQL_BOOKMARKS_PER_TOKEN = 50
MAX_EXPORT_ROWS = 1000


def _load_dynamic_institution_aliases(session: Session) -> Dict[str, str]:
    try:
        rows = session.execute(text("SELECT name, aliases FROM institutions")).all()
        return build_institution_alias_map([(r[0], r[1]) for r in rows])
    except Exception:
        return {}


def _period_key(date_str: str, granularity: str) -> str:
    if granularity == "year":
        return date_str[:4]
    if granularity == "quarter":
        y = date_str[:4]
        m = int(date_str[5:7])
        q = (m - 1) // 3 + 1
        return f"{y}-Q{q}"
    return date_str[:7]


def _continuous_periods(first: str, last: str, granularity: str) -> List[str]:
    if granularity == "year":
        return [f"{year:04d}" for year in range(int(first), int(last) + 1)]

    periods_per_year = 4 if granularity == "quarter" else 12
    start = int(first[:4]) * periods_per_year + int(first[6:] if granularity == "quarter" else first[5:]) - 1
    end = int(last[:4]) * periods_per_year + int(last[6:] if granularity == "quarter" else last[5:]) - 1
    periods = []
    for index in range(start, end + 1):
        year, period = divmod(index, periods_per_year)
        suffix = f"Q{period + 1}" if granularity == "quarter" else f"{period + 1:02d}"
        periods.append(f"{year:04d}-{suffix}")
    return periods


def _serialize_bookmark(b: McpUserBookmark) -> Dict[str, Any]:
    try:
        meta = json.loads(b.meta_json or "{}")
    except Exception:
        meta = {}
    return {
        "id": b.id,
        "item_type": b.item_type,
        "ref_id": b.ref_id,
        "title": b.title,
        "subtitle": b.subtitle,
        "meta": meta,
        "note": b.note,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def _serialize_sql_bookmark(s: McpSqlBookmark) -> Dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "sql_text": s.sql_text,
        "description": s.description,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


# =====================================================================
# 1. Workbench Launcher Tool (aux_pane + global in Antigravity; inline elsewhere)
# =====================================================================

def tool_open_ai4s_workbench(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import tool_dataip_overview, tool_list_brief_issues

    tab = str(args.get("tab") or "dataip").strip().lower()
    if tab not in {"dataip", "brief", "sql", "basket"}:
        tab = "dataip"
    subtab = str(args.get("subtab") or "").strip().lower()
    province = str(args.get("province") or "").strip()
    issue_number = args.get("issue_number")
    query = str(args.get("query") or "").strip()
    holder = str(args.get("holder") or "").strip()

    ov = tool_dataip_overview(session, {})
    issues = tool_list_brief_issues(session, {"limit": 5})

    return {
        "view": "workbench",
        "initial_state": {
            "tab": tab,
            "subtab": subtab,
            "province": province,
            "issue_number": int(issue_number) if issue_number is not None else None,
            "query": query,
            "holder": holder,
        },
        "summary": {
            "total_provinces": ov["total_provinces"],
            "total_dataip_records": ov["total_records"],
            "latest_issue_number": issues["issues"][0]["number"] if issues["issues"] else None,
            "latest_issue_count": issues["issues"][0]["item_count"] if issues["issues"] else 0,
        },
        "overview": ov,
    }


# =====================================================================
# 2. DataIP Deep Analytics Tools (4)
# =====================================================================

def tool_dataip_province_trends(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import _effective_record_date, _parse_date_str, _resolve_source

    granularity = str(args.get("granularity") or "month").strip().lower()
    if granularity not in {"month", "quarter", "year"}:
        granularity = "month"
    date_from = _parse_date_str(args.get("date_from"))
    date_to = _parse_date_str(args.get("date_to"))
    if date_from and date_to and date_from > date_to:
        return {"error": "起始日期须早于或等于截止日期"}
    provinces_arg = args.get("provinces")

    selected_sources: List[RegistrySource] = []

    if isinstance(provinces_arg, list) and provinces_arg:
        seen_ids = set()
        for p in provinces_arg:
            src = _resolve_source(session, str(p))
            if src and src.id not in seen_ids:
                seen_ids.add(src.id)
                selected_sources.append(src)
    else:
        selected_sources = list(session.scalars(select(RegistrySource).order_by(RegistrySource.id)))

    if not selected_sources:
        return {"error": "未匹配到有效省市", "periods": [], "series": []}

    per_src_counts: Dict[int, Counter] = defaultdict(Counter)
    record_counts: Counter = Counter()
    undated_counts: Counter = Counter()

    def add_count(source_id: int, effective_date: Optional[str], count: int) -> None:
        record_counts[source_id] += count
        if not effective_date:
            undated_counts[source_id] += count
        elif (not date_from or effective_date >= date_from) and (not date_to or effective_date <= date_to):
            per_src_counts[source_id][_period_key(effective_date, granularity)] += count

    non_anhui_ids = [src.id for src in selected_sources if src.code != "anhui"]
    if non_anhui_ids:
        stmt = (
            select(RegistryRecord.source_id, RegistryRecord.registered_on, func.count())
            .where(RegistryRecord.source_id.in_(non_anhui_ids))
            .group_by(RegistryRecord.source_id, RegistryRecord.registered_on)
        )
        for sid, reg_on, count in session.execute(stmt):
            add_count(sid, reg_on.isoformat() if reg_on else None, int(count))

    anhui_ids = [src.id for src in selected_sources if src.code == "anhui"]
    if anhui_ids:
        stmt = select(
            RegistryRecord.source_id, RegistryRecord.registered_on, RegistryRecord.raw
        ).where(RegistryRecord.source_id.in_(anhui_ids))
        for sid, reg_on, raw_val in session.execute(stmt):
            add_count(sid, _effective_record_date("anhui", reg_on, raw_val), 1)

    observed = sorted({p for counts in per_src_counts.values() for p in counts})
    all_periods = _continuous_periods(observed[0], observed[-1], granularity) if observed else []
    series = []
    for src in selected_sources:
        c = per_src_counts[src.id]
        vals = [int(c.get(p, 0)) for p in all_periods]
        cum = []
        running = 0
        for v in vals:
            running += v
            cum.append(running)
        series.append(
            {
                "code": src.code,
                "name": src.name,
                "total": sum(vals),
                "record_count": record_counts[src.id],
                "undated_count": undated_counts[src.id],
                "note": "源站仅公开近期公示期数据，无历史归档" if src.code == "shanghai" else "",
                "values": vals,
                "cumulative_values": cum,
            }
        )

    series.sort(key=lambda x: x["total"], reverse=True)
    return {
        "granularity": granularity,
        "date_from": date_from,
        "date_to": date_to,
        "selected_provinces": [src.code for src in selected_sources] if provinces_arg else [],
        "periods": all_periods,
        "series": series,
        "coverage": {
            "record_count": sum(record_counts.values()),
            "plotted_count": sum(s["total"] for s in series),
            "undated_count": sum(undated_counts.values()),
        },
        "caveats": (
            ["上海市仅公开近期公示期记录（无历史归档），跨期对比时请注意。"]
            if any(src.code == "shanghai" for src in selected_sources)
            else []
        ),
    }


def tool_dataip_province_industry_matrix(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import _parse_date_str

    mode = str(args.get("mode") or "normalized").strip().lower()
    if mode not in {"normalized", "raw"}:
        mode = "normalized"
    top_n = max(5, min(int(args.get("top_n") or 20), 30))
    date_from = _parse_date_str(args.get("date_from"))
    date_to = _parse_date_str(args.get("date_to"))

    sources = list(session.scalars(select(RegistrySource).order_by(RegistrySource.id)))
    src_by_id = {s.id: s for s in sources}
    if not sources:
        return {"mode": mode, "provinces": [], "industries": [], "cells": []}

    # Fast grouped SQL by (source_id, industry) instead of scanning all 57k rows
    stmt = (
        select(
            RegistryRecord.source_id,
            RegistryRecord.industry,
            func.count(RegistryRecord.id).label("cnt"),
        )
        .where(RegistryRecord.source_id.in_(list(src_by_id.keys())))
        .group_by(RegistryRecord.source_id, RegistryRecord.industry)
    )
    if date_from:
        stmt = stmt.where(RegistryRecord.registered_on >= date.fromisoformat(date_from))
    if date_to:
        stmt = stmt.where(RegistryRecord.registered_on <= date.fromisoformat(date_to))

    prov_total: Counter = Counter()
    prov_disclosed: Counter = Counter()
    prov_multi_records: Counter = Counter()
    cell_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    ind_totals: Counter = Counter()
    ind_names: Dict[str, str] = {}

    for sid, raw_ind, cnt_val in session.execute(stmt):
        cnt = int(cnt_val or 0)
        src = src_by_id.get(sid)
        if not src:
            continue
        prov_total[src.code] += cnt
        raw_str = str(raw_ind or "").strip()
        if not raw_str or raw_str == "/":
            continue

        if mode == "normalized":
            labels = normalize_industry_labels(raw_str)
            if not labels:
                continue
            prov_disclosed[src.code] += cnt
            if len(labels) > 1:
                prov_multi_records[src.code] += cnt
            # Approved multi-label splitting: every matched GB section gets +cnt
            for gb_code, gb_name in labels:
                cell_counts[(src.code, gb_code)] += cnt
                ind_totals[gb_code] += cnt
                ind_names[gb_code] = gb_name
        else:
            prov_disclosed[src.code] += cnt
            cell_counts[(src.code, raw_str)] += cnt
            ind_totals[raw_str] += cnt
            ind_names[raw_str] = raw_str

    if mode == "normalized":
        top_ind_keys = [
            k for k, _ in ind_totals.most_common(top_n)
        ]
        industries = [
            {
                "code": k,
                "name": GB_INDUSTRY_SECTIONS.get(k, ind_names.get(k, k)),
                "label": f"{k} {GB_INDUSTRY_SECTIONS.get(k, k)}",
                "total": int(ind_totals[k]),
            }
            for k in top_ind_keys
        ]
    else:
        top_ind_keys = [k for k, _ in ind_totals.most_common(top_n)]
        industries = [
            {"code": k, "name": k, "label": k, "total": int(ind_totals[k])}
            for k in top_ind_keys
        ]

    provinces = []
    for s in sorted(sources, key=lambda x: (-prov_disclosed[x.code], -prov_total[x.code])):
        tot = int(prov_total[s.code])
        disc = int(prov_disclosed[s.code])
        cov = round(disc / tot, 4) if tot > 0 else 0.0
        provinces.append(
            {
                "code": s.code,
                "name": s.name,
                "total_records": tot,
                "disclosed_records": disc,
                "coverage_rate": cov,
                "has_industry_disclosure": disc > 0,
                "multi_industry_records": int(prov_multi_records[s.code]),
            }
        )

    cells = []
    for p in provinces:
        pcode = p["code"]
        denom = p["disclosed_records"]
        for ind in industries:
            icode = ind["code"]
            if not p["has_industry_disclosure"]:
                cells.append(
                    {
                        "province_code": pcode,
                        "industry_code": icode,
                        "count": None,
                        "share": None,
                        "is_na": True,
                    }
                )
            else:
                v = int(cell_counts.get((pcode, icode), 0))
                cells.append(
                    {
                        "province_code": pcode,
                        "industry_code": icode,
                        "count": v,
                        "share": round(v / denom, 4) if denom > 0 else 0.0,
                        "is_na": False,
                    }
                )

    undisclosed_names = [p["name"] for p in provinces if not p["has_industry_disclosure"]]
    caveats = [
        "支持在国标 20 门类归并口径与原始行业字段间切换。",
        "多标签行业记录（主要集中在山东省）按多标签拆分计数，涉及的每个国标门类均计入一次。",
    ]
    if undisclosed_names:
        caveats.append(
            f"以下省市源站未公开行业字段，矩阵单元格标注为 N/A（而非 0）：{'、'.join(undisclosed_names)}。"
        )

    return {
        "mode": mode,
        "counting_mode": "multi_label" if mode == "normalized" else "raw",
        "provinces": provinces,
        "industries": industries,
        "cells": cells,
        "caveats": caveats,
    }


def tool_dataip_holder_analytics(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import _effective_record_date, _parse_date_str, _resolve_source

    province = str(args.get("province") or "").strip()
    holder_q = str(args.get("holder") or "").strip()
    top_n = max(5, min(int(args.get("top_n") or 20), 50))
    date_from = _parse_date_str(args.get("date_from"))
    date_to = _parse_date_str(args.get("date_to"))

    src = _resolve_source(session, province) if province else None
    if province and not src:
        return {"error": f"未找到匹配的省市：{province}"}

    filters = [RegistryRecord.holder.isnot(None), RegistryRecord.holder != ""]
    if src is not None:
        filters.append(RegistryRecord.source_id == src.id)
    if date_from:
        filters.append(RegistryRecord.registered_on >= date.fromisoformat(date_from))
    if date_to:
        filters.append(RegistryRecord.registered_on <= date.fromisoformat(date_to))

    # Holder counts across filtered scope
    holder_rows = session.execute(
        select(RegistryRecord.holder, func.count(RegistryRecord.id).label("c"))
        .where(*filters)
        .group_by(RegistryRecord.holder)
        .order_by(func.count(RegistryRecord.id).desc())
    ).all()

    total_records = sum(int(c) for _, c in holder_rows)
    unique_holders = len(holder_rows)
    single_record_holders = sum(1 for _, c in holder_rows if int(c) == 1)
    cr5 = sum(int(c) for _, c in holder_rows[:5])
    cr10 = sum(int(c) for _, c in holder_rows[:10])
    cr20 = sum(int(c) for _, c in holder_rows[:20])

    # Distribution buckets for long-tail chart
    dist_buckets = {"1条": 0, "2-5条": 0, "6-20条": 0, "21-100条": 0, "100条以上": 0}
    for _, c_raw in holder_rows:
        c = int(c_raw)
        if c == 1:
            dist_buckets["1条"] += 1
        elif c <= 5:
            dist_buckets["2-5条"] += 1
        elif c <= 20:
            dist_buckets["6-20条"] += 1
        elif c <= 100:
            dist_buckets["21-100条"] += 1
        else:
            dist_buckets["100条以上"] += 1

    top_names = [h for h, _ in holder_rows[:top_n]]
    top_meta: Dict[str, Dict[str, Any]] = {
        h: {"provinces": Counter(), "industries": Counter()} for h in top_names
    }
    if top_names:
        meta_rows = session.execute(
            select(
                RegistryRecord.holder,
                RegistrySource.name,
                RegistryRecord.industry,
                func.count(RegistryRecord.id),
            )
            .join(RegistrySource, RegistrySource.id == RegistryRecord.source_id)
            .where(*filters, RegistryRecord.holder.in_(top_names))
            .group_by(RegistryRecord.holder, RegistrySource.name, RegistryRecord.industry)
        ).all()
        for h_name, p_name, ind_raw, c_val in meta_rows:
            cnt = int(c_val or 0)
            m = top_meta.get(h_name)
            if not m:
                continue
            m["provinces"][p_name] += cnt
            for gb_code, gb_name in normalize_industry_labels(ind_raw):
                m["industries"][f"{gb_code} {gb_name}"] += cnt

    top_holders = []
    for h_name, c_raw in holder_rows[:top_n]:
        c = int(c_raw)
        m = top_meta.get(h_name, {"provinces": Counter(), "industries": Counter()})
        top_provs = [p for p, _ in m["provinces"].most_common(3)]
        top_ind = m["industries"].most_common(1)[0][0] if m["industries"] else "未披露"
        top_holders.append(
            {
                "holder": sanitize_payload(h_name),
                "count": c,
                "share": round(c / total_records, 4) if total_records > 0 else 0.0,
                "provinces": top_provs,
                "primary_industry": top_ind,
            }
        )

    holder_profile = None
    if holder_q:
        prof_rows = session.execute(
            select(RegistryRecord, RegistrySource.code, RegistrySource.name)
            .join(RegistrySource, RegistrySource.id == RegistryRecord.source_id)
            .where(*filters, RegistryRecord.holder.like(f"%{holder_q}%"))
            .order_by(RegistryRecord.registered_on.desc(), RegistryRecord.id.desc())
            .limit(300)
        ).all()
        p_counter: Counter = Counter()
        i_counter: Counter = Counter()
        m_counter: Counter = Counter()
        samples = []
        for rec, pcode, pname in prof_rows:
            p_counter[pname] += 1
            eff_date = _effective_record_date(pcode, rec.registered_on, rec.raw if pcode == "anhui" else None)
            if eff_date:
                m_counter[eff_date[:7]] += 1
            labels = normalize_industry_labels(rec.industry)
            if labels:
                for gb_code, gb_name in labels:
                    i_counter[f"{gb_code} {gb_name}"] += 1
            else:
                i_counter["未披露"] += 1
            if len(samples) < 25:
                samples.append(
                    sanitize_payload(
                        {
                            "id": rec.id,
                            "province_code": pcode,
                            "province_name": pname,
                            "registration_number": rec.registration_number,
                            "title": rec.title,
                            "holder": rec.holder,
                            "registered_on": eff_date,
                            "industry": rec.industry,
                            "status": rec.status,
                        }
                    )
                )
        holder_profile = {
            "query": holder_q,
            "matched_records": len(prof_rows),
            "truncated_at_300": len(prof_rows) >= 300,
            "by_province": [{"name": k, "count": int(v)} for k, v in p_counter.most_common()],
            "by_industry": [{"name": k, "count": int(v)} for k, v in i_counter.most_common(12)],
            "by_month": [{"month": k, "count": int(v)} for k, v in sorted(m_counter.items())],
            "sample_records": samples,
        }

    return {
        "province": src.name if src else "全部省市",
        "concentration": {
            "total_records": total_records,
            "unique_holders": unique_holders,
            "single_record_holders": single_record_holders,
            "single_record_holder_share": round(single_record_holders / unique_holders, 4) if unique_holders else 0.0,
            "cr5_share": round(cr5 / total_records, 4) if total_records else 0.0,
            "cr10_share": round(cr10 / total_records, 4) if total_records else 0.0,
            "cr20_share": round(cr20 / total_records, 4) if total_records else 0.0,
        },
        "distribution_buckets": [{"bucket": k, "holders": v} for k, v in dist_buckets.items()],
        "top_holders": top_holders,
        "holder_profile": holder_profile,
    }


def tool_dataip_schema_matrix(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import _effective_record_date

    sources = list(session.scalars(select(RegistrySource).order_by(RegistrySource.id)))
    core_fields = [
        {"key": "registration_number", "label": "登记编号"},
        {"key": "certificate_number", "label": "证书编号"},
        {"key": "title", "label": "数据名称"},
        {"key": "holder", "label": "登记主体"},
        {"key": "registered_on", "label": "登记/发证日期"},
        {"key": "industry", "label": "所属行业"},
        {"key": "status", "label": "登记状态"},
        {"key": "source_url", "label": "源站链接"},
    ]

    # Preload official dictionary availability & detail kinds across all provinces
    src_dict_counts: Dict[int, Counter] = defaultdict(Counter)
    for sid, kind, cnt in session.execute(
        select(
            RegistrySourceDetail.source_id,
            RegistrySourceDetail.kind,
            func.count(RegistrySourceDetail.id),
        ).group_by(RegistrySourceDetail.source_id, RegistrySourceDetail.kind)
    ):
        src_dict_counts[int(sid)][str(kind)] = int(cnt)

    detail_kind_counts: Dict[int, Counter] = defaultdict(Counter)
    all_detail_kinds: Counter = Counter()
    for sid, kind, cnt in session.execute(
        select(
            RegistryRecord.source_id,
            RegistryDetail.kind,
            func.count(RegistryDetail.id),
        )
        .join(RegistryRecord, RegistryRecord.id == RegistryDetail.record_id)
        .group_by(RegistryRecord.source_id, RegistryDetail.kind)
    ):
        k = str(kind)
        if k == "原始详情":
            continue
        detail_kind_counts[int(sid)][k] = int(cnt)
        all_detail_kinds[k] += int(cnt)

    # Use SQLAlchemy case() for 100% MySQL 5.7 + SQLite portability
    from sqlalchemy import case

    def _nonempty_case(col):
        return func.sum(case((col.isnot(None) & (func.trim(col) != ""), 1), else_=0))

    agg_rows = session.execute(
        select(
            RegistryRecord.source_id,
            func.count(RegistryRecord.id).label("total"),
            _nonempty_case(RegistryRecord.registration_number).label("registration_number"),
            _nonempty_case(RegistryRecord.certificate_number).label("certificate_number"),
            _nonempty_case(RegistryRecord.title).label("title"),
            _nonempty_case(RegistryRecord.holder).label("holder"),
            func.sum(case((RegistryRecord.registered_on.isnot(None), 1), else_=0)).label("registered_on"),
            func.sum(
                case(
                    (
                        RegistryRecord.industry.isnot(None)
                        & (func.trim(RegistryRecord.industry) != "")
                        & (func.trim(RegistryRecord.industry) != "/"),
                        1,
                    ),
                    else_=0,
                )
            ).label("industry"),
            _nonempty_case(RegistryRecord.status).label("status"),
            _nonempty_case(RegistryRecord.source_url).label("source_url"),
        ).group_by(RegistryRecord.source_id)
    ).all()
    agg_by_sid = {int(r.source_id): r for r in agg_rows}

    # Fused Anhui date count
    anhui_src = next((s for s in sources if s.code == "anhui"), None)
    anhui_fused_dates = None
    if anhui_src is not None:
        dated = 0
        for reg_on, raw_val in session.execute(
            select(RegistryRecord.registered_on, RegistryRecord.raw).where(
                RegistryRecord.source_id == anhui_src.id
            )
        ):
            if _effective_record_date("anhui", reg_on, raw_val):
                dated += 1
        anhui_fused_dates = dated

    provinces_out = []
    for src in sources:
        row = agg_by_sid.get(src.id)
        total = int(row.total) if row else 0
        coverages: Dict[str, float] = {}
        for f in core_fields:
            k = f["key"]
            if row is None or total == 0:
                coverages[k] = 0.0
            else:
                val = int(getattr(row, k) or 0)
                if k == "registered_on" and src.code == "anhui" and anhui_fused_dates is not None:
                    val = anhui_fused_dates
                coverages[k] = round(val / total, 4)

        dicts = src_dict_counts.get(src.id, Counter())
        has_official_dict = bool(dicts.get("字段字典") or (src.code == "beijing" and dicts.get("数据字典")))
        d_kinds = [
            {"kind": k, "count": int(c)}
            for k, c in detail_kind_counts.get(src.id, Counter()).most_common(12)
        ]
        provinces_out.append(
            {
                "code": src.code,
                "name": src.name,
                "total_records": total,
                "has_official_dict": has_official_dict,
                "source_dict_kinds": dict(dicts),
                "core_field_coverage": coverages,
                "detail_kinds": d_kinds,
                "avg_core_coverage": round(sum(coverages.values()) / len(core_fields), 4),
            }
        )

    provinces_out.sort(key=lambda x: (-x["avg_core_coverage"], -x["total_records"]))
    return {
        "core_fields": core_fields,
        "top_detail_kinds": [{"kind": k, "count": int(c)} for k, c in all_detail_kinds.most_common(12)],
        "provinces": provinces_out,
        "caveats": [
            "安徽省“登记/发证日期”已按发证日期口径统计。",
            "点击任意省市行可展开查看该省完整细分字段字典。",
        ],
    }


# =====================================================================
# 3. AI4S Briefs Deep Analytics Tools (2)
# =====================================================================

def tool_brief_temporal_trends(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import _formal_item_filters

    channel_filter = str(args.get("channel") or "").strip()
    top_n = max(5, min(int(args.get("top_n") or 15), 30))
    issue_from = args.get("issue_from")
    issue_to = args.get("issue_to")

    alias_map = _load_dynamic_institution_aliases(session)
    cat_defs = list(session.scalars(select(CategoryDefinition).order_by(CategoryDefinition.position)))
    cat_order = [c.name for c in cat_defs]

    iss_stmt = select(Issue).where(Issue.status == "published").order_by(Issue.number.asc())
    if issue_from is not None:
        iss_stmt = iss_stmt.where(Issue.number >= int(issue_from))
    if issue_to is not None:
        iss_stmt = iss_stmt.where(Issue.number <= int(issue_to))
    issues = list(session.scalars(iss_stmt))
    if not issues:
        return {"issues": [], "categories": cat_order, "channels": [], "top_sources": [], "paper_institutions": {}}

    issue_ids = [i.id for i in issues]
    item_rows = session.execute(
        select(
            BriefItem.issue_id,
            Issue.number,
            BriefItem.category,
            BriefItem.source_name,
            BriefItem.source_url,
            BriefItem.paper_institution,
        )
        .join(Issue, Issue.id == BriefItem.issue_id)
        .where(*_formal_item_filters(), BriefItem.issue_id.in_(issue_ids))
    ).all()

    iss_cat: Dict[int, Counter] = defaultdict(Counter)
    iss_chan: Dict[int, Counter] = defaultdict(Counter)
    iss_tot: Counter = Counter()
    chan_tot: Counter = Counter()
    source_tot: Counter = Counter()
    source_chan: Dict[str, str] = {}
    source_by_issue: Dict[str, Counter] = defaultdict(Counter)

    paper_inst_tot: Counter = Counter()
    paper_inst_issues: Dict[str, set] = defaultdict(set)
    paper_covered_issues: set = set()
    paper_tagged_items = 0
    seen_cats: set = set(cat_order)

    for _iid, iss_num, cat, src_name, src_url, paper_inst in item_rows:
        num = int(iss_num)
        cat_str = str(cat or "未分类")
        if cat_str not in seen_cats:
            seen_cats.add(cat_str)
            cat_order.append(cat_str)

        norm_src = normalize_brief_source(src_name, src_url, alias_map)
        sname = norm_src["name"]
        schan = norm_src["channel"]

        iss_cat[num][cat_str] += 1
        iss_chan[num][schan] += 1
        iss_tot[num] += 1
        chan_tot[schan] += 1

        if not channel_filter or channel_filter == "全部" or schan == channel_filter:
            source_tot[sname] += 1
            source_chan[sname] = schan
            source_by_issue[sname][num] += 1

        if paper_inst and str(paper_inst).strip():
            paper_tagged_items += 1
            paper_covered_issues.add(num)
            for inst_name in extract_paper_institutions(paper_inst):
                paper_inst_tot[inst_name] += 1
                paper_inst_issues[inst_name].add(num)

    issues_out = []
    for iss in issues:
        num = int(iss.number)
        issues_out.append(
            {
                "number": num,
                "label": f"第{num}期",
                "period_start": iss.period_start.isoformat() if iss.period_start else None,
                "period_end": iss.period_end.isoformat() if iss.period_end else None,
                "total": int(iss_tot.get(num, 0)),
                "by_category": {c: int(iss_cat[num].get(c, 0)) for c in cat_order},
                "by_channel": {ch: int(iss_chan[num].get(ch, 0)) for ch in BRIEF_CHANNELS},
            }
        )

    top_sources = []
    for sname, cnt in source_tot.most_common(top_n):
        top_sources.append(
            {
                "name": sname,
                "channel": source_chan.get(sname, ""),
                "total": int(cnt),
                "by_issue": {str(k): int(v) for k, v in sorted(source_by_issue[sname].items())},
            }
        )

    top_paper_insts = [
        {
            "name": name,
            "count": int(cnt),
            "issues": sorted(paper_inst_issues[name]),
        }
        for name, cnt in paper_inst_tot.most_common(25)
    ]

    return {
        "total_issues": len(issues_out),
        "total_items": sum(iss_tot.values()),
        "channel_filter": channel_filter or "全部",
        "categories": cat_order,
        "channels": [{"channel": ch, "count": int(chan_tot.get(ch, 0))} for ch in BRIEF_CHANNELS],
        "issues": issues_out,
        "top_sources": top_sources,
        "paper_institutions": {
            "covered_issues": sorted(paper_covered_issues),
            "total_tagged_items": paper_tagged_items,
            "note": (
                f"当前库仅第 {', '.join(map(str, sorted(paper_covered_issues)))} 期录入了论文机构字段"
                f"（共 {paper_tagged_items} 条，已按一级母机构归并、中科院保留所级，并在单篇论文内去重）。"
                if paper_covered_issues
                else "当前筛选范围内暂无论文机构标注数据。"
            ),
            "top_institutions": top_paper_insts,
        },
    }


def tool_brief_semantic_landscape(
    session: Session,
    args: Dict[str, Any],
    *,
    token_id: Optional[int] = None,
    owner_name: str = "",
) -> Dict[str, Any]:
    from .tools import tool_search_brief_items, tool_semantic_search_briefs

    query = str(args.get("query") or "").strip()[:200]
    if not query:
        return {"error": "请提供检索主题 query"}
    category = str(args.get("category") or "").strip()
    top_k = max(5, min(int(args.get("top_k") or 20), 30))

    alias_map = _load_dynamic_institution_aliases(session)
    sem = tool_semantic_search_briefs(
        session,
        {"query": query, "category": category, "top_k": top_k},
        token_id=token_id,
        owner_name=owner_name,
    )

    mode = "semantic"
    fallback_note = ""
    items: List[Dict[str, Any]] = []
    if sem.get("error") and not sem.get("items"):
        # Graceful fallback to keyword search if embedding server is temporarily unreachable or throttled
        mode = "keyword_fallback"
        if sem.get("rate_limited"):
            fallback_note = "语义检索请求较频繁，已自动切换为关键词检索模式。"
        else:
            fallback_note = "当前环境暂未启用语义检索引擎，已自动切换为关键词检索模式。"
        kw = tool_search_brief_items(
            session, {"keyword": query, "category": category, "limit": top_k, "offset": 0}
        )
        for it in kw.get("items", []):
            items.append({**it, "score": None})
    else:
        items = list(sem.get("items", []))

    by_issue: Counter = Counter()
    by_category: Counter = Counter()
    by_channel: Counter = Counter()
    by_source: Counter = Counter()

    enriched = []
    for it in items:
        norm_src = normalize_brief_source(it.get("source_name"), it.get("source_url"), alias_map)
        iss_no = it.get("issue_number")
        if iss_no is not None:
            by_issue[int(iss_no)] += 1
        by_category[str(it.get("category") or "未分类")] += 1
        by_channel[norm_src["channel"]] += 1
        by_source[norm_src["name"]] += 1
        enriched.append(
            {
                **it,
                "normalized_source": norm_src["name"],
                "source_channel": norm_src["channel"],
            }
        )

    return {
        "query": query,
        "category": category,
        "mode": mode,
        "fallback_note": fallback_note,
        "model": sem.get("model", ""),
        "total_indexed_candidates": sem.get("total_indexed_candidates", 0),
        "returned": len(enriched),
        "by_issue": [{"issue_number": k, "label": f"第{k}期", "count": int(v)} for k, v in sorted(by_issue.items())],
        "by_category": [{"category": k, "count": int(v)} for k, v in by_category.most_common()],
        "by_channel": [{"channel": k, "count": int(v)} for k, v in by_channel.most_common()],
        "by_source": [{"source": k, "count": int(v)} for k, v in by_source.most_common(12)],
        "items": enriched,
    }


# =====================================================================
# 4. App-Only Tools (visibility: ["app"] — Hidden from LLM)
# =====================================================================

def tool_app_workbench_bootstrap(
    session: Session,
    args: Dict[str, Any],
    *,
    token_id: int,
    owner_name: str,
) -> Dict[str, Any]:
    from .tools import tool_dataip_overview, tool_list_brief_issues

    ov = tool_dataip_overview(session, {})
    issues = tool_list_brief_issues(session, {"limit": 100})
    cats = [
        {"key": c.key, "name": c.name}
        for c in session.scalars(select(CategoryDefinition).order_by(CategoryDefinition.position))
    ]
    bookmarks = [
        _serialize_bookmark(b)
        for b in session.scalars(
            select(McpUserBookmark)
            .where(McpUserBookmark.token_id == token_id)
            .order_by(desc(McpUserBookmark.created_at), desc(McpUserBookmark.id))
            .limit(MAX_BOOKMARKS_PER_TOKEN)
        )
    ]
    sql_bookmarks = [
        _serialize_sql_bookmark(s)
        for s in session.scalars(
            select(McpSqlBookmark)
            .where(McpSqlBookmark.token_id == token_id)
            .order_by(desc(McpSqlBookmark.updated_at), desc(McpSqlBookmark.id))
            .limit(MAX_SQL_BOOKMARKS_PER_TOKEN)
        )
    ]

    return {
        "owner_name": owner_name,
        "overview": ov,
        "issues": issues["issues"],
        "categories": cats,
        "gb_industries": [
            {"code": code, "name": GB_INDUSTRY_SECTIONS[code], "label": f"{code} {GB_INDUSTRY_SECTIONS[code]}"}
            for code in GB_SECTION_ORDER
        ],
        "brief_channels": BRIEF_CHANNELS,
        "bookmarks": bookmarks,
        "sql_bookmarks": sql_bookmarks,
    }


def tool_app_export_data(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    from .tools import _effective_record_date, _formal_item_filters, _parse_date_str, _resolve_source

    kind = str(args.get("kind") or "").strip().lower()
    fmt = str(args.get("format") or "csv").strip().lower()
    if fmt not in {"csv", "markdown"}:
        fmt = "csv"
    max_rows = max(1, min(int(args.get("max_rows") or 500), MAX_EXPORT_ROWS))

    columns: List[str] = []
    rows_out: List[Dict[str, Any]] = []
    filename = f"ai4s_export.{ 'md' if fmt == 'markdown' else 'csv' }"

    if kind == "dataip_search":
        filename = f"dataip_records.{ 'md' if fmt == 'markdown' else 'csv' }"
        province = str(args.get("province") or "").strip()
        keyword = str(args.get("keyword") or "").strip()
        holder = str(args.get("holder") or "").strip()
        industry = str(args.get("industry") or "").strip()
        status = str(args.get("status") or "").strip()
        date_from = _parse_date_str(args.get("date_from"))
        date_to = _parse_date_str(args.get("date_to"))

        stmt = select(RegistryRecord, RegistrySource.code, RegistrySource.name).join(
            RegistrySource, RegistrySource.id == RegistryRecord.source_id
        )
        filters = []
        if province:
            src = _resolve_source(session, province)
            if not src:
                return {"error": f"未找到匹配的省市：{province}"}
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
        if status:
            filters.append(RegistryRecord.status.like(f"%{status}%"))
        if date_from:
            filters.append(RegistryRecord.registered_on >= date.fromisoformat(date_from))
        if date_to:
            filters.append(RegistryRecord.registered_on <= date.fromisoformat(date_to))
        if filters:
            stmt = stmt.where(*filters)

        columns = [
            "id", "province_name", "registration_number", "certificate_number",
            "title", "holder", "registered_on", "gb_industries", "industry_raw", "status",
        ]
        for rec, code, name in session.execute(
            stmt.order_by(RegistryRecord.registered_on.desc(), RegistryRecord.id.desc()).limit(max_rows)
        ):
            gb = "; ".join(f"{c} {n}" for c, n in normalize_industry_labels(rec.industry))
            rows_out.append(
                sanitize_payload(
                    {
                        "id": rec.id,
                        "province_name": name,
                        "registration_number": rec.registration_number,
                        "certificate_number": rec.certificate_number,
                        "title": rec.title,
                        "holder": rec.holder,
                        "registered_on": _effective_record_date(code, rec.registered_on, rec.raw if code == "anhui" else None) or "",
                        "gb_industries": gb,
                        "industry_raw": rec.industry,
                        "status": rec.status,
                    }
                )
            )
    elif kind == "brief_search":
        filename = f"ai4s_briefs.{ 'md' if fmt == 'markdown' else 'csv' }"
        alias_map = _load_dynamic_institution_aliases(session)
        keyword = str(args.get("keyword") or "").strip()
        issue_number = args.get("issue_number")
        category = str(args.get("category") or "").strip()
        institution = str(args.get("institution") or "").strip()

        stmt = (
            select(BriefItem, Issue.number, Issue.period_start, Issue.period_end)
            .join(Issue, Issue.id == BriefItem.issue_id)
            .where(*_formal_item_filters())
        )
        extra = []
        if issue_number is not None:
            extra.append(Issue.number == int(issue_number))
        if category:
            extra.append(BriefItem.category.like(f"%{category}%"))
        if institution:
            lk = f"%{institution}%"
            extra.append(
                or_(
                    BriefItem.paper_institution.like(lk),
                    BriefItem.source_name.like(lk),
                    BriefItem.content.like(lk),
                )
            )
        if keyword:
            lk = f"%{keyword}%"
            extra.append(or_(BriefItem.title.like(lk), BriefItem.content.like(lk)))
        if extra:
            stmt = stmt.where(*extra)

        columns = [
            "id", "issue_number", "category", "title", "normalized_source",
            "source_channel", "paper_institution", "source_url", "content_preview",
        ]
        for item, iss_num, _, _ in session.execute(
            stmt.order_by(Issue.number.desc(), BriefItem.id.desc()).limit(max_rows)
        ):
            ns = normalize_brief_source(item.source_name, item.source_url, alias_map)
            rows_out.append(
                sanitize_payload(
                    {
                        "id": item.id,
                        "issue_number": iss_num,
                        "category": item.category,
                        "title": item.title,
                        "normalized_source": ns["name"],
                        "source_channel": ns["channel"],
                        "paper_institution": item.paper_institution or "",
                        "source_url": item.source_url or "",
                        "content_preview": (item.content or "").replace("\n", " ")[:300],
                    }
                )
            )
    elif kind == "readonly_sql":
        filename = f"readonly_sql_result.{ 'md' if fmt == 'markdown' else 'csv' }"
        sql = str(args.get("sql") or "")
        res = execute_readonly_sql(session, sql, limit=min(max_rows, 200))
        columns = res["columns"]
        rows_out = res["rows"]
    else:
        return {"error": "kind 仅支持 dataip_search, brief_search, readonly_sql"}

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for r in rows_out:
            writer.writerow({k: ("" if r.get(k) is None else str(r.get(k))) for k in columns})
        content_text = buf.getvalue()
    else:
        lines = []
        if columns:
            lines.append("| " + " | ".join(columns) + " |")
            lines.append("| " + " | ".join(["---"] * len(columns)) + " |")
            for r in rows_out:
                vals = [str(r.get(k) if r.get(k) is not None else "").replace("|", "\\|").replace("\n", " ") for k in columns]
                lines.append("| " + " | ".join(vals) + " |")
        content_text = "\n".join(lines)

    return {
        "kind": kind,
        "format": fmt,
        "filename": filename,
        "row_count": len(rows_out),
        "truncated": len(rows_out) >= max_rows,
        "content_text": content_text,
    }


def tool_app_workspace_state(
    rw_session: Session,
    args: Dict[str, Any],
    *,
    token_id: int,
) -> Dict[str, Any]:
    """Read/write per-token Research Basket bookmarks and saved read-only SQL snippets.

    Strictly isolated to `mcp_user_bookmarks` and `mcp_sql_bookmarks`; never touches business tables.
    """
    action = str(args.get("action") or "list").strip().lower()

    if action == "add_bookmark":
        item_type = str(args.get("item_type") or "").strip().lower()
        if item_type not in {"dataip", "brief"}:
            return {"error": "item_type 仅支持 dataip 或 brief"}
        ref_id = int(args.get("ref_id") or 0)
        if ref_id <= 0:
            return {"error": "缺少有效的 ref_id"}
        title = str(args.get("title") or "")[:500]
        subtitle = str(args.get("subtitle") or "")[:500]
        note = str(args.get("note") or "")[:500]
        meta_obj = args.get("meta") if isinstance(args.get("meta"), dict) else {}
        meta_str = json.dumps(sanitize_payload(meta_obj), ensure_ascii=False)[:4000]

        existing = rw_session.scalar(
            select(McpUserBookmark).where(
                McpUserBookmark.token_id == token_id,
                McpUserBookmark.item_type == item_type,
                McpUserBookmark.ref_id == ref_id,
            )
        )
        if existing is not None:
            existing.title = title or existing.title
            existing.subtitle = subtitle or existing.subtitle
            existing.meta_json = meta_str
            if note:
                existing.note = note
        else:
            cnt = int(
                rw_session.scalar(
                    select(func.count(McpUserBookmark.id)).where(
                        McpUserBookmark.token_id == token_id
                    )
                )
                or 0
            )
            if cnt >= MAX_BOOKMARKS_PER_TOKEN:
                return {"error": f"调研篮已达上限（最多 {MAX_BOOKMARKS_PER_TOKEN} 条），请先清理部分收藏"}
            rw_session.add(
                McpUserBookmark(
                    token_id=token_id,
                    item_type=item_type,
                    ref_id=ref_id,
                    title=title,
                    subtitle=subtitle,
                    meta_json=meta_str,
                    note=note,
                )
            )
        rw_session.commit()

    elif action == "remove_bookmark":
        bm_id = args.get("id")
        item_type = str(args.get("item_type") or "").strip().lower()
        ref_id = args.get("ref_id")
        if bm_id is not None:
            row = rw_session.scalar(
                select(McpUserBookmark).where(
                    McpUserBookmark.id == int(bm_id),
                    McpUserBookmark.token_id == token_id,
                )
            )
        elif item_type and ref_id is not None:
            row = rw_session.scalar(
                select(McpUserBookmark).where(
                    McpUserBookmark.token_id == token_id,
                    McpUserBookmark.item_type == item_type,
                    McpUserBookmark.ref_id == int(ref_id),
                )
            )
        else:
            return {"error": "删除书签需提供 id 或 (item_type, ref_id)"}
        if row is not None:
            rw_session.delete(row)
            rw_session.commit()

    elif action == "clear_bookmarks":
        item_type = str(args.get("item_type") or "").strip().lower()
        stmt = select(McpUserBookmark).where(McpUserBookmark.token_id == token_id)
        if item_type in {"dataip", "brief"}:
            stmt = stmt.where(McpUserBookmark.item_type == item_type)
        for row in rw_session.scalars(stmt):
            rw_session.delete(row)
        rw_session.commit()

    elif action == "save_sql":
        name = str(args.get("name") or "").strip()[:128]
        sql_text = str(args.get("sql_text") or "").strip()
        desc_text = str(args.get("description") or "").strip()[:500]
        if not name:
            return {"error": "SQL 书签名称不能为空"}
        # Enforce read-only SQL policy even when saving a bookmark
        validate_readonly_sql(sql_text)
        sql_id = args.get("id")
        if sql_id is not None:
            row = rw_session.scalar(
                select(McpSqlBookmark).where(
                    McpSqlBookmark.id == int(sql_id),
                    McpSqlBookmark.token_id == token_id,
                )
            )
            if row is None:
                return {"error": "未找到对应的 SQL 书签"}
            row.name = name
            row.sql_text = sql_text
            row.description = desc_text
            row.updated_at = datetime.utcnow()
        else:
            cnt = int(
                rw_session.scalar(
                    select(func.count(McpSqlBookmark.id)).where(
                        McpSqlBookmark.token_id == token_id
                    )
                )
                or 0
            )
            if cnt >= MAX_SQL_BOOKMARKS_PER_TOKEN:
                return {"error": f"SQL 书签已达上限（最多 {MAX_SQL_BOOKMARKS_PER_TOKEN} 条）"}
            rw_session.add(
                McpSqlBookmark(
                    token_id=token_id,
                    name=name,
                    sql_text=sql_text,
                    description=desc_text,
                )
            )
        rw_session.commit()

    elif action == "delete_sql":
        sql_id = int(args.get("id") or 0)
        row = rw_session.scalar(
            select(McpSqlBookmark).where(
                McpSqlBookmark.id == sql_id,
                McpSqlBookmark.token_id == token_id,
            )
        )
        if row is not None:
            rw_session.delete(row)
            rw_session.commit()

    elif action != "list":
        return {"error": f"未知操作：{action}"}

    bookmarks = [
        _serialize_bookmark(b)
        for b in rw_session.scalars(
            select(McpUserBookmark)
            .where(McpUserBookmark.token_id == token_id)
            .order_by(desc(McpUserBookmark.created_at), desc(McpUserBookmark.id))
            .limit(MAX_BOOKMARKS_PER_TOKEN)
        )
    ]
    sql_bookmarks = [
        _serialize_sql_bookmark(s)
        for s in rw_session.scalars(
            select(McpSqlBookmark)
            .where(McpSqlBookmark.token_id == token_id)
            .order_by(desc(McpSqlBookmark.updated_at), desc(McpSqlBookmark.id))
            .limit(MAX_SQL_BOOKMARKS_PER_TOKEN)
        )
    ]
    return {
        "ok": True,
        "action": action,
        "bookmarks": bookmarks,
        "sql_bookmarks": sql_bookmarks,
    }

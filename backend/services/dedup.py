from __future__ import annotations

import hashlib
import asyncio
import time
import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations
from typing import Callable, Iterable
from urllib.parse import urlsplit, urlunsplit

import httpx
import numpy as np
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session, selectinload

from ..config import settings
from ..models import Attachment, BriefItem, BriefItemEmbedding, DedupGroup, DedupMember, DedupDecisionCache, Issue, IssueHighlight
from .categories import category_key_map, category_name_for_key
from .ai_endpoints import allowed_ai_endpoint
from .embeddings import embedding_map, embedding_is_current, ensure_embeddings
from .model_config import embedding_config, llm_configs, post_chat
from .dedup_batch import RULE_VERSION, review_batches

TARGET_CATEGORIES = ("技术动态", "研究进展")
ARXIV_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv\s*[:：]?\s*)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
DOI_RE = re.compile(r"(?:doi\.org/|doi\s*[:：]?\s*)(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.I)


class QwenDecision(BaseModel):
    relation: str | None = None
    same_entity: bool | None = None
    confidence: float = Field(ge=0, le=1)
    preferred_record_id: int | None = None
    preferred_category: str | None = None
    evidence_codes: list[str] = Field(default_factory=list)
    reason: str = ""

    @property
    def is_same_event(self) -> bool:
        return self.relation == "same_event" if self.relation else bool(self.same_entity)


@dataclass
class DedupResult:
    candidate_count: int = 0
    deduplicated_count: int = 0
    pending_count: int = 0
    qwen_error: str = ""


def normalized_text(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (value or "").lower())


def arxiv_id(item: BriefItem) -> str:
    haystack = " ".join((item.source_url or "", item.source_name or "", item.paper_english_title or ""))
    match = ARXIV_RE.search(haystack)
    return match.group(1).lower() if match else ""


def doi(item: BriefItem) -> str:
    haystack = " ".join((item.source_url or "", item.source_name or "", item.content or ""))
    match = DOI_RE.search(haystack)
    return match.group(1).rstrip(".,;)").lower() if match else ""


def exact_keys(item: BriefItem) -> set[str]:
    keys: set[str] = set()
    if value := arxiv_id(item):
        keys.add("arxiv:" + value)
    if value := doi(item):
        keys.add("doi:" + value)
    if value := normalized_text(item.patent_number):
        keys.add("patent:" + value)
    if value := normalized_text(item.paper_english_title):
        keys.add("paper:" + value)
    parts = urlsplit((item.source_url or "").strip())
    if parts.scheme in {"http", "https"} and parts.netloc:
        path = parts.path.rstrip("/")
        # Hub/listing pages are not stable content identifiers.
        if parts.netloc.lower() == "mp.weixin.qq.com" or len([p for p in path.split("/") if p]) >= 2:
            keys.add("url:" + urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, "")))
    return keys


BUSINESS_FIELDS = (
    "title", "content", "source_name", "source_url", "contributor", "patent_source",
    "patent_number", "paper_language", "paper_type", "paper_english_title",
    "paper_publish_time", "paper_institution", "paper_venue",
)


def survivor_score(item: BriefItem) -> tuple:
    filled = sum(bool(getattr(item, field, "")) for field in BUSINESS_FIELDS)
    return (filled, len(item.attachments), len(item.content or ""), -item.submitted_at.timestamp(), -item.id)


def choose_master(items: Iterable[BriefItem]) -> BriefItem:
    return max(items, key=survivor_score)


def _fingerprint(items: Iterable[BriefItem]) -> str:
    value = "|".join(sorted(item.feishu_record_id for item in items))
    return hashlib.sha256(value.encode()).hexdigest()


def _fuzzy_candidate(left: BriefItem, right: BriefItem) -> bool:
    # Distinct authoritative identifiers prove these are different works even
    # when boilerplate patent/paper titles are lexically very similar.
    left_patent, right_patent = normalized_text(left.patent_number), normalized_text(right.patent_number)
    if left_patent and right_patent and left_patent != right_patent:
        return False
    left_arxiv, right_arxiv = arxiv_id(left), arxiv_id(right)
    if left_arxiv and right_arxiv and left_arxiv != right_arxiv:
        return False
    left_doi, right_doi = doi(left), doi(right)
    if left_doi and right_doi and left_doi != right_doi:
        return False
    title_score = SequenceMatcher(None, normalized_text(left.title), normalized_text(right.title)).ratio()
    content_score = SequenceMatcher(None, normalized_text(left.content), normalized_text(right.content)).ratio()
    return title_score >= 0.82 or content_score >= 0.88


def qwen_health() -> dict:
    base = settings.qwen_base_url.rstrip("/")
    if not allowed_ai_endpoint(base):
        return {"ok": False, "error": "endpoint_not_allowed"}
    try:
        response = httpx.get(base + "/health", timeout=min(settings.qwen_timeout_seconds, 10))
        return {"ok": response.is_success, "status_code": response.status_code}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def _qwen_chat_endpoint() -> str:
    base = settings.qwen_base_url.rstrip("/")
    return base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions"


def qwen_probe() -> dict:
    """Check that Qwen returns an answer without exposing the answer text."""
    base = settings.qwen_base_url.rstrip("/")
    if not allowed_ai_endpoint(base):
        return {"ok": False, "error": "endpoint_not_allowed"}
    try:
        headers = {"Authorization": f"Bearer {settings.qwen_api_key}"} if settings.qwen_api_key else {}
        payload = {
                "messages": [{"role": "user", "content": "只返回JSON：{\"ok\":true}"}],
                "stream": False, "temperature": 0, "max_tokens": 32,
                "chat_template_kwargs": {"enable_thinking": False},
            }
        if settings.qwen_model:
            payload["model"] = settings.qwen_model
        response = httpx.post(
            _qwen_chat_endpoint(),
            headers=headers, json=payload,
            timeout=settings.qwen_timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        parsed = _extract_json(content)
        return {
            "ok": bool(content), "status_code": response.status_code,
            "finish_reason": data["choices"][0].get("finish_reason", ""),
            "answer_length": len(content), "json_valid": parsed.get("ok") is True,
        }
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def _extract_json(content: str) -> dict:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("模型未返回JSON对象")
    return json.loads(text[start:end + 1])


def qwen_decide(left: BriefItem, right: BriefItem, target_categories: tuple[str, ...] = TARGET_CATEGORIES) -> QwenDecision:
    allowed = "或".join(target_categories)
    prompt = f"""判断以下两条快报的关系。relation只能是same_event、updated_event、related_topic或different。
same_event表示同一篇论文、同一专利、同一标准项目或同一事件的重复报道；updated_event表示同一事项有实质性新进展；related_topic表示主题相关但不是同一事件。
机构名称写法、摘要措辞或栏目不同不代表不同记录；仅同机构、同网站、同模型系列或同研究方向不能判重。
只能返回JSON，不要Markdown：
{{"relation":"same_event","confidence":0.95,"preferred_record_id":1,"preferred_category":"{target_categories[-1] if target_categories else ''}","evidence_codes":["same_work"],"reason":"简短理由"}}
preferred_category只能是{allowed}。"""
    def payload(item: BriefItem) -> dict:
        return {
            "record_id": item.id, "category": item.category, "title": item.title,
            "content": (item.content or "")[:1800], "paper_title": item.paper_english_title,
            "patent_number": item.patent_number, "source_identifier": arxiv_id(item) or doi(item),
        }
    request_payload = {"messages": [{"role": "system", "content": prompt},
                                     {"role": "user", "content": json.dumps([payload(left), payload(right)], ensure_ascii=False)}],
                       "stream": False, "temperature": 0, "max_tokens": 400,
                       "chat_template_kwargs": {"enable_thinking": False}}
    data, _ = post_chat(request_payload, timeout=settings.qwen_timeout_seconds)
    content = data["choices"][0]["message"]["content"]
    return QwenDecision.model_validate(_extract_json(content))


def _components(items: list[BriefItem], deadline: float | None = None) -> tuple[list[list[BriefItem]], list[tuple[BriefItem, BriefItem]]]:
    parents = {item.id: item.id for item in items}
    by_id = {item.id: item for item in items}
    def find(value: int) -> int:
        while parents[value] != value:
            parents[value] = parents[parents[value]]
            value = parents[value]
        return value
    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parents[rb] = ra
    keys = {item.id: exact_keys(item) for item in items}
    fuzzy: list[tuple[BriefItem, BriefItem]] = []
    for index, (left, right) in enumerate(combinations(items, 2)):
        if index % 100 == 0 and deadline is not None and time.monotonic() >= deadline:
            raise RuntimeError("重复检测未完成：候选生成超时，请重试")
        if keys[left.id] & keys[right.id]:
            union(left.id, right.id)
        elif _fuzzy_candidate(left, right):
            fuzzy.append((left, right))
    grouped: dict[int, list[BriefItem]] = {}
    for item in items:
        grouped.setdefault(find(item.id), []).append(by_id[item.id])
    return [group for group in grouped.values() if len(group) > 1], fuzzy


def _replace_highlights(session: Session, duplicates: list[BriefItem], master: BriefItem) -> None:
    duplicate_ids = {item.id for item in duplicates}
    highlights = list(session.scalars(select(IssueHighlight).where(IssueHighlight.item_id.in_(duplicate_ids))))
    if not highlights:
        return
    master_exists = session.scalar(select(IssueHighlight.id).where(
        IssueHighlight.issue_id == master.issue_id, IssueHighlight.item_id == master.id))
    for highlight in highlights:
        if master_exists:
            session.delete(highlight)
        else:
            highlight.item_id = master.id
            master_exists = highlight.id


def _merge_attachments(session: Session, duplicates: list[BriefItem], master: BriefItem) -> None:
    """Move non-deleted attachments to the retained same-issue record."""
    tokens = set(session.scalars(select(Attachment.file_token).where(Attachment.item_id == master.id)))
    for duplicate in duplicates:
        if duplicate.issue_id != master.issue_id:
            continue
        for attachment in session.scalars(select(Attachment).where(
            Attachment.item_id == duplicate.id, Attachment.is_deleted.is_(False)
        )):
            if attachment.file_token not in tokens:
                attachment.item_id = master.id
                tokens.add(attachment.file_token)


def _save_group(session: Session, issue_id: int, items: list[BriefItem], *, status: str,
                method: str, confidence: float, reason: str, evidence: list[str],
                master: BriefItem | None = None, final_category: str = "", model_version: str = "") -> DedupGroup:
    fingerprint = _fingerprint(items)
    group = session.scalar(select(DedupGroup).where(
        DedupGroup.issue_id == issue_id, DedupGroup.fingerprint == fingerprint).with_for_update())
    if group and group.decision_method == 'manual':
        return group
    if not group:
        group = DedupGroup(issue_id=issue_id, fingerprint=fingerprint)
        session.add(group)
        session.flush()
    group.status, group.decision_method, group.confidence = status, method, confidence
    group.reason, group.evidence_codes, group.model_version = reason, evidence, model_version
    group.master_item_id = master.id if master else None
    group.kept_item_ids = [master.id] if master else []
    group.final_category = final_category or (master.category if master else "")
    session.execute(delete(DedupMember).where(DedupMember.group_id == group.id))
    for item in items:
        session.add(DedupMember(group_id=group.id, item_id=item.id,
                                role="master" if master and item.id == master.id else "duplicate",
                                original_category=item.category))
    if status == "confirmed" and master:
        master.category = group.final_category
        issue = session.get(Issue, issue_id)
        if issue:
            master.category_key = category_key_map(session, issue).get(group.final_category, master.category_key)
        master.is_active = True
        duplicates = [item for item in items if item.id != master.id]
        _merge_attachments(session, duplicates, master)
        for item in duplicates:
            item.is_active = False
            item.dedup_excluded = True
        _replace_highlights(session, duplicates, master)
    return group


def _save_pending_groups(session: Session, issue_id: int, entries: list[tuple[list[BriefItem], dict]]) -> int:
    """Persist review groups in bulk while respecting existing manual decisions."""
    unique = {}
    for items, attrs in entries:
        unique.setdefault(_fingerprint(items), (items, attrs))
    existing = {g.fingerprint:g for g in session.scalars(select(DedupGroup).where(
        DedupGroup.issue_id == issue_id, DedupGroup.fingerprint.in_(list(unique))).with_for_update())} if unique else {}
    unique = {key:value for key,value in unique.items()
              if key not in existing or existing[key].decision_method != 'manual'}
    new = []
    for key,(items,attrs) in unique.items():
        if key not in existing:
            new.append({'issue_id':issue_id,'fingerprint':key,'status':'pending',
                'decision_method':attrs['method'],'confidence':attrs['confidence'],
                'reason':attrs['reason'],'evidence_codes':attrs['evidence'],
                'model_version':attrs.get('model_version',''),
                'final_category':attrs.get('final_category',''),'kept_item_ids':[]})
        else:
            group=existing[key]
            group.status='pending';group.decision_method=attrs['method'];group.confidence=attrs['confidence']
            group.reason=attrs['reason'];group.evidence_codes=attrs['evidence']
            group.model_version=attrs.get('model_version','');group.final_category=attrs.get('final_category','')
            group.master_item_id=None;group.kept_item_ids=[]
    if new:
        session.execute(insert(DedupGroup),new)
        keys=[row['fingerprint'] for row in new]
        for offset in range(0,len(keys),500):
            existing.update({g.fingerprint:g for g in session.scalars(select(DedupGroup).where(
                DedupGroup.issue_id==issue_id,DedupGroup.fingerprint.in_(keys[offset:offset+500])))})
    ids=[existing[key].id for key in unique]
    for offset in range(0,len(ids),500):
        session.execute(delete(DedupMember).where(DedupMember.group_id.in_(ids[offset:offset+500])))
    members=[{'group_id':existing[key].id,'item_id':item.id,'role':'duplicate','original_category':item.category}
             for key,(items,_) in unique.items() for item in items]
    if members: session.execute(insert(DedupMember),members)
    session.flush()
    return len(unique)


def deduplicate_issue(session: Session, issue_id: int, *, dry_run: bool = False,
                      call_qwen: bool = True,
                      progress: Callable[[str, int, int], None] | None = None,
                      mode: str = 'current') -> DedupResult:
    if mode not in {'current', 'all'}:
        raise ValueError('无效的重复检测模式')
    deadline = time.monotonic() + 150.0
    def check_deadline():
        if time.monotonic() >= deadline:
            raise RuntimeError("重复检测未完成：候选生成超时，请重试")
    issue = session.get(Issue, issue_id)
    if not issue:
        raise ValueError("期次不存在")
    categories = tuple(entry["name"] for entry in (issue.category_config or []) if entry.get("name"))
    items = list(session.scalars(select(BriefItem).options(selectinload(BriefItem.attachments)).where(
        BriefItem.issue_id == issue_id, BriefItem.is_active.is_(True),
        BriefItem.manual_deleted.is_(False), BriefItem.category != "待分类")
        .order_by(BriefItem.submitted_at, BriefItem.id)).all())
    if progress: progress('dedup_candidates', 0, len(items))
    exact_groups, fuzzy_pairs = _components(items, deadline=deadline)
    vectors = {}
    cfg = embedding_config()
    if cfg.enabled and cfg.base_url and cfg.api_key and cfg.model:
        # Import has already persisted vectors. Never block detection to retry
        # unavailable embedding calls; existing lexical signals remain active.
        item_by_id = {item.id:item for item in items}
        rows = session.scalars(select(BriefItemEmbedding).where(BriefItemEmbedding.item_id.in_(item_by_id))) if item_by_id else []
        valid_ids = [row.item_id for row in rows if embedding_is_current(row, item_by_id[row.item_id])]
        vectors = embedding_map(session, valid_ids)
    known = {tuple(sorted((a.id, b.id))) for a, b in fuzzy_pairs}
    grouped_ids = {item.id for group in exact_groups for item in group}
    for index, left in enumerate(items):
        check_deadline()
        if progress and index % 5 == 0: progress('dedup_candidates', index, len(items))
        candidates = []
        for right in items[index + 1:]:
            if tuple(sorted((left.id, right.id))) in known or left.id in grouped_ids or right.id in grouped_ids:
                continue
            metrics = _hybrid_metrics(left, right, vectors)
            if _is_semantic_candidate(metrics): candidates.append((metrics['base'], right))
        for _, right in sorted(candidates, key=lambda x:x[0], reverse=True)[:20]:
            fuzzy_pairs.append((left,right)); known.add(tuple(sorted((left.id,right.id))))
    prior = list(session.scalars(select(BriefItem).join(Issue).where(
        Issue.id != issue_id, Issue.status == 'published', BriefItem.is_active.is_(True),
        BriefItem.manual_deleted.is_(False), BriefItem.category != '待分类'))) if mode == 'all' else []
    vectors.update(embedding_map(session, [item.id for item in prior]))
    manual = {g.fingerprint for g in session.scalars(select(DedupGroup).where(
        DedupGroup.issue_id == issue_id, DedupGroup.decision_method == 'manual'))}
    decisions = []
    result = DedupResult()
    for group in exact_groups:
        if _fingerprint(group) in manual: continue
        master = choose_master(group)
        common = set.intersection(*(exact_keys(x) for x in group))
        decisions.append((group, dict(status='confirmed',method='identifier',confidence=1.0,
            reason='规范化唯一标识符相同',evidence=sorted(common),master=master)))
        result.deduplicated_count += len(group)-1
    candidates = []
    for a,b in fuzzy_pairs:
        if a.id in grouped_ids or b.id in grouped_ids or _fingerprint((a,b)) in manual: continue
        candidates.append((a,b,False,_hybrid_metrics(a,b,vectors)))
    prior_keys = {x.id:exact_keys(x) for x in prior}
    current_keys = {x.id:exact_keys(x) for x in items}
    title_cache = {x.id: (normalized_text(x.title), _char_ngrams(x.title)) for x in [*items, *prior]}
    def possible(left, right):
        lv, rv = vectors.get(left.id), vectors.get(right.id)
        title_vec = float(np.dot(lv[0], rv[0])) if lv and rv else 0.0
        body_vec = float(np.dot(lv[1], rv[1])) if lv and rv else 0.0
        if title_vec >= .84 or body_vec >= .88:
            return True
        lt, la = title_cache[left.id]; rt, ra = title_cache[right.id]
        union = len(la | ra)
        ngram = len(la & ra) / union if union else 0.0
        lexical_upper = .5 * SequenceMatcher(None, lt, rt).quick_ratio() + .5 * ngram
        base_upper = (.5 * title_vec + .3 * body_vec + .1 + .1 * lexical_upper
                      if lv and rv else .65 * lexical_upper + .35)
        return lexical_upper >= .86 or base_upper >= .78
    cross_seen = set(manual)
    for index,left in enumerate(items if mode == 'all' else []):
        check_deadline()
        if progress and index % 5 == 0: progress('dedup_cross_candidates',index,len(items))
        ranked=[]
        for n,right in enumerate(prior):
            if n % 100 == 0: check_deadline()
            common=current_keys[left.id] & prior_keys[right.id]
            if common:
                related=[x for x in [*items,*prior] if exact_keys(x) & common]
                fingerprint=_fingerprint(related)
                if fingerprint not in cross_seen:
                    decisions.append((related,dict(status='pending',method='cross_issue',confidence=1.0,
                        reason='规范化唯一标识符相同',evidence=sorted(common),model_version='identifier')))
                    cross_seen.add(fingerprint);result.pending_count+=1
                continue
            if not possible(left,right): continue
            metrics=_hybrid_metrics(left,right,vectors)
            if _is_semantic_candidate(metrics): ranked.append((metrics['base'],right,metrics))
        for _,right,metrics in sorted(ranked,key=lambda x:x[0],reverse=True)[:20]:
            fingerprint=_fingerprint((left,right))
            if fingerprint not in cross_seen:
                candidates.append((left,right,True,metrics));cross_seen.add(fingerprint)
    result.candidate_count=len(decisions)+len(candidates)
    if dry_run:
        result.pending_count+=len(candidates)
        return result
    candidates.sort(key=lambda x:x[3]['base'],reverse=True)
    snapshots={}
    for a,b,_,_ in candidates:
        for item in (a,b):
            snapshots[item.id]={'record_id':item.id,'category':item.category,'title':item.title,
                'content':(item.content or '')[:1800],'paper_title':item.paper_english_title,
                'patent_number':item.patent_number,'source_identifier':arxiv_id(item) or doi(item)}
    configs=llm_configs() if call_qwen else []
    def cache_key(a,b,cfg):
        material={'rule':RULE_VERSION,'model':cfg.model,'endpoint':cfg.base_url,
                  'categories':categories,'records':[snapshots[x] for x in sorted((a.id,b.id))]}
        return hashlib.sha256(json.dumps(material,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    keys={}
    for a,b,_,_ in candidates:
        for c in configs: keys[(a.id,b.id,c.slot)]=cache_key(a,b,c)
    cached={}
    values=list(set(keys.values()))
    for start in range(0,len(values),500):
        cached.update({row.cache_key:row.decision for row in session.scalars(select(DedupDecisionCache).where(
            DedupDecisionCache.cache_key.in_(values[start:start+500])))})
    results={};requests=[]
    for a,b,_,_ in candidates:
        pair_id=f'{a.id}:{b.id}'
        hit=next((cached[keys[(a.id,b.id,c.slot)]] for c in configs if keys[(a.id,b.id,c.slot)] in cached),None)
        if hit is not None: results[pair_id]=hit
        elif call_qwen: requests.append({'pair_id':pair_id,'left':a.id,'right':b.id})
    check_deadline()
    error=''
    if requests and configs:
        def report(done,total):
            if progress: progress('dedup_batch',len(results)+done,len(candidates))
        reviewed,error=asyncio.run(review_batches(snapshots,requests,configs,deadline,report))
        results.update(reviewed)
        for pair in requests:
            value=reviewed.get(pair['pair_id'])
            if value is None: continue
            chosen=next((c for c in configs if c.slot==value.get('_slot')),None)
            if chosen:
                key=keys[(pair['left'],pair['right'],chosen.slot)]
                if key not in cached:
                    session.add(DedupDecisionCache(cache_key=key,decision=value));cached[key]=value
    elif requests:
        error='模型未配置'
    for a,b,cross,metrics in candidates:
        row=results.get(f'{a.id}:{b.id}')
        if not call_qwen: continue
        if row is None:
            decisions.append(([a,b],dict(status='pending',method='manual_required',confidence=metrics['base'],
                reason='模型未完成复核，请人工判断',evidence=['unreviewed'],final_category=a.category)))
            result.pending_count+=1
            continue
        score=0.60*metrics['base']+0.40*row['confidence']-(_age_penalty(a,b) if cross else 0)
        if row['relation']=='same_event' and score>0.85:
            preferred = a if row.get('preferred_record_id') == a.id else b if row.get('preferred_record_id') == b.id else a
            category = row.get('preferred_category') if row.get('preferred_category') in categories else preferred.category
            decisions.append(([a,b],dict(status='pending',method='cross_issue' if cross else 'qwen',
                confidence=round(score,4),reason=str(row.get('reason') or '')[:2000],
                evidence=row.get('evidence_codes') if isinstance(row.get('evidence_codes'),list) else [],
                final_category=category,model_version=str(row.get('_model') or '')[:128])))
            result.pending_count+=1
    result.qwen_error=error
    if progress: progress('dedup_saving',0,len(decisions))
    for group,kwargs in decisions:
        if kwargs['status'] != 'pending': _save_group(session,issue_id,group,**kwargs)
    pending=[(group,kwargs) for group,kwargs in decisions if kwargs['status']=='pending']
    result.pending_count = _save_pending_groups(session,issue_id,pending)
    session.flush()
    return result


def _token_overlap(left: str, right: str) -> float:
    def tokens(value: str) -> set[str]:
        compact = normalized_text(value)
        return set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,4}", compact))
    a, b = tokens(left), tokens(right)
    return len(a & b) / len(a | b) if a and b else 0.0


def _char_ngrams(value: str, width: int = 3) -> set[str]:
    compact = normalized_text(value)
    if len(compact) <= width:
        return {compact} if compact else set()
    return {compact[index:index + width] for index in range(len(compact) - width + 1)}


def _lexical_similarity(left: str, right: str) -> float:
    a, b = _char_ngrams(left), _char_ngrams(right)
    ngram = len(a & b) / len(a | b) if a and b else 0.0
    sequence = SequenceMatcher(None, normalized_text(left), normalized_text(right)).ratio()
    return 0.5 * sequence + 0.5 * ngram


def _hybrid_metrics(left: BriefItem, right: BriefItem,
                    vectors: dict[int, tuple[np.ndarray, np.ndarray]]) -> dict[str, float]:
    left_vectors, right_vectors = vectors.get(left.id), vectors.get(right.id)
    title_vector = float(np.dot(left_vectors[0], right_vectors[0])) if left_vectors and right_vectors else 0.0
    content_vector = float(np.dot(left_vectors[1], right_vectors[1])) if left_vectors and right_vectors else 0.0
    lexical = _lexical_similarity(left.title, right.title)
    entities = _token_overlap(f"{left.title} {left.content}", f"{right.title} {right.content}")
    if left_vectors and right_vectors:
        base = 0.50 * title_vector + 0.30 * content_vector + 0.10 * entities + 0.10 * lexical
    else:
        # Graceful degradation while a backfill is incomplete. This never
        # pretends lexical scores are embeddings and keeps the old detector useful.
        base = 0.65 * lexical + 0.35 * entities
    return {
        "title_vector": title_vector, "content_vector": content_vector,
        "entities": entities, "lexical": lexical, "base": max(0.0, min(1.0, base)),
    }


def _is_semantic_candidate(metrics: dict[str, float]) -> bool:
    return (
        metrics["base"] >= 0.78
        or metrics["title_vector"] >= 0.84
        or metrics["content_vector"] >= 0.88
        or metrics["lexical"] >= 0.86
    )


def _age_penalty(left: BriefItem, right: BriefItem) -> float:
    days = abs((left.submitted_at.date() - right.submitted_at.date()).days)
    return min(0.05, days / 36500.0)


def _cross_issue_candidates(session: Session, issue: Issue | None, current: list[BriefItem],
                            result: DedupResult, *, call_qwen: bool,
                            progress: Callable[[str, int, int], None] | None = None,
                            decisions: list[tuple[list[BriefItem], dict]] | None = None) -> None:
    if not issue or not current:
        return
    embed_cfg = embedding_config()
    if decisions is None:
        raise ValueError('去重结果需要暂存后统一保存')
    prior = list(session.scalars(select(BriefItem).join(Issue).where(
        Issue.id != issue.id, Issue.status == "published", BriefItem.is_active.is_(True),
        BriefItem.manual_deleted.is_(False), BriefItem.category != "待分类"
    )))
    vectors = embedding_map(session, [item.id for item in [*current, *prior]])
    existing = {group.fingerprint for group in session.scalars(select(DedupGroup).where(DedupGroup.issue_id == issue.id))}
    if progress:
        progress('dedup_cross', 0, len(current))
    for index, left in enumerate(current):
        if progress:
            progress('dedup_cross', index, len(current))
        semantic_candidates: list[tuple[float, BriefItem, dict[str, float]]] = []
        exact_candidates: list[tuple[BriefItem, set[str]]] = []
        for right in prior:
            common = exact_keys(left) & exact_keys(right)
            if common:
                exact_candidates.append((right, common))
                continue
            metrics = _hybrid_metrics(left, right, vectors)
            if not _is_semantic_candidate(metrics):
                continue
            semantic_candidates.append((metrics["base"], right, metrics))

        for right, common in exact_candidates:
            related = [item for item in [*current, *prior] if exact_keys(item) & common]
            fingerprint = _fingerprint(related)
            if fingerprint not in existing:
                decisions.append((related, dict(status="pending", method="cross_issue",
                            confidence=1.0, reason="规范化唯一标识符相同",
                            evidence=sorted(common), model_version="identifier")))
                existing.add(fingerprint)
                result.candidate_count += 1
                result.pending_count += 1

        for base, right, metrics in sorted(semantic_candidates, key=lambda row: row[0], reverse=True)[:20]:
            try:
                if not call_qwen:
                    continue
                decision = qwen_decide(left, right, tuple(dict.fromkeys((left.category, right.category))))
                reason, evidence = decision.reason, decision.evidence_codes
                final_score = 0.60 * base + 0.40 * decision.confidence - _age_penalty(left, right)
                model_version = "local-qwen"
            except Exception as exc:
                raise RuntimeError(f"跨期重复候选模型复核失败：{type(exc).__name__}") from exc
            if not decision.is_same_event or final_score <= 0.85:
                continue
            fingerprint = _fingerprint((left, right))
            if fingerprint in existing:
                continue
            decisions.append(([left, right], dict(status="pending", method="cross_issue",
                        confidence=round(final_score, 4), reason=reason, evidence=evidence,
                        model_version=model_version + "+" + embed_cfg.model)))
            existing.add(fingerprint)
            result.candidate_count += 1
            result.pending_count += 1


def apply_group_decision(session: Session, group: DedupGroup, master_item_id: int | None,
                         final_category: str, kept_item_ids: list[int] | None = None) -> None:
    members = list(session.scalars(select(DedupMember).options(selectinload(DedupMember.item)).where(
        DedupMember.group_id == group.id)))
    requested = list(dict.fromkeys(kept_item_ids if kept_item_ids is not None else ([master_item_id] if master_item_id else [])))
    current_ids = {member.item_id for member in members if member.item.issue_id == group.issue_id}
    if not requested or not set(requested).issubset(current_ids):
        raise ValueError("至少保留一条本期记录，且不能修改往期记录")
    master = next((member.item for member in members if member.item_id == (master_item_id or requested[0])), None)
    issue = session.get(Issue, group.issue_id)
    target_categories = tuple(filter(None, (
        category_name_for_key(session, issue, "technology"),
        category_name_for_key(session, issue, "research"),
    ))) if issue else TARGET_CATEGORIES
    allowed = {entry["name"] for entry in (issue.category_config or [])} if issue else set(target_categories)
    final_category = final_category or master.category if master else final_category
    if not master or final_category not in allowed:
        raise ValueError("无效的主记录或栏目")
    keys = category_key_map(session, issue)
    for member in members:
        item = member.item
        if item.issue_id != group.issue_id:
            member.role = "historical"
            continue
        keep = item.id in requested
        item.is_active, item.dedup_excluded = keep, not keep
        member.role = "kept" if keep else "excluded"
        if keep:
            item.category, item.category_key = final_category, keys.get(final_category, item.category_key)
    excluded = [member.item for member in members if member.item.issue_id == group.issue_id and member.item.id not in requested]
    _merge_attachments(session, excluded, master)
    group.status, group.decision_method, group.reason = "confirmed", "manual", "管理员确认保留范围"
    group.master_item_id, group.kept_item_ids, group.final_category = master.id, requested, final_category
    session.flush()


def restore_group(session: Session, group: DedupGroup) -> None:
    members = list(session.scalars(select(DedupMember).options(selectinload(DedupMember.item)).where(
        DedupMember.group_id == group.id)))
    for member in members:
        if member.item.issue_id == group.issue_id:
            member.item.is_active = True
            member.item.dedup_excluded = False
            member.item.category = member.original_category
        member.role = "restored"
    group.status, group.master_item_id, group.decision_method = "restored", None, "manual"
    group.kept_item_ids = [member.item_id for member in members if member.item.issue_id == group.issue_id]
    group.reason = "管理员恢复全部记录"
    session.flush()

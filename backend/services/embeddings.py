from __future__ import annotations

import hashlib
import math
import time
from datetime import datetime
from typing import Iterable, Sequence

import httpx
import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal, engine
from ..models import BriefItem, BriefItemEmbedding, EmbeddingRun, Issue
from .model_config import RuntimeModelConfig, embedding_config, embedding_endpoint
from .model_config import valid_model_endpoint


TASK_INSTRUCTION = "任务：识别两条 AI4Science 快报是否描述同一事件。"


class EmbeddingUnavailable(RuntimeError):
    pass


def _config() -> RuntimeModelConfig:
    # Preserve dependency injection used by unit tests and command-line tools.
    if settings.database_url in {"sqlite:///:memory:", "sqlite+pysqlite:///:memory:"}:
        return RuntimeModelConfig("embedding", settings.embedding_base_url, settings.embedding_api_key,
                                  settings.embedding_model, True)
    return embedding_config()


def _endpoint() -> str:
    cfg = _config()
    base = cfg.base_url.rstrip("/")
    if not cfg.enabled or not base or not cfg.model or not cfg.api_key:
        raise EmbeddingUnavailable("Embedding 服务尚未配置")
    if not valid_model_endpoint(base):
        raise EmbeddingUnavailable("Embedding Base URL 必须是合法的 HTTP 或 HTTPS 地址")
    return embedding_endpoint(base)


def embedding_inputs(item: BriefItem) -> tuple[str, str]:
    title = (item.title or "").strip()
    content = (item.content or "").strip()[:6000]
    title_input = f"{TASK_INSTRUCTION}\n标题：{title}"
    content_input = f"{TASK_INSTRUCTION}\n标题：{title}\n正文：{content}"
    return title_input, content_input


def _hash(text: str) -> str:
    cfg = _config()
    material = "\n".join((
        settings.embedding_prompt_version,
        cfg.model,
        str(settings.embedding_dimension),
        text,
    ))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def expected_hashes(item: BriefItem) -> tuple[str, str]:
    title, content = embedding_inputs(item)
    return _hash(title), _hash(content)


def encode_vector(values: Sequence[float]) -> bytes:
    vector = np.asarray(values, dtype=np.float32)
    dimension = settings.embedding_dimension
    if vector.ndim != 1 or vector.size < dimension:
        raise ValueError(f"Embedding 维度不足：期望至少 {dimension}，实际 {vector.size}")
    vector = vector[:dimension]
    norm = float(np.linalg.norm(vector))
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Embedding 向量范数无效")
    return (vector / norm).astype("<f4", copy=False).tobytes()


def decode_vector(value: bytes | None, dimension: int | None = None) -> np.ndarray | None:
    if not value:
        return None
    expected = dimension or settings.embedding_dimension
    vector = np.frombuffer(value, dtype="<f4")
    if vector.size != expected:
        return None
    return vector


def request_embeddings(texts: Sequence[str], *, attempts: int = 3) -> tuple[list[bytes], str]:
    if not texts:
        return [], ""
    if len(texts) > settings.embedding_batch_size * 2:
        raise ValueError("单次 Embedding 请求文本数超过配置上限")
    endpoint = _endpoint()
    cfg = _config()
    headers = {"Authorization": f"Bearer {cfg.api_key}"}
    payload = {
        "model": cfg.model,
        "input": list(texts),
        "encoding_format": "float",
        # CSTCloud may ignore this. The returned vector is always validated,
        # truncated to the configured MRL prefix and normalized locally.
        "dimensions": settings.embedding_dimension,
    }
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = httpx.post(endpoint, headers=headers, json=payload,
                                  timeout=settings.qwen_timeout_seconds)
            response.raise_for_status()
            body = response.json()
            rows = sorted(body["data"], key=lambda row: int(row["index"]))
            if len(rows) != len(texts) or [int(row["index"]) for row in rows] != list(range(len(texts))):
                raise ValueError("Embedding 批量响应索引不完整")
            return [encode_vector(row["embedding"]) for row in rows], str(body.get("model") or "")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 4))
    raise EmbeddingUnavailable(f"Embedding 请求连续失败：{type(last_error).__name__}") from last_error


def embedding_is_current(row: BriefItemEmbedding | None, item: BriefItem) -> bool:
    if not row or row.status != "ready":
        return False
    title_hash, content_hash = expected_hashes(item)
    cfg = _config()
    return (
        row.requested_model == cfg.model
        and row.dimension == settings.embedding_dimension
        and row.prompt_version == settings.embedding_prompt_version
        and row.title_hash == title_hash
        and row.content_hash == content_hash
        and decode_vector(row.title_vector, row.dimension) is not None
        and decode_vector(row.content_vector, row.dimension) is not None
    )


def invalidate_embedding(session: Session, item_id: int) -> None:
    row = session.scalar(select(BriefItemEmbedding).where(BriefItemEmbedding.item_id == item_id))
    if row:
        row.status = "pending"
        row.error = "内容已变更，等待重新生成"


def ensure_embeddings(session: Session, items: Iterable[BriefItem], *, force: bool = False) -> dict[str, int]:
    unique = {item.id: item for item in items if item.id is not None}
    if not unique:
        return {"completed": 0, "failed": 0, "skipped": 0}
    cfg = _config()
    if not (cfg.enabled and cfg.base_url and cfg.api_key and cfg.model):
        return {"completed": 0, "failed": 0, "skipped": len(unique)}
    existing = {
        row.item_id: row for row in session.scalars(
            select(BriefItemEmbedding).where(BriefItemEmbedding.item_id.in_(unique))
        )
    }
    pending: list[tuple[BriefItem, BriefItemEmbedding]] = []
    skipped = 0
    for item in unique.values():
        row = existing.get(item.id)
        if row and not force and embedding_is_current(row, item):
            skipped += 1
            continue
        title_hash, content_hash = expected_hashes(item)
        if row is None:
            row = BriefItemEmbedding(
                item_id=item.id,
                requested_model=cfg.model,
                dimension=settings.embedding_dimension,
                prompt_version=settings.embedding_prompt_version,
                title_hash=title_hash,
                content_hash=content_hash,
            )
            session.add(row)
        row.requested_model = cfg.model
        row.dimension = settings.embedding_dimension
        row.prompt_version = settings.embedding_prompt_version
        row.title_hash, row.content_hash = title_hash, content_hash
        row.status, row.error = "pending", ""
        pending.append((item, row))
    session.flush()

    completed = failed = 0
    batch_size = max(1, min(settings.embedding_batch_size, 16))
    for offset in range(0, len(pending), batch_size):
        batch = pending[offset:offset + batch_size]
        texts = [text for item, _ in batch for text in embedding_inputs(item)]
        try:
            vectors, response_model = request_embeddings(texts)
            for index, (_, row) in enumerate(batch):
                row.title_vector = vectors[index * 2]
                row.content_vector = vectors[index * 2 + 1]
                row.response_model = response_model
                row.status, row.error = "ready", ""
                row.generated_at = datetime.utcnow()
                completed += 1
        except Exception as exc:
            for _, row in batch:
                row.status = "failed"
                row.error = str(exc)[:2000]
                row.retry_count = (row.retry_count or 0) + 1
                failed += 1
        session.flush()
    return {"completed": completed, "failed": failed, "skipped": skipped}


def embedding_map(session: Session, item_ids: Iterable[int]) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    ids = list(set(item_ids))
    if not ids:
        return {}
    result: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for row in session.scalars(select(BriefItemEmbedding).where(
        BriefItemEmbedding.item_id.in_(ids), BriefItemEmbedding.status == "ready",
        BriefItemEmbedding.dimension == settings.embedding_dimension,
        BriefItemEmbedding.prompt_version == settings.embedding_prompt_version,
    )):
        title, content = decode_vector(row.title_vector, row.dimension), decode_vector(row.content_vector, row.dimension)
        if title is not None and content is not None:
            result[row.item_id] = (title, content)
    return result


def _target_query(issue_max: int):
    return select(BriefItem).join(Issue).where(
        Issue.status == "published",
        Issue.number <= issue_max,
        BriefItem.is_active.is_(True),
        BriefItem.manual_deleted.is_(False),
    ).order_by(BriefItem.id)


def backfill_embeddings(run_id: int, *, force: bool = False, failed_only: bool = False) -> None:
    """Run one backfill globally; MySQL named lock also covers multiple workers."""
    if settings.database_url.startswith("mysql"):
        with engine.connect() as connection:
            acquired = connection.scalar(text("SELECT GET_LOCK('ai4s_embedding_backfill', 0)"))
            if acquired != 1:
                return
            try:
                _run_backfill_embeddings(run_id, force=force, failed_only=failed_only)
            finally:
                connection.execute(text("SELECT RELEASE_LOCK('ai4s_embedding_backfill')"))
        return
    _run_backfill_embeddings(run_id, force=force, failed_only=failed_only)


def _run_backfill_embeddings(run_id: int, *, force: bool = False, failed_only: bool = False) -> None:
    with SessionLocal() as session:
        run = session.get(EmbeddingRun, run_id)
        if not run:
            return
        run.status, run.started_at, run.error = "running", datetime.utcnow(), ""
        items = list(session.scalars(_target_query(run.issue_max)))
        run.total_count = len(items)
        session.commit()
        try:
            size = max(1, min(settings.embedding_batch_size, 16))
            for offset in range(0, len(items), size):
                batch = items[offset:offset + size]
                if failed_only:
                    failed_ids = set(session.scalars(select(BriefItemEmbedding.item_id).where(
                        BriefItemEmbedding.item_id.in_([item.id for item in batch]),
                        BriefItemEmbedding.status == "failed",
                    )))
                    batch = [item for item in batch if item.id in failed_ids]
                if batch:
                    ensure_embeddings(session, batch, force=force or failed_only)
                status = embedding_status(session, issue_max=run.issue_max, include_run=False)
                run.completed_count = status["completed"]
                run.failed_count = status["failed"]
                session.commit()
            run.status = "completed" if run.failed_count == 0 else "completed_with_errors"
            run.error = ""
            run.finished_at = datetime.utcnow()
            session.commit()
        except Exception as exc:
            session.rollback()
            run = session.get(EmbeddingRun, run_id)
            run.status, run.error, run.finished_at = "failed", str(exc)[:2000], datetime.utcnow()
            session.commit()


def embedding_status(session: Session, *, issue_max: int = 24, include_run: bool = True) -> dict:
    cfg = _config()
    items = list(session.scalars(_target_query(issue_max)))
    rows = {row.item_id: row for row in session.scalars(select(BriefItemEmbedding).where(
        BriefItemEmbedding.item_id.in_([item.id for item in items]) if items else False
    ))}
    completed = failed = stale = 0
    for item in items:
        row = rows.get(item.id)
        if embedding_is_current(row, item):
            completed += 1
        elif row and row.status == "failed":
            failed += 1
        else:
            stale += 1
    result = {
        "total": len(items), "completed": completed, "failed": failed, "pending": stale,
        "coverage": round(completed / len(items), 4) if items else 1.0,
        "model": cfg.model, "dimension": settings.embedding_dimension,
        "prompt_version": settings.embedding_prompt_version,
        "configured": bool(cfg.enabled and cfg.base_url and cfg.api_key and cfg.model),
    }
    if include_run:
        run = session.scalar(select(EmbeddingRun).order_by(EmbeddingRun.id.desc()).limit(1))
        result["latest_run"] = None if not run else {
            "id": run.id, "status": run.status, "total": run.total_count,
            "completed": run.completed_count, "failed": run.failed_count,
            "error": run.error, "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        }
    return result

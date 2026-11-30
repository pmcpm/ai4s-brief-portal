from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, JSON, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Issue(Base):
    __tablename__ = "issues"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    source_start: Mapped[date] = mapped_column(Date)
    source_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    overview: Mapped[str] = mapped_column(Text, default="")
    overview_source: Mapped[str] = mapped_column(String(20), default="")
    overview_generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    overview_generation_error: Mapped[str] = mapped_column(Text, default="")
    overview_supporting_items: Mapped[dict] = mapped_column(JSON, default=dict)
    overview_candidate: Mapped[str] = mapped_column(Text, default="")
    overview_candidate_supporting_items: Mapped[dict] = mapped_column(JSON, default=dict)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    pdf_path: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    pdf_version: Mapped[int] = mapped_column(Integer, default=0)
    pdf_error: Mapped[str] = mapped_column(Text, default="")
    category_order: Mapped[list] = mapped_column(JSON, default=list)
    category_config: Mapped[list] = mapped_column(JSON, default=list)
    source_kind: Mapped[str] = mapped_column(String(20), default="feishu", index=True)
    source_document_path: Mapped[str] = mapped_column(String(1000), default="")
    source_document_name: Mapped[str] = mapped_column(String(1000), default="")
    display_date_text: Mapped[str] = mapped_column(String(255), default="")
    publisher_names: Mapped[list] = mapped_column(JSON, default=list)
    editorial_contacts: Mapped[list] = mapped_column(JSON, default=list)
    product_intro: Mapped[str] = mapped_column(Text, default="")
    product_statement: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    items: Mapped[list["BriefItem"]] = relationship(back_populates="issue", cascade="all, delete-orphan")
    highlights: Mapped[list["IssueHighlight"]] = relationship(back_populates="issue", cascade="all, delete-orphan")


class BriefItem(Base):
    __tablename__ = "brief_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    feishu_record_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    dynamic_id: Mapped[str] = mapped_column(String(64), default="")
    category: Mapped[str] = mapped_column(String(32), index=True)
    category_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    classification_source: Mapped[str] = mapped_column(String(20), default="feishu")
    source_kind: Mapped[str] = mapped_column(String(20), default="feishu", index=True)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str] = mapped_column(String(500), default="")
    source_url: Mapped[str] = mapped_column(String(2000), default="")
    contributor: Mapped[str] = mapped_column(String(255), default="")
    patent_source: Mapped[str] = mapped_column(String(255), default="")
    patent_number: Mapped[str] = mapped_column(String(255), default="")
    paper_language: Mapped[str] = mapped_column(String(64), default="")
    paper_type: Mapped[str] = mapped_column(String(128), default="")
    paper_english_title: Mapped[str] = mapped_column(Text, default="")
    paper_publish_time: Mapped[str] = mapped_column(String(255), default="")
    paper_institution: Mapped[str] = mapped_column(Text, default="")
    paper_venue: Mapped[str] = mapped_column(Text, default="")
    submitted_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    feishu_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    manual_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    manual_overrides: Mapped[list] = mapped_column(JSON, default=list)
    dedup_excluded: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    issue: Mapped[Issue] = relationship(back_populates="items")
    attachments: Mapped[list["Attachment"]] = relationship(back_populates="item", cascade="all, delete-orphan")

    __table_args__ = (Index("ix_brief_issue_category", "issue_id", "category"),)


class CategoryDefinition(Base):
    __tablename__ = "category_definitions"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    position: Mapped[int] = mapped_column(Integer)


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("brief_items.id", ondelete="CASCADE"), index=True)
    file_token: Mapped[str] = mapped_column(String(255))
    filename: Mapped[str] = mapped_column(String(1000))
    mime_type: Mapped[str] = mapped_column(String(255), default="")
    local_path: Mapped[str] = mapped_column(String(1000), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    item: Mapped[BriefItem] = relationship(back_populates="attachments")
    __table_args__ = (UniqueConstraint("item_id", "file_token", name="uq_attachment_item_token"),)


class ImportRun(Base):
    __tablename__ = "import_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_number: Mapped[int] = mapped_column(Integer, index=True)
    source_start: Mapped[date] = mapped_column(Date)
    source_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    progress_stage: Mapped[str] = mapped_column(String(32), default="queued")
    progress_current: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    fetched_count: Mapped[int] = mapped_column(Integer, default=0)
    imported_count: Mapped[int] = mapped_column(Integer, default=0)
    pending_count: Mapped[int] = mapped_column(Integer, default=0)
    deduplicated_count: Mapped[int] = mapped_column(Integer, default=0)
    dedup_pending_count: Mapped[int] = mapped_column(Integer, default=0)
    dedup_error: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class IssueHighlight(Base):
    __tablename__ = "issue_highlights"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("brief_items.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    issue: Mapped[Issue] = relationship(back_populates="highlights")
    item: Mapped[BriefItem] = relationship()
    __table_args__ = (
        UniqueConstraint("issue_id", "item_id", name="uq_highlight_issue_item"),
        UniqueConstraint("issue_id", "position", name="uq_highlight_issue_position"),
    )


class DedupGroup(Base):
    __tablename__ = "dedup_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    master_item_id: Mapped[int | None] = mapped_column(ForeignKey("brief_items.id", ondelete="SET NULL"), nullable=True)
    final_category: Mapped[str] = mapped_column(String(32), default="")
    decision_method: Mapped[str] = mapped_column(String(32), default="")
    confidence: Mapped[float] = mapped_column(default=0.0)
    model_version: Mapped[str] = mapped_column(String(128), default="")
    evidence_codes: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(Text, default="")
    kept_item_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    members: Mapped[list["DedupMember"]] = relationship(back_populates="group", cascade="all, delete-orphan")
    master_item: Mapped[BriefItem | None] = relationship(foreign_keys=[master_item_id])
    __table_args__ = (UniqueConstraint("issue_id", "fingerprint", name="uq_dedup_issue_fingerprint"),)


class DedupDecisionCache(Base):
    __tablename__ = "dedup_decision_cache"
    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    decision: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DedupMember(Base):
    __tablename__ = "dedup_members"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("dedup_groups.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("brief_items.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20), default="duplicate")
    original_category: Mapped[str] = mapped_column(String(32), default="")
    group: Mapped[DedupGroup] = relationship(back_populates="members")
    item: Mapped[BriefItem] = relationship()
    __table_args__ = (UniqueConstraint("group_id", "item_id", name="uq_dedup_group_item"),)


class WechatImportBatch(Base):
    __tablename__ = "wechat_import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(1000), default="")
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, default=0)
    keep_count: Mapped[int] = mapped_column(Integer, default=0)
    reject_count: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    issue: Mapped[Issue] = relationship()
    candidates: Mapped[list["WechatImportCandidate"]] = relationship(back_populates="batch", cascade="all, delete-orphan")


class WechatImportCandidate(Base):
    __tablename__ = "wechat_import_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("wechat_import_batches.id", ondelete="CASCADE"), index=True)
    mp_name: Mapped[str] = mapped_column(String(255), default="")
    source_url: Mapped[str] = mapped_column(String(2000))
    canonical_url: Mapped[str] = mapped_column(String(700), index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    article_title: Mapped[str] = mapped_column(Text, default="")
    article_date: Mapped[str] = mapped_column(String(32), default="")
    raw_content: Mapped[str] = mapped_column(Text, default="")
    clean_content: Mapped[str] = mapped_column(Text, default="")
    generated_title: Mapped[str] = mapped_column(Text, default="")
    generated_content: Mapped[str] = mapped_column(Text, default="")
    decision: Mapped[str] = mapped_column(String(16), default="")
    ai4s_relevance: Mapped[float] = mapped_column(default=0.0)
    foundation_model_only: Mapped[bool] = mapped_column(Boolean, default=False)
    judge_reason: Mapped[str] = mapped_column(Text, default="")
    judge_evidence: Mapped[list] = mapped_column(JSON, default=list)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    feishu_record_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    brief_item_id: Mapped[int | None] = mapped_column(ForeignKey("brief_items.id", ondelete="SET NULL"), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    batch: Mapped[WechatImportBatch] = relationship(back_populates="candidates")
    brief_item: Mapped[BriefItem | None] = relationship()
    __table_args__ = (UniqueConstraint("batch_id", "canonical_url", name="uq_wechat_batch_url"),)


class BriefItemEmbedding(Base):
    __tablename__ = "brief_item_embeddings"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("brief_items.id", ondelete="CASCADE"), unique=True, index=True)
    requested_model: Mapped[str] = mapped_column(String(128))
    response_model: Mapped[str] = mapped_column(String(128), default="")
    dimension: Mapped[int] = mapped_column(Integer)
    prompt_version: Mapped[str] = mapped_column(String(64))
    title_hash: Mapped[str] = mapped_column(String(64), index=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    title_vector: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    content_vector: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    error: Mapped[str] = mapped_column(Text, default="")
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    item: Mapped[BriefItem] = relationship()


class EmbeddingRun(Base):
    __tablename__ = "embedding_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    issue_max: Mapped[int] = mapped_column(Integer, default=24)
    requested_model: Mapped[str] = mapped_column(String(128))
    dimension: Mapped[int] = mapped_column(Integer)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    completed_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AIModelConfig(Base):
    """Administrator-managed AI endpoints. API keys are never serialized."""
    __tablename__ = "ai_model_configs"
    slot: Mapped[str] = mapped_column(String(32), primary_key=True)
    base_url: Mapped[str] = mapped_column(String(1000), default="")
    api_key: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(255), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

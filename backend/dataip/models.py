from __future__ import annotations

from datetime import datetime
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base


class RegistrySource(Base):
    __tablename__ = 'dataip_sources'
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    parent: Mapped[str] = mapped_column(String(64), default='')
    source_url: Mapped[str] = mapped_column(String(2000), default='')
    adapter: Mapped[str] = mapped_column(String(64), default='')
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RegistryRecord(Base):
    __tablename__ = 'dataip_records'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey('dataip_sources.id'), index=True)
    identity_hash: Mapped[str] = mapped_column(String(64), unique=True)
    source_key: Mapped[str] = mapped_column(String(255))
    registration_number: Mapped[str] = mapped_column(String(255), default='')
    certificate_number: Mapped[str] = mapped_column(String(255), default='')
    title: Mapped[str] = mapped_column(Text, default='')
    holder: Mapped[str] = mapped_column(Text, default='')
    registered_on: Mapped[object | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(128), default='')
    industry: Mapped[str] = mapped_column(String(255), default='')
    source_url: Mapped[str] = mapped_column(String(2000), default='')
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    mapping_version: Mapped[str] = mapped_column(String(32), default='v1')
    content_hash: Mapped[str] = mapped_column(String(64), default='')
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    __table_args__ = (
        Index('ix_dataip_source_date', 'source_id', 'registered_on'),
        Index('ix_dataip_status','status'),
        Index('ix_dataip_industry','industry',mysql_length=120),
        Index('ix_dataip_registration','registration_number',mysql_length=120),
    )


class RegistryDetail(Base):
    __tablename__ = 'dataip_details'
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey('dataip_records.id', ondelete='CASCADE'), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    ordinal: Mapped[int] = mapped_column(Integer)
    fields: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint('record_id', 'kind', 'ordinal', name='uq_dataip_detail'),)


class RegistryRun(Base):
    __tablename__ = 'dataip_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey('dataip_sources.id'), index=True)
    operation: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(32), default='queued', index=True)
    records_seen: Mapped[int] = mapped_column(Integer, default=0)
    inserted: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    unavailable: Mapped[int] = mapped_column(Integer, default=0)
    phase: Mapped[str] = mapped_column(String(32), default='queued')
    list_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    checkpoint: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default='')
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RegistrySourceDetail(Base):
    __tablename__ = 'dataip_source_details'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey('dataip_sources.id'), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    ordinal: Mapped[int] = mapped_column(Integer)
    fields: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint('source_id','kind','ordinal',name='uq_dataip_source_detail'),)

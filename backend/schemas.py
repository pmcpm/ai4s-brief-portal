from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator



class LoginIn(BaseModel):
    username: str
    password: str


class ModelConfigIn(BaseModel):
    base_url: str = Field(default="", max_length=1000)
    api_key: str | None = Field(default=None, max_length=4000)
    model: str = Field(default="", max_length=255)
    enabled: bool = True

    @field_validator("base_url", "model")
    @classmethod
    def clean_model_field(cls, value: str) -> str:
        return value.strip()


class ImportIssueIn(BaseModel):
    issue_number: int = Field(gt=0)
    period_start: date
    period_end: date
    source_start: date
    source_end: date
    dedup_mode: Literal['current', 'all'] = 'current'


class IssueEditIn(BaseModel):
    overview: str | None = None


class CategoryEditIn(BaseModel):
    category: str


class CategoryConfigEntryIn(BaseModel):
    key: str | None = None
    name: str = Field(min_length=1, max_length=32)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or value == "待分类":
            raise ValueError("无效栏目名称")
        return value


class CategoryConfigIn(BaseModel):
    categories: list[CategoryConfigEntryIn] = Field(min_length=1, max_length=30)


class HighlightsIn(BaseModel):
    item_ids: list[int] = Field(max_length=10)


class WordOverviewApplyIn(BaseModel):
    overview: str = Field(min_length=1)
    item_ids: list[int] = Field(min_length=1, max_length=10)
    previous_overview: str
    previous_item_ids: list[int]


class WordImportApplyIn(WordOverviewApplyIn):
    document_sha256: str = Field(min_length=64, max_length=64)
    new_indexes: list[int] = Field(default_factory=list, max_length=500)


class DedupDecisionIn(BaseModel):
    master_item_id: int | None = None
    kept_item_ids: list[int] | None = None
    final_category: str = ""


class WechatCandidateEditIn(BaseModel):
    generated_title: str | None = None
    generated_content: str | None = None
    selected: bool | None = None


class WechatWriteIn(BaseModel):
    candidate_ids: list[int] = Field(default_factory=list, max_length=500)


ITEM_EDIT_FIELDS = (
    "category", "dynamic_id", "title", "content", "source_name", "source_url", "contributor",
    "patent_source", "patent_number", "paper_language", "paper_type", "paper_english_title",
    "paper_publish_time", "paper_institution", "paper_venue", "submitted_at",
)


class ItemWriteIn(BaseModel):
    category: str
    dynamic_id: str = ""
    title: str
    content: str
    source_name: str = ""
    source_url: str = ""
    contributor: str = ""
    patent_source: str = ""
    patent_number: str = ""
    paper_language: str = ""
    paper_type: str = ""
    paper_english_title: str = ""
    paper_publish_time: str = ""
    paper_institution: str = ""
    paper_venue: str = ""
    submitted_at: datetime

    @field_validator("title", "content")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("标题和正文不能为空")
        return value

    @field_validator("source_url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        from .services.source_urls import validate_source_urls
        value = value.strip()
        if value and not value.lower().startswith(("http://", "https://")):
            raise ValueError("来源链接必须以 http:// 或 https:// 开头")
        return validate_source_urls(value)


class AttachmentEditIn(BaseModel):
    filename: str = Field(min_length=1, max_length=1000)
    caption: str = ""

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        value = value.strip()
        if not value or value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError("无效文件名")
        return value

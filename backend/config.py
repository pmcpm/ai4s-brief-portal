from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(ROOT / 'data' / 'portal.sqlite3').as_posix()}",
    )
    feishu_app_id: str = os.getenv("FEISHU_APP_ID", "")
    feishu_app_secret: str = os.getenv("FEISHU_APP_SECRET", "")
    feishu_app_token: str = os.getenv("FEISHU_BITABLE_APP_TOKEN", "")
    feishu_table_id: str = os.getenv("FEISHU_BITABLE_TABLE_ID", "")
    feishu_wechat_contributor: str = os.getenv("FEISHU_WECHAT_CONTRIBUTOR", "")
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password_hash: str = os.getenv("ADMIN_PASSWORD_HASH", "")
    session_secret: str = os.getenv("SESSION_SECRET", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_model: str = os.getenv("LLM_MODEL", "")
    qwen_base_url: str = os.getenv("QWEN_BASE_URL", "")
    qwen_api_key: str = os.getenv("QWEN_API_KEY", "")
    qwen_model: str = os.getenv("QWEN_MODEL", "")
    qwen_timeout_seconds: float = float(os.getenv("QWEN_TIMEOUT_SECONDS", "90"))
    qwen_dedup_threshold: float = float(os.getenv("QWEN_DEDUP_THRESHOLD", "0.90"))
    dedup_embedding_threshold: int = int(os.getenv("DEDUP_EMBEDDING_THRESHOLD", "500"))
    embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", "")
    embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "")
    embedding_dimension: int = int(os.getenv("EMBEDDING_DIMENSION", "512"))
    embedding_batch_size: int = int(os.getenv("EMBEDDING_BATCH_SIZE", "16"))
    embedding_prompt_version: str = os.getenv("EMBEDDING_PROMPT_VERSION", "event-v1")
    wechat_timeout_seconds: float = float(os.getenv("WECHAT_TIMEOUT_SECONDS", "35"))
    wechat_fetch_attempts: int = int(os.getenv("WECHAT_FETCH_ATTEMPTS", "3"))
    word_publishers: tuple[str, ...] = tuple(
        name.strip() for name in os.getenv("WORD_PUBLISHERS", "").split("|") if name.strip()
    )
    xelatex_path: str = os.getenv("XELATEX_PATH", "xelatex")
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8020")
    mcp_public_endpoint_url: str = os.getenv(
        "MCP_PUBLIC_ENDPOINT_URL",
        os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8020").rstrip("/") + "/mcp",
    )
    data_dir: Path = Path(os.getenv("DATA_DIR", str(ROOT / "data"))).resolve()

    @property
    def attachments_dir(self) -> Path:
        return self.data_dir / "attachments"

    @property
    def pdf_dir(self) -> Path:
        return self.data_dir / "pdf"

    @property
    def pdf_work_dir(self) -> Path:
        return self.data_dir / "pdf-work"

    @property
    def documents_dir(self) -> Path:
        return self.data_dir / "documents"

    def ensure_dirs(self) -> None:
        for path in (self.attachments_dir, self.pdf_dir, self.pdf_work_dir, self.documents_dir):
            path.mkdir(parents=True, exist_ok=True)


settings = Settings()

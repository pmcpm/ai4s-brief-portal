from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import settings


class Base(DeclarativeBase):
    pass


_engine_options = {"pool_pre_ping": True, "future": True}
if settings.database_url in {"sqlite:///:memory:", "sqlite+pysqlite:///:memory:"}:
    _engine_options.update(
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
engine = create_engine(settings.database_url, **_engine_options)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def init_db() -> None:
    from .mcp import models as _mcp_models  # noqa: F401
    from . import models  # noqa: F401
    Base.metadata.create_all(engine)
    # create_all does not add columns to an existing installation. Keep this
    # small additive migration idempotent so upgrades do not require Alembic.
    if settings.database_url.startswith("mysql"):
        import_run_additions = {
            "deduplicated_count": "INT NOT NULL DEFAULT 0",
            "dedup_pending_count": "INT NOT NULL DEFAULT 0",
            "dedup_error": "TEXT NOT NULL",
            "progress_stage": "VARCHAR(32) NOT NULL DEFAULT 'queued'",
            "progress_current": "INT NOT NULL DEFAULT 0",
            "progress_total": "INT NOT NULL DEFAULT 0",
        }
        with engine.begin() as conn:
            existing = {row[0] for row in conn.execute(text("SHOW COLUMNS FROM import_runs"))}
            for column, ddl in import_run_additions.items():
                if column not in existing:
                    conn.execute(text(f"ALTER TABLE import_runs ADD COLUMN `{column}` {ddl}"))
            issue_additions = {
                "category_order": "JSON NULL",
                "category_config": "JSON NULL",
                "source_kind": "VARCHAR(20) NOT NULL DEFAULT 'feishu'",
                "source_document_path": "VARCHAR(1000) NOT NULL DEFAULT ''",
                "source_document_name": "VARCHAR(1000) NOT NULL DEFAULT ''",
                "display_date_text": "VARCHAR(255) NOT NULL DEFAULT ''",
                "publisher_names": "JSON NULL",
                "editorial_contacts": "JSON NULL",
                "product_intro": "TEXT NOT NULL",
                "product_statement": "TEXT NOT NULL",
                "overview_source": "VARCHAR(20) NOT NULL DEFAULT ''",
                "overview_generated_at": "DATETIME NULL",
                "overview_generation_error": "TEXT NOT NULL",
                "overview_supporting_items": "JSON NULL",
                "overview_candidate": "TEXT NOT NULL",
                "overview_candidate_supporting_items": "JSON NULL",
            }
            existing = {row[0] for row in conn.execute(text("SHOW COLUMNS FROM issues"))}
            for column, ddl in issue_additions.items():
                if column not in existing:
                    conn.execute(text(f"ALTER TABLE issues ADD COLUMN `{column}` {ddl}"))
            item_existing = {row[0] for row in conn.execute(text("SHOW COLUMNS FROM brief_items"))}
            if "source_kind" not in item_existing:
                conn.execute(text("ALTER TABLE brief_items ADD COLUMN `source_kind` VARCHAR(20) NOT NULL DEFAULT 'feishu'"))
            if "manual_deleted" not in item_existing:
                conn.execute(text("ALTER TABLE brief_items ADD COLUMN `manual_deleted` TINYINT(1) NOT NULL DEFAULT 0"))
            if "manual_overrides" not in item_existing:
                conn.execute(text("ALTER TABLE brief_items ADD COLUMN `manual_overrides` JSON NULL"))
            if "dedup_excluded" not in item_existing:
                conn.execute(text("ALTER TABLE brief_items ADD COLUMN `dedup_excluded` TINYINT(1) NOT NULL DEFAULT 0"))
                conn.execute(text("CREATE INDEX ix_brief_items_dedup_excluded ON brief_items (`dedup_excluded`)"))
            if "category_key" not in item_existing:
                conn.execute(text("ALTER TABLE brief_items ADD COLUMN `category_key` VARCHAR(64) NOT NULL DEFAULT ''"))
                conn.execute(text("CREATE INDEX ix_brief_items_category_key ON brief_items (`category_key`)"))
            attachment_existing = {row[0] for row in conn.execute(text("SHOW COLUMNS FROM attachments"))}
            if "caption" not in attachment_existing:
                conn.execute(text("ALTER TABLE attachments ADD COLUMN `caption` TEXT NOT NULL"))
            if "is_deleted" not in attachment_existing:
                conn.execute(text("ALTER TABLE attachments ADD COLUMN `is_deleted` TINYINT(1) NOT NULL DEFAULT 0"))
            dedup_existing = {row[0] for row in conn.execute(text("SHOW COLUMNS FROM dedup_groups"))}
            if "kept_item_ids" not in dedup_existing:
                conn.execute(text("ALTER TABLE dedup_groups ADD COLUMN `kept_item_ids` JSON NULL"))
    from .models import BriefItem, Issue
    from .services.categories import global_category_config, issue_category_config, category_key_map
    with SessionLocal() as session:
        from .services.model_config import seed_model_configs
        seed_model_configs(session)
        global_category_config(session)
        for issue in session.scalars(select(Issue)):
            by_name = category_key_map(session, issue)
            for item in session.scalars(select(BriefItem).where(BriefItem.issue_id == issue.id)):
                if not item.category_key:
                    item.category_key = by_name.get(item.category, "")
        session.commit()


@contextmanager
def session_scope():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

from datetime import date, datetime
from hashlib import sha256

from sqlalchemy import select

from backend.config import ROOT, settings
from backend.dataip.models import RegistryDetail, RegistryRecord, RegistrySource
from backend.db import engine, init_db, session_scope
from backend.models import BriefItem, Issue, IssueHighlight


def main() -> None:
    demo_path = (ROOT / "data" / "portal.sqlite3").resolve()
    if (engine.dialect.name != "sqlite" or not engine.url.database
            or ROOT.joinpath(engine.url.database).resolve() != demo_path):
        raise SystemExit("演示数据只能写入项目默认的本地 SQLite 文件。")

    settings.ensure_dirs()
    init_db()
    with session_scope() as db:
        existing = db.scalar(select(Issue).where(Issue.number == 25))
        if existing:
            if existing.source_kind == "demo":
                print("虚构演示数据已存在。")
                return
            raise SystemExit("第 25 期已存在，请在独立的本地数据库中体验演示。")
        if db.scalar(select(RegistrySource.id).where(RegistrySource.code == "beijing")):
            raise SystemExit("已存在同地区的数据源，请在独立的本地数据库中体验演示。")

        start, end = date(2031, 1, 1), date(2031, 1, 31)
        published = datetime(2031, 2, 1)
        issue = Issue(
            number=25, period_start=start, period_end=end, source_start=start, source_end=end,
            source_kind="demo", status="published", published_at=published,
            overview="本期以两条虚构案例展示科学技术快报的栏目、要目与来源链接。",
            publisher_names=["示例编辑部"], product_statement="本期内容仅用于本地演示。",
        )
        db.add(issue)
        db.flush()
        item = BriefItem(
            issue_id=issue.id, feishu_record_id="demo-spectral-001", source_kind="manual",
            category="研究进展", category_key="research", classification_source="manual",
            title="示例研究组发布光谱分析基准",
            content="虚构研究组提供了一套模拟光谱数据，用于演示模型比较与结果记录。",
            source_name="虚构研究组", source_url="https://example.org/spectral-benchmark",
            submitted_at=published,
        )
        db.add_all([item, BriefItem(
            issue_id=issue.id, feishu_record_id="demo-tool-002", source_kind="manual",
            category="技术动态", category_key="technology", classification_source="manual",
            title="示例工具支持记录实验参数",
            content="虚构工具可以导出实验参数和版本号，方便在团队内部核对记录。",
            source_name="虚构工具团队", source_url="https://example.org/tool-release",
            submitted_at=published,
        )])
        db.flush()
        db.add(IssueHighlight(issue_id=issue.id, item_id=item.id, position=0))

        registry = RegistrySource(code="beijing", name="北京市（虚构演示）", adapter="demo")
        db.add(registry)
        db.flush()
        key = "demo-registry-001"
        record = RegistryRecord(
            source_id=registry.id, source_key=key, identity_hash=sha256(key.encode()).hexdigest(),
            registration_number="DEMO-2031-001", title="虚构气象站观测数据集",
            holder="示例数据团队", registered_on=end, status="演示登记", industry="气象",
            raw={"数据名称": "虚构气象站观测数据集", "登记主体": "示例数据团队"},
        )
        db.add(record)
        db.flush()
        db.add(RegistryDetail(record_id=record.id, kind="demo", ordinal=0, fields={"用途": "界面演示"}))
    print("已写入虚构的快报和数据知识产权登记样例。")


if __name__ == "__main__":
    main()

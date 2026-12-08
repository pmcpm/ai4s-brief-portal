from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterator

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlglot import exp, parse, parse_one
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from ..config import settings
from ..db import SessionLocal
from .security import sanitize_payload


# These projections define the SQL tool's data surface. They use only public
# columns and apply the portal's visibility rules before user expressions run.
_PUBLIC_QUERIES = {
    "dataip_sources": "SELECT id, code, name, parent, enabled FROM dataip_sources",
    "dataip_records": (
        "SELECT id, source_id, registration_number, certificate_number, title, holder, "
        "registered_on, status, industry, source_url, visible FROM dataip_records WHERE visible = 1"
    ),
    "dataip_details": (
        "SELECT d.id, d.record_id, d.kind, d.ordinal FROM dataip_details AS d "
        "JOIN dataip_records AS r ON d.record_id = r.id WHERE r.visible = 1"
    ),
    "dataip_source_details": "SELECT id, source_id, kind, ordinal FROM dataip_source_details",
    "issues": (
        "SELECT id, number, period_start, period_end, status, overview, display_date_text, published_at "
        "FROM issues WHERE status = 'published'"
    ),
    "issue_highlights": (
        "SELECT h.id, h.issue_id, h.item_id, h.position FROM issue_highlights AS h "
        "JOIN issues AS i ON h.issue_id = i.id "
        "JOIN brief_items AS b ON h.item_id = b.id AND b.issue_id = i.id "
        "WHERE i.status = 'published' AND b.is_active = 1 AND b.manual_deleted = 0 "
        "AND b.dedup_excluded = 0"
    ),
    "brief_items": (
        "SELECT b.id, b.issue_id, b.category, b.category_key, b.title, b.content, b.source_name, "
        "b.source_url, b.paper_institution, b.paper_venue, b.paper_publish_time, b.submitted_at, "
        "b.is_active, b.manual_deleted, b.dedup_excluded FROM brief_items AS b "
        "JOIN issues AS i ON b.issue_id = i.id WHERE i.status = 'published' "
        "AND b.is_active = 1 AND b.manual_deleted = 0 AND b.dedup_excluded = 0"
    ),
    "category_definitions": "SELECT `key`, name, position FROM category_definitions",
}
ALLOWED_SQL_TABLES = frozenset(_PUBLIC_QUERIES)
_ALLOWED_FUNCTIONS = frozenset("""
    ABS AVG CASE CAST CEIL COALESCE CONCAT COUNT CURRENT_DATE CURRENT_TIMESTAMP
    DATE DATE_FORMAT EXTRACT FLOOR GROUP_CONCAT IF IFNULL LAG LEAD LENGTH LOWER MAX MIN MONTH
    NULLIF REPLACE ROUND ROW_NUMBER STRFTIME SUBSTRING SUM TIME_TO_STR TRIM UPPER YEAR
""".split())
MAX_SQL_LIMIT = 200
_MAX_SQL_LENGTH = 10_000
_QUERY_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)


class SqlValidationError(ValueError):
    pass


@contextmanager
def readonly_session() -> Iterator[Session]:
    """Open a session that always rolls back."""
    with SessionLocal() as session:
        try:
            if settings.database_url.startswith("mysql"):
                session.execute(text("SET TRANSACTION READ ONLY"))
            yield session
        finally:
            session.rollback()


def validate_readonly_sql(sql: str) -> str:
    if not sql or not sql.strip() or len(sql) > _MAX_SQL_LENGTH:
        raise SqlValidationError("请输入不超过 10000 字符的 SQL 查询")
    dialect = "mysql" if settings.database_url.startswith("mysql") else "sqlite"
    try:
        statements = [statement for statement in parse(sql, read=dialect) if statement is not None]
        if len(statements) != 1 or not isinstance(statements[0], _QUERY_TYPES):
            raise SqlValidationError("仅允许执行单条 SELECT 查询")
        query = statements[0]
        for node in query.walk():
            node.comments = None
            if isinstance(node, (exp.DDL, exp.DML, exp.Into, exp.Lock, exp.Command, exp.Parameter, exp.Placeholder)):
                raise SqlValidationError("仅允许执行只读查询")
            if isinstance(node, exp.Func):
                name = node.name.upper() if isinstance(node, exp.Anonymous) else node.sql_name()
                if name not in _ALLOWED_FUNCTIONS:
                    raise SqlValidationError(f"不支持的 SQL 函数：{name}")
            if isinstance(node, exp.With) and node.args.get("recursive"):
                raise SqlValidationError("不支持递归查询")

        selected = {}
        reads_public_table = False
        for scope in traverse_scope(query):
            if not isinstance(scope.expression, _QUERY_TYPES):
                raise SqlValidationError("仅允许读取白名单表或 SELECT 子查询")
            for node, source in scope.selected_sources.values():
                if not isinstance(node, exp.Table):
                    continue
                if not isinstance(node.this, exp.Identifier) or node.db or node.catalog:
                    raise SqlValidationError("仅允许使用当前数据库中的白名单表名")
                selected[id(node)] = (node, isinstance(source, exp.Table))
                if isinstance(source, exp.Table):
                    reads_public_table = True
                    if node.name.lower() not in ALLOWED_SQL_TABLES:
                        raise SqlValidationError(f"禁止访问非白名单表：{node.name}")
        if not reads_public_table or any(id(table) not in selected for table in query.find_all(exp.Table)):
            raise SqlValidationError("查询必须明确指定白名单内的业务表")

        accesses_records = any(
            is_base and table.name.lower() == "dataip_records" for table, is_base in selected.values()
        )
        if accesses_records:
            if any(column.name.lower() == "raw" for column in query.find_all(exp.Column)):
                raise SqlValidationError("请使用登记开放字段，或通过登记明细工具查看脱敏详情")
            if any(not isinstance(star.parent, exp.Count) for star in query.find_all(exp.Star)):
                raise SqlValidationError("登记查询请明确指定列，例如 id、title、registered_on")

        for table, is_base in selected.values():
            if is_base:
                public_query = parse_one(_PUBLIC_QUERIES[table.name.lower()], read="mysql")
                alias = table.args.get("alias") or exp.TableAlias(this=table.this.copy())
                table.replace(exp.Subquery(this=public_query, alias=alias.copy()))

        return query.sql(dialect=dialect, comments=False)
    except SqlglotError as exc:
        raise SqlValidationError("无法解析 SQL 查询") from exc


def _serialize_cell(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        return f"<binary {len(value)} bytes>"
    return value


def execute_readonly_sql(session: Session, sql: str, limit: int = 100) -> dict[str, Any]:
    query = validate_readonly_sql(sql)
    bounded = max(1, min(int(limit or 100), MAX_SQL_LIMIT))
    try:
        if settings.database_url.startswith("mysql"):
            result = session.execute(
                text(f"SELECT /*+ MAX_EXECUTION_TIME(5000) */ * FROM ({query}) AS mcp_query LIMIT :limit"),
                {"limit": bounded + 1},
            )
            columns, rows = list(result.keys()), result.fetchall()
        else:
            connection = session.connection().connection.driver_connection
            connection.set_progress_handler(lambda: 1, 5_000_000)
            try:
                result = session.execute(
                    text(f"SELECT * FROM ({query}) AS mcp_query LIMIT :limit"), {"limit": bounded + 1}
                )
                columns, rows = list(result.keys()), result.fetchall()
            finally:
                connection.set_progress_handler(None, 0)
    except SQLAlchemyError as exc:
        raise SqlValidationError("无法执行查询，请检查列名、表达式和查询范围") from exc
    return {
        "columns": columns,
        "row_count": min(len(rows), bounded),
        "limit_applied": bounded,
        "truncated": len(rows) > bounded,
        "rows": [
            {name: sanitize_payload(_serialize_cell(value), key_name=name) for name, value in zip(columns, row)}
            for row in rows[:bounded]
        ],
    }

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import BriefItem, CategoryDefinition, Issue


DEFAULT_CATEGORIES = (
    ("policy", "政策规划"),
    ("industry", "产业动态"),
    ("standards", "技术标准化"),
    ("technology", "技术动态"),
    ("research", "研究进展"),
)
DEFAULT_KEY_BY_NAME = {name: key for key, name in DEFAULT_CATEGORIES}


def legacy_key(name: str) -> str:
    if name in DEFAULT_KEY_BY_NAME:
        return DEFAULT_KEY_BY_NAME[name]
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
    return f"legacy-{digest}"


def normalized_config(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    result: list[dict] = []
    for position, entry in enumerate(value):
        if isinstance(entry, str) and entry.strip():
            name = entry.strip()
            result.append({"key": legacy_key(name), "name": name, "position": position})
        elif isinstance(entry, dict) and str(entry.get("name") or "").strip():
            name = str(entry["name"]).strip()
            result.append({
                "key": str(entry.get("key") or legacy_key(name)),
                "name": name,
                "position": position,
            })
    return result


def global_category_config(db: Session) -> list[dict]:
    rows = list(db.scalars(select(CategoryDefinition).order_by(CategoryDefinition.position, CategoryDefinition.key)))
    if not rows:
        rows = [CategoryDefinition(key=key, name=name, position=position)
                for position, (key, name) in enumerate(DEFAULT_CATEGORIES)]
        db.add_all(rows)
        db.flush()
    return [{"key": row.key, "name": row.name, "position": position}
            for position, row in enumerate(rows)]


def issue_category_config(db: Session, issue: Issue) -> list[dict]:
    config = normalized_config(issue.category_config)
    if not config:
        if issue.category_order:
            config = normalized_config(issue.category_order)
        else:
            config = global_category_config(db)
        issue.category_config = config
    names = [entry["name"] for entry in config]
    if issue.category_order != names:
        issue.category_order = names
    return config


def category_name_map(db: Session, issue: Issue) -> dict[str, str]:
    return {entry["key"]: entry["name"] for entry in issue_category_config(db, issue)}


def category_key_map(db: Session, issue: Issue) -> dict[str, str]:
    return {entry["name"]: entry["key"] for entry in issue_category_config(db, issue)}


def sync_item_category_key(db: Session, issue: Issue, item: BriefItem) -> None:
    by_name = category_key_map(db, issue)
    if not item.category_key or item.category_key not in category_name_map(db, issue):
        item.category_key = by_name.get(item.category, "")


def nonempty_category_names(db: Session, issue: Issue, items: list[BriefItem]) -> list[str]:
    names_with_items = {item.category for item in items}
    return [entry["name"] for entry in issue_category_config(db, issue)
            if entry["name"] in names_with_items]


def category_name_for_key(db: Session, issue: Issue, key: str) -> str | None:
    return category_name_map(db, issue).get(key)

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import Session
from .mapping import SOURCES, normalize_row, redact_credentials
from .models import RegistryDetail, RegistryRecord, RegistrySource
from .workbooks import iter_workbook, preview_workbook
from .audit import file_hash


def import_workbook(session: Session, path: Path, source_code: str) -> dict:
    """Import a checked workbook atomically; absence never implies deletion.

    The caller owns the transaction. A failed import must be rolled back by the
    caller. Workbook files must be supplied from a trusted, restricted location.
    """
    digest = file_hash(path)
    preview = preview_workbook(path, source_code)
    if digest != file_hash(path):
        raise ValueError('预览期间文件发生变化，请重新预览')
    if preview['duplicate_ids']:
        raise ValueError('来源主键重复，不能导入')
    source = session.scalar(select(RegistrySource).where(RegistrySource.code == source_code))
    if source is None:
        name, parent = SOURCES[source_code]
        source = RegistrySource(code=source_code, name=name, parent=parent, enabled=True)
        session.add(source)
        session.flush()
    inserted = updated = 0
    now = datetime.utcnow()
    batch = []
    def process(rows):
        nonlocal inserted, updated
        existing = {r.identity_hash: r for r in session.scalars(select(RegistryRecord).where(
            RegistryRecord.identity_hash.in_([r['identity_hash'] for r in rows])))}
        for data in rows:
            record = existing.get(data['identity_hash'])
            if record is None:
                record = RegistryRecord(source_id=source.id, first_seen_at=now, last_seen_at=now, **data)
                session.add(record)
                inserted += 1
            else:
                if record.content_hash != data['content_hash'] or record.visible != data['visible']:
                    for key, value in data.items():
                        setattr(record, key, value)
                    updated += 1
                record.last_seen_at = now
        session.flush()
    for row in iter_workbook(path, source_code):
        batch.append(row)
        if len(batch) >= 500:
            process(batch)
            batch.clear()
    if batch:
        process(batch)
    if digest != file_hash(path):
        raise ValueError('导入期间文件发生变化，请回滚并重新预览')
    return {**preview, 'inserted': inserted, 'updated': updated}


def import_zhejiang_fields(session: Session, path: Path) -> dict:
    """Stream Zhejiang field JSONL. Caller must commit or roll back the transaction.

    Does not delete existing detail rows. Unknown source IDs or ambiguous ordinals
    abort the import rather than silently attaching details to the wrong record.
    """
    digest = file_hash(path)
    seen = inserted = updated = 0
    batch = []

    def process(rows):
        nonlocal inserted, updated
        hashes = {normalize_row('zhejiang', {'source_id': str(x['source_id'])})['identity_hash'] for x in rows}
        records = {r.identity_hash: r.id for r in session.scalars(
            select(RegistryRecord).where(RegistryRecord.identity_hash.in_(hashes)))}
        if len(records) != len(hashes):
            raise ValueError('明细包含未导入主表的来源标识')
        record_ids = set(records.values())
        existing = {(d.record_id, d.ordinal): d for d in session.scalars(
            select(RegistryDetail).where(RegistryDetail.record_id.in_(record_ids), RegistryDetail.kind == 'data_field'))}
        for row in rows:
            record_hash = normalize_row('zhejiang', {'source_id': str(row['source_id'])})['identity_hash']
            record_id = records[record_hash]
            try:
                ordinal = int(row['字段序号'])
            except (KeyError, ValueError, TypeError):
                raise ValueError('明细缺少有效字段序号') from None
            if ordinal < 0:
                raise ValueError('明细字段序号无效')
            fields = redact_credentials(row)
            key = record_id, ordinal
            detail = existing.get(key)
            if detail is None:
                detail = RegistryDetail(record_id=record_id, kind='data_field', ordinal=ordinal, fields=fields)
                session.add(detail)
                existing[key] = detail
                inserted += 1
            elif detail.fields != fields:
                detail.fields = fields
                updated += 1
        session.flush()

    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or not row.get('source_id'):
                raise ValueError('明细缺少来源标识')
            seen += 1
            batch.append(row)
            if len(batch) >= 500:
                process(batch)
                batch.clear()
    if batch:
        process(batch)
    if digest != file_hash(path):
        raise ValueError('导入期间文件发生变化，请回滚并重新预览')
    return {'records': seen, 'inserted': inserted, 'updated': updated, 'sha256': digest}

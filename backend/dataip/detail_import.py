"""Stream related workbook rows and source detail files without loading them whole."""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from openpyxl import load_workbook
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session
from .mapping import SOURCE_KEYS, normalize_row, redact_credentials, text
from .models import RegistryDetail, RegistryRecord, RegistrySource, RegistrySourceDetail

SKIP_SHEETS = {'登记主表', '采集日志', '说明', '采集概览'}


def workbook_details(path: Path, source: str):
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in book:
            if sheet.title in SKIP_SHEETS:
                continue
            rows = sheet.iter_rows(values_only=True)
            headers = [text(x) for x in next(rows, ())]
            key_field = SOURCE_KEYS[source]
            unlinked = key_field not in headers
            used = [h for h in headers if h]
            if len(used) != len(set(used)):
                raise ValueError('明细工作表字段重复')
            counters = defaultdict(int)
            for ordinal,values in enumerate(rows,1):
                row = {h:v for h,v in zip(headers,values) if h and v is not None}
                if not row:
                    continue
                if unlinked:
                    yield '',sheet.title,ordinal,redact_credentials(row)
                    continue
                key = text(row.get(key_field))
                if not key:
                    yield None, sheet.title, None, None
                    continue
                counters[key] += 1
                yield key, sheet.title, counters[key], redact_credentials(row)
    finally:
        book.close()


def jsonl_details(path: Path, kind: str, key_field: str='source_id'):
    counters = defaultdict(int)
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError('原始明细不是 JSON 对象')
            key = text(row.get(key_field))
            if not key:
                yield None,kind,None,None
                continue
            counters[key] += 1
            yield key,kind,counters[key],redact_credentials(row)


def hunan_state(path: Path):
    with path.open(encoding='utf-8-sig') as stream:
        data=json.load(stream)
    records=data.get('records')
    if not isinstance(records,dict): raise ValueError('湖南原始数据格式无效')
    for key,row in records.items():
        if not isinstance(row,dict) or text(row.get('registerNo')) != text(key):
            raise ValueError('湖南原始数据主键不一致')
        yield text(key),'原始详情',1,redact_credentials(row)


def shandong_state(path: Path):
    wal=Path(str(path)+'-wal')
    if wal.exists() and wal.stat().st_size:
        raise ValueError('山东数据仍有未合并的日志，需先停止采集')
    connection=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        for key,fields in connection.execute('SELECT source_id, fields_json FROM records ORDER BY source_id'):
            if not key: raise ValueError('山东原始数据缺少来源标识')
            obj=json.loads(fields) if fields else {}
            yield text(key),'原始详情',1,redact_credentials(obj)
    finally:
        connection.close()
    if wal.exists() and wal.stat().st_size:
        raise ValueError('山东数据在读取期间发生变化')


def anhui_historical_rows(path: Path):
    """Recover the crawler's non-visible history omitted by its workbook export."""
    from urllib.parse import urlencode
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip(): continue
            obj=json.loads(line)
            if obj.get('visible') is not False: continue
            key=text(obj.get('source_id'))
            if not key: raise ValueError('历史记录缺少来源标识')
            listing=obj.get('list') or {}; detail=obj.get('detail') or {}
            if not isinstance(listing,dict) or not isinstance(detail,dict):
                raise ValueError('历史记录详情格式无效')
            cert=detail.get('certInfo') or {}
            if not isinstance(cert,dict):cert={}
            raw={'source_id':key,'登记编号':detail.get('registerCode') or listing.get('registerCode'),
                 '数据知识产权名称':detail.get('dataName') or listing.get('dataName'),
                 '申请主体':detail.get('creatorName') or listing.get('creatorName'),
                 '登记状态':listing.get('stateText') or listing.get('state') or '登记成功',
                 '登记日期':cert.get('issuingTime') or detail.get('issuingTime'),
                 '当前可见':False,
                 '详情页链接':'https://ip.ah-amr.cn:10087/registerAnnouncementDetail?'+urlencode({'id':key,'state':'2'})}
            yield normalize_row('anhui',raw)


def import_details(session: Session, source: str, rows, batch_size: int=300):
    """Upsert detail stream in caller transaction; never mark absent data deleted."""
    if not 1 <= batch_size <= 500:
        raise ValueError('批大小无效')
    totals = {'read':0,'inserted':0,'updated':0,'unmatched':0,'source_level':0}
    batch=[]; batch_bytes=0
    source_row=session.scalar(select(RegistrySource).where(RegistrySource.code==source))
    if source_row is None:raise ValueError('地区来源不存在')
    def flush():
        if not batch: return
        hashes = {normalize_row(source, {SOURCE_KEYS[source]:r[0]})['identity_hash'] for r in batch if r[0]}
        records={r.identity_hash:r.id for r in session.scalars(select(RegistryRecord).where(RegistryRecord.identity_hash.in_(hashes)))}
        ids=set(records.values())
        existing={(d.record_id,d.kind,d.ordinal):d for d in session.scalars(select(RegistryDetail).where(RegistryDetail.record_id.in_(ids)))} if ids else {}
        source_keys={(r[1][:64],r[2]) for r in batch if not r[0]}
        unlinked={(d.kind,d.ordinal):d for d in session.scalars(select(RegistrySourceDetail).where(RegistrySourceDetail.source_id==source_row.id,tuple_(RegistrySourceDetail.kind,RegistrySourceDetail.ordinal).in_(source_keys)))} if source_keys else {}
        for key,kind,ordinal,fields in batch:
            if not key:
                k=(kind[:64],ordinal);item=unlinked.get(k);totals['source_level']+=1
                if item is None:
                    item=RegistrySourceDetail(source_id=source_row.id,kind=k[0],ordinal=ordinal,fields=fields)
                    session.add(item);unlinked[k]=item;totals['inserted']+=1
                elif item.fields != fields:item.fields=fields;totals['updated']+=1
                continue
            identity=normalize_row(source, {SOURCE_KEYS[source]:key})['identity_hash']
            rid=records.get(identity)
            if rid is None:
                totals['unmatched']+=1
                continue
            k=(rid,kind[:64],ordinal)
            item=existing.get(k)
            if item is None:
                item=RegistryDetail(record_id=rid,kind=k[1],ordinal=ordinal,fields=fields)
                session.add(item);existing[k]=item;totals['inserted']+=1
            elif item.fields != fields:
                item.fields=fields;totals['updated']+=1
        session.flush()
        batch.clear()
    for key,kind,ordinal,fields in rows:
        totals['read']+=1
        if key is None:
            totals['unmatched']+=1
            continue
        size=len(json.dumps(fields,ensure_ascii=False,allow_nan=False).encode('utf-8'))
        if size>512*1024:raise ValueError('单条明细超过安全批大小')
        if batch and (len(batch)>=batch_size or batch_bytes+size>512*1024):
            flush();batch_bytes=0
        batch.append((key,kind,ordinal,fields));batch_bytes+=size
    flush()
    return totals

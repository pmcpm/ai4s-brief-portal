"""Import the Shanghai public notice SQLite snapshot without running the crawler."""
from __future__ import annotations
import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from sqlalchemy import select
from .audit import file_hash
from .mapping import normalize_row
from .models import RegistryRecord, RegistryRun, RegistrySource

PRODUCT_TYPES = {'2':'数据加工产品', '3':'数据技术算法（数据应用场景）', '4':'数据加工集合'}

def records(path: Path):
    path=path.resolve(strict=True)
    if Path(str(path)+'-wal').exists() or Path(str(path)+'-journal').exists():
        raise ValueError('采集数据库仍有未合并的日志，请先关闭采集程序')
    db=sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True)
    try:
        if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('采集数据库完整性检查失败')
        last=db.execute('SELECT total,status FROM runs ORDER BY rowid DESC LIMIT 1').fetchone()
        active=db.execute('SELECT count(*) FROM records WHERE active=1').fetchone()[0]
        if not last or last[1]!='成功' or last[0]!=active:
            raise ValueError('最近一次完整采集的状态或数量不匹配')
        for key,payload,visible in db.execute('SELECT id,payload,active FROM records ORDER BY id'):
            data=json.loads(payload)
            if not isinstance(data,dict) or not key or str(data.get('applicationMainRecordId',''))!=str(key):
                raise ValueError('来源记录主键不一致')
            if visible not in (0,1):raise ValueError('来源可见状态无效')
            raw=dict(data)
            raw.update({'source_id':str(key), '数据名称':data.get('dataProductNameZh',''),
                '申请人名称':data.get('applicantPeopleNameZh',''),
                '公示开始日期':data.get('publicityStartDateStr',''),
                '公示结束日期':data.get('publicityEndDateStr',''),
                '登记日期':data.get('publicityStartDateStr',''),
                '状态':'登记公示', '当前可见':'是' if visible else '否',
                '产品类型':PRODUCT_TYPES.get(str(data.get('dataProductType','')), '')})
            result=normalize_row('shanghai',raw)
            if not result['title'] or not result['holder']:raise ValueError('缺少名称或登记主体')
            yield result
    finally: db.close()


def load(session, path: Path, apply=False):
    digest=file_hash(path); path=path.resolve(strict=True)
    source=session.scalar(select(RegistrySource).where(RegistrySource.code=='shanghai'))
    old={r.identity_hash:r for r in session.scalars(select(RegistryRecord).where(RegistryRecord.source_id==source.id))} if source else {}
    inserted=updated=visible=invisible=0;seen=set();data=[]
    for row in records(path):
        key=row['identity_hash']
        if key in seen:raise ValueError('来源主键重复')
        seen.add(key); visible+=bool(row['visible']);invisible+=not row['visible']
        prior=old.get(key)
        inserted+=prior is None
        updated+=prior is not None and (prior.content_hash!=row['content_hash'] or prior.visible!=row['visible'])
        if apply:data.append(row)
    if digest!=file_hash(path):raise ValueError('采集数据在导入中发生变化')
    result={'source':'shanghai','records':len(seen),'visible':visible,'not_visible':invisible,
            'inserted':inserted,'updated':updated,'existing_not_in_snapshot':len(set(old)-seen),'sha256':digest}
    if not apply:return result
    if source is None:
        source=RegistrySource(code='shanghai',name='上海市',parent='',enabled=True)
        session.add(source);session.flush()
    run=RegistryRun(source_id=source.id,operation='historical_import',status='running',phase='main')
    session.add(run);session.flush()
    now=datetime.utcnow()
    for row in data:
        record=old.get(row['identity_hash'])
        if record is None:session.add(RegistryRecord(source_id=source.id,first_seen_at=now,last_seen_at=now,**row))
        else:
            if record.content_hash!=row['content_hash'] or record.visible!=row['visible']:
                for key,value in row.items():setattr(record,key,value)
            record.last_seen_at=now
    run.records_seen=len(seen);run.inserted=inserted;run.updated=updated
    run.status='completed';run.phase='finished';run.finished_at=now
    session.flush()
    if digest!=file_hash(path):raise ValueError('采集数据在导入中发生变化')
    return result


def main():
    from ..db import SessionLocal
    parser=argparse.ArgumentParser();parser.add_argument('file',type=Path);parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    with SessionLocal() as session:
        try:
            result=load(session,args.file,args.apply)
            if args.apply:session.commit()
            print(json.dumps(result,ensure_ascii=False),flush=True)
        except Exception:
            session.rollback()
            print('上海数据导入失败，事务已回滚；请检查来源文件与主键',flush=True)
            raise SystemExit(1)

if __name__=='__main__':main()

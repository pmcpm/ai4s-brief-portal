"""Explicit, resumable data-only importer; never reads crawler credentials or runs crawlers."""
from __future__ import annotations
import argparse
import itertools
import json
import sys
from datetime import datetime
from pathlib import Path
from sqlalchemy import select
from ..db import Base, SessionLocal, engine
from .audit import file_hash
from .detail_import import anhui_historical_rows, hunan_state, shandong_state, import_details, jsonl_details, workbook_details
from .ingest import import_workbook
from .mapping import SOURCES
from .models import RegistryDetail, RegistryRecord, RegistryRun, RegistrySource, RegistrySourceDetail


def workbook_path(root: Path, code: str) -> Path:
    region=SOURCES[code][0]
    suffix='数据知识产权证书.xlsx' if code in ('shanxi','guangdong') else '数据知识产权登记证书.xlsx'
    return root / region / (region+suffix)


def stream_batched(session, code, stream, step=500, run=None):
    totals={'read':0,'inserted':0,'updated':0,'unmatched':0,'source_level':0}
    iterator=iter(stream)
    while True:
        chunk=list(itertools.islice(iterator,step))
        if not chunk: break
        result=import_details(session,code,chunk)
        if result['unmatched']:
            session.rollback()
            raise ValueError('明细存在未匹配主记录，当前批次已回滚')
        for key in totals: totals[key]+=result[key]
        if run is not None:
            run.records_seen += result['read']
            run.inserted += result['inserted']
            run.updated += result['updated']
            run.checkpoint={'phase':run.phase,'committed_rows':totals['read']}
        session.commit()
    return totals


def run(root: Path, codes: list[str], apply: bool):
    files={code:workbook_path(root,code).resolve(strict=True) for code in codes}
    if not apply:
        from .workbooks import preview_workbook
        for code,path in files.items():
            print(json.dumps({'source':code,'sha256':file_hash(path),**preview_workbook(path,code)},ensure_ascii=False),flush=True)
        return
    Base.metadata.create_all(engine,tables=[RegistrySource.__table__,RegistryRecord.__table__,RegistryDetail.__table__,RegistryRun.__table__,RegistrySourceDetail.__table__])
    for code,path in files.items():
        with SessionLocal() as session:
            source=session.scalar(select(RegistrySource).where(RegistrySource.code==code))
            if source is None:
                name,parent=SOURCES[code]
                source=RegistrySource(code=code,name=name,parent=parent,enabled=True)
                session.add(source);session.flush()
            task=RegistryRun(source_id=source.id,operation='historical_import',status='running',phase='main')
            session.add(task);session.commit()
            try:
                main=import_workbook(session,path,code)
                task.records_seen+=main['records'];task.inserted+=main['inserted'];task.updated+=main['updated'];session.commit()
                print(json.dumps({'source':code,'stage':'主表',**main},ensure_ascii=False),flush=True)
                if code=='anhui':
                    historical=0
                    for data in anhui_historical_rows(root/'安徽省/data/crawl-state.ndjson'):
                        existing=session.scalar(select(RegistryRecord.id).where(RegistryRecord.identity_hash==data['identity_hash']))
                        if existing is None:
                            session.add(RegistryRecord(source_id=source.id,**data));historical+=1
                    task.inserted+=historical;session.commit()
                    print(json.dumps({'source':code,'stage':'不可见历史','inserted':historical},ensure_ascii=False),flush=True)
                workbook_digest=file_hash(path)
                task.phase='workbook_details';session.commit()
                counts=stream_batched(session,code,workbook_details(path,code),run=task)
                if file_hash(path)!=workbook_digest: raise ValueError('工作簿发生变化，结果需重新核对')
                print(json.dumps({'source':code,'stage':'工作簿明细',**counts},ensure_ascii=False),flush=True)
                extra=[]
                if code=='zhejiang':extra=[('原始详情','浙江省/浙江省证书公开详情原始数据.jsonl','source_id'),('数据字段','浙江省/浙江省数据结构明细.jsonl','source_id')]
                if code=='jiangsu':extra=[('原始详情','江苏省/江苏省证书公开详情原始数据.jsonl','source_id')]
                if code=='anhui':extra=[('原始详情','安徽省/data/crawl-state.ndjson','source_id')]
                if code=='hebei':extra=[('原始详情','河北省/data/crawl-state.ndjson','source_id')]
                if code=='shaanxi':extra=[('原始详情','陕西省/data/crawl-state.jsonl','source_id')]
                if code=='guangdong':extra=[('原始详情','广东省/data/certificates.jsonl','platform_certificate_no')]
                if code=='hunan':extra=[('原始详情','湖南省/crawler-state.json','hunan')]
                if code=='shandong':extra=[('原始详情','山东省/山东省数据知识产权.sqlite','shandong')]
                for kind,name,key_field in extra:
                    target=(root / name).resolve(strict=True)
                    digest=file_hash(target)
                    task.phase='raw_details' if kind=='原始详情' else 'data_fields';session.commit()
                    rows=hunan_state(target) if key_field=='hunan' else shandong_state(target) if key_field=='shandong' else jsonl_details(target,kind,key_field)
                    result=stream_batched(session,code,rows,run=task)
                    if file_hash(target)!=digest: raise ValueError('原始文件发生变化，结果需重新核对')
                    print(json.dumps({'source':code,'stage':kind,'sha256':digest,**result},ensure_ascii=False),flush=True)
                task.status='completed';task.phase='finished';task.finished_at=datetime.utcnow();session.commit()
            except Exception:
                session.rollback()
                task.status='failed';task.failed+=1;task.error='导入失败，请核对输入、主键和数据库';task.finished_at=datetime.utcnow();session.commit()
                # Do not print exception messages: source data may appear in them.
                print(json.dumps({'source':code,'stage':'失败','message':'请检查输入、主键和数据库；已提交批次可安全重跑'},ensure_ascii=False),flush=True)
                sys.exit(1)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,required=True)
    workbook_sources=[code for code in SOURCES if code != 'shanghai']
    parser.add_argument('--source',choices=workbook_sources,action='append')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    run(args.root.resolve(strict=True),args.source or workbook_sources,args.apply)

if __name__=='__main__': main()

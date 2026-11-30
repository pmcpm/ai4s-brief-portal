from __future__ import annotations

from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from ..db import get_db
from ..security import require_admin
from .mapping import SOURCES
from .models import RegistryDetail, RegistryRecord, RegistryRun, RegistrySource
from .projection import public_detail_fields

public_router = APIRouter(prefix='/api/public/dataip', tags=['数据知识产权'])
admin_router = APIRouter(prefix='/api/admin/dataip', tags=['数据知识产权管理'])


def public_record(row: RegistryRecord, source: RegistrySource) -> dict:
    return {'id':row.id,'source':source.code,'region':source.name,'parent':source.parent,
            'registration_number':row.registration_number,'certificate_number':row.certificate_number,
            'title':row.title,'holder':row.holder,
            'registered_on':row.registered_on.isoformat() if row.registered_on else None,
            'status':row.status,'industry':row.industry,'source_url':row.source_url,'visible':row.visible,
            'last_seen_at':row.last_seen_at.isoformat() if row.last_seen_at else None}


@public_router.get('/sources')
def public_sources(db: Session=Depends(get_db)):
    counts=(select(RegistryRecord.source_id,func.count(RegistryRecord.id).label('n'))
        .where(RegistryRecord.visible.is_(True)).group_by(RegistryRecord.source_id).subquery())
    rows=db.execute(select(RegistrySource,func.coalesce(counts.c.n,0)).outerjoin(
        counts,counts.c.source_id==RegistrySource.id).where(RegistrySource.enabled.is_(True))).all()
    return {'items':[{'code':source.code,'name':source.name,'parent':source.parent,'count':count,
        'last_success_at':source.last_success_at.isoformat() if source.last_success_at else None} for source,count in rows]}


@public_router.get('/records')
def list_records(source: str='', q: str='', start: date | None=None, end: date | None=None,
                 status: str='', industry: str='', page: int=Query(1,ge=1),
                 page_size: int=Query(20,ge=1,le=100), include_total: bool=True,
                 db: Session=Depends(get_db)):
    if source and source not in SOURCES:raise HTTPException(422,'地区无效')
    if start and end and start>end:raise HTTPException(422,'开始日期不能晚于结束日期')
    if len(q)>120 or len(status)>128 or len(industry)>255:raise HTTPException(422,'筛选条件过长')
    conditions=[RegistryRecord.visible.is_(True),RegistrySource.enabled.is_(True)]
    if source:conditions.append(RegistrySource.code==source)
    if q:conditions.append(RegistryRecord.title.contains(q,autoescape=True) | RegistryRecord.holder.contains(q,autoescape=True))
    if start:conditions.append(RegistryRecord.registered_on>=start)
    if end:conditions.append(RegistryRecord.registered_on<=end)
    if status:conditions.append(RegistryRecord.status==status)
    if industry:conditions.append(RegistryRecord.industry.contains(industry,autoescape=True))
    total=None
    if include_total:
        total=db.scalar(select(func.count(RegistryRecord.id)).join(RegistrySource).where(*conditions)) or 0
    # Select only the columns needed by the cards.  Selecting the whole ORM row
    # pulls the large ``raw`` JSON into the filesort and made unfiltered pages
    # take about three seconds.
    columns=(RegistryRecord.id,RegistryRecord.registration_number,RegistryRecord.certificate_number,
             RegistryRecord.title,RegistryRecord.holder,RegistryRecord.registered_on,
             RegistryRecord.status,RegistryRecord.industry,RegistryRecord.source_url,
             RegistryRecord.visible,RegistryRecord.last_seen_at,
             RegistrySource.code,RegistrySource.name,RegistrySource.parent)
    rows=db.execute(select(*columns).join(RegistrySource).where(*conditions)
        .order_by(RegistryRecord.registered_on.desc(),RegistryRecord.id.desc())
        .offset((page-1)*page_size).limit(page_size)).all()
    items=[]
    for row in rows:
        (rid,registration,certificate,title,holder,registered_on,status_value,industry_value,
         source_url,visible,last_seen,code,name,parent)=row
        items.append({'id':rid,'source':code,'region':name,'parent':parent,
            'registration_number':registration,'certificate_number':certificate,
            'title':title,'holder':holder,
            'registered_on':registered_on.isoformat() if registered_on else None,
            'status':status_value,'industry':industry_value,'source_url':source_url,'visible':visible,
            'last_seen_at':last_seen.isoformat() if last_seen else None})
    return {'items':items,'total':total,'page':page,'page_size':page_size}


@public_router.get('/filters')
def filter_options(source: str='', db: Session=Depends(get_db)):
    if source and source not in SOURCES: raise HTTPException(422,'地区无效')
    conditions=[RegistryRecord.visible.is_(True), RegistrySource.enabled.is_(True)]
    if source: conditions.append(RegistrySource.code==source)
    statuses=list(db.scalars(select(RegistryRecord.status).join(RegistrySource).where(
        *conditions,RegistryRecord.status!='').distinct().order_by(RegistryRecord.status).limit(500)))
    industries=list(db.scalars(select(RegistryRecord.industry).join(RegistrySource).where(
        *conditions,RegistryRecord.industry!='').distinct().order_by(RegistryRecord.industry).limit(500)))
    return {'statuses':statuses,'industries':industries}


@public_router.get('/records/{record_id}')
def record_detail(record_id: int,db: Session=Depends(get_db)):
    pair=db.execute(select(RegistryRecord,RegistrySource).join(RegistrySource).where(
        RegistryRecord.id==record_id,RegistryRecord.visible.is_(True),RegistrySource.enabled.is_(True))).first()
    if not pair:raise HTTPException(404,'记录不存在')
    row,source=pair
    return {'record':public_record(row,source),'fields':public_detail_fields(source.code,row.raw or {})}


@admin_router.get('/sources')
def admin_sources(_:dict=Depends(require_admin),db: Session=Depends(get_db)):
    rows={x.code:x for x in db.scalars(select(RegistrySource))}
    runs=db.scalars(select(RegistryRun).order_by(RegistryRun.id.desc()).limit(500)).all()
    latest={}
    for run in runs:
        latest.setdefault(run.source_id,run)
    weekly={'beijing','tianjin','anhui','shandong','shanxi','guangdong','shenzhen','jiangsu',
            'hebei','zhejiang','hubei','hunan','fujian','shaanxi','shanghai'}
    items=[]
    for code,(name,parent) in SOURCES.items():
        source=rows.get(code)
        run=latest.get(source.id) if source else None
        last_success=source.last_success_at if source and source.last_success_at else None
        stale=bool(source and source.enabled and (last_success is None or
              (date.today()-last_success.date()).days>8))
        items.append({'code':code,'name':name,'parent':parent,
            'enabled':source.enabled if source else False,
            'last_success_at':last_success.isoformat() if last_success else None,
            'collector_ready':code in weekly,
            'stale':stale,
            'last_run':({'status':run.status,'error':run.error,
                'started_at':run.started_at.isoformat() if run.started_at else None,
                'finished_at':run.finished_at.isoformat() if run.finished_at else None,
                'records_seen':run.records_seen,'inserted':run.inserted,'updated':run.updated,
                'failed':run.failed,'unavailable':run.unavailable} if run else None)})
    return {'items':items}


@admin_router.get('/records/{record_id}')
def admin_detail(record_id: int,_:dict=Depends(require_admin),db: Session=Depends(get_db)):
    row=db.get(RegistryRecord,record_id)
    if not row:raise HTTPException(404,'记录不存在')
    src=db.get(RegistrySource,row.source_id)
    return {'summary':public_record(row,src)}


@admin_router.get('/runs')
def admin_runs(_:dict=Depends(require_admin),db: Session=Depends(get_db)):
    rows=db.scalars(select(RegistryRun).order_by(RegistryRun.id.desc()).limit(100)).all()
    return {'items':[{'id':r.id,'source_id':r.source_id,'operation':r.operation,'status':r.status,
        'records_seen':r.records_seen,'inserted':r.inserted,'updated':r.updated,'failed':r.failed,
        'error':r.error,'started_at':r.started_at.isoformat(),'finished_at':r.finished_at.isoformat() if r.finished_at else None} for r in rows]}

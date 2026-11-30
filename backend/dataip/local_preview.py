from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit, quote

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from starlette.responses import FileResponse
from openpyxl import load_workbook

from .mapping import SOURCES, SOURCE_KEYS, text

ROOT = Path(os.getenv("DATAIP_WORKBOOK_DIR", "data/workbooks")).resolve()
FRONTEND = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
# Explicitly selected official workbooks; never scan node_modules, samples or tests.
FILES = {code: ROOT / name / (name + ('数据知识产权证书.xlsx' if code in ('shanxi', 'guangdong') else '数据知识产权登记证书.xlsx')) for code, (name, _) in SOURCES.items() if code != 'shanghai'}
from .projection import record, public_detail_fields, detail_url

def sheet_rows(sheet):
    it = sheet.iter_rows(values_only=True)
    headers = [text(x) for x in next(it,())]
    if len([x for x in headers if x]) != len(set(x for x in headers if x)): raise ValueError('重复列名')
    for row in it:
        if any(v is not None for v in row): yield {k:v for k,v in zip(headers,row) if k and v is not None}

class Preview:
    def __init__(self):
        self.items=[]; self.by_key={}; self.details={}; self.stats={}; self.stage='准备读取'; self.ready=False; self.error=''; self.unmatched=Counter()
    def load(self):
        try:
            for code,path in FILES.items():
                self.stage='读取'+SOURCES[code][0]
                book=load_workbook(path,read_only=True,data_only=True)
                try:
                    if '登记主表' not in book.sheetnames: raise ValueError('缺少登记主表')
                    count=0
                    for raw in sheet_rows(book['登记主表']):
                        key=text(raw.get(SOURCE_KEYS[code]))
                        if not key: self.unmatched[code+'主表缺少来源标识']+=1; continue
                        if (code,key) in self.by_key: self.unmatched[code+'主表来源标识重复']+=1; continue
                        item=record(code,raw); self.items.append(item); self.by_key[(code,key)]=item
                        if not item['source_url']: self.details[(code,key)]=public_detail_fields(code,raw)
                        count+=1
                    self.stats[code]=count
                    extra={'hubei':('权利主体','权利主体.name'),'fujian':('申请主体','主体.subjectName')}.get(code)
                    if extra and extra[0] in book.sheetnames:
                        names=defaultdict(list)
                        for raw in sheet_rows(book[extra[0]]):
                            key=text(raw.get('source_id')); person=text(raw.get(extra[1])); item=self.by_key.get((code,key))
                            if not item: self.unmatched[code+'主体找不到主表']+=1; continue
                            if person and person not in names[key]: names[key].append(person)
                        for key,people in names.items():
                            item=self.by_key[(code,key)]
                            if not item['holder']:item['holder']='；'.join(people)
                finally: book.close()
            # Raw detail files supplement only preselected public fields; never retain full JSON.
            for code,filename in [('jiangsu','江苏省证书公开详情原始数据.jsonl'),('zhejiang','浙江省证书公开详情原始数据.jsonl'),('zhejiang','浙江省数据结构明细.jsonl')]:
                self.stage='核对'+SOURCES[code][0]+'明细'; path=ROOT/SOURCES[code][0]/filename
                with path.open(encoding='utf-8-sig') as stream:
                    for line in stream:
                        if not line.strip():continue
                        data=json.loads(line); key=text(data.get('source_id')); item=self.by_key.get((code,key))
                        if not item: self.unmatched[code+'明细找不到主表']+=1;continue
                        listing=data.get('list') or {}
                        if not isinstance(listing,dict):continue
                        if not item['holder']:
                            item['holder']=text(listing.get('dataUserName') if code=='zhejiang' else listing.get('fApplyname'))
                        if not item['title']:
                            item['title']=text(listing.get('dataRegName') if code=='zhejiang' else listing.get('fEntityname'))
            self.items.sort(key=lambda x:(x['registered_on'],x['id']),reverse=True)
            self.stage='读取完成';self.ready=True
        except Exception as exc:
            # No raw field values, source contents, or secrets in error output.
            self.error=f'{self.stage}失败（{type(exc).__name__}），请检查文件及格式';self.stage='读取失败'

preview=Preview()
app=FastAPI(title='数据知识产权本地预览',docs_url=None,redoc_url=None,openapi_url=None)
@app.on_event('startup')
def start(): Thread(target=preview.load,daemon=True).start()
@app.get('/api/public/dataip/sources')
def sources():
    return {'ready':preview.ready,'stage':preview.stage,'error':preview.error,'unmatched':dict(preview.unmatched),
            'items':[{'code':c,'name':n,'parent':p,'count':preview.stats.get(c,0)} for c,(n,p) in SOURCES.items()]}
@app.get('/api/public/dataip/filters')
def filters(source: str=''):
    if source and source not in SOURCES: raise HTTPException(422,'地区无效')
    items=(x for x in preview.items if not source or x['source']==source)
    statuses=Counter(); industries=Counter()
    for x in items:
        if x['status']:statuses[x['status']]+=1
        if x['industry']:industries[x['industry']]+=1
    return {'statuses':list(statuses), 'industries':list(industries)}
@app.get('/api/public/dataip/local-detail')
def local_detail(source: str, key: str):
    if not preview.ready: raise HTTPException(503,'正在读取历史资料，请稍后重试')
    item=preview.by_key.get((source,key))
    if not item or item['source_url']: raise HTTPException(404,'记录不存在')
    return {'record':item,'fields':preview.details.get((source,key),[])}
@app.get('/api/public/dataip/records')
def records(source:str='',q:str='',start:str='',end:str='',status:str='',industry:str='',page:int=Query(1,ge=1),page_size:int=Query(20,ge=1,le=100)):
    if not preview.ready: return {'items':[],'total':0,'page':page,'page_size':page_size,'ready':False,'stage':preview.stage,'error':preview.error}
    if source and source not in SOURCES:raise HTTPException(422,'地区无效')
    if len(q)>120 or len(status)>128 or len(industry)>255:raise HTTPException(422,'筛选条件过长')
    for day in (start,end):
        if day:
            try: date.fromisoformat(day)
            except ValueError:raise HTTPException(422,'日期无效') from None
    if start and end and start>end:raise HTTPException(422,'开始日期不能晚于结束日期')
    needle=q.casefold()
    selected=[x for x in preview.items if (not source or x['source']==source) and (not needle or needle in (x['title']+' '+x['holder']).casefold())
              and (not start or x['registered_on'] and x['registered_on']>=start) and (not end or x['registered_on'] and x['registered_on']<=end)
              and (not status or status==x['status']) and (not industry or industry.casefold() in x['industry'].casefold())]
    return {'items':selected[(page-1)*page_size:page*page_size],'total':len(selected),'page':page,'page_size':page_size,'ready':True}

class SPA(StaticFiles):
    async def get_response(self,path,scope):
        try:return await super().get_response(path,scope)
        except Exception as exc:
            if getattr(exc,'status_code',None)==404 and '.' not in Path(path).name:return FileResponse(FRONTEND/'index.html')
            raise
app.mount('/',SPA(directory=FRONTEND,html=True),name='frontend')

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=5182,access_log=False)

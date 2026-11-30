from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

SOURCES = {
    'beijing':('北京市',''), 'shanghai':('上海市',''), 'tianjin':('天津市',''), 'anhui':('安徽省',''),
    'shandong':('山东省',''), 'shanxi':('山西省',''), 'guangdong':('广东省',''),
    'shenzhen':('广东省深圳市','广东省'), 'jiangsu':('江苏省',''), 'hebei':('河北省',''),
    'zhejiang':('浙江省',''), 'hubei':('湖北省',''), 'hunan':('湖南省',''),
    'fujian':('福建省',''), 'shaanxi':('陕西省',''),
}

FIELD_MAP = {
    'registration_number': ('登记编号','登记号','数据登记号','数据登记申请号'),
    'certificate_number': ('证书编号','证书号码','平台证书编号'),
    'title': ('数据知识产权名称','数据集合名称','登记数据名称','登记名称','数据名称','数据名称_列表','名称'),
    'holder': ('登记主体','登记主体名称','申请主体','申请人','登记主体_列表','申请人名称'),
    'registered_on': ('登记日期','证书发布日期','发证日期','发证日期_列表','登记日期_列表','公告开始时间'),
    'status': ('证书状态','登记状态','状态','页面显示状态','当前公告类型','公告状态','公告类型'),
    'industry': ('所属行业','行业分类','数据所属行业分类','一级行业名称'),
    'source_url': ('详情页URL','详情页链接','详情URL','详情页','来源页面'),
}
SOURCE_KEYS = {code: 'source_id' for code in SOURCES}
SOURCE_KEYS.update({'shanxi':'license_id', 'guangdong':'平台证书编号', 'hunan':'登记号'})
SECRET_KEY = re.compile(r'(?i)(token|password|passwd|secret|cookie|authorization|credential|api.?key|private.?key|session)')
CORPORATE_WORDS = ('公司','大学','学院','研究所','研究院','实验室','中心','协会','医院','集团','银行','政府','委员会','事务所','学校','机构','研究室','bureau','university','inc.','ltd.')


def redact_credentials(value):
    if isinstance(value, dict):
        return {str(k):redact_credentials(v) for k,v in value.items() if not SECRET_KEY.search(str(k))}
    if isinstance(value, list): return [redact_credentials(x) for x in value]
    if isinstance(value, (datetime,date)): return value.isoformat()
    if isinstance(value,str) and value.lower().startswith(('http://','https://')):
        try: parts=urlsplit(value)
        except ValueError: return '[无法安全解析的链接已移除]'
        if parts.username or parts.password:return '[带认证信息的链接已移除]'
        query=urlencode([(k,v) for k,v in parse_qsl(parts.query,keep_blank_values=True) if not SECRET_KEY.search(k)])
        return urlunsplit((parts.scheme,parts.netloc,parts.path,query,''))
    if isinstance(value,str) and re.search(r'(?i)\bbearer\s+\S+|\b(?:access[_-]?token|refresh[_-]?token|password|api[_-]?key|authorization)\s*[:=]\s*\S+',value): return '[redacted]'
    if isinstance(value, (str,int,float,bool)) or value is None:return value
    return str(value)


def text(value):
    if value is None:return ''
    if isinstance(value,(datetime,date)):return value.isoformat()
    return str(value).strip()


def safe_url(value):
    try:
        parts=urlsplit(text(value))
        if parts.scheme not in ('https','http') or not parts.hostname or parts.username or parts.password:return ''
        query=urlencode([(k,v) for k,v in parse_qsl(parts.query,keep_blank_values=True) if k.lower() in {'id','source_id','noticeid'}])
        return urlunsplit((parts.scheme,parts.netloc,parts.path,query,''))[:2000]
    except ValueError:return ''


def corporate_holder(value):
    value=text(value)
    return value if any(word in value.lower() for word in CORPORATE_WORDS) else ''


def normalize_row(source_code: str, row: dict) -> dict:
    if source_code not in SOURCES:raise ValueError('未知地区')
    from .projection import record
    def first(field):
        return next((text(row.get(k)) for k in FIELD_MAP[field] if text(row.get(k))), '')
    key=text(row.get(SOURCE_KEYS[source_code]))
    if not key:raise ValueError('缺少来源记录标识')
    identity=hashlib.sha256((source_code+'\\0'+key).encode('utf8')).hexdigest()
    raw=redact_credentials(row)
    # Collector bookkeeping must not change the payload hash on every weekly run.
    hashed={key:value for key,value in raw.items() if key not in ('_collector','_dedupe')}
    raw_json=json.dumps(hashed,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    raw_date=first('registered_on')
    found=re.search(r'(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})',raw_date)
    parsed=None
    if found:
        try:parsed=date(*map(int,found.groups()))
        except ValueError:pass
    visible_text=text(row.get('当前可见')).lower()
    projected=record(source_code,row)
    projected_date=date.fromisoformat(projected['registered_on']) if projected['registered_on'] else None
    return {'identity_hash':identity,'source_key':key[:255],
        'registration_number':projected['registration_number'][:255],
        'certificate_number':projected['certificate_number'][:255],
        'title':projected['title'], 'holder':projected['holder'], 'registered_on':projected_date,
        'status':projected['status'][:128], 'industry':projected['industry'][:255],
        'source_url':projected['source_url'], 'visible':projected['visible'],
        'raw':raw, 'content_hash':hashlib.sha256(raw_json.encode('utf8')).hexdigest()}

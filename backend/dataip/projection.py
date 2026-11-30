from __future__ import annotations
import re
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit, quote
from .mapping import SOURCES, SOURCE_KEYS, text

FIELDS = {
 'title': ('数据知识产权名称','数据集合名称','登记数据名称','登记名称','数据名称','数据名称_列表','名称'),
 'holder': ('登记主体','登记主体名称','申请主体','申请人','登记主体_列表','申请人名称'),
 'registered_on': ('登记日期','证书发布日期','发证日期','发证日期_列表','登记日期_列表','公告开始时间','证书签发日期'),
 'registration_number': ('登记编号','登记号','数据登记号','数据登记申请号'),
 'certificate_number': ('证书编号','证书号码','平台证书编号'),
 'status': ('证书状态','登记状态','状态','页面显示状态','公告状态','证书状态_列表'),
 'industry': ('所属行业','行业分类','数据所属行业分类','一级行业名称','数据所属国民经济行业'),
}
# Review each field explicitly. Free-form/sample, contact, address, identity,
# attachment and authentication fields must never be returned by this preview.
DETAIL_FIELDS = {
 'beijing': {
  '数据来源':'数据来源', '详情.sourceName':'数据来源说明', '详情.format':'数据格式',
  '详情.formationTime':'数据形成时间', '详情.frequency':'更新频率',
  '详情.industry':'所属行业', '详情.num':'数据规模', '详情.unit':'数据单位',
  '详情.certificateType':'证书类型', '详情.publicBeginTime':'公示开始时间',
  '详情.publicEndTime':'公示结束时间', '详情.validTime':'有效期',
  '详情.depositPlatform':'存证平台', '详情.depositType':'存证类型',
  '详情.algorithmRule':'加工算法或规则',
  '详情.applicationScenarios':'应用场景',
 },
 'fujian': {
  '数据来源名称':'数据来源', '一级行业名称':'一级行业', '二级行业名称':'二级行业',
  '更新频率名称':'更新频率', '案件.applyDate':'申请日期', '案件.applyNo':'申请号',
  '案件.caseDissentStart':'异议开始时间', '案件.caseDissentEnd':'异议结束时间',
  '案件.caseNoticeStart':'公告开始时间', '案件.caseNoticeEnd':'公告结束时间',
  '数据.dataFormat':'数据格式', '数据.dataFormingDate':'数据形成时间',
  '数据.dataScale':'数据规模', '数据.dataUnit':'数据单位',
  '数据.dataStorageType':'数据存储类型', '证书.authDate':'发证日期',
  '证书.certificateNo':'证书编号', '证书.expireDate':'证书有效期',
  '证书.regNo':'登记编号', '存证.saveOrg':'存证机构', '存证.saveTime':'存证时间',
  '存证.saveType':'存证类型', '存证.saveStatus':'存证状态',
  '数据.dataApplyPurpose':'数据用途', '数据.dataAppScene':'应用场景',
  '数据.dataDesc':'数据描述', '数据.dataCollect':'数据采集方式',
  '数据.dataProcRule':'数据加工规则', '数据.dataSourceDesc':'数据来源说明',
  '数据.dataStructureDesc':'数据结构说明',
 },
}
PRIVATE_VALUE = re.compile(r'(?i)(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)|(?<!\d)\d{17}[\dXx](?!\w)|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|联系人|联系电话|联系方式|身份证|住址|联系地址|详细地址|(?:https?://|javascript:)|#(?:pdf|docx?|xlsx?|zip)(?:&|$)')

# These are the source's descriptive fields, not its attachments, samples,
# subject details, internal IDs, or authentication material.
DETAIL_FIELDS.update({
 'shenzhen': {'数据来源':'数据来源', '数据格式':'数据格式', '数据规模':'数据规模',
  '更新频率':'更新频率', '数据简介':'数据简介', '应用场景':'应用场景', '处理规则':'加工规则',
  '存证平台':'存证平台', '公示开始时间':'公示开始时间', '公示结束时间':'公示结束时间',
  '证书有效期至':'证书有效期至'},
 'tianjin': {'数据来源':'数据来源', '详情.data_format':'数据格式', '数据规模':'数据规模',
  '更新频次':'更新频率', '存证平台':'存证平台', '详情.data_algorithmic_rule':'加工规则',
  '详情.data_applicability':'应用场景', '详情.data_publicity_date':'公示开始时间',
  '详情.data_publicity_end_date':'公示结束时间', '所属行业':'所属行业',
  '应用场景':'应用场景', '算法规则简要说明':'加工规则', '存证公证情况':'存证情况',
  '登记机构':'登记机构'},
 'hunan': {'详情.dataSource':'数据来源', '详情.dataSize':'数据规模', '详情.updateFrequency':'更新频率',
  '详情.summary':'数据简介', '详情.dataScene':'应用场景', '详情.dataRule':'加工规则',
  '详情.publicityDate':'公示开始时间', '详情.publicityEndDate':'公示结束时间'},
 'shaanxi': {'详情.dataFormat':'数据格式', '详情.dataVolume':'数据规模',
  '详情.dataUpdateFrequency':'更新频率', '详情.dataIntroduct':'数据简介',
  '详情.collectRules':'采集规则', '详情.applyScenarios':'应用场景',
  '详情.pubStartTime':'公示开始时间', '详情.pubEndTime':'公示结束时间',
  '详情.certEndDate':'证书有效期至', '详情.economicIndustry1Name':'所属行业'},
 'shanghai': {'产品类型':'数据产品类型', '公示结束日期':'公示结束日期',
  'productInformation':'数据产品摘要'},
})
_ADDITIONAL_SOURCES = {'shenzhen', 'tianjin', 'hunan', 'shaanxi', 'shanghai'}
_PRIVATE_KEY = re.compile(r'(?i)联系人|联系电话|联系方式|邮箱|电话|手机|证件|身份证|地址|法定代表人|邮政编码|contacts?name|contacts?phone|mobile|email|address|idcard|legalperson')
_PRIVATE_EXTRA = re.compile(r'(?i)电话|手机|邮箱|邮编|邮政编码|联系人|联络人|证件|身份证|住址|地址|住宅|门牌|(?:[省市区县镇乡街道]{1}[^，。；\n]{0,20}(?:路|街|巷|号|栋|室))|(?<![A-Za-z0-9])[0-9A-Z]{18}(?![A-Za-z0-9])')
_EMPTY = {'', '-', '--', 'none', 'null', 'nan', '无', '暂无', '未提供', '未填写'}

def _private_values(raw):
    """Find known contact details without returning them or storing them elsewhere."""
    result = set()
    for key, value in raw.items():
        if _PRIVATE_KEY.search(str(key)) and isinstance(value, (str, int)):
            value = str(value).strip()
            if len(value) >= 2 and value.lower() not in _EMPTY:
                result.add(value.casefold())
    return result

def public_detail_fields(code, raw):
    fields=[]
    private_values = _private_values(raw) if code in _ADDITIONAL_SOURCES else set()
    for key,label in DETAIL_FIELDS.get(code,{}).items():
        value = raw.get(key)
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            continue
        v=text(value)
        if v.lower() in _EMPTY or PRIVATE_VALUE.search(v):
            continue
        if code in _ADDITIONAL_SOURCES and (_PRIVATE_EXTRA.search(v) or any(x in v.casefold() for x in private_values)):
            continue
        fields.append({'label':label,'value':v})
    return fields
# Only real detail page URLs, not list pages or API endpoints. Per-source query keys are explicit.
LINKS = {
 'tianjin': ('详情页面', 'dengji.tjippc.cn', '/xxgg_nr', {'id'}),
 'anhui': ('详情页链接','ip.ah-amr.cn','/registerAnnouncementDetail',{'id','state'}),
 'shandong': ('详情URL','sddip.com','/djgg/publicDetails/',set()),
 'shanxi': ('详情页URL','zwfwpt.sxzwfw.gov.cn','/licensesDetails',{'licenseCode'}),
 'guangdong': ('详情页','data.gpic.gd.cn','/dataStorage/credentialInfo.jhtml',{'no'}),
 'shenzhen': ('详情页URL','sjdj.sist.org.cn','/cqdjCms/detail/certdetail.html',{'id'}),
 'zhejiang': ('详情页URL','www.zjip.org.cn','/home/announce/trends/',set()),
 'hunan': ('详情页','zspt.hunandex.com','/notice',{'registerNo'}),
 'shaanxi': ('详情页链接','data.snippc.com','/registrationPublicity',{'id'}),
}

def detail_url(code, raw):
    if code == 'jiangsu':
        try:
            u=urlsplit(text(raw.get('详情页URL')))
            route, _, query=u.fragment.partition('?')
            params=dict(parse_qsl(query,keep_blank_values=True))
            if (u.scheme=='https' and u.hostname=='dataip.jsipp.cn' and not u.username and not u.password
                    and route=='/changeDetialCertical' and params.get('id')==text(raw.get('source_id'))):
                selected=[(k,params[k]) for k in ('pType','cType','id') if params.get(k)]
                return urlunsplit((u.scheme,u.netloc,'/', '',route+'?'+urlencode(selected)))
        except ValueError:
            pass
        return ''
    if code == 'hebei':
        key=text(raw.get('source_id')); kind=text(raw.get('证书类型'))
        if re.fullmatch(r'[a-fA-F0-9]{32}',key) and kind:
            return 'https://dataip.hebamr.cn/#/changeDetialCertical?'+urlencode({'pType':kind,'cType':kind,'id':key})
        return ''
    if code == 'hubei':
        key=text(raw.get('source_id'))
        if re.fullmatch(r'[A-Za-z0-9-]{10,80}',key):
            return 'https://dpr.hubei-data.com/publicity/'+quote(key,safe='-')
        return ''
    if code == 'tianjin':
        try:
            u=urlsplit(text(raw.get('详情页面')))
            official_routes = {
                '/tjDataCheck/dataStorage/noticeInfo.jhtml': ('id', '天津公示编号'),
                '/tjDataCheck/dataStorage/credentialInfo.jhtml': ('no', '天津证书编号'),
            }
            if u.scheme == 'https' and u.netloc == 'dipr.tjipe.cn' and u.path in official_routes:
                parameter, field = official_routes[u.path]
                expected = text(raw.get(field))
                if re.fullmatch(r'[A-Za-z0-9-]{1,80}', expected) and parse_qsl(u.query) == [(parameter, expected)]:
                    return urlunsplit((u.scheme, u.netloc, u.path, urlencode({parameter: expected}), ''))
            if (u.scheme=='https' and u.hostname=='zscq.tpre.cn' and not u.username and not u.password
                    and u.path.startswith('/IP/Notice/Detail/')):
                return urlunsplit((u.scheme,u.netloc,u.path,'',''))
        except ValueError:
            pass
    if code == 'shenzhen':
        try:
            u=urlsplit(text(raw.get('详情页URL')))
            route, _, query=u.fragment.partition('?')
            params=dict(parse_qsl(query,keep_blank_values=True))
            if (u.scheme=='https' and u.hostname=='sjdj.sist.org.cn' and not u.username and not u.password
                    and u.path=='/cqdj/' and route=='/zsxq' and params.get('id')==text(raw.get('source_id'))):
                return urlunsplit((u.scheme,u.netloc,u.path,'',u.fragment))
        except ValueError:
            pass
    spec = LINKS.get(code)
    if not spec: return ''
    field, host, prefix, allowed = spec
    try:
        u = urlsplit(text(raw.get(field)))
        if u.scheme not in ('http', 'https') or u.hostname != host or u.username or u.password or not u.path.startswith(prefix): return ''
        query = [(k,v) for k,v in parse_qsl(u.query, keep_blank_values=True) if k in allowed]
        if allowed and not query: return ''
        return urlunsplit((u.scheme,u.netloc,u.path,urlencode(query),''))
    except ValueError:
        return ''

def value(raw, names):
    return next((text(raw.get(name)) for name in names if text(raw.get(name))), '')

def record(code, raw):
    name,parent = SOURCES[code]
    result = {k:value(raw,names) for k,names in FIELDS.items()}
    day = result['registered_on']
    match = re.search(r'(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})',day)
    try: result['registered_on'] = date(*map(int,match.groups())).isoformat() if match else ''
    except ValueError: result['registered_on'] = ''
    visible = value(raw, ('当前可见',)).lower()
    result.update({'id':code+':'+text(raw.get(SOURCE_KEYS[code])), 'source':code, 'region':name,'parent':parent,
                   'source_url':detail_url(code,raw), 'visible':visible not in ('否','false','0','不可见')})
    return result

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

# =====================================================================
# 1. DataIP Industry -> GB/T 4754 (20 Standard Sections A - T)
# =====================================================================

GB_INDUSTRY_SECTIONS: Dict[str, str] = {
    "A": "农、林、牧、渔业",
    "B": "采矿业",
    "C": "制造业",
    "D": "电力、热力、燃气及水生产和供应业",
    "E": "建筑业",
    "F": "批发和零售业",
    "G": "交通运输、仓储和邮政业",
    "H": "住宿和餐饮业",
    "I": "信息传输、软件和信息技术服务业",
    "J": "金融业",
    "K": "房地产业",
    "L": "租赁和商务服务业",
    "M": "科学研究和技术服务业",
    "N": "水利、环境和公共设施管理业",
    "O": "居民服务、修理和其他服务业",
    "P": "教育",
    "Q": "卫生和社会工作",
    "R": "文化、体育和娱乐业",
    "S": "公共管理、社会保障和社会组织",
    "T": "国际组织",
}

GB_SECTION_ORDER: List[str] = list(GB_INDUSTRY_SECTIONS.keys())

_NAME_TO_GB_CODE: Dict[str, str] = {name: code for code, name in GB_INDUSTRY_SECTIONS.items()}
# Verified real typo/truncation aliases observed in Beijing & Tianjin records
_NAME_TO_GB_CODE.update(
    {
        "信息传输、软件和信息技术服务": "I",  # Beijing missing trailing "业"
        "租赁和商业服务业": "L",  # Beijing/Tianjin "商务" typo as "商业"
        "公共管理、社会保障和社会组织业": "S",
        "教育业": "P",
    }
)

_GB_CODE_PREFIX_RE = re.compile(r"^([A-T])\s*\d{2}(?:\s+|$|[^\u4e00-\u9fffA-Za-z0-9])")


def _match_gb_name(segment: str) -> Optional[Tuple[str, str]]:
    s = segment.strip().strip("/").strip()
    if not s:
        return None
    m = _GB_CODE_PREFIX_RE.match(s)
    if m:
        code = m.group(1)
        return (code, GB_INDUSTRY_SECTIONS[code])
    code = _NAME_TO_GB_CODE.get(s)
    if code:
        return (code, GB_INDUSTRY_SECTIONS[code])
    return None


def normalize_industry_labels(raw_industry: Any) -> List[Tuple[str, str]]:
    """Map a raw DataIP industry string to one or more GB/T 4754 section (code, name) tuples.

    Supports:
    - Direct GB/T 4754 section names (Zhejiang, Fujian, Anhui, etc.)
    - Code-prefixed major classes like 'M74 专业技术服务业' (Guangdong, Tianjin)
    - Slash-separated hierarchies like '制造业 / 专用设备制造业' (Shandong, Shenzhen, Beijing)
    - Comma-separated hierarchies (Tianjin: only segment 0 is a GB section)
    - Multi-label comma-separated selections (Shandong: multiple GB sections split as multi-label)
    - Empty values and lone '/' return [] (treated as undisclosed/invalid)
    """
    if raw_industry is None:
        return []
    text = str(raw_industry).strip()
    if not text or text == "/":
        return []

    # 1. Direct code prefix or exact match
    direct = _match_gb_name(text)
    if direct:
        return [direct]

    # 2. Split on '/' (hierarchy delimiter in Shandong/Shenzhen/Beijing)
    slash_parts = [p.strip() for p in text.split("/") if p.strip()]
    if not slash_parts:
        return []

    results: List[Tuple[str, str]] = []
    seen: set[str] = set()

    def _add(pair: Optional[Tuple[str, str]]) -> None:
        if pair and pair[0] not in seen:
            seen.add(pair[0])
            results.append(pair)

    # Check head segment (comma-separated may be Shandong multi-select or Tianjin hierarchy)
    head = slash_parts[0]
    head_exact = _match_gb_name(head)
    if head_exact:
        _add(head_exact)
    else:
        for seg in re.split(r"[,，;；]", head):
            _add(_match_gb_name(seg))

    # Handle rare Shandong format like "A / A , B" where secondary GB sections appear after '/'
    if len(slash_parts) > 1 and ("," in slash_parts[1] or "，" in slash_parts[1]):
        tail_segs = [s.strip() for s in re.split(r"[,，;；]", slash_parts[1]) if s.strip()]
        for seg in tail_segs:
            _add(_match_gb_name(seg))

    return results


# =====================================================================
# 2. AI4S Brief Source / Channel Cleaning
# =====================================================================

CHANNEL_MEDIA = "国内监测媒体与公众号"
CHANNEL_ACADEMIC = "学术期刊与预印本"
CHANNEL_GOV_STD = "国内外政府与标准组织"
CHANNEL_OTHER = "其他与未标注"

BRIEF_CHANNELS: List[str] = [
    CHANNEL_MEDIA,
    CHANNEL_ACADEMIC,
    CHANNEL_GOV_STD,
    CHANNEL_OTHER,
]

_WRAPPER_PATTERNS = (
    re.compile(r'^(?:微信公众号|微信公众平台|公众号|新浪财经|网易号|澎湃号|搜狐号)\s*[“"\'「『《](.+?)[”"\'」』》]$'),
    re.compile(r'^(?:微信公众号|微信公众平台|公众号)\s*[:：]?\s*(.+)$'),
)

_URL_IN_TEXT_RE = re.compile(r"(?:https?\s*[:：]//\s*)+([^\s;；,，]+)", re.IGNORECASE)

_SOURCE_EXACT_ALIASES: Dict[str, Tuple[str, str]] = {
    # Core monitored accounts
    "新智元": ("新智元", CHANNEL_MEDIA),
    "机器之心": ("机器之心", CHANNEL_MEDIA),
    "scienceai": ("ScienceAI", CHANNEL_MEDIA),
    "上海人工智能实验室": ("上海人工智能实验室", CHANNEL_MEDIA),
    "深势科技": ("深势科技 DP Technology", CHANNEL_MEDIA),
    "深势科技 dp technology": ("深势科技 DP Technology", CHANNEL_MEDIA),
    "量子位": ("量子位", CHANNEL_MEDIA),
    "之江实验室": ("之江实验室", CHANNEL_MEDIA),
    # OCR / typo fixes verified from DB
    "可信ai评测": ("可信AI评测", CHANNEL_MEDIA),
    "可信al评测": ("可信AI评测", CHANNEL_MEDIA),
    "人工智能产业发展联盟aiia": ("中国人工智能产业发展联盟（AIIA）", CHANNEL_GOV_STD),
    "人工智能产业发展联盟alia": ("中国人工智能产业发展联盟（AIIA）", CHANNEL_GOV_STD),
    "中国人工智能产业发展联盟aiia": ("中国人工智能产业发展联盟（AIIA）", CHANNEL_GOV_STD),
    # Academic names
    "arxiv": ("arXiv", CHANNEL_ACADEMIC),
    "nature": ("Nature 系列期刊", CHANNEL_ACADEMIC),
    "science": ("Science 系列期刊", CHANNEL_ACADEMIC),
    # Standards & Government bodies
    "工信部人工智能标准化技术委员会": ("工信部人工智能标准化技术委员会", CHANNEL_GOV_STD),
    "人工智能标准化 sc42": ("ISO/IEC SC42 人工智能标准化", CHANNEL_GOV_STD),
    "ieee官网": ("IEEE 标准组织", CHANNEL_GOV_STD),
    "nist官网": ("美国国家标准与技术研究院（NIST）", CHANNEL_GOV_STD),
    "全国标准信息公共服务平台": ("全国标准信息公共服务平台", CHANNEL_GOV_STD),
    "中国电子技术标准化研究院": ("中国电子技术标准化研究院", CHANNEL_GOV_STD),
    "中国标准化研究院": ("中国标准化研究院", CHANNEL_GOV_STD),
    "中国标准化": ("中国标准化", CHANNEL_GOV_STD),
    "中国信通院caict": ("中国信通院（CAICT）", CHANNEL_GOV_STD),
    "中国互联网协会": ("中国互联网协会", CHANNEL_GOV_STD),
    "市场监管总局": ("国家市场监管总局", CHANNEL_GOV_STD),
    "国际电信联盟": ("国际电信联盟（ITU）", CHANNEL_GOV_STD),
    "智能计算标准化": ("智能计算标准化", CHANNEL_GOV_STD),
    "知识工程标准化": ("知识工程标准化", CHANNEL_GOV_STD),
    "stm官方公告": ("国际 STM 出版协会", CHANNEL_GOV_STD),
    "杭州市余杭区政府": ("杭州市余杭区政府", CHANNEL_GOV_STD),
    "数字中国建设峰会": ("数字中国建设峰会", CHANNEL_GOV_STD),
    # Domestic / global tech media & org blogs
    "智猩猩": ("智猩猩", CHANNEL_MEDIA),
    "极客开源": ("极客开源", CHANNEL_MEDIA),
    "深度学习与nlp": ("深度学习与NLP", CHANNEL_MEDIA),
    "科技行者": ("科技行者", CHANNEL_MEDIA),
    "上观新闻": ("上观新闻", CHANNEL_MEDIA),
    "至顶ai实验室": ("至顶AI实验室", CHANNEL_MEDIA),
    "中国光谷": ("中国光谷", CHANNEL_MEDIA),
    "新华网": ("新华网", CHANNEL_MEDIA),
    "中国新闻网": ("中国新闻网", CHANNEL_MEDIA),
    "中国经济网": ("中国经济网", CHANNEL_MEDIA),
    "搜狐网": ("搜狐网", CHANNEL_MEDIA),
    "腾讯网": ("腾讯网", CHANNEL_MEDIA),
    "reuters 报道": ("路透社（Reuters）", CHANNEL_MEDIA),
    "deepmind blog": ("Google DeepMind", CHANNEL_MEDIA),
    "deepseek": ("DeepSeek", CHANNEL_MEDIA),
    "智谱": ("智谱 AI", CHANNEL_MEDIA),
    "百度智能云": ("百度智能云", CHANNEL_MEDIA),
    "国网浙江电科院": ("国网浙江电科院", CHANNEL_MEDIA),
}


def _extract_domain(url_text: str) -> str:
    if not url_text:
        return ""
    s = url_text.strip()
    m = _URL_IN_TEXT_RE.search(s)
    if m:
        candidate = "https://" + m.group(1)
    else:
        candidate = s
    try:
        parsed = urlparse(candidate)
        host = (parsed.netloc or "").lower().strip()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def _map_domain_to_source(domain: str, full_url: str = "") -> Optional[Tuple[str, str]]:
    if not domain:
        return None
    d = domain.lower()
    url_low = (full_url or "").lower()

    if d == "arxiv.org" or d.endswith(".arxiv.org"):
        return ("arXiv", CHANNEL_ACADEMIC)
    if d == "nature.com" or d.endswith(".nature.com"):
        return ("Nature 系列期刊", CHANNEL_ACADEMIC)
    if d == "science.org" or d.endswith(".science.org") or ("10.1126/sci" in url_low):
        return ("Science 系列期刊", CHANNEL_ACADEMIC)
    if d in {"doi.org", "sciencedirect.com", "iopscience.iop.org"} or d.endswith(".springer.com"):
        return ("国际学术期刊（DOI/出版商）", CHANNEL_ACADEMIC)

    if d == "mp.weixin.qq.com":
        return ("微信公众号（未标注号名）", CHANNEL_MEDIA)
    if d.endswith("shlab.org.cn"):
        return ("上海人工智能实验室", CHANNEL_MEDIA)
    if d.endswith("zhejianglab.org"):
        return ("之江实验室", CHANNEL_MEDIA)

    if d == "energy.gov" or d.endswith(".energy.gov") or d in {"anl.gov", "lbl.gov", "elements.lbl.gov"}:
        return ("美国能源部及国家实验室（DOE）", CHANNEL_GOV_STD)
    if (
        d.endswith(".ec.europa.eu")
        or d == "ec.europa.eu"
        or d.endswith(".europa.eu")
        or d == "lumi-supercomputer.eu"
        or d == "horizon-europe.gouv.fr"
    ):
        return ("欧盟官方及科研计划（EU/EC）", CHANNEL_GOV_STD)
    if d in {
        "whitehouse.gov",
        "commerce.gov",
        "nsf.gov",
        "nist.gov",
        "war.gov",
        "media.defense.gov",
    } or d.endswith(".house.gov") or d.endswith(".navy.mil"):
        return ("美国政府与联邦机构", CHANNEL_GOV_STD)
    if d == "gov.uk" or d.endswith(".gov.uk") or d == "ukri.org":
        return ("英国政府 / UKRI", CHANNEL_GOV_STD)
    if d.endswith(".gov.cn") or d in {"cas.cn", "ncsti.gov.cn", "bita.org.cn"}:
        return ("中国政府及部委机构", CHANNEL_GOV_STD)
    if d == "standards.ieee.org" or d.endswith(".ieee.org"):
        return ("IEEE 标准组织", CHANNEL_GOV_STD)
    if (
        d.endswith(".go.jp")
        or d.endswith(".gov.au")
        or d.endswith(".canada.ca")
        or d == "canada.ca"
        or d.endswith(".go.kr")
        or d == "korea.net"
        or d in {"bundesregierung.de", "hightech-agenda-deutschland.de", "un.org", "oecd.org", "nordicinnovation.org"}
        or d.endswith(".gov.ie")
        or d.endswith(".gov.in")
    ):
        return ("其他国家政府及国际组织", CHANNEL_GOV_STD)

    if d == "reuters.com":
        return ("路透社（Reuters）", CHANNEL_MEDIA)
    if d == "blog.google":
        return ("Google / DeepMind", CHANNEL_MEDIA)
    if d in {"news.cn", "cnr.cn", "tech.cnr.cn", "news.sciencenet.cn", "ce.cn", "adimg.ce.cn"}:
        return ("国内官方及科技媒体", CHANNEL_MEDIA)
    if d in {"scale.com", "meritalk.com", "sciencebusiness.net", "eubusiness.com", "japantimes.co.jp", "nippon.com"}:
        return ("国际科技与产业媒体", CHANNEL_MEDIA)
    if d in {"sohu.com", "163.com", "finance.sina.com.cn", "news.qq.com", "techwalker.com", "hainwin.com"}:
        return ("国内综合资讯平台", CHANNEL_MEDIA)

    return (d, CHANNEL_OTHER)


def normalize_brief_source(
    source_name: Any,
    source_url: Any = None,
    dynamic_aliases: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Normalize a brief item's source_name + source_url into canonical name and channel group."""
    raw_name = str(source_name or "").strip()
    raw_url = str(source_url or "").strip()

    cleaned = raw_name
    # Strip WeChat/media wrapper quotes
    for pat in _WRAPPER_PATTERNS:
        m = pat.match(cleaned)
        if m:
            cleaned = m.group(1).strip()
            break
    cleaned = cleaned.strip('“”"\'「」『』 ')

    # Check if source_name itself is actually a URL
    is_url_in_name = bool(cleaned and _URL_IN_TEXT_RE.search(cleaned))
    if cleaned and not is_url_in_name:
        key_low = cleaned.lower()
        if dynamic_aliases and key_low in dynamic_aliases:
            canonical = dynamic_aliases[key_low]
            return {"name": canonical, "channel": CHANNEL_MEDIA, "raw": raw_name}
        hit = _SOURCE_EXACT_ALIASES.get(key_low)
        if hit:
            return {"name": hit[0], "channel": hit[1], "raw": raw_name}
        # Heuristic channel classification for remaining named sources
        if any(kw in cleaned for kw in ("标准", "政府", "委", "局", "部", "联盟", "协会", "研究院", "ITU", "ISO", "IEEE", "NIST")):
            return {"name": cleaned, "channel": CHANNEL_GOV_STD, "raw": raw_name}
        if any(kw in cleaned for kw in ("网", "新闻", "媒体", "报道", "实验室", "科技", "AI", "评测", "开源", "智能")):
            return {"name": cleaned, "channel": CHANNEL_MEDIA, "raw": raw_name}
        return {"name": cleaned, "channel": CHANNEL_OTHER, "raw": raw_name}

    # Fallback: extract domain from URL in source_name or source_url
    url_candidate = cleaned if is_url_in_name else raw_url
    domain = _extract_domain(url_candidate)
    if domain:
        mapped = _map_domain_to_source(domain, url_candidate)
        if mapped:
            return {"name": mapped[0], "channel": mapped[1], "raw": raw_name or raw_url}

    return {"name": "未标注来源", "channel": CHANNEL_OTHER, "raw": raw_name or raw_url}


# =====================================================================
# 3. AI4S Paper Institution Extraction & Per-Paper Deduplication
# =====================================================================

_GEO_PAREN_RE = re.compile(r"[（(][^（）()]*?(?:中国|美国|英国|德国|法国|日本|瑞士|新加坡|加拿大|澳大利亚|波兰|亚美尼亚|上海|北京|杭州|南京|合肥|烟台|剑桥|纽约|匹兹堡|马萨诸塞|华沙)[^（）()]*?[）)]")
_GEO_COMMA_TAIL_RE = re.compile(r"[，,]\s*(?:中国|美国|英国|德国|法国|日本|瑞士|新加坡|北京|上海|杭州|广州|深圳|南京|合肥|烟台|剑桥|纽约|华沙|埃里温|什布普|马萨诸塞).*$")
_LEADING_GEO_RE = re.compile(
    r"^(?:中国(?!(?:科学|药科|海洋|人民|农业|政法|传媒|地质|石油|矿业|美术|音乐|戏曲|计量|民航))|美国(?:印第安纳州西拉斐特)?|英国|德国|法国|日本(?:仙台)?|瑞士(?:卢加诺)?|新加坡|荷兰|意大利|澳大利亚|以色列|印度(?:旁遮普邦莫哈里)?|孟加拉国|北京(?=(?:清华大学|北京大学|深势科技)))+"
)

_NOISE_FRAGMENTS = {
    "中国",
    "北京",
    "上海",
    "新加坡",
    "德国",
    "法国",
    "美国",
    "烟台",
    "剑桥",
    "南京",
    "合肥",
    "杭州",
    "广州",
    "深圳",
    "scms",
    "scam",
    "ccsb",
    "信息枢纽",
    "独立研究者",
    "北京独立研究员",
    "前沿基础研究中心",
    "科学数据枢纽研究中心",
    "计算物理科学研究所",
    "表面物理国家重点实验室",
    "目标认知与应用技术国家重点实验室",
    "先进化学工程人工智能重点实验室",
    "化工与低碳技术国家重点实验室",
    "教育部癌变与癌症侵袭重点实验室",
    "教育部计算物理科学重点实验室",
    "教育部前沿脑科学中心",
    "教育部人工智能重点实验室",
    "前沿科学中心",
    "脑科学研究所",
    "医学蛋白质组学国家重点实验室",
    "国家核物理与技术重点实验室",
    "精密与智能化学国家重点实验室",
    "肝癌研究所及复杂表型遗传与发展国家重点实验室",
    "广东省结构与基本相互作用物质基础研究卓越中心",
    "广东省核科学重点实验室",
}

# Ordered prefix/substring rules reflecting approved Phase 0 granularity:
# - CAS institutes kept at institute level (e.g. 中国科学院理论物理研究所)
# - Independent cross-region legal campuses kept distinct (港科大广州 / 港中大深圳)
# - Tsinghua SIGS merged into 清华大学
# - Tech giant labs merged into parent company (阿里巴巴 / 华为 / 腾讯 / 字节跳动)
_EXACT_OR_PREFIX_INST_RULES: List[Tuple[re.Pattern, str]] = [
    # Independent cross-region campuses (check BEFORE parent university!)
    (re.compile(r"^香港科技大学[（(]广州[）)]"), "香港科技大学（广州）"),
    (re.compile(r"^香港中文大学[（(]深圳[）)]"), "香港中文大学（深圳）"),
    # Parent universities & flagship labs
    (re.compile(r"^上海人工智能实验室"), "上海人工智能实验室"),
    (re.compile(r"^之江实验室"), "之江实验室"),
    (re.compile(r"(?:^北京)?深势科技"), "深势科技"),
    (re.compile(r"^(?:北京人工智能科学研(?:究院|究所)|人工智能科学研究所|AI for Science Institute)"), "北京科学智能研究院（AISI）"),
    (re.compile(r"^清华大学"), "清华大学"),
    (re.compile(r"^北京大学"), "北京大学"),
    (re.compile(r"^(?:上海交通大学|张江先进研究院[（(]上海交通大学[）)])"), "上海交通大学"),
    (re.compile(r"^复旦大学"), "复旦大学"),
    (re.compile(r"^浙江大学"), "浙江大学"),
    (re.compile(r"^中国科学技术大学"), "中国科学技术大学"),
    (re.compile(r"^南京大学"), "南京大学"),
    (re.compile(r"^同济大学"), "同济大学"),
    (re.compile(r"^哈尔滨工业大学"), "哈尔滨工业大学"),
    (re.compile(r"^北京航空航天大学"), "北京航空航天大学"),
    (re.compile(r"^香港科技大学"), "香港科技大学"),
    (re.compile(r"^香港中文大学"), "香港中文大学"),
    (re.compile(r"^香港理工大学"), "香港理工大学"),
    (re.compile(r"^香港大学"), "香港大学"),
    (re.compile(r"^武汉大学"), "武汉大学"),
    (re.compile(r"^华东师范大学"), "华东师范大学"),
    (re.compile(r"^华东理工大学"), "华东理工大学"),
    (re.compile(r"^北京邮电大学"), "北京邮电大学"),
    (re.compile(r"^北京师范大学"), "北京师范大学"),
    (re.compile(r"^中山大学"), "中山大学"),
    (re.compile(r"^天津大学"), "天津大学"),
    (re.compile(r"^西湖大学"), "西湖大学"),
    (re.compile(r"^上海大学"), "上海大学"),
    (re.compile(r"^上海科技大学"), "上海科技大学"),
    (re.compile(r"^深圳先进技术大学"), "深圳理工大学"),
    (re.compile(r"^中国海洋大学"), "中国海洋大学"),
    (re.compile(r"^合肥工业大学"), "合肥工业大学"),
    (re.compile(r"^华中科技大学"), "华中科技大学"),
    (re.compile(r"^四川大学"), "四川大学"),
    (re.compile(r"^东北大学"), "东北大学"),
    (re.compile(r"^南开大学"), "南开大学"),
    (re.compile(r"^兰州大学"), "兰州大学"),
    (re.compile(r"^重庆大学"), "重庆大学"),
    (re.compile(r"^华南师范大学"), "华南师范大学"),
    (re.compile(r"^中国药科大学"), "中国药科大学"),
    (re.compile(r"^澳门大学"), "澳门大学"),
    (re.compile(r"^澳门科技大学"), "澳门科技大学"),
    (re.compile(r"^中国人民大学"), "中国人民大学"),
    (re.compile(r"^宁波大学"), "宁波大学"),
    (re.compile(r"^中南大学"), "中南大学"),
    (re.compile(r"^西南交通大学"), "西南交通大学"),
    (re.compile(r"^北京交通大学"), "北京交通大学"),
    (re.compile(r"^新加坡国立大学"), "新加坡国立大学"),
    (re.compile(r"^南洋理工大学"), "南洋理工大学"),
    (re.compile(r"^麻省理工学院"), "麻省理工学院"),
    (re.compile(r"^卡内基[·.]?梅隆大学"), "卡内基梅隆大学"),
    (re.compile(r"^约翰斯[·.]?霍普金斯大学"), "约翰斯·霍普金斯大学"),
    (re.compile(r"^苏黎世联邦理工学院"), "苏黎世联邦理工学院"),
    (re.compile(r"^洛桑联邦理工学院"), "洛桑联邦理工学院"),
    (re.compile(r"^苏黎世大学"), "苏黎世大学"),
    (re.compile(r"^剑桥大学"), "剑桥大学"),
    (re.compile(r"^牛津大学"), "牛津大学"),
    (re.compile(r"^伦敦国王学院"), "伦敦国王学院"),
    (re.compile(r"^杜克大学"), "杜克大学"),
    (re.compile(r"^加州理工学院"), "加州理工学院"),
    (re.compile(r"^加州大学洛杉矶分校"), "加州大学洛杉矶分校"),
    (re.compile(r"^加州大学河滨分校"), "加州大学河滨分校"),
    (re.compile(r"^宾夕法尼亚州立大学"), "宾夕法尼亚州立大学"),
    (re.compile(r"^德克萨斯大学奥斯汀分校"), "德克萨斯大学奥斯汀分校"),
    (re.compile(r"^威斯康星大学麦迪逊分校"), "威斯康星大学麦迪逊分校"),
    (re.compile(r"^马萨诸塞大学阿姆赫斯特分校"), "马萨诸塞大学阿姆赫斯特分校"),
    (re.compile(r"^马里兰大学巴尔的摩县分校"), "马里兰大学巴尔的摩县分校"),
    (re.compile(r"^韩国科学技术院"), "韩国科学技术院（KAIST）"),
    (re.compile(r"^高丽大学"), "高丽大学"),
    (re.compile(r"^京都大学"), "京都大学"),
    (re.compile(r"^东京大学"), "东京大学"),
    (re.compile(r"^岐阜大学"), "岐阜大学"),
    (re.compile(r"^代尔夫特理工大学"), "代尔夫特理工大学"),
    (re.compile(r"^卡尔斯鲁厄理工学院"), "卡尔斯鲁厄理工学院"),
    (re.compile(r"^柏林工业大学"), "柏林工业大学"),
    (re.compile(r"^汉堡大学"), "汉堡大学"),
    (re.compile(r"^墨尔本大学"), "墨尔本大学"),
    (re.compile(r"^匹兹堡大学"), "匹兹堡大学"),
    (re.compile(r"^华沙大学"), "华沙大学"),
    (re.compile(r"^谢菲尔德大学"), "谢菲尔德大学"),
    (re.compile(r"^格赖夫斯瓦尔德大学"), "格赖夫斯瓦尔德大学"),
    (re.compile(r"^帕维亚大学"), "帕维亚大学"),
    (re.compile(r"^伯尔尼大学"), "伯尔尼大学"),
    (re.compile(r"^日内瓦大学"), "日内瓦大学"),
    (re.compile(r"^阿里尔大学"), "阿里尔大学"),
    (re.compile(r"^梨花女子大学"), "梨花女子大学"),
    (re.compile(r"^勃兰登堡工业技术大学"), "勃兰登堡工业技术大学"),
    (re.compile(r"^萨瓦-蒙布朗大学"), "萨瓦-蒙布朗大学"),
    # Tech giants -> parent company
    (re.compile(r"阿里巴巴"), "阿里巴巴"),
    (re.compile(r"^华为"), "华为"),
    (re.compile(r"^腾讯"), "腾讯"),
    (re.compile(r"^字节跳动"), "字节跳动"),
    (re.compile(r"^万华化工"), "万华化学"),
    (re.compile(r"^国家电网"), "国家电网"),
    (re.compile(r"^Stellantis", re.IGNORECASE), "Stellantis"),
    (re.compile(r"^LGAI", re.IGNORECASE), "LG AI Research"),
    # CAS: keep at institute level!
    (re.compile(r"^(中国科学院大学)"), "中国科学院大学"),
    (re.compile(r"^(中国科学院[\u4e00-\u9fff]{2,14}?(?:研究所|研究院))"), "__CAS_MATCH__"),
    (re.compile(r"^中国科学院$"), "中国科学院"),
]

_GENERIC_UNIV_RE = re.compile(
    r"^([\u4e00-\u9fffA-Za-z·\-]{2,20}?(?:大学(?:[\u4e00-\u9fff]{1,6}分校)?|理工学院|联邦理工学院))"
    r"(?:[\u4e00-\u9fffA-Za-z（）()·\-]*(?:学院|系|研究所|研究院|研究中心|实验室|中心|医院|学部|分院|研究生院|校区))$"
)


def _normalize_single_institution(token: str) -> Optional[str]:
    s = token.strip().strip("、,，;；.。 ")
    if not s:
        return None
    # Remove trailing geographic parentheses / commas
    s = _GEO_PAREN_RE.sub("", s).strip()
    s = _GEO_COMMA_TAIL_RE.sub("", s).strip()
    # Keep track if it's Japanese Tohoku University before stripping leading geo
    is_jp_tohoku = s.startswith("日本仙台东北大学")
    s = _LEADING_GEO_RE.sub("", s).strip()
    s = s.strip("、,，;；.。 ")
    if not s or len(s) <= 1:
        return None
    if s.lower() in _NOISE_FRAGMENTS or s in _NOISE_FRAGMENTS:
        return None
    if is_jp_tohoku:
        return "东北大学（日本）"

    # Handle special compound entries containing comma sub-items like "复旦大学生物医学科学研究所，人类表型组学研究所"
    if "，" in s and not s.startswith("中国科学院"):
        s = s.split("，", 1)[0].strip()

    for pat, target in _EXACT_OR_PREFIX_INST_RULES:
        m = pat.search(s)
        if m:
            if target == "__CAS_MATCH__":
                return m.group(1)
            return target

    # Generic university sub-department collapse
    gm = _GENERIC_UNIV_RE.match(s)
    if gm:
        return gm.group(1)

    if s.lower() in _NOISE_FRAGMENTS or s in _NOISE_FRAGMENTS:
        return None
    return s


def extract_paper_institutions(raw_inst: Any) -> List[str]:
    """Split and normalize a paper_institution string into deduplicated canonical institution names."""
    if not raw_inst:
        return []
    text = str(raw_inst).strip()
    if not text:
        return []

    # Split primarily on Chinese enumeration comma '、' and semicolons
    raw_tokens = re.split(r"[、;；]+", text)
    # Also handle rare ", AI for Science Institute" mixed separator
    expanded: List[str] = []
    for tok in raw_tokens:
        if ", AI for Science Institute" in tok:
            parts = tok.split(",")
            expanded.extend(parts)
        else:
            expanded.append(tok)

    deduped: List[str] = []
    seen: set[str] = set()
    for tok in expanded:
        norm = _normalize_single_institution(tok)
        if norm and norm not in seen:
            seen.add(norm)
            deduped.append(norm)
    return deduped


def build_institution_alias_map(rows: Iterable[Tuple[str, Any]]) -> Dict[str, str]:
    """Build lowercase alias -> canonical name map from `institutions` table rows."""
    alias_map: Dict[str, str] = {}
    for name, aliases_raw in rows:
        canon = str(name or "").strip()
        if not canon:
            continue
        alias_map[canon.lower()] = canon
        if isinstance(aliases_raw, list):
            for a in aliases_raw:
                al = str(a or "").strip()
                if al:
                    alias_map[al.lower()] = canon
        elif isinstance(aliases_raw, str) and aliases_raw.strip():
            s = aliases_raw.strip()
            try:
                import json

                parsed = json.loads(s)
                if isinstance(parsed, list):
                    for a in parsed:
                        al = str(a or "").strip()
                        if al:
                            alias_map[al.lower()] = canon
            except Exception:
                alias_map[s.lower()] = canon
    return alias_map

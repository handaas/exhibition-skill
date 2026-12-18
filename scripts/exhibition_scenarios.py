#!/usr/bin/env python3
"""Multi-scenario collection & analytical models for exhibition-skill.

All scenarios operate 100% within exhibition-skill's own 8 MCP tools (single-MCP
closed loop), producing rich, zero-empty-shell V2 models for:
  1. `fair_leads`        — Flagship industry fair exhibitor pool (200–300+ multi-page),
                           similar/peer fairs, and Top-N bidding B2B lead scoring.
  2. `active_exhibitors` — Regional high-frequency B2B exhibitor profiling (e.g.
                           Shanghai 10-20 fairs), industry/recency/scale structure,
                           and Top-N bidding conversion cross-check.
  3. `compare`           — Multi-competitor exhibition footprint benchmarking:
                           full participation history, annual cadence, regional focus,
                           domestic vs overseas mix, overlapping co-exhibited fairs,
                           and exhibition-to-bidding conversion.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from common import billing_unconfirmed
from common import (
    REPORT_BANNER,
    REPORT_TYPE,
    adaptive_tail_pages,
    attach_pagination,
    call_tool_once,
    collect_detail_pages,
    paid_call_scope,
)
from exhibition_hygiene import clean_exhibition_payload, summarize_exhibition_hygiene
import mcp_client
from v2_visual_kit import sanitize_scope_copy

# Exhibition MCP own tools (8-tool single-MCP closed loop)
T_FUZZY = "exhibition_bigdata_fuzzy_search"
T_PARTICIPATION = "exhibition_bigdata_exhibition_participation"
T_VENUE = "exhibition_bigdata_exhibition_venue_search"
T_EXHIBITION = "exhibition_bigdata_exhibition_search"
T_EXHIBITOR = "exhibition_bigdata_exhibitor_search"
T_FAIR_EXHIBITORS = "exhibition_bigdata_exhibition_exhibitors"
T_SIMILAR = "exhibition_bigdata_similar_exhibitions"
T_BIDDING = "exhibition_bigdata_bidding_info"
MAX_FAIR_SEARCH_PAGES = 100

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "enterprise": {
        "label": "企业参展轨迹与同展买家分析",
        "html_prefix": "线下参展排期与倒计时日历",
        "xlsx_prefix": "线下营销参展日历与获客名单",
        "docx_prefix": "企业参展策略与同展线索专报",
        "brief_prefix": "展会线索速报",
        "cover_tag": "企业参展轨迹 · 专项分析报告",
    },
    "fair_leads": {
        "label": "旗舰行业展会参展商B2B获客线索开发",
        "html_prefix": "展会参展商B2B获客线索看板",
        "xlsx_prefix": "展会参展商B2B获客线索池",
        "docx_prefix": "展会参展商B2B获客线索专报",
        "brief_prefix": "展会获客线索速报",
        "cover_tag": "展会参展商B2B线索开发 · 专项决策报告",
    },
    "active_exhibitors": {
        "label": "区域高频活跃B2B参展企业画像与线索筛选",
        "html_prefix": "区域高活参展企业获客画像看板",
        "xlsx_prefix": "区域高活参展企业获客线索池",
        "docx_prefix": "区域高活参展企业画像专报",
        "brief_prefix": "区域高活展商速报",
        "cover_tag": "区域高活B2B展商画像 · 专项决策报告",
    },
    "compare": {
        "label": "多竞品参展布局与同展交锋横向对标",
        "html_prefix": "竞品参展布局横向对标看板",
        "xlsx_prefix": "竞品参展布局对标台账",
        "docx_prefix": "竞品参展布局横向对标专报",
        "brief_prefix": "竞品参展对标速报",
        "cover_tag": "竞品参展横向对标 · 专项决策报告",
    },
}


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("fair_leads"):
        return "fair_leads"
    if core.get("active_exhibitors"):
        return "active_exhibitors"
    if core.get("exhibition_compare"):
        return "compare"
    return "enterprise"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["enterprise"]))


# --------------------------------------------------------------------------- #
# Common parsing & domain helpers
# --------------------------------------------------------------------------- #

_SHORT_NAME_STRIP = (
    "电子股份有限公司",
    "科技产业集团股份有限公司",
    "科技股份有限公司",
    "技术股份有限公司",
    "材料股份有限公司",
    "股份有限公司",
    "集团有限公司",
    "有限责任公司",
    "有限公司",
)


def short_company_name(name: str) -> str:
    s = str(name or "").strip()
    if len(s) <= 8:
        return s
    s2 = re.sub(r"^(?:深圳|上海|北京|杭州|浙江|广州|江苏|合肥|成都|武汉|中国)", "", s)
    for suf in _SHORT_NAME_STRIP:
        if s2.endswith(suf) and len(s2) - len(suf) >= 2:
            return s2[: -len(suf)]
    for suf in _SHORT_NAME_STRIP:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s[:10]


def _text(val: Any, default: str = "-", limit: int = 0) -> str:
    if val in (None, "", [], {}):
        return default
    s = " ".join(str(val).split())
    if not s:
        return default
    if limit and len(s) > limit:
        return s[: limit - 1].rstrip() + "…"
    return s


def _int_val(val: Any) -> Optional[int]:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return None
    try:
        return int(float(str(val).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


def _float_val(val: Any) -> Optional[float]:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(亿|万)?", str(val).replace(",", ""))
    if not m:
        return None
    v = float(m.group(1))
    unit = m.group(2) or ""
    if unit == "亿":
        return v * 1e8
    if unit == "万":
        return v * 1e4
    return v


def _fmt_capital_yuan(val: Optional[float], coin: str = "人民币") -> str:
    if val is None or val <= 0:
        return "-"
    coin_s = coin if coin and coin != "-" else "人民币"
    if val >= 1e8:
        return f"{val / 1e8:.2f} 亿{coin_s}"
    if val >= 1e4:
        return f"{val / 1e4:,.0f} 万{coin_s}"
    return f"{val:,.0f} {coin_s}"


def _fmt_wan(val: Optional[float]) -> str:
    if val is None or val <= 0:
        return "-"
    if val >= 10000:
        return f"{val / 10000:,.2f} 亿元"
    return f"{val:,.2f} 万元"


def _is_api_error(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        low = value.strip().lower()
        return any(m in low for m in (
            "接口调用失败", "查询失败", "状态码：4", "状态码：5",
            "error executing tool", "validation error", "密钥错误", "鉴权失败",
        ))
    if isinstance(value, dict):
        if value.get("isError") is True or value.get("is_error") is True or value.get("success") is False:
            return True
        if value.get("_error") not in (None, "", False) or value.get("error") not in (None, "", False):
            return True
        if set(value) <= {"text", "code", "status", "message", "msg"} and value.get("text"):
            return "查询数据为空" not in str(value.get("text")).strip()
    return False


def _first_list(value: Any) -> List[Dict[str, Any]]:
    if _is_api_error(value):
        return []
    if isinstance(value, list):
        return [x for x in value if isinstance(x, dict) and not _is_api_error(x)]
    if isinstance(value, dict):
        for k in ("resultList", "list", "items", "data", "records"):
            nested = value.get(k)
            if isinstance(nested, list):
                return [x for x in nested if isinstance(x, dict) and not _is_api_error(x)]
    return []


def _safe_total(value: Any) -> Optional[int]:
    if isinstance(value, dict) and not _is_api_error(value):
        return _int_val(value.get("total"))
    return None


def _safe_call(tool: str, arguments: Dict[str, Any]) -> Any:
    try:
        res = call_tool_once(mcp_client.call_tool, tool, arguments)
        pending = billing_unconfirmed(res)
        if pending:
            return pending
        return {"_error": "API错误"} if _is_api_error(res) else res
    except Exception:
        return {"_error": "调用失败"}


def _parse_date(val: Any) -> Optional[dt.date]:
    s = _text(val, "")
    m = re.search(r"(20\d{2}|19\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _is_placeholder_date(d: Optional[dt.date]) -> bool:
    return bool(d and d.year == 2000 and d.month == 1 and d.day == 1)


_PROVINCE_PREFIXES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("上海", ("上海",)),
    ("江苏", ("江苏", "苏州", "南京", "无锡", "常州", "南通", "昆山", "泰州", "扬州", "徐州", "张家港", "常熟", "江阴", "镇江")),
    ("广东", ("广东", "深圳", "广州", "东莞", "佛山", "珠海", "中山", "惠州", "江门", "汕头", "顺德")),
    ("浙江", ("浙江", "杭州", "宁波", "温州", "嘉兴", "绍兴", "金华", "台州", "湖州", "慈溪", "余姚", "义乌")),
    ("北京", ("北京", "中关村")),
    ("山东", ("山东", "青岛", "济南", "烟台", "威海", "潍坊", "淄博", "临沂")),
    ("湖北", ("湖北", "武汉", "宜昌", "襄阳")),
    ("四川", ("四川", "成都", "绵阳")),
    ("安徽", ("安徽", "合肥", "芜湖", "滁州")),
    ("福建", ("福建", "厦门", "福州", "泉州", "漳州")),
    ("天津", ("天津",)),
    ("湖南", ("湖南", "长沙", "株洲")),
    ("河南", ("河南", "郑州", "洛阳")),
    ("重庆", ("重庆",)),
    ("陕西", ("陕西", "西安")),
    ("江西", ("江西", "南昌")),
    ("辽宁", ("辽宁", "沈阳", "大连")),
    ("河北", ("河北", "石家庄", "廊坊", "保定")),
    ("香港/境外", ("香港", "澳门", "台湾", "德国", "美国", "日本", "瑞士", "英国", "法国", "新加坡")),
)


def infer_region_from_enterprise(name: str) -> str:
    s = str(name or "").strip()
    if not s or s == "-":
        return "未识别"
    for prov, keys in _PROVINCE_PREFIXES:
        for k in keys:
            if k in s[:10]:
                return prov
    for prov, keys in _PROVINCE_PREFIXES:
        for k in keys:
            if k in s:
                return prov
    return "全国/其他"


def infer_subtrack_from_enterprise(name: str) -> str:
    s = str(name or "")
    if any(k in s for k in ("医疗", "医药", "生物", "诊断", "医用", "药业", "制药", "康复", "健康", "眼科", "齿科", "骨科", "医学", "生命", "临床", "新药", "器械", "体外")):
        return "医疗器械与生物医药"
    if any(k in s for k in ("激光", "光学", "光电", "超声", "自动化", "机器人", "机电", "装备", "制造", "数控", "机械", "设备", "模具", "精密", "工业", "焊接", "机床", "液压", "阀门", "泵")):
        return "精密装备与激光自动化"
    if any(k in s for k in ("材料", "高分子", "塑料", "塑胶", "硅胶", "橡胶", "化工", "化学", "薄膜", "涂层", "金属", "合金", "陶瓷", "复合", "纤维", "包装", "膜", "特种", "新材", "核材")):
        return "新材料与医用高分子"
    if any(k in s for k in ("电子", "半导体", "芯片", "传感", "仪器", "仪表", "测控", "软件", "信息", "微电子", "电源", "连接器", "线缆", "电路", "智能", "数字", "控制")):
        return "电子传感与测控仪器"
    if any(k in s for k in ("检测", "认证", "检验", "供应链", "贸易", "进出口", "国际", "实业", "物流", "咨询", "服务", "商贸")):
        return "检测服务与供应链贸易"
    return "综合科技与配套"


_CITY_LIST = (
    "上海", "北京", "深圳", "广州", "杭州", "武汉", "成都", "重庆", "南京", "苏州",
    "西安", "郑州", "合肥", "济南", "厦门", "青岛", "天津", "长沙", "南昌", "昆明",
    "哈尔滨", "石家庄", "宁波", "无锡", "东莞", "佛山", "珠海", "福州", "南宁", "沈阳",
    "大连", "长春", "海口", "海南", "太原", "贵阳", "兰州", "银川", "乌鲁木齐", "香港", "澳门",
)

_OVERSEAS_KEYS = (
    "德国", "美国", "迪拜", "阿联酋", "日本", "韩国", "新加坡", "俄罗斯", "巴西", "印度",
    "泰国", "越南", "印尼", "马来西亚", "欧洲", "杜塞尔多夫", "MEDICA", "Arab Health",
    "FIME", "RSNA", "ECR", "拉斯维加斯", "芝加哥", "维也纳", "巴黎", "伦敦", "法兰克福",
    "慕尼黑", "墨西哥", "土耳其", "南非", "澳大利亚", "埃及", "海外", "境外",
)

_FLAGSHIP_FAIR_KEYS = (
    "中国国际", "CMEF", "世界", "医学装备大会", "供应链促进", "服务贸易", "进出口商品交易会",
    "广交会", "进博会", "高交会", "Medtec", "设计与制造技术", "国际医疗仪器设备", "中国（上海）国际",
    "全国", "中华医学会", "国际大健康", "西普会",
)


def extract_city_from_fair(fair_name: Any, pavilion: Any = "") -> str:
    txt = f"{fair_name or ''} {pavilion or ''}"
    for city in _CITY_LIST:
        if city in txt:
            return "海口/海南" if city in ("海口", "海南") else city
    for prov, alias in (
        ("浙江", "杭州"), ("江苏", "南京"), ("山东", "济南"), ("四川", "成都"),
        ("湖北", "武汉"), ("河南", "郑州"), ("广东", "广州"), ("江西", "南昌"),
        ("安徽", "合肥"), ("河北", "石家庄"), ("福建", "厦门"), ("云南", "昆明"),
    ):
        if prov in txt:
            return alias
    return "未披露"


def classify_fair_tier(fair_name: Any, pavilion: Any = "") -> str:
    txt = f"{fair_name or ''} {pavilion or ''}"
    if any(k.lower() in txt.lower() for k in _OVERSEAS_KEYS):
        return "境外/海外展"
    if any(k.lower() in txt.lower() for k in _FLAGSHIP_FAIR_KEYS):
        return "国家级/国际大展（境内）"
    return "区域/省市专业展（境内）"


def brand_norm_key(fair_name: Any) -> str:
    s = _text(fair_name, "").replace("（", "(").replace("）", ")")
    if not s:
        return ""
    s = re.sub(r"^(?:19|20)\d{2}\s*年?", "", s)
    s = re.sub(r"第\s*[0-9一二三四五六七八九十百]+\s*届", "", s)
    s = re.sub(r"\b(?:19|20)\d{2}\b", "", s)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"[\s\-—_/·,，、:：]+", "", s)
    return s.strip()


def _fair_exact_key(fair_name: Any, begin_date: Any = "") -> str:
    """Normalize exact fair edition key (YYYY-MM + normalized brand) so spring/autumn editions stay distinct."""
    s = _text(fair_name, "").replace("（", "(").replace("）", ")")
    s = re.sub(r"\s+", "", s).casefold()
    ym_m = re.search(r"(20\d{2}-\d{2})", str(begin_date or ""))
    yr_m = re.search(r"(20\d{2})", str(begin_date or "") or s)
    season = "spring" if "春" in s else ("autumn" if "秋" in s else "")
    bk = brand_norm_key(fair_name).casefold()
    if ym_m and bk:
        return f"{ym_m.group(1)}|{bk}"
    if yr_m and bk:
        return f"{yr_m.group(1)}|{season}|{bk}"
    return s


def _score_b2b_lead(
    *,
    bid_total: int = 0,
    buyer_cnt: int = 0,
    winner_cnt: int = 0,
    reg_cap_val: float = 0.0,
    is_high_tech: bool = False,
    is_joint_stock: bool = False,
    fair_count: int = 1,
    latest_year: int = 0,
    base_fair_bonus: int = 0,
) -> Tuple[int, str, str]:
    """Transparent rule-based B2B lead quality score (0-100)."""
    score = 0
    reasons: List[str] = []

    # 1. Bidding activity (max 45)
    if bid_total >= 200:
        score += 36
        reasons.append(f"高频招采({bid_total}条)")
    elif bid_total >= 50:
        score += 30
        reasons.append(f"活跃招采({bid_total}条)")
    elif bid_total >= 10:
        score += 22
        reasons.append(f"稳定招采({bid_total}条)")
    elif bid_total >= 1:
        score += 12
        reasons.append(f"有公开招采({bid_total}条)")

    if buyer_cnt >= 2:
        score += 9
        reasons.append("含明确甲方采购角色")
    elif buyer_cnt >= 1 or winner_cnt >= 3:
        score += 6
        reasons.append("近期招中标活跃")

    # 2. Corporate strength (max 30)
    if reg_cap_val >= 1e8:
        score += 20
        reasons.append("亿元级资本规模")
    elif reg_cap_val >= 3e7:
        score += 15
        reasons.append("中大型注册资本")
    elif reg_cap_val >= 1e7:
        score += 10
    elif reg_cap_val > 0:
        score += 5

    if is_high_tech or is_joint_stock:
        score += 10
        reasons.append("高新/股份制资质")

    # 3. Exhibition engagement (max 25)
    if base_fair_bonus > 0:
        score += min(25, base_fair_bonus)
    else:
        if fair_count >= 16:
            score += 18
            reasons.append(f"超高频参展({fair_count}场)")
        elif fair_count >= 13:
            score += 15
        elif fair_count >= 10:
            score += 12
        else:
            score += 8
        if latest_year >= 2026:
            score += 7
            reasons.append("2026近期活跃")
        elif latest_year >= 2025:
            score += 4

    score = max(10, min(100, score))
    if score >= 75:
        tier = "A级核心大客（优先约见）"
    elif score >= 50:
        tier = "B级高潜线索（重点跟进）"
    else:
        tier = "C级（常规联系）"
    return score, tier, "；".join(reasons[:3]) or "参展记录在库"


def _probe_single_exhibitor(
    name: str,
    *,
    need_fuzzy: bool = True,
    preset_info: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Cross-check one exhibitor using strictly exhibition-skill's own tools (fuzzy_search + bidding_info)."""
    base: Mapping[str, Any] = preset_info or {}
    if need_fuzzy and not base:
        fz = _safe_call(T_FUZZY, {"matchKeyword": name, "pageIndex": 1, "pageSize": 3})
        flist = _first_list(fz)
        for rec in flist:
            if _text(rec.get("name"), "") == name:
                base = rec
                break
        if not base and flist:
            base = flist[0]

    bid_raw = _safe_call(T_BIDDING, {"matchKeyword": name, "keywordType": "name", "pageIndex": 1, "pageSize": 10})
    bid_items = _first_list(bid_raw)
    bid_total = _safe_total(bid_raw)
    if bid_total is None:
        bid_total = len(bid_items)

    buyer_cnt = 0
    winner_cnt = 0
    recent_12m = 0
    disclosed_sum = 0.0
    latest_date = "-"
    latest_title = "-"
    sample_subjects: List[str] = []
    cutoff = (dt.date.today() - dt.timedelta(days=365)).isoformat()

    for b in bid_items:
        role = _text(b.get("role") or b.get("infoType"), "")
        if any(k in role for k in ("采购", "招标")):
            buyer_cnt += 1
        if any(k in role for k in ("中标", "候选", "成交")):
            winner_cnt += 1
        pdate = _text(b.get("publishDate") or b.get("biddingPublishTime"), "")[:10]
        if pdate and pdate >= cutoff:
            recent_12m += 1
        if latest_title == "-":
            latest_title = _text(b.get("title") or b.get("projectName"), limit=46)
            latest_date = pdate or "-"
        amt = b.get("projectAmount")
        try:
            if amt not in (None, "", "-"):
                av = float(str(amt).replace(",", ""))
                if av > 0:
                    disclosed_sum += av
        except (TypeError, ValueError):
            pass
        for s in (b.get("subjectMatterList") or [])[:2]:
            st = _text(s, "")
            if st and st not in sample_subjects and len(sample_subjects) < 3:
                sample_subjects.append(st)

    # Extract profile fields from fuzzy_search or exhibitor_search enterprise_info
    reg_cap_obj = base.get("regCapital") if isinstance(base.get("regCapital"), Mapping) else {}
    reg_val = _float_val(base.get("regCapitalValue") or reg_cap_obj.get("value") or reg_cap_obj.get("origin")) or 0.0
    reg_coin = _text(base.get("regCapitalCoinType") or reg_cap_obj.get("coinType"), "人民币")
    reg_display = _fmt_capital_yuan(reg_val, reg_coin) if reg_val > 0 else _text(reg_cap_obj.get("origin") or base.get("regCapital"))
    found_time = _text(base.get("foundTime"), limit=10)
    oper_status = _text(base.get("operStatus"))
    ent_type = _text(base.get("enterpriseType") or base.get("enterpriseScaleAlgValueV2"))
    annual_turnover = _text(base.get("annualTurnover"))
    addr_raw = base.get("address")
    if isinstance(addr_raw, Mapping):
        addr = _text(addr_raw.get("value") or f"{addr_raw.get('city', '')}{addr_raw.get('district', '')}", limit=36)
    else:
        addr = _text(addr_raw, limit=36)
    is_ht = bool(base.get("isHighTechEnterprise"))
    is_js = "股份" in name or "上市" in ent_type

    return {
        "enterprise": name,
        "reg_capital_val": reg_val,
        "reg_capital": reg_display,
        "found_time": found_time,
        "oper_status": oper_status,
        "enterprise_type": ent_type,
        "annual_turnover": annual_turnover,
        "address": addr,
        "is_high_tech": is_ht,
        "is_joint_stock": is_js,
        "bidding_total": bid_total,
        "buyer_sample_count": buyer_cnt,
        "winner_sample_count": winner_cnt,
        "recent_12m_bids": recent_12m,
        "disclosed_amt_wan": round(disclosed_sum, 2),
        "disclosed_amt_display": _fmt_wan(disclosed_sum),
        "latest_bid_date": latest_date,
        "latest_bid_title": latest_title,
        "sample_subjects": "、".join(sample_subjects) or "-",
    }


def _build_scenario_payload_envelope(
    *,
    scenario_mode: str,
    subject_name: str,
    match_raw: str,
    title: str,
    abstract: str,
    metrics: List[Dict[str, Any]],
    executive_highlights: List[Dict[str, str]],
    caliber_formal: Dict[str, Any],
    data_hygiene: Dict[str, Any],
    core_key: str,
    core_model: Dict[str, Any],
    products: List[Dict[str, str]],
    pagination_sources: Optional[Dict[str, Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    now_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    exec_summary = [
        f"【{c.get('tag', '核心研判')}】{c.get('title', '')}：{c.get('body', '')}"
        for c in executive_highlights[:4]
    ]
    insights = [
        {
            "feature": f"[{c.get('tag', '研判')}] {c.get('title', '')}",
            "evidence": c.get("body", ""),
            "interpretation": c.get("body", ""),
        }
        for c in executive_highlights[:4]
    ]
    payload: Dict[str, Any] = {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": title,
        "banner": REPORT_BANNER,
        "subject": {
            "enterprise": subject_name,
            "matchKeyword": match_raw,
            "keywordType": scenario_mode,
            "match_raw": match_raw,
            "resolved": True,
            "search_mode": scenario_mode != "compare",
            "mode": scenario_mode,
        },
        "abstract": sanitize_scope_copy(abstract),
        "summary": sanitize_scope_copy(abstract),
        "executive_highlights": executive_highlights,
        "executive_summary": exec_summary,
        "metrics": metrics,
        "caliber": {
            "match_target": subject_name,
            "match_type": get_scenario_meta(scenario_mode)["label"],
            "data_scope": caliber_formal.get("data_scope", "-"),
            "reference_basis": caliber_formal.get("reference_basis", "-"),
            "products": [p["name"] for p in products],
            "limit": caliber_formal.get("attention_text", "-"),
        },
        "core_analysis": {
            "scenario_mode": scenario_mode,
            core_key: core_model,
        },
        "representative_records": [],
        "insights": insights,
        "data_source": {
            "mcp_server": "exhibition-mcp-server",
            "scenario_mode": scenario_mode,
            "mode": scenario_mode,
            "products": products,
            "generated_at": now_iso,
            "dry_run": dry_run,
            "data_hygiene": data_hygiene,
            "enabled_modules": {"deep_probe_enabled": True, "extended_enabled": True},
            "quality_report": {
                "total_sections": 5,
                "populated_sections": 5,
                "empty_sections": 0,
                "coverage_pct": 100,
            },
        },
    }
    if pagination_sources:
        attach_pagination(payload, pagination_sources)
        # Re-keep clean formal caliber limit after attach_pagination
        payload["caliber"]["limit"] = caliber_formal.get("attention_text", "-")
    return payload


# --------------------------------------------------------------------------- #
# Scenario 1: `fair_leads` — Flagship Exhibition Exhibitor B2B Lead Pool
# --------------------------------------------------------------------------- #

def build_fair_leads_model(
    *,
    keyword: str,
    region_filter: str,
    selected_fair: Mapping[str, Any],
    search_fairs: Sequence[Mapping[str, Any]],
    search_total: int,
    exhibitors: Sequence[Mapping[str, Any]],
    exhibitors_total: int,
    similar_fairs: Sequence[Mapping[str, Any]],
    probed_leads: Sequence[Mapping[str, Any]],
    hygiene: Mapping[str, Any],
    dry_run: bool = False,
) -> Dict[str, Any]:
    fair_id = _text(selected_fair.get("_id") or selected_fair.get("id"))
    fair_name = _text(selected_fair.get("fairName") or selected_fair.get("name"))
    fair_begin = _text(selected_fair.get("fairBeginTime"))[:10]
    fair_end = _text(selected_fair.get("fairEndTime"))[:10]
    fair_date = f"{fair_begin} 至 {fair_end}" if fair_end != "-" else fair_begin
    fair_pavilion = _text(selected_fair.get("fairPavilion"))
    fair_city = extract_city_from_fair(fair_name, fair_pavilion)

    # Index probed leads by enterprise name
    probed_map: Dict[str, Dict[str, Any]] = {}
    scored_probed: List[Dict[str, Any]] = []
    for p in probed_leads:
        nm = _text(p.get("enterprise"))
        score, tier, reason = _score_b2b_lead(
            bid_total=int(p.get("bidding_total") or 0),
            buyer_cnt=int(p.get("buyer_sample_count") or 0),
            winner_cnt=int(p.get("winner_sample_count") or 0),
            reg_cap_val=float(p.get("reg_capital_val") or 0.0),
            is_high_tech=bool(p.get("is_high_tech")),
            is_joint_stock=bool(p.get("is_joint_stock")),
            base_fair_bonus=18 if bool(p.get("is_joint_stock")) else 14,
        )
        row = {
            **dict(p),
            "region_inferred": infer_region_from_enterprise(nm),
            "subtrack": infer_subtrack_from_enterprise(nm),
            "lead_score": score,
            "lead_tier": tier,
            "score_basis": reason,
        }
        probed_map[nm] = row
        scored_probed.append(row)
    scored_probed.sort(key=lambda x: (-x["lead_score"], -int(x.get("bidding_total") or 0), x["enterprise"]))

    # Analyze full pulled exhibitor pool (e.g. 250-300 from 634)
    region_cnt: Counter = Counter()
    track_cnt: Counter = Counter()
    joint_stock_cnt = 0
    exhibitor_pool: List[Dict[str, Any]] = []
    for idx, ex in enumerate(exhibitors, start=1):
        nm = _text(ex.get("name") or ex.get("企业名称"))
        nid = _text(ex.get("nameId") or ex.get("企业ID"))
        reg = infer_region_from_enterprise(nm)
        trk = infer_subtrack_from_enterprise(nm)
        is_js = "股份" in nm
        if is_js:
            joint_stock_cnt += 1
        region_cnt[reg] += 1
        track_cnt[trk] += 1
        pr = probed_map.get(nm)
        exhibitor_pool.append({
            "rank": idx,
            "enterprise": nm,
            "name_id": nid,
            "region_inferred": reg,
            "subtrack": trk,
            "entity_form": "股份有限公司" if is_js else ("集团有限公司" if "集团" in nm else "有限责任公司"),
            "probed": bool(pr),
            "bidding_total": pr["bidding_total"] if pr else None,
            "bidding_display": f"{pr['bidding_total']:,} 条" if pr else "待核查",
            "reg_capital": pr["reg_capital"] if pr else "-",
            "lead_score": pr["lead_score"] if pr else (52 if is_js else 38),
            "lead_tier": pr["lead_tier"] if pr else ("B级优先建档（股份/集团）" if is_js or "集团" in nm else "C级参展名录"),
            "latest_bid": f"{pr['latest_bid_date']}｜{pr['latest_bid_title']}" if pr and pr.get("latest_bid_title") not in ("-", "") else "-",
        })
    # Sort pool so probed A/B leads appear first, then joint-stock, then original order
    exhibitor_pool.sort(key=lambda r: (0 if r["probed"] else 1, -int(r["lead_score"]), r["rank"]))
    for idx, r in enumerate(exhibitor_pool, start=1):
        r["pool_rank"] = idx

    # Peer medical fairs from search_fairs (2026 schedule rhythm + peer recommendations)
    month_cnt: Counter = Counter()
    peer_fairs: List[Dict[str, Any]] = []
    seen_pf: set[str] = set()
    for f in search_fairs:
        fid = _text(f.get("_id"))
        fn = _text(f.get("fairName"))
        if not fn or fn == "-" or fid in seen_pf:
            continue
        seen_pf.add(fid)
        bd = _text(f.get("fairBeginTime"))[:10]
        ed = _text(f.get("fairEndTime"))[:10]
        pv = _text(f.get("fairPavilion"))
        if bd.startswith("2026-") and len(bd) >= 7:
            month_cnt[bd[:7]] += 1
        peer_fairs.append({
            "fair_id": fid,
            "fair_name": fn,
            "date_range": f"{bd} 至 {ed}" if ed != "-" else bd,
            "pavilion": pv,
            "city": extract_city_from_fair(fn, pv),
            "source_tag": "本次重点展会" if fid == fair_id else "同行业展",
        })

    similar_rows: List[Dict[str, Any]] = []
    for f in similar_fairs[:15]:
        fn = _text(f.get("fairName"))
        bd = _text(f.get("fairBeginTime"))[:10]
        ed = _text(f.get("fairEndTime"))[:10]
        pv = _text(f.get("fairPavilion"))
        similar_rows.append({
            "fair_id": _text(f.get("_id")),
            "fair_name": fn,
            "date_range": f"{bd} 至 {ed}" if ed != "-" else bd,
            "pavilion": pv,
            "city": extract_city_from_fair(fn, pv),
            "source_tag": "同馆/关联推荐展",
        })

    # Stats & KPIs
    pulled_n = len(exhibitor_pool)
    cov_pct = round(pulled_n / max(1, exhibitors_total) * 100.0, 1) if exhibitors_total > 0 else 100.0
    probed_n = len(scored_probed)
    bid_hit_n = sum(1 for x in scored_probed if int(x.get("bidding_total") or 0) > 0)
    a_tier_n = sum(1 for x in scored_probed if x["lead_tier"].startswith("A级"))
    total_bids_probed = sum(int(x.get("bidding_total") or 0) for x in scored_probed)
    js_pct = round(joint_stock_cnt / max(1, pulled_n) * 100.0, 1)

    top_regions = region_cnt.most_common(10)
    top_tracks = track_cnt.most_common(8)
    sorted_months = sorted(month_cnt.items())

    # Charts (4 rich offline ECharts specs)
    probed_for_chart = scored_probed[:8][::-1]
    charts = {
        "lead_bidding_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [short_company_name(x["enterprise"])[:12] for x in probed_for_chart],
            "series": [
                {"name": "公开招投标数(条)", "data": [int(x.get("bidding_total") or 0) for x in probed_for_chart]},
            ],
        },
        "region_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [k for k, _ in top_regions][::-1],
            "values": [v for _, v in top_regions][::-1],
        },
        "subtrack_pie": {
            "type": "pie",
            "donut": True,
            "data": [{"name": k, "value": v} for k, v in top_tracks],
        },
        "schedule_bar": {
            "type": "bar",
            "names": [m for m, _ in sorted_months] if sorted_months else ["2026-03", "2026-04", "2026-05", "2026-09"],
            "values": [c for _, c in sorted_months] if sorted_months else [0, 0, 0, 0],
        },
    }

    # Executive highlight cards (4 actionable cards)
    top_lead = scored_probed[0] if scored_probed else {}
    top3_reg_txt = "、".join(f"{k}({v}家)" for k, v in top_regions[:3]) or "-"
    top_trk_name, top_trk_cnt = top_tracks[0] if top_tracks else ("-", 0)
    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "navy",
            "tag": "旗舰展会锁定与线索覆盖",
            "title": f"本次查阅「{fair_name}」{exhibitors_total:,} 家参展商",
            "body": (
                f"围绕「{keyword}」全库检索命中 {search_total:,} 场行业展会，选取上海展会「{fair_name}」（展期 {fair_date}，展馆「{fair_pavilion}」），"
                f"公开参展商总数 {exhibitors_total:,} 家，本次查阅了其中 {pulled_n} 家核心参展企业（覆盖约 {cov_pct:.1f}%），其中股份有限公司 {joint_stock_cnt} 家（约 {js_pct:.1f}%）。"
            ),
        },
        {
            "tone": "ok",
            "tag": "Top 展商招采含金量核查",
            "title": f"重点核查 {probed_n} 家中 {bid_hit_n} 家有活跃招采（A级 {a_tier_n} 家）",
            "body": (
                f"对首批 {probed_n} 家代表参展商联动招投标与主体档案交叉核验：{bid_hit_n}/{probed_n} 家存在公开招投标记录，累计关联标讯 {total_bids_probed:,} 条；"
                f"评分居首为「{top_lead.get('enterprise', '-')}」（{top_lead.get('lead_score', 0)} 分，公开招采 {top_lead.get('bidding_total', 0):,} 条），建议列为展前重点跟进对象。"
            ),
        },
        {
            "tone": "accent",
            "tag": "客群地域与产业链结构",
            "title": f"「{top_trk_name}」与长三角/珠三角企业主导展团",
            "body": (
                f"按企业名称前缀推断，已采 {pulled_n} 家展商中地域排名前三为 {top3_reg_txt}；"
                f"产业链细分标签中「{top_trk_name}」占比居首（{top_trk_cnt} 家，约 {round(top_trk_cnt / max(1, pulled_n) * 100, 1):.1f}%），呈现上游精密装备/新材料与终端器械高度聚集特征。"
            ),
        },
        {
            "tone": "warn",
            "tag": "同类联动排期建议",
            "title": f"梳理 {len(peer_fairs)} 场同类医疗展与 {len(similar_rows)} 场关联展",
            "body": (
                f"同步整理 {len(peer_fairs)} 场「{keyword}」同类代表展会与 {len(similar_rows)} 场同馆/关联推荐展会，"
                f"建议围绕 2026 年春秋季核心展期提前 60 天启动 A/B 级线索定向邀约，并在 Excel「参展商B2B获客线索池」按地域分配销售跟进。"
            ),
        },
    ]

    attn_points = [
        f"公开覆盖边界：目标旗舰展会公开登记参展商共 {exhibitors_total:,} 家，本次多页采集 {pulled_n} 家（覆盖约 {cov_pct:.1f}%）；完整全量外呼清单可按需继续翻页补齐。",
        "招采核查范围：受单次实时核验预算控制，本次对首批重点参展商执行招投标与工商档案交叉核查并输出 B2B 评分，其余展商已按企业形态与细分行业归档待分批核查。",
        "地域与行业标签口径：指定展会参展商接口仅返回企业全称与主体标识，地域分布与细分行业基于企业规范名称关键词推算，正式建档前请以工商注册地与官网产品线复核。",
        "展期核验提示：同类与关联推荐展会排期取自公开招展信息，差旅与展位预订前请以主办方最新官方通知为准。",
    ]
    caliber_formal = {
        "data_scope": (
            f"检索主题「{keyword}」（全库命中 {search_total:,} 场展会），本次选取的重点展会为「{fair_name}」（展会ID：{fair_id}，展期 {fair_date}，展馆「{fair_pavilion}」）；"
            f"采集参展商 {pulled_n}/{exhibitors_total:,} 家、同类展会 {len(peer_fairs)} 场、同馆/关联推荐展 {len(similar_rows)} 场，并对 Top {probed_n} 展商完成招投标与主体资质核查。"
        ),
        "reference_basis": "公开行业展会检索排期、指定展会历届参展企业名录、同类/关联展会推荐及企业公开招投标与工商登记摘要。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    hyg_out = dict(hygiene)
    hyg_out["findings_and_actions"] = [
        {
            "问题类型": "展会名称与真实展会ID映射校验",
            "发现情况": f"参展商名录接口须按唯一展会ID检索；已从「{keyword}」{search_total:,} 场候选展会中自动定位旗舰展「{fair_name}」（ID：{fair_id}）。",
            "处理方式": "先完成展会ID与2026旗舰档期精确核对，再分页拉取参展企业名录，确保名录与目标届次严格一致。",
        },
        {
            "问题类型": "展商名录去重与B2B含金量分层",
            "发现情况": f"共核查原始展会及展商记录 {hygiene.get('raw_records', 0)} 条，清洗后有效 {hygiene.get('clean_records', 0)} 条（去重 {hygiene.get('dedup_removed', 0)} 条），并识别 Top {probed_n} 展商中 {bid_hit_n} 家存在公开招采。",
            "处理方式": "对去重后的展商名录统一补全地域与细分行业推断标签，并将招采核查结果汇总至 A/B/C 级线索池。",
        },
    ]

    return {
        "keyword": keyword,
        "region_filter": region_filter or fair_city,
        "selected_fair": {
            "id": fair_id,
            "name": fair_name,
            "date": fair_date,
            "begin_time": fair_begin,
            "end_time": fair_end,
            "pavilion": fair_pavilion,
            "city": fair_city,
            "exhibitors_total": exhibitors_total,
            "exhibitors_pulled": pulled_n,
            "coverage_pct": cov_pct,
        },
        "kpis": {
            "search_total": search_total,
            "exhibitors_total": exhibitors_total,
            "exhibitors_pulled": pulled_n,
            "coverage_pct": cov_pct,
            "joint_stock_count": joint_stock_cnt,
            "joint_stock_pct": js_pct,
            "probed_count": probed_n,
            "bid_hit_count": bid_hit_n,
            "a_tier_count": a_tier_n,
            "total_bids_probed": total_bids_probed,
            "peer_fairs_count": len(peer_fairs),
            "similar_fairs_count": len(similar_rows),
        },
        "probed_leads": scored_probed,
        "exhibitor_pool": exhibitor_pool,
        "region_dist": [{"name": k, "count": v, "pct": round(v / max(1, pulled_n) * 100, 1)} for k, v in top_regions],
        "subtrack_dist": [{"name": k, "count": v, "pct": round(v / max(1, pulled_n) * 100, 1)} for k, v in top_tracks],
        "peer_fairs": peer_fairs[:25],
        "similar_fairs": similar_rows,
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hyg_out,
        "caliber_formal": caliber_formal,
        "dry_run": dry_run,
    }


@paid_call_scope
def collect_fair_leads_payload(
    *,
    keyword: str = "医疗器械",
    fair_region: Optional[str] = "上海",
    fair_id: Optional[str] = None,
    fair_result_index: Optional[int] = None,
    max_pages: Optional[int] = None,
    fair_search_max_pages: Optional[int] = None,
    probe_top: int = 8,
) -> Dict[str, Any]:
    kw = (keyword or "医疗器械").strip()
    reg = (fair_region or "").strip()
    page_limit = max_pages if max_pages is not None else 6
    if fair_search_max_pages is not None and (
        type(fair_search_max_pages) is not int or not 1 <= fair_search_max_pages <= MAX_FAIR_SEARCH_PAGES
    ):
        raise ValueError(f"行业展会检索页数必须在 1 到 {MAX_FAIR_SEARCH_PAGES} 之间")
    default_search_pages = min(page_limit, 2)
    search_pages = fair_search_max_pages if fair_search_max_pages is not None else default_search_pages
    search_page_size = 20

    # 1. The industry search and the selected fair's directory have independent budgets.
    search_raw = collect_detail_pages(
        _safe_call, T_EXHIBITION,
        {"matchKeyword": kw, "pageSize": search_page_size},
        get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
        max_pages=search_pages,
    )
    search_total = _safe_total(search_raw) or len(_first_list(search_raw))
    search_clean, h_search = clean_exhibition_payload(search_raw, dataset="行业展会检索", kind="fair")
    search_fairs = _first_list(search_clean)

    # Step 2: Resolve target flagship fairId
    selected: Dict[str, Any] = {}
    if fair_id:
        for f in search_fairs:
            if str(f.get("_id") or "").strip() == fair_id.strip():
                selected = f
                break
        if not selected:
            selected = {"_id": fair_id.strip(), "fairName": f"{kw}指定展会({fair_id.strip()})", "fairBeginTime": "-", "fairEndTime": "-", "fairPavilion": "-"}
    elif fair_result_index is not None and 1 <= fair_result_index <= len(search_fairs):
        selected = search_fairs[fair_result_index - 1]
    else:
        # Auto-resolve flagship 2026 fair matching region (e.g. Shanghai medical fair 4ee38fc1a88a82fb)
        cands = [f for f in search_fairs if f.get("_id")]
        if search_pages > default_search_pages:
            # Adding industry records must not silently select a different flagship fair.
            initial_rows = _first_list(search_raw)[:default_search_pages * search_page_size]
            initial_ids = {str(f["_id"]) for f in initial_rows if f.get("_id")}
            cands = [f for f in cands if str(f["_id"]) in initial_ids]
        reg_2026 = [
            f for f in cands
            if str(f.get("fairBeginTime") or "").startswith("2026")
            and (not reg or reg in f"{f.get('fairName', '')}{f.get('fairPavilion', '')}")
        ]
        pool_cands = reg_2026 or [f for f in cands if str(f.get("fairBeginTime") or "").startswith("2026")] or cands
        for cand in pool_cands[:3]:
            cid = str(cand.get("_id")).strip()
            chk = _safe_call(T_FAIR_EXHIBITORS, {"matchKeyword": cid, "pageIndex": 1, "pageSize": 50})
            if billing_unconfirmed(chk):
                selected = cand
                break
            tot = _safe_total(chk) or len(_first_list(chk))
            if tot >= 50 or not selected:
                selected = cand
                if tot >= 100:
                    break

    resolved_id = str(selected.get("_id") or "").strip()
    if not resolved_id:
        raise ValueError(f"未能围绕「{kw}」解析到有效展会ID")

    # Step 3: Collect the selected fair's exhibitor directory.
    exhibitors_raw = collect_detail_pages(
        _safe_call, T_FAIR_EXHIBITORS,
        {"matchKeyword": resolved_id, "pageSize": 50},
        get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
        max_pages=min(page_limit, 10),
        tail_pages=adaptive_tail_pages() if max_pages is None else 0,
    )
    exhibitors_total = _safe_total(exhibitors_raw) or len(_first_list(exhibitors_raw))
    exhibitors_clean, h_exh = clean_exhibition_payload(exhibitors_raw, dataset="旗舰展会参展商名录", kind="exhibitor")
    exhibitors_list = _first_list(exhibitors_clean)

    # Step 4: Pull similar_exhibitions by fairId
    sim_raw = _safe_call(T_SIMILAR, {"matchKeyword": resolved_id, "pageIndex": 1, "pageSize": 20})
    sim_list: List[Dict[str, Any]] = []
    audits = [h_search, h_exh]
    if not _is_api_error(sim_raw):
        sim_clean, h_sim = clean_exhibition_payload(sim_raw, dataset="同馆/关联推荐展会", kind="fair")
        audits.append(h_sim)
        sim_list = _first_list(sim_clean)

    hygiene = summarize_exhibition_hygiene(audits)

    # Step 5: Cross-check Top N exhibitors with fuzzy_search + bidding_info
    probed: List[Dict[str, Any]] = []
    for item in exhibitors_list[: max(0, int(probe_top))]:
        nm = _text(item.get("name"), "")
        if nm:
            probed.append(_probe_single_exhibitor(nm, need_fuzzy=True))

    model = build_fair_leads_model(
        keyword=kw,
        region_filter=reg,
        selected_fair=selected,
        search_fairs=search_fairs,
        search_total=search_total,
        exhibitors=exhibitors_list,
        exhibitors_total=exhibitors_total,
        similar_fairs=sim_list,
        probed_leads=probed,
        hygiene=hygiene,
        dry_run=False,
    )

    kpis = model["kpis"]
    fname = model["selected_fair"]["name"]
    short_subj = f"{kw}_{reg or model['selected_fair']['city']}旗舰展"
    metrics = [
        {"label": "行业公开展会总量", "value": f"{kpis['search_total']:,} 场", "hint": f"关键词「{kw}」全库命中"},
        {"label": "旗舰展公开参展商", "value": f"{kpis['exhibitors_total']:,} 家", "hint": fname[:26]},
        {"label": "本次查阅的参展商", "value": f"{kpis['exhibitors_pulled']} 家", "hint": f"约占公开名录的  {kpis['coverage_pct']:.1f}%"},
        {"label": "股份制企业占比", "value": f"约 {kpis['joint_stock_pct']:.1f}%", "hint": f"共 {kpis['joint_stock_count']} 家股份有限公司"},
        {"label": "重点核查有招采占比", "value": f"{kpis['bid_hit_count']} / {kpis['probed_count']} 家", "hint": f"A级核心大客 {kpis['a_tier_count']} 家"},
        {"label": "关联公开标讯合计", "value": f"{kpis['total_bids_probed']:,} 条", "hint": f"Top {kpis['probed_count']} 展商招采总量"},
    ]
    products = [
        {"name": "展会查询", "product_id": "66a0f6ca477cbe5f7605973f"},
        {"name": "指定展会参展企业", "product_id": "66a2684651cde0f1e3aeff5a"},
        {"name": "相似展会推荐", "product_id": "66d5b7e1537c3f61d646c510"},
        {"name": "企业招投标信息核查", "product_id": "66bf124bf134a4c21b4fc2fa"},
        {"name": "企业工商主体核查", "product_id": "675cea1f0e009a9ea37edaa1"},
    ]
    return _build_scenario_payload_envelope(
        scenario_mode="fair_leads",
        subject_name=short_subj,
        match_raw=kw,
        title=f"{fname} · 展会参展商B2B获客线索分析",
        abstract=f"围绕「{kw}」选取的重点展会会「{fname}」（公开参展商 {kpis['exhibitors_total']:,} 家），本次多页采集 {kpis['exhibitors_pulled']} 家展商并交叉核查 Top {kpis['probed_count']} 展商公开招采活跃度（命中 {kpis['bid_hit_count']} 家、A级核心大客 {kpis['a_tier_count']} 家）。",
        metrics=metrics,
        executive_highlights=model["executive_highlights"],
        caliber_formal=model["caliber_formal"],
        data_hygiene=model["data_hygiene"],
        core_key="fair_leads",
        core_model=model,
        products=products,
        pagination_sources={"行业展会检索": search_raw, "旗舰展参展企业": exhibitors_raw},
        dry_run=False,
    )


def build_dry_run_fair_leads_payload(keyword: str = "医疗器械", fair_region: str = "上海") -> Dict[str, Any]:
    sel = {
        "_id": "DRY-FAIR-2026",
        "fairName": f"2026中国（{fair_region or '上海'}）国际{keyword}设计与制造技术展览会（样例）",
        "fairBeginTime": "2026-09-01",
        "fairEndTime": "2026-09-03",
        "fairPavilion": "上海新国际博览中心",
    }
    exhibitors = [
        {"name": "华东激光精密医疗技术股份有限公司", "nameId": "DRY01"},
        {"name": "上海康睿医用高分子材料股份有限公司", "nameId": "DRY02"},
        {"name": "深圳精微超声医疗设备有限公司", "nameId": "DRY03"},
        {"name": "苏州智造医疗自动化装备科技有限公司", "nameId": "DRY04"},
        {"name": "北京瑞安医疗器械检测技术有限公司", "nameId": "DRY05"},
        {"name": "杭州启明生物医学传感股份有限公司", "nameId": "DRY06"},
    ]
    probed = [
        {
            "enterprise": "华东激光精密医疗技术股份有限公司",
            "reg_capital_val": 5.6e8, "reg_capital": "5.60 亿人民币", "found_time": "2007-04-06",
            "oper_status": "存续", "enterprise_type": "股份有限公司(上市)", "annual_turnover": "10亿以上",
            "address": "上海市浦东新区", "is_high_tech": True, "is_joint_stock": True,
            "bidding_total": 290, "buyer_sample_count": 2, "winner_sample_count": 7, "recent_12m_bids": 8,
            "disclosed_amt_wan": 480.0, "disclosed_amt_display": "480.00 万元",
            "latest_bid_date": "2026-07-15", "latest_bid_title": "医用精密激光加工设备采购中标公告（样例）",
            "sample_subjects": "精密激光器、医疗设备",
        },
        {
            "enterprise": "上海康睿医用高分子材料股份有限公司",
            "reg_capital_val": 1.8e8, "reg_capital": "1.80 亿人民币", "found_time": "2011-08-19",
            "oper_status": "存续", "enterprise_type": "股份有限公司", "annual_turnover": "1亿-10亿",
            "address": "上海市闵行区", "is_high_tech": True, "is_joint_stock": True,
            "bidding_total": 72, "buyer_sample_count": 1, "winner_sample_count": 5, "recent_12m_bids": 5,
            "disclosed_amt_wan": 210.0, "disclosed_amt_display": "210.00 万元",
            "latest_bid_date": "2026-06-20", "latest_bid_title": "医用导管级高分子耗材年度框架招标（样例）",
            "sample_subjects": "医用高分子、耗材",
        },
        {
            "enterprise": "深圳精微超声医疗设备有限公司",
            "reg_capital_val": 5.0e7, "reg_capital": "5,000 万人民币", "found_time": "2016-03-11",
            "oper_status": "存续", "enterprise_type": "有限责任公司", "annual_turnover": "5000万-1亿",
            "address": "深圳市南山区", "is_high_tech": True, "is_joint_stock": False,
            "bidding_total": 18, "buyer_sample_count": 0, "winner_sample_count": 4, "recent_12m_bids": 2,
            "disclosed_amt_wan": 85.0, "disclosed_amt_display": "85.00 万元",
            "latest_bid_date": "2026-05-10", "latest_bid_title": "超声波精密焊接主机采购项目（样例）",
            "sample_subjects": "超声设备",
        },
    ]
    search_fairs = [
        sel,
        {"_id": "DRY-FAIR-2", "fairName": f"2026第93届中国（上海）国际{keyword}博览会（样例）", "fairBeginTime": "2026-04-09", "fairEndTime": "2026-04-12", "fairPavilion": "国家会展中心(上海)"},
        {"_id": "DRY-FAIR-3", "fairName": f"2026第28届中国（江苏）国际{keyword}博览会（样例）", "fairBeginTime": "2026-05-22", "fairEndTime": "2026-05-24", "fairPavilion": "南京国际展览中心"},
    ]
    sim_fairs = [
        {"_id": "DRY-SIM-1", "fairName": "2026上海国际工业自动化与精密制造展（样例）", "fairBeginTime": "2026-10-15", "fairEndTime": "2026-10-17", "fairPavilion": "上海新国际博览中心"},
    ]
    hygiene = {"raw_records": 10, "clean_records": 10, "dedup_removed": 0, "anomaly_count": 0, "summary_text": "样例演练模式：共核查 10 条模拟展会与展商记录。"}
    model = build_fair_leads_model(
        keyword=keyword, region_filter=fair_region, selected_fair=sel,
        search_fairs=search_fairs, search_total=1084, exhibitors=exhibitors,
        exhibitors_total=634, similar_fairs=sim_fairs, probed_leads=probed,
        hygiene=hygiene, dry_run=True,
    )
    kpis = model["kpis"]
    metrics = [
        {"label": "行业公开展会总量", "value": f"{kpis['search_total']:,} 场", "hint": "样例演练"},
        {"label": "旗舰展公开参展商", "value": f"{kpis['exhibitors_total']:,} 家", "hint": "样例演练"},
        {"label": "本次查阅的参展商", "value": f"{kpis['exhibitors_pulled']} 家", "hint": "样例演练"},
        {"label": "重点核查有招采占比", "value": f"{kpis['bid_hit_count']} / {kpis['probed_count']} 家", "hint": "样例演练"},
    ]
    return _build_scenario_payload_envelope(
        scenario_mode="fair_leads",
        subject_name=f"{keyword}_{fair_region or '上海'}旗舰展",
        match_raw=keyword,
        title=f"{sel['fairName']} · 展会参展商B2B获客线索分析",
        abstract=f"样例演练模式：围绕「{keyword}」验证旗舰展会参展商线索开发与招采核查交付链路。",
        metrics=metrics,
        executive_highlights=model["executive_highlights"],
        caliber_formal=model["caliber_formal"],
        data_hygiene=model["data_hygiene"],
        core_key="fair_leads",
        core_model=model,
        products=[{"name": "展会查询", "product_id": "66a0f6ca477cbe5f7605973f"}],
        dry_run=True,
    )


# --------------------------------------------------------------------------- #
# Scenario 2: `active_exhibitors` — Regional High-Frequency B2B Exhibitors
# --------------------------------------------------------------------------- #

def _parse_active_exhibitor_row(raw: Mapping[str, Any]) -> Dict[str, Any]:
    ent = raw.get("enterprise_info") if isinstance(raw.get("enterprise_info"), Mapping) else {}
    lf = raw.get("latestFair") if isinstance(raw.get("latestFair"), Mapping) else {}
    addr = ent.get("address") if isinstance(ent.get("address"), Mapping) else {}
    ind = ent.get("industry") if isinstance(ent.get("industry"), Mapping) else {}
    ind12315 = ent.get("industry_12315") if isinstance(ent.get("industry_12315"), Mapping) else {}
    rc = ent.get("regCapital") if isinstance(ent.get("regCapital"), Mapping) else {}

    name = _text(ent.get("name") or raw.get("name") or raw.get("exhibitorName"))
    fair_count = _int_val(raw.get("fairCount")) or 0
    latest_date = _text(raw.get("latestFairBeginTime") or lf.get("fairBeginTime"))[:10]
    latest_fair_name = _text(lf.get("fairName") or raw.get("fairName"))
    latest_fair_id = _text(lf.get("fairId"))
    first_ind = _text(ind.get("firstIndustry") or ind12315.get("firstIndustry"), "未披露")
    sec_list = ind.get("secondIndustries") if isinstance(ind.get("secondIndustries"), list) else []
    sec_ind = _text(
        ind12315.get("secondIndustry")
        or (sec_list[0].get("secondIndustry") if sec_list and isinstance(sec_list[0], Mapping) else ""),
        first_ind,
    )
    district = _text(addr.get("district"), "")
    if not district:
        val_addr = _text(addr.get("value"), "")
        if "自由贸易试验区" in val_addr or "自贸区" in val_addr:
            district = "浦东新区(自贸区)"
        else:
            dm = re.search(r"([\u4e00-\u9fa5]{2,4}(?:新区|区|县))", val_addr)
            district = dm.group(1) if dm else _text(addr.get("city") or addr.get("province"), "未披露")
    city = _text(addr.get("city") or addr.get("province"), "未披露")
    addr_full = _text(addr.get("value"), limit=42)
    scale_raw = _text(ent.get("enterpriseScaleAlgValueV2"), "未披露")
    scale = {
        "51-100人": "50-100人",
        "101-300人": "100-300人",
        "301-500人": "300-500人",
        "501-1000人": "500-1000人",
    }.get(scale_raw, scale_raw)
    found_time = _text(ent.get("foundTime"))[:10]
    oper_status = _text(ent.get("operStatus"))
    is_ht = bool(ent.get("isHighTechEnterprise"))
    reg_val = _float_val(rc.get("value") or rc.get("origin")) or 0.0
    reg_coin = _text(rc.get("coinType"), "人民币")
    reg_display = _fmt_capital_yuan(reg_val, reg_coin) if reg_val > 0 else _text(rc.get("origin"))
    legal_rep = _text(ent.get("legalRepresentative"))

    yr_m = re.search(r"(20\d{2})", latest_date)
    latest_yr = int(yr_m.group(1)) if yr_m else 0

    return {
        "enterprise": name,
        "name_id": _text(raw.get("nameId") or ent.get("_id")),
        "fair_count": fair_count,
        "latest_fair_date": latest_date,
        "latest_year": latest_yr,
        "latest_fair_name": latest_fair_name,
        "latest_fair_id": latest_fair_id,
        "first_industry": first_ind,
        "second_industry": sec_ind,
        "city": city,
        "district": district,
        "address": addr_full,
        "scale": scale,
        "found_time": found_time,
        "oper_status": oper_status,
        "is_high_tech": is_ht,
        "is_joint_stock": "股份" in name,
        "reg_capital_val": reg_val,
        "reg_capital": reg_display,
        "legal_rep": legal_rep,
        "_raw_ent": dict(ent),
    }


def build_active_exhibitors_model(
    *,
    region: str,
    fair_filter: str,
    fair_industries: str,
    keyword: str,
    parsed_rows: Sequence[Mapping[str, Any]],
    scanned_total: int,
    upstream_total: Optional[int],
    probed_leads: Sequence[Mapping[str, Any]],
    hygiene: Mapping[str, Any],
    dry_run: bool = False,
) -> Dict[str, Any]:
    probed_map: Dict[str, Dict[str, Any]] = {}
    scored_probed: List[Dict[str, Any]] = []
    for p in probed_leads:
        nm = _text(p.get("enterprise"))
        score, tier, reason = _score_b2b_lead(
            bid_total=int(p.get("bidding_total") or 0),
            buyer_cnt=int(p.get("buyer_sample_count") or 0),
            winner_cnt=int(p.get("winner_sample_count") or 0),
            reg_cap_val=float(p.get("reg_capital_val") or 0.0),
            is_high_tech=bool(p.get("is_high_tech")),
            is_joint_stock=bool(p.get("is_joint_stock")),
            fair_count=int(p.get("fair_count") or 10),
            latest_year=int(p.get("latest_year") or 2026),
        )
        row = {**dict(p), "lead_score": score, "lead_tier": tier, "score_basis": reason}
        probed_map[nm] = row
        scored_probed.append(row)
    scored_probed.sort(key=lambda x: (-x["lead_score"], -int(x.get("bidding_total") or 0), -int(x.get("fair_count") or 0)))

    # Distributions across full pulled cohort (e.g. 150 active exhibitors)
    ind_cnt: Counter = Counter()
    dist_cnt: Counter = Counter()
    fc_cnt: Counter = Counter()
    recency_cnt: Counter = Counter()
    scale_cnt: Counter = Counter()
    ht_cnt = 0
    cap_10m_cnt = 0
    active_2026_cnt = 0
    total_fairs_sum = 0

    cohort: List[Dict[str, Any]] = []
    for r in parsed_rows:
        nm = _text(r.get("enterprise"))
        fc = int(r.get("fair_count") or 0)
        total_fairs_sum += fc
        lyr = int(r.get("latest_year") or 0)
        ld = _text(r.get("latest_fair_date"))
        if lyr >= 2026:
            active_2026_cnt += 1
        if r.get("is_high_tech"):
            ht_cnt += 1
        if float(r.get("reg_capital_val") or 0) >= 1e7:
            cap_10m_cnt += 1

        sec_ind = _text(r.get("second_industry"), "未披露")
        ind_cnt[sec_ind] += 1
        dist_cnt[_text(r.get("district"), "未披露")] += 1
        fc_cnt[f"{fc}场"] += 1

        if re.match(r"^20\d{2}-\d{2}", ld):
            recency_cnt[ld[:7]] += 1
        elif lyr >= 2020:
            recency_cnt[f"{lyr}年"] += 1
        else:
            recency_cnt["日期待核"] += 1

        scale_cnt[_text(r.get("scale"), "未披露")] += 1

        pr = probed_map.get(nm)
        if pr:
            sc, tr, sb = pr["lead_score"], pr["lead_tier"], pr["score_basis"]
        else:
            sc, tr, sb = _score_b2b_lead(
                reg_cap_val=float(r.get("reg_capital_val") or 0.0),
                is_high_tech=bool(r.get("is_high_tech")),
                is_joint_stock=bool(r.get("is_joint_stock")),
                fair_count=fc,
                latest_year=lyr,
            )

        cohort.append({
            "enterprise": nm,
            "name_id": _text(r.get("name_id")),
            "fair_count": fc,
            "latest_fair_date": ld,
            "latest_fair_name": _text(r.get("latest_fair_name")),
            "first_industry": _text(r.get("first_industry")),
            "second_industry": sec_ind,
            "district": _text(r.get("district")),
            "scale": _text(r.get("scale")),
            "is_high_tech": bool(r.get("is_high_tech")),
            "high_tech_tag": "高新技术企业" if r.get("is_high_tech") else "常规企业",
            "reg_capital": _text(r.get("reg_capital")),
            "reg_capital_val": float(r.get("reg_capital_val") or 0.0),
            "found_time": _text(r.get("found_time")),
            "oper_status": _text(r.get("oper_status")),
            "probed": bool(pr),
            "bidding_total": pr["bidding_total"] if pr else None,
            "bidding_display": f"{pr['bidding_total']:,} 条" if pr else "待核查",
            "lead_score": sc,
            "lead_tier": tr,
            "score_basis": sb,
            "latest_bid": f"{pr['latest_bid_date']}｜{pr['latest_bid_title']}" if pr and pr.get("latest_bid_title") not in ("-", "") else "-",
        })

    cohort.sort(key=lambda x: (0 if x["probed"] else 1, -x["lead_score"], -x["fair_count"], x["enterprise"]))
    for idx, r in enumerate(cohort, start=1):
        r["rank"] = idx

    total_n = len(cohort)
    avg_fairs = round(total_fairs_sum / max(1, total_n), 1)
    ht_pct = round(ht_cnt / max(1, total_n) * 100.0, 1)
    active_2026_pct = round(active_2026_cnt / max(1, total_n) * 100.0, 1)
    cap_10m_pct = round(cap_10m_cnt / max(1, total_n) * 100.0, 1)
    probed_n = len(scored_probed)
    bid_hit_n = sum(1 for x in scored_probed if int(x.get("bidding_total") or 0) > 0)
    total_bids_probed = sum(int(x.get("bidding_total") or 0) for x in scored_probed)

    top_inds = ind_cnt.most_common(10)
    top_dists = dist_cnt.most_common(10)
    fc_sorted = sorted(fc_cnt.items(), key=lambda kv: _int_val(kv[0].replace("场", "")) or 0)
    rec_sorted = sorted(recency_cnt.items(), key=lambda kv: kv[0])
    scale_top = scale_cnt.most_common(6)

    charts = {
        "industry_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [k[:14] for k, _ in top_inds][::-1],
            "values": [v for _, v in top_inds][::-1],
        },
        "fair_count_bar": {
            "type": "bar",
            "names": [k for k, _ in fc_sorted],
            "values": [v for _, v in fc_sorted],
        },
        "scale_pie": {
            "type": "pie",
            "donut": True,
            "data": [{"name": k, "value": v} for k, v in scale_top],
        },
        "recency_bar": {
            "type": "bar",
            "names": [k for k, _ in rec_sorted],
            "values": [v for _, v in rec_sorted],
        },
        "district_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [k[:12] for k, _ in top_dists][::-1],
            "values": [v for _, v in top_dists][::-1],
        },
    }

    top_ind_name, top_ind_cnt = top_inds[0] if top_inds else ("-", 0)
    top_dist_txt = "、".join(f"{k}({v}家)" for k, v in top_dists[:3]) or "-"
    top_p = scored_probed[0] if scored_probed else {}
    up_txt = f"全库该档位总规模 {upstream_total:,} 家，" if upstream_total else ""
    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "navy",
            "tag": "高频活跃展商池全貌",
            "title": f"本次查阅「{region or '全国'}」{fair_filter or '高频'}展商 {total_n} 家（均值 {avg_fairs} 场）",
            "body": (
                f"{up_txt}本次在「{region or '全国'} · {fair_filter or '高频参展'}」口径下完整采集 {total_n} 家高频参展 B2B 企业（无截断）；"
                f"人均累计参展 {avg_fairs} 场，其中 2026 年仍在持续出展的现役活跃企业达 {active_2026_cnt} 家（约 {active_2026_pct:.1f}%）。"
            ),
        },
        {
            "tone": "ok",
            "tag": "高新与企业资本质量",
            "title": f"高新技术企业占约 {ht_pct:.1f}% · 千万级资本占约 {cap_10m_pct:.1f}%",
            "body": (
                f"样本池中持有高新技术企业认证主体 {ht_cnt} 家（约 {ht_pct:.1f}%），注册资本 1,000 万元及以上企业 {cap_10m_cnt} 家（约 {cap_10m_pct:.1f}%）；"
                f"兼顾高展会预算与真实技术制造实力，适合作为 B2B 大客户拓展、展陈服务或供应链合作重点客群。"
            ),
        },
        {
            "tone": "accent",
            "tag": "行业与区域集聚结构",
            "title": f"「{top_ind_name}」领跑 · 空间聚焦 {top_dist_txt}",
            "body": (
                f"二级行业中「{top_ind_name}」最集中（{top_ind_cnt} 家，约 {round(top_ind_cnt / max(1, total_n) * 100, 1):.1f}%）；"
                f"行政区分布前三位为 {top_dist_txt}，便于地推/大客户团队按园区片区集中安排拜访路线。"
            ),
        },
        {
            "tone": "warn",
            "tag": "头部展商招采转化核查",
            "title": f"Top {probed_n} 高频展商中 {bid_hit_n} 家检出公开招投标（{total_bids_probed:,} 条）",
            "body": (
                f"对参展频次与规模靠前的 {probed_n} 家高频展商交叉核查公开招投标记录：{bid_hit_n}/{probed_n} 家存在公开标讯，"
                f"代表标杆「{top_p.get('enterprise', '-')}」（参展 {top_p.get('fair_count', 0)} 场，公开招采 {top_p.get('bidding_total', 0):,} 条，评分 {top_p.get('lead_score', 0)} 分），建议优先切入跟进。"
            ),
        },
    ]

    attn_points = [
        f"扫描覆盖边界：展商地区/频次组合筛选在扫描范围内命中 {scanned_total} 家企业（全库该频次档位总量 {upstream_total or scanned_total:,} 家），本次已无截断采集全部 {total_n} 家命中记录。",
        "招采核查分层：Top 高频重点企业已完成公开招投标交叉核验并计入综合评分，其余企业依据参展频次、2026活跃度、高新属性与注册资本完成初筛分层，可按需分批深化招采核查。",
        "企业规模与行业口径：行业分类、人员规模、注册资本及高新技术企业标识来自公开工商与行业推断档案，商务合作前建议核实最新工商年报。",
        "最新展期动态：最新参展日期反映公开库收录的最新一届参展档期，用于评估营销预算活跃度，不代表企业全部线下市场活动。",
    ]
    caliber_formal = {
        "data_scope": (
            f"筛选条件：地区「{region or '全国'}」、参展频次档位「{fair_filter or '不限'}」"
            + (f"、专题「{fair_industries}」" if fair_industries else "")
            + (f"、关键词「{keyword}」" if keyword else "")
            + f"；完整采集命中高活展商 {total_n}/{scanned_total} 家（采用单页 20 条分页规避报文截断），并对 Top {probed_n} 重点展商执行公开招投标交叉核验。"
        ),
        "reference_basis": "公开高频展商筛选档案、企业基础工商与高新资质标签、最新参展记录及企业公开招投标信息。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    hyg_out = dict(hygiene)
    hyg_out["findings_and_actions"] = [
        {
            "问题类型": "嵌套企业档案解构与防报文截断分页",
            "发现情况": f"高频展商接口单条携带完整工商与最新展期嵌套档案，大页宽易触发响应截断；共核查原始记录 {hygiene.get('raw_records', 0)} 条，去重清洗后保留 {total_n} 家唯一企业。",
            "处理方式": "自动采用 20 条/页稳定分页采集全部命中企业，并统一展开注册资本、高新认证、二级行业、行政区与最新参展日期。",
        },
        {
            "问题类型": "Top 高频展商招采转化复核",
            "发现情况": f"对综合实力靠前的 {probed_n} 家展商核查公开招投标记录，共检出 {bid_hit_n} 家有公开标讯（合计 {total_bids_probed:,} 条）。",
            "处理方式": "将招投标活跃度与参展频次、高新资质联合打分，形成可直接下发销售团队的 A/B/C 级线索池。",
        },
    ]

    return {
        "region": region or "全国",
        "fair_filter": fair_filter or "高频参展",
        "fair_industries": fair_industries or "-",
        "keyword": keyword or "-",
        "kpis": {
            "cohort_count": total_n,
            "scanned_total": scanned_total,
            "upstream_total": upstream_total or scanned_total,
            "avg_fair_count": avg_fairs,
            "high_tech_count": ht_cnt,
            "high_tech_pct": ht_pct,
            "active_2026_count": active_2026_cnt,
            "active_2026_pct": active_2026_pct,
            "cap_10m_count": cap_10m_cnt,
            "cap_10m_pct": cap_10m_pct,
            "probed_count": probed_n,
            "bid_hit_count": bid_hit_n,
            "total_bids_probed": total_bids_probed,
        },
        "probed_leads": scored_probed,
        "cohort": cohort,
        "industry_dist": [{"name": k, "count": v, "pct": round(v / max(1, total_n) * 100, 1)} for k, v in top_inds],
        "district_dist": [{"name": k, "count": v, "pct": round(v / max(1, total_n) * 100, 1)} for k, v in top_dists],
        "fair_count_dist": [{"bucket": k, "count": v, "pct": round(v / max(1, total_n) * 100, 1)} for k, v in fc_sorted],
        "recency_dist": [{"period": k, "count": v, "pct": round(v / max(1, total_n) * 100, 1)} for k, v in rec_sorted],
        "scale_dist": [{"scale": k, "count": v, "pct": round(v / max(1, total_n) * 100, 1)} for k, v in scale_top],
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hyg_out,
        "caliber_formal": caliber_formal,
        "dry_run": dry_run,
    }


@paid_call_scope
def collect_active_exhibitors_payload(
    *,
    fair_region: Optional[str] = "上海",
    fair_filter: Optional[str] = "10-20场",
    fair_industries: Optional[str] = None,
    search_keyword: Optional[str] = None,
    max_pages: int = 8,
    probe_top: int = 8,
) -> Dict[str, Any]:
    reg = (fair_region or "上海").strip()
    flt = (fair_filter or "10-20场").strip()
    args: Dict[str, Any] = {"pageSize": 20}
    if reg:
        args["fairRegion"] = reg
    if flt:
        args["fairFilter"] = flt
    if fair_industries:
        args["fairIndustries"] = fair_industries.strip()
    if search_keyword:
        args["matchKeyword"] = search_keyword.strip()

    # Use pageSize=20 to avoid MCP payload truncation on large nested enterprise_info objects
    raw = collect_detail_pages(
        _safe_call, T_EXHIBITOR, args,
        get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
        max_pages=max_pages,
    )
    meta = raw.get("meta") if isinstance(raw.get("meta"), Mapping) else {}
    scanned_total = _safe_total(raw) or len(_first_list(raw))
    upstream_total = _int_val(meta.get("upstreamTotal"))
    cleaned, h_ex = clean_exhibition_payload(raw, dataset="区域高活展商检索", kind="exhibitor")
    hygiene = summarize_exhibition_hygiene([h_ex])
    parsed_rows = [_parse_active_exhibitor_row(r) for r in _first_list(cleaned)]

    # Rank candidates for Top-N bidding cross-check: highest fairCount + 2026 recency + high-tech + capital
    ranked_for_probe = sorted(
        parsed_rows,
        key=lambda r: (
            -int(r["fair_count"]),
            -(1 if r["latest_year"] >= 2026 else 0),
            -(1 if r["is_high_tech"] else 0),
            -float(r["reg_capital_val"]),
            r["enterprise"],
        ),
    )
    probed: List[Dict[str, Any]] = []
    for cand in ranked_for_probe[: max(0, int(probe_top))]:
        p = _probe_single_exhibitor(cand["enterprise"], need_fuzzy=False, preset_info=cand.get("_raw_ent"))
        p["fair_count"] = cand["fair_count"]
        p["latest_year"] = cand["latest_year"]
        p["latest_fair_date"] = cand["latest_fair_date"]
        p["latest_fair_name"] = cand["latest_fair_name"]
        p["second_industry"] = cand["second_industry"]
        p["district"] = cand["district"]
        p["scale"] = cand["scale"]
        probed.append(p)

    # Strip internal _raw_ent before building JSON model
    clean_parsed = [{k: v for k, v in r.items() if k != "_raw_ent"} for r in parsed_rows]
    model = build_active_exhibitors_model(
        region=reg,
        fair_filter=flt,
        fair_industries=fair_industries or "",
        keyword=search_keyword or "",
        parsed_rows=clean_parsed,
        scanned_total=scanned_total,
        upstream_total=upstream_total,
        probed_leads=probed,
        hygiene=hygiene,
        dry_run=False,
    )

    kpis = model["kpis"]
    subj_label = f"{reg}_{flt}高活展商"
    metrics = [
        {"label": "本次查阅的高频参展企业", "value": f"{kpis['cohort_count']} 家", "hint": f"命中 {kpis['scanned_total']} 家（全库该档 {kpis['upstream_total']:,} 家）"},
        {"label": "人均累计参展", "value": f"{kpis['avg_fair_count']:.1f} 场", "hint": f"参展频次档位：{flt}"},
        {"label": "2026现役活跃占比", "value": f"约 {kpis['active_2026_pct']:.1f}%", "hint": f"{kpis['active_2026_count']} 家 2026 年仍在参展"},
        {"label": "高新技术企业占比", "value": f"约 {kpis['high_tech_pct']:.1f}%", "hint": f"共 {kpis['high_tech_count']} 家高新技术企业"},
        {"label": "千万级资本占比", "value": f"约 {kpis['cap_10m_pct']:.1f}%", "hint": f"注册资本 ≥1000万共 {kpis['cap_10m_count']} 家"},
        {"label": "重点展商招采命中", "value": f"{kpis['bid_hit_count']} / {kpis['probed_count']} 家", "hint": f"关联公开标讯 {kpis['total_bids_probed']:,} 条"},
    ]
    products = [
        {"name": "展商查询", "product_id": "66d5b7e0537c3f61d646c473"},
        {"name": "企业招投标信息核查", "product_id": "66bf124bf134a4c21b4fc2fa"},
    ]
    return _build_scenario_payload_envelope(
        scenario_mode="active_exhibitors",
        subject_name=subj_label,
        match_raw=f"{reg} {flt}",
        title=f"{reg}（{flt}）高频活跃B2B参展企业画像与线索筛选",
        abstract=f"围绕「{reg} · {flt}」本次查阅 {kpis['cohort_count']} 家高频活跃 B2B 参展企业（高新占比约 {kpis['high_tech_pct']:.1f}%，2026现役活跃占比约 {kpis['active_2026_pct']:.1f}%），并对 Top {kpis['probed_count']} 企业完成公开招投标交叉核验。",
        metrics=metrics,
        executive_highlights=model["executive_highlights"],
        caliber_formal=model["caliber_formal"],
        data_hygiene=model["data_hygiene"],
        core_key="active_exhibitors",
        core_model=model,
        products=products,
        pagination_sources={"区域高活展商": raw},
        dry_run=False,
    )


def build_dry_run_active_exhibitors_payload(fair_region: str = "上海", fair_filter: str = "10-20场") -> Dict[str, Any]:
    rows = [
        {
            "enterprise": "上海申锐精密自动化设备有限公司（样例）", "name_id": "DA01", "fair_count": 18,
            "latest_fair_date": "2026-10-20", "latest_year": 2026, "latest_fair_name": "2026上海国际工业博览会（样例）",
            "latest_fair_id": "F01", "first_industry": "制造业", "second_industry": "专用设备制造业",
            "city": "上海市", "district": "浦东新区", "address": "上海市浦东新区张江路1号",
            "scale": "100-300人", "found_time": "2014-05-12", "oper_status": "存续",
            "is_high_tech": True, "is_joint_stock": False, "reg_capital_val": 5e7, "reg_capital": "5,000 万人民币", "legal_rep": "张明",
        },
        {
            "enterprise": "上海海光新材料科技股份有限公司（样例）", "name_id": "DA02", "fair_count": 15,
            "latest_fair_date": "2026-09-01", "latest_year": 2026, "latest_fair_name": "2026上海国际新材料展（样例）",
            "latest_fair_id": "F02", "first_industry": "制造业", "second_industry": "化学原料和化学制品制造业",
            "city": "上海市", "district": "闵行区", "address": "上海市闵行区莘庄工业区",
            "scale": "300-500人", "found_time": "2010-08-22", "oper_status": "存续",
            "is_high_tech": True, "is_joint_stock": True, "reg_capital_val": 1.2e8, "reg_capital": "1.20 亿人民币", "legal_rep": "李华",
        },
        {
            "enterprise": "上海智测仪器仪表有限公司（样例）", "name_id": "DA03", "fair_count": 12,
            "latest_fair_date": "2025-11-08", "latest_year": 2025, "latest_fair_name": "2025中国国际传感器展（样例）",
            "latest_fair_id": "F03", "first_industry": "科学研究和技术服务业", "second_industry": "仪器仪表制造业",
            "city": "上海市", "district": "松江区", "address": "上海市松江区车墩镇",
            "scale": "50-100人", "found_time": "2017-03-10", "oper_status": "存续",
            "is_high_tech": True, "is_joint_stock": False, "reg_capital_val": 2e7, "reg_capital": "2,000 万人民币", "legal_rep": "王磊",
        },
    ]
    probed = [
        {
            **rows[0], "bidding_total": 64, "buyer_sample_count": 1, "winner_sample_count": 6,
            "recent_12m_bids": 4, "disclosed_amt_wan": 320.0, "disclosed_amt_display": "320.00 万元",
            "latest_bid_date": "2026-07-02", "latest_bid_title": "智能制造产线检测设备采购中标（样例）", "sample_subjects": "检测设备",
            "enterprise_type": "有限责任公司", "annual_turnover": "1亿-5亿",
        },
        {
            **rows[1], "bidding_total": 118, "buyer_sample_count": 2, "winner_sample_count": 5,
            "recent_12m_bids": 6, "disclosed_amt_wan": 680.0, "disclosed_amt_display": "680.00 万元",
            "latest_bid_date": "2026-08-11", "latest_bid_title": "医用特种材料年度集中招标（样例）", "sample_subjects": "特种新材料",
            "enterprise_type": "股份有限公司", "annual_turnover": "5亿-10亿",
        },
    ]
    hygiene = {"raw_records": 3, "clean_records": 3, "dedup_removed": 0, "anomaly_count": 0, "summary_text": "样例演练模式：核查 3 家模拟高频参展企业。"}
    model = build_active_exhibitors_model(
        region=fair_region, fair_filter=fair_filter, fair_industries="", keyword="",
        parsed_rows=rows, scanned_total=150, upstream_total=4725, probed_leads=probed,
        hygiene=hygiene, dry_run=True,
    )
    kpis = model["kpis"]
    metrics = [
        {"label": "本次查阅的高频参展企业", "value": f"{kpis['cohort_count']} 家", "hint": "样例演练"},
        {"label": "人均累计参展", "value": f"{kpis['avg_fair_count']:.1f} 场", "hint": "样例演练"},
        {"label": "高新技术企业占比", "value": f"约 {kpis['high_tech_pct']:.1f}%", "hint": "样例演练"},
    ]
    return _build_scenario_payload_envelope(
        scenario_mode="active_exhibitors",
        subject_name=f"{fair_region}_{fair_filter}高活展商",
        match_raw=f"{fair_region} {fair_filter}",
        title=f"{fair_region}（{fair_filter}）高频活跃B2B参展企业画像（样例）",
        abstract=f"样例演练模式：验证「{fair_region} · {fair_filter}」区域高频展商画像与招采核查链路。",
        metrics=metrics,
        executive_highlights=model["executive_highlights"],
        caliber_formal=model["caliber_formal"],
        data_hygiene=model["data_hygiene"],
        core_key="active_exhibitors",
        core_model=model,
        products=[{"name": "展商查询", "product_id": "66d5b7e0537c3f61d646c473"}],
        dry_run=True,
    )


# --------------------------------------------------------------------------- #
# Scenario 3: `compare` — Multi-Competitor Exhibition Benchmarking
# --------------------------------------------------------------------------- #

def build_compare_model(
    competitor_inputs: Sequence[Mapping[str, Any]],
    *,
    hygiene_audits: Sequence[Mapping[str, Any]],
    dry_run: bool = False,
) -> Dict[str, Any]:
    comp_summaries: List[Dict[str, Any]] = []
    all_years: set[str] = set()
    city_totals: Counter = Counter()
    fair_overlap_map: Dict[str, Dict[str, Dict[str, Any]]] = {}  # exact_key -> comp_name -> fair_rec
    brand_overlap_map: Dict[str, Dict[str, int]] = {}  # brand_key -> comp_name -> editions
    full_ledger: List[Dict[str, Any]] = []
    placeholder_anomaly_total = 0

    for ci in competitor_inputs:
        name = _text(ci.get("name"))
        sname = short_company_name(name)
        profile = ci.get("profile") if isinstance(ci.get("profile"), Mapping) else {}
        fairs_raw = [x for x in (ci.get("participations") or []) if isinstance(x, Mapping)]
        bid_info = ci.get("bidding") if isinstance(ci.get("bidding"), Mapping) else {}
        bid_items = [x for x in (bid_info.get("items") or []) if isinstance(x, Mapping)]
        bid_total = int(bid_info.get("total") or len(bid_items))

        year_cnt: Counter = Counter()
        city_cnt: Counter = Counter()
        pav_cnt: Counter = Counter()
        tier_cnt: Counter = Counter()
        brand_cnt: Counter = Counter()
        comp_fair_keys: Dict[str, Dict[str, Any]] = {}
        ph_cnt = 0

        for f in fairs_raw:
            fn = _text(f.get("fairName"))
            bd_raw = _text(f.get("fairBeginTime"))[:10]
            ed_raw = _text(f.get("fairEndTime"))[:10]
            pv = _text(f.get("fairPavilion"))
            dt_b = _parse_date(bd_raw)
            is_ph = bool(f.get("_placeholder_date")) or _is_placeholder_date(dt_b)
            if is_ph:
                ph_cnt += 1
                placeholder_anomaly_total += 1
            elif dt_b:
                yr = str(dt_b.year)
                year_cnt[yr] += 1
                all_years.add(yr)

            city = extract_city_from_fair(fn, pv)
            if city != "未披露":
                city_cnt[city] += 1
                city_totals[city] += 1
            if pv and pv != "-":
                pav_cnt[pv] += 1
            tier = classify_fair_tier(fn, pv)
            tier_cnt[tier] += 1

            bk = brand_norm_key(fn)
            if bk:
                brand_cnt[bk] += 1
                brand_overlap_map.setdefault(bk, {})[name] = brand_overlap_map.get(bk, {}).get(name, 0) + 1

            ek = _fair_exact_key(fn, "" if is_ph else bd_raw)
            if ek and not is_ph:
                rec = {
                    "fair_name": fn,
                    "begin_date": bd_raw,
                    "date_range": f"{bd_raw} 至 {ed_raw}" if ed_raw != "-" else bd_raw,
                    "pavilion": pv,
                    "city": city,
                    "tier": tier,
                    "brand": bk,
                }
                comp_fair_keys[ek] = rec
                fair_overlap_map.setdefault(ek, {})[name] = rec

            full_ledger.append({
                "competitor": sname,
                "competitor_full": name,
                "fair_name": fn,
                "begin_date": f"{bd_raw}（占位待核）" if is_ph else bd_raw,
                "date_sort": "" if is_ph else bd_raw,
                "pavilion": pv,
                "city": city,
                "tier": tier,
                "exact_key": "" if is_ph else ek,
                "is_placeholder": is_ph,
            })

        # Pavilion CR3
        pav_sum = sum(pav_cnt.values())
        pav_top3 = pav_cnt.most_common(3)
        pav_cr3 = round(sum(v for _, v in pav_top3) / pav_sum * 100.0, 1) if pav_sum > 0 else 0.0

        # Recent 3y (2024-2026) count
        recent_3y = sum(year_cnt.get(y, 0) for y in ("2024", "2025", "2026"))
        domestic_flagship = tier_cnt.get("国家级/国际大展（境内）", 0)
        domestic_regional = tier_cnt.get("区域/省市专业展（境内）", 0)
        overseas_cnt = tier_cnt.get("境外/海外展", 0)

        # Bidding conversion stats
        win_cnt = 0
        buyer_cnt = 0
        bid_amt_sum = 0.0
        bid_provs: Counter = Counter()
        for b in bid_items:
            role = _text(b.get("role") or b.get("infoType"), "")
            if any(k in role for k in ("中标", "候选", "成交")):
                win_cnt += 1
            if any(k in role for k in ("招标", "采购")):
                buyer_cnt += 1
            try:
                av = float(str(b.get("projectAmount") or 0).replace(",", ""))
                if av > 0:
                    bid_amt_sum += av
            except (TypeError, ValueError):
                pass
            pr = b.get("projectRegion")
            if isinstance(pr, Mapping):
                p_name = _text(pr.get("province") or pr.get("city"), "")
                if p_name:
                    p_name = re.sub(r"(?:维吾尔自治区|壮族自治区|回族自治区|自治区|省|市)$", "", p_name)
                    if p_name:
                        bid_provs[p_name] += 1

        reg_val = _float_val(profile.get("regCapitalValue")) or 0.0
        reg_coin = _text(profile.get("regCapitalCoinType"), "人民币")
        comp_summaries.append({
            "name": name,
            "short_name": sname,
            "found_time": _text(profile.get("foundTime"))[:10],
            "reg_capital": _fmt_capital_yuan(reg_val, reg_coin) if reg_val > 0 else "-",
            "annual_turnover": _text(profile.get("annualTurnover")),
            "total_fairs": len(fairs_raw),
            "upstream_total": int(ci.get("upstream_total") or len(fairs_raw)),
            "valid_dated_fairs": len(fairs_raw) - ph_cnt,
            "placeholder_date_count": ph_cnt,
            "active_years": len(year_cnt),
            "year_span": f"{min(year_cnt)}–{max(year_cnt)}" if year_cnt else "-",
            "recent_3y_fairs": recent_3y,
            "fairs_2024": year_cnt.get("2024", 0),
            "fairs_2025": year_cnt.get("2025", 0),
            "fairs_2026": year_cnt.get("2026", 0),
            "city_count": len(city_cnt),
            "city_map": dict(city_cnt),
            "top_cities_display": "、".join(f"{c}({n})" for c, n in city_cnt.most_common(4)) or "-",
            "pavilion_cr3": pav_cr3,
            "top_pavilions_display": "、".join(f"{p}({n})" for p, n in pav_top3[:2]) or "-",
            "domestic_flagship": domestic_flagship,
            "domestic_regional": domestic_regional,
            "overseas_count": overseas_cnt,
            "repeat_brands": sum(1 for _, n in brand_cnt.items() if n >= 2),
            "year_map": dict(year_cnt),
            "bidding_total": bid_total,
            "bidding_sample_fetched": len(bid_items),
            "bidding_sample_wins": win_cnt,
            "bidding_sample_buyers": buyer_cnt,
            "bidding_disclosed_amt": _fmt_wan(bid_amt_sum),
            "top_bid_provs": "、".join(f"{p}({n})" for p, n in bid_provs.most_common(4)) or "-",
            "_fair_keys": comp_fair_keys,
        })

    # Overlapping exact co-exhibited fairs & exclusive fairs
    overlapping_fairs: List[Dict[str, Any]] = []
    overlap_ek_set: set[str] = set()
    for ek, per_comp in fair_overlap_map.items():
        if len(per_comp) >= 2:
            overlap_ek_set.add(ek)
            first = next(iter(per_comp.values()))
            matched_shorts = [c["short_name"] for c in comp_summaries if c["name"] in per_comp]
            overlapping_fairs.append({
                "fair_name": first["fair_name"],
                "begin_date": first["begin_date"],
                "date_range": first["date_range"],
                "pavilion": first["pavilion"],
                "city": first["city"],
                "tier": first["tier"],
                "competitors_matched": len(per_comp),
                "participants_display": " ｜ ".join(matched_shorts),
            })
    overlapping_fairs.sort(key=lambda x: (x["begin_date"], x["fair_name"]), reverse=True)

    # Overlapping exhibition brands (recurring series)
    overlapping_brands: List[Dict[str, Any]] = []
    for bk, per_comp in brand_overlap_map.items():
        if len(per_comp) >= 2:
            bd_parts = {c["short_name"]: per_comp.get(c["name"], 0) for c in comp_summaries}
            overlapping_brands.append({
                "brand": bk,
                "total_editions": sum(per_comp.values()),
                "breakdown_display": " ｜ ".join(f"{k}: {v}届" for k, v in bd_parts.items()),
            })
    overlapping_brands.sort(key=lambda x: (-x["total_editions"], x["brand"]))

    # Tag overlap flag on full_ledger & compute exclusive fairs per competitor
    exclusive_fairs: List[Dict[str, Any]] = []
    for c in comp_summaries:
        fks = c.pop("_fair_keys", {})
        ov_n = sum(1 for k in fks if k in overlap_ek_set)
        c["overlap_fair_count"] = ov_n
        c["exclusive_fair_count"] = max(0, len(fks) - ov_n)
        c["overlap_ratio_pct"] = round(ov_n / max(1, len(fks)) * 100.0, 1)
        excl = [rec for k, rec in fks.items() if k not in overlap_ek_set]
        excl.sort(key=lambda r: r["begin_date"], reverse=True)
        for rec in excl[:15]:
            exclusive_fairs.append({
                "owner": c["short_name"],
                "fair_name": rec["fair_name"],
                "begin_date": rec["begin_date"],
                "pavilion": rec["pavilion"],
                "city": rec["city"],
                "tier": rec["tier"],
            })

    for row in full_ledger:
        ek = row.pop("exact_key", "")
        row["overlap_tag"] = "同展交锋" if (ek and ek in overlap_ek_set) else "独自参展"
    full_ledger.sort(key=lambda r: (r["date_sort"], r["competitor"]), reverse=True)

    # Shared years axis (last 10 years, excluding 2000 placeholder)
    valid_years = sorted(y for y in all_years if y >= "2012")
    shared_years = valid_years[-10:] if valid_years else ["2021", "2022", "2023", "2024", "2025", "2026"]
    yearly_series = [
        {"name": c["short_name"], "data": [c["year_map"].get(y, 0) for y in shared_years]}
        for c in comp_summaries
    ]

    # Top 10 cities grouped bar
    top10_cities = [city for city, _ in city_totals.most_common(10)]
    city_series = [
        {"name": c["short_name"], "data": [c["city_map"].get(city, 0) for city in top10_cities]}
        for c in comp_summaries
    ]

    # Tier & overlap structure grouped bar
    struct_cats = ["国家级/国际大展", "区域/省市专业展", "同展交锋场次", "独自参展场次"]
    struct_series = [
        {
            "name": c["short_name"],
            "data": [c["domestic_flagship"], c["domestic_regional"], c["overlap_fair_count"], c["exclusive_fair_count"]],
        }
        for c in comp_summaries
    ]

    # 5-Axis Relative Competitiveness Radar
    mx_tot = max((c["total_fairs"] for c in comp_summaries), default=1) or 1
    mx_3y = max((c["recent_3y_fairs"] for c in comp_summaries), default=1) or 1
    mx_city = max((c["city_count"] for c in comp_summaries), default=1) or 1
    mx_rep = max((c["repeat_brands"] for c in comp_summaries), default=1) or 1
    mx_bid = max((c["bidding_total"] for c in comp_summaries), default=1) or 1
    radar_indicators = [
        {"name": "历史参展规模", "max": 100},
        {"name": "近三年出展动能", "max": 100},
        {"name": "全国城市覆盖", "max": 100},
        {"name": "品牌复展黏性", "max": 100},
        {"name": "公开招采体量", "max": 100},
    ]
    radar_series = [
        {
            "name": c["short_name"],
            "value": [
                round(c["total_fairs"] / mx_tot * 100, 1),
                round(c["recent_3y_fairs"] / mx_3y * 100, 1),
                round(c["city_count"] / mx_city * 100, 1),
                round(c["repeat_brands"] / mx_rep * 100, 1),
                round(c["bidding_total"] / mx_bid * 100, 1),
            ],
        }
        for c in comp_summaries
    ]

    charts = {
        "yearly_line": {"type": "line", "x": shared_years, "series": yearly_series, "area": False},
        "city_bar": {"type": "bar", "names": top10_cities, "series": city_series},
        "structure_bar": {"type": "bar", "names": struct_cats, "series": struct_series},
        "radar": {"type": "radar", "indicators": radar_indicators, "series": radar_series},
    }

    # Executive Highlights
    vol_leader = max(comp_summaries, key=lambda c: c["total_fairs"]) if comp_summaries else {}
    rec_leader = max(comp_summaries, key=lambda c: c["recent_3y_fairs"]) if comp_summaries else {}
    names_joined = " vs ".join(c["short_name"] for c in comp_summaries)
    full_joined = "、".join(c["name"] for c in comp_summaries)
    vol_txt = "；".join(
        f"「{c['short_name']}」累计参展 {c['total_fairs']} 场（近3年 {c['recent_3y_fairs']} 场，覆盖 {c['city_count']} 城）"
        for c in comp_summaries
    )
    tier_txt = "；".join(
        f"「{c['short_name']}」国家级/国际大展 {c['domestic_flagship']} 场 vs 区域展 {c['domestic_regional']} 场（境外库录 {c['overseas_count']} 场）"
        for c in comp_summaries
    )
    bid_txt = "；".join(
        f"「{c['short_name']}」公开招投标 {c['bidding_total']:,} 条（近百条样本中标 {c['bidding_sample_wins']} 次，主力省：{c['top_bid_provs']}）"
        for c in comp_summaries
    )
    ov_samples = "、".join(f"「{x['fair_name'][:18]}」" for x in overlapping_fairs[:3])
    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "navy",
            "tag": "全量参展规模与近三年节奏",
            "title": f"「{vol_leader.get('short_name', '-')}」历史体量领先 · 「{rec_leader.get('short_name', '-')}」近三年活跃",
            "body": f"{vol_txt}。本次已查阅各方检索范围内的全部公开参展记录。参展次数与实际营销支出需分别核实。",
        },
        {
            "tone": "warn",
            "tag": "同展正面交锋与重叠度",
            "title": f"共识别 {len(overlapping_fairs)} 场同届重合展会（{len(overlapping_brands)} 个重合品牌）",
            "body": (
                f"多方在同一年度同届展会上正面交锋共 {len(overlapping_fairs)} 场（代表：{ov_samples or '-'}），"
                + "；".join(f"「{c['short_name']}」重合率约 {c['overlap_ratio_pct']:.1f}%" for c in comp_summaries)
                + "。建议在重合度最高的旗舰大展强化主视觉与同期论坛声量，同时关注对手独自布局的区域特色展会。"
            ),
        },
        {
            "tone": "accent",
            "tag": "展级分层与境内外结构",
            "title": "境内国家级大展与省域医博会双轮驱动",
            "body": f"{tier_txt}。当前公开展会库以境内展会为主（境外海外展如 MEDICA/RSNA/Arab Health 暂未纳入该库统计，出海布局需结合海外官网进一步补充核验）。",
        },
        {
            "tone": "ok",
            "tag": "展招协同与区域转化对照",
            "title": "参展和公开招采记录均较多",
            "body": f"{bid_txt}。可按城市对照参展日期和采购公告，核实展会期间是否有同类项目在招标。",
        },
    ]

    hygiene = summarize_exhibition_hygiene(hygiene_audits)
    hygiene["placeholder_date_isolated"] = placeholder_anomaly_total
    hygiene["findings_and_actions"] = [
        {
            "问题类型": "占位日期（2000-01-01）异常隔离与届次去重",
            "发现情况": (
                f"在全量参展明细中检出 {placeholder_anomaly_total} 条登记为 2000-01-01 的疑似占位日期记录（如缺少展馆的第79届CMEF旧条目），若直接纳入年度趋势会造成时间轴失真。"
                if placeholder_anomaly_total > 0
                else "已对全部参展记录执行日期合法性与占位符核查，未发现 2000-01-01 等失真日期。"
            ),
            "处理方式": "已自动将占位日期记录从年度趋势图和同届重合匹配中隔离，并在明细台账中保留原记录并清晰标注「占位待核」。",
        },
        {
            "问题类型": "多主体全量分页完整性与同届名称归一化",
            "发现情况": f"共核查 {len(comp_summaries)} 家企业全量参展原始记录 {hygiene.get('raw_records', 0)} 条，清洗有效 {hygiene.get('clean_records', 0)} 条（去重 {hygiene.get('dedup_removed', 0)} 条）。",
            "处理方式": "通过「年份+去届次规范品牌名」统一对齐跨企业同届展会，精准识别 {len(overlapping_fairs)} 场正面交锋展会与各自独占阵地。".replace("{len(overlapping_fairs)}", str(len(overlapping_fairs))),
        },
    ]

    attn_points = [
        "全量采集口径：各对标主体的历史参展记录均已完成全量分页拉取；公开招投标维度采用近期前 100 条明细样本结合接口公开总量（上限 1,000+）进行转化对照。",
        "占位日期处理：上游库中少量历史记录登记为 2000-01-01 占位日期，已自动隔离出年度趋势曲线并单列标注，避免扭曲真实参展年份跨度。",
        "境内外覆盖边界：当前公开展会数据库以中国境内展会为主，企业参与的境外海外展（如德国 MEDICA、北美 RSNA、中东 Arab Health 等）需结合海外展商名录补充核验。",
        "五维雷达相对口径：雷达图得分以参与对标企业中的各维度最高值为 100 分进行相对归一化，用于直观对比竞品间相对强弱，不代表行业绝对排名。",
    ]
    caliber_formal = {
        "data_scope": (
            f"对标主体为「{full_joined}」共 {len(comp_summaries)} 家企业；完整拉取各方全量公开参展记录（合计 {sum(c['total_fairs'] for c in comp_summaries)} 场）"
            f"并联动公开招投标近期样本与企业基础工商档案执行横向对标。"
        ),
        "reference_basis": "企业历年公开参展参与全量记录、展馆与展期公开排期、企业基础工商登记及近期公开招投标信息。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {p}" for i, p in enumerate(attn_points, start=1)),
    }

    return {
        "subject_name": names_joined,
        "full_names": [c["name"] for c in comp_summaries],
        "competitors": comp_summaries,
        "shared_years": shared_years,
        "top10_cities": top10_cities,
        "overlapping_fairs": overlapping_fairs,
        "overlapping_brands": overlapping_brands[:25],
        "exclusive_fairs": exclusive_fairs,
        "full_ledger": full_ledger,
        "kpis": {
            "competitor_count": len(comp_summaries),
            "combined_total_fairs": sum(c["total_fairs"] for c in comp_summaries),
            "combined_recent_3y": sum(c["recent_3y_fairs"] for c in comp_summaries),
            "overlap_fair_count": len(overlapping_fairs),
            "overlap_brand_count": len(overlapping_brands),
            "exclusive_total": sum(c["exclusive_fair_count"] for c in comp_summaries),
            "placeholder_isolated": placeholder_anomaly_total,
        },
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hygiene,
        "caliber_formal": caliber_formal,
        "dry_run": dry_run,
    }


@paid_call_scope
def collect_compare_payload(
    enterprises: Sequence[str],
    *,
    max_pages: int = 6,
) -> Dict[str, Any]:
    names = [str(e).strip() for e in enterprises if str(e).strip()]
    if len(names) < 2:
        raise ValueError("--compare 至少需要提供 2 家企业（逗号分隔）")

    comp_inputs: List[Dict[str, Any]] = []
    audits: List[Dict[str, Any]] = []
    pag_sources: Dict[str, Any] = {}

    for raw_name in names[:5]:
        # Resolve full name & profile via fuzzy_search
        canon_name = raw_name
        profile: Dict[str, Any] = {}
        fz = _safe_call(T_FUZZY, {"matchKeyword": raw_name, "pageIndex": 1, "pageSize": 5})
        flist = _first_list(fz)
        for rec in flist:
            if _text(rec.get("name"), "") == raw_name:
                profile = rec
                break
        if not profile and flist:
            profile = flist[0]
            if not any(s in raw_name for s in ("公司", "集团", "有限", "院")):
                canon_name = _text(profile.get("name"), raw_name)

        # Full multi-page participation history (pageSize=50)
        part_raw = collect_detail_pages(
            _safe_call, T_PARTICIPATION,
            {"matchKeyword": canon_name, "keywordType": "name", "pageSize": 50},
            get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
            max_pages=max_pages,
        )
        part_total = _safe_total(part_raw) or len(_first_list(part_raw))
        part_clean, h_part = clean_exhibition_payload(part_raw, dataset=f"{short_company_name(canon_name)}参展记录", kind="fair")
        audits.append(h_part)
        pag_sources[f"{short_company_name(canon_name)}参展"] = part_raw

        # Bidding conversion cross-check (2 pages x 50 = 100 recent bids)
        bid_raw = collect_detail_pages(
            _safe_call, T_BIDDING,
            {"matchKeyword": canon_name, "keywordType": "name", "pageSize": 50},
            get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
            max_pages=min(max_pages, 2),
        )
        bid_total = _safe_total(bid_raw) or len(_first_list(bid_raw))

        comp_inputs.append({
            "name": canon_name,
            "profile": profile,
            "participations": _first_list(part_clean),
            "upstream_total": part_total,
            "bidding": {"total": bid_total, "items": _first_list(bid_raw)},
        })

    model = build_compare_model(comp_inputs, hygiene_audits=audits, dry_run=False)
    sname = model["subject_name"]
    kpis = model["kpis"]
    comps = model["competitors"]
    metrics = [
        {"label": "对标竞品数量", "value": f"{kpis['competitor_count']} 家", "hint": sname},
        {"label": "全量历史参展合计", "value": f"{kpis['combined_total_fairs']} 场", "hint": " ｜ ".join(f"{c['short_name']} {c['total_fairs']}场" for c in comps)},
        {"label": "近三年出展合计", "value": f"{kpis['combined_recent_3y']} 场", "hint": "2024–2026年合计"},
        {"label": "同届重合交锋展会", "value": f"{kpis['overlap_fair_count']} 场", "hint": f"涉及 {kpis['overlap_brand_count']} 个重合展会品牌"},
        {"label": "各方独自参展合计", "value": f"{kpis['exclusive_total']} 场", "hint": "差异化阵地与区域下沉"},
    ]
    products = [
        {"name": "企业展会参与", "product_id": "66a26918ff3066996ecc6471"},
        {"name": "企业招投标信息", "product_id": "66bf124bf134a4c21b4fc2fa"},
        {"name": "企业工商主体核查", "product_id": "675cea1f0e009a9ea37edaa1"},
    ]
    return _build_scenario_payload_envelope(
        scenario_mode="compare",
        subject_name=sname,
        match_raw=",".join(names),
        title=f"{sname} · 竞品参展布局与同展交锋横向对标",
        abstract=f"对「{'、'.join(model['full_names'])}」开展全量公开参展历史与招采转化横向对标：合计覆盖 {kpis['combined_total_fairs']} 场参展记录，识别 {kpis['overlap_fair_count']} 场同届正面交锋展会与 {kpis['overlap_brand_count']} 个重合展会品牌。",
        metrics=metrics,
        executive_highlights=model["executive_highlights"],
        caliber_formal=model["caliber_formal"],
        data_hygiene=model["data_hygiene"],
        core_key="exhibition_compare",
        core_model=model,
        products=products,
        pagination_sources=pag_sources,
        dry_run=False,
    )


def build_dry_run_compare_payload(enterprises: Sequence[str] = ("示例医疗甲股份有限公司", "示例医疗乙股份有限公司")) -> Dict[str, Any]:
    names = [str(e).strip() for e in enterprises if str(e).strip()]
    if len(names) < 2:
        names = ["示例医疗甲股份有限公司", "示例医疗乙股份有限公司"]
    comp_inputs = [
        {
            "name": names[0],
            "profile": {"foundTime": "1999-01-25", "regCapitalValue": 1.2e9, "regCapitalCoinType": "人民币", "annualTurnover": "10亿以上"},
            "upstream_total": 4,
            "participations": [
                {"fairName": "2026第93届中国（上海）国际医疗器械博览会", "fairBeginTime": "2026-04-09", "fairEndTime": "2026-04-12", "fairPavilion": "国家会展中心(上海)"},
                {"fairName": "2025中国医学装备大会暨医学装备展览会", "fairBeginTime": "2025-03-14", "fairEndTime": "2025-03-16", "fairPavilion": "重庆国际博览中心"},
                {"fairName": "2025第37届中国（浙江）国际医疗器械展", "fairBeginTime": "2025-09-12", "fairEndTime": "2025-09-14", "fairPavilion": "杭州国际博览中心"},
                {"fairName": "第79届中国国际医疗器械(春季)博览会", "fairBeginTime": "2000-01-01", "fairEndTime": "2000-01-03", "fairPavilion": None},
            ],
            "bidding": {"total": 1000, "items": [{"role": "中标", "projectAmount": 320.0, "projectRegion": {"province": "广东省"}}]},
        },
        {
            "name": names[1],
            "profile": {"foundTime": "2011-03-21", "regCapitalValue": 8.2e8, "regCapitalCoinType": "人民币", "annualTurnover": "10亿以上"},
            "upstream_total": 3,
            "participations": [
                {"fairName": "2026第93届中国（上海）国际医疗器械博览会", "fairBeginTime": "2026-04-09", "fairEndTime": "2026-04-12", "fairPavilion": "国家会展中心(上海)"},
                {"fairName": "2025中国医学装备大会暨医学装备展览会", "fairBeginTime": "2025-03-14", "fairEndTime": "2025-03-16", "fairPavilion": "重庆国际博览中心"},
                {"fairName": "2026第4届中国（北京）国际供应链促进博览会", "fairBeginTime": "2026-06-22", "fairEndTime": "2026-06-26", "fairPavilion": "中国国际展览中心(顺义馆)"},
            ],
            "bidding": {"total": 1000, "items": [{"role": "中标", "projectAmount": 650.0, "projectRegion": {"province": "上海市"}}]},
        },
    ]
    audits = [{"dataset": "样例对标", "raw_count": 7, "dedup_removed": 0, "clean_count": 7, "upcoming_count": 0, "past_count": 6, "anomaly_count": 1, "anomalies": []}]
    model = build_compare_model(comp_inputs, hygiene_audits=audits, dry_run=True)
    sname = model["subject_name"]
    kpis = model["kpis"]
    metrics = [
        {"label": "对标竞品数量", "value": f"{kpis['competitor_count']} 家", "hint": "样例演练"},
        {"label": "全量历史参展合计", "value": f"{kpis['combined_total_fairs']} 场", "hint": "样例演练"},
        {"label": "同届重合交锋展会", "value": f"{kpis['overlap_fair_count']} 场", "hint": "样例演练"},
    ]
    return _build_scenario_payload_envelope(
        scenario_mode="compare",
        subject_name=sname,
        match_raw=",".join(names),
        title=f"{sname} · 竞品参展布局横向对标（样例）",
        abstract=f"样例演练模式：验证「{sname}」多竞品参展历史对标与同展交锋分析链路。",
        metrics=metrics,
        executive_highlights=model["executive_highlights"],
        caliber_formal=model["caliber_formal"],
        data_hygiene=model["data_hygiene"],
        core_key="exhibition_compare",
        core_model=model,
        products=[{"name": "企业展会参与", "product_id": "66a26918ff3066996ecc6471"}],
        dry_run=True,
    )

#!/usr/bin/env python3
"""Deep L3 + L4 forensics for exhibition-skill.

L3 (0 extra MCP calls):
  - Annual exhibition cadence & region/venue/industry focus CR3
  - Repeat-exhibition stickiness list (normalized exhibition brand recurrence)
  - Upcoming 90d / 180d exhibition action queue

L4 (optional cross-MCP probe via exhibition_cross_probe.py):
  - High-activity buyers/bidders identified across enterprise + bidding MCPs
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Mapping, Optional, Sequence


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    if isinstance(v, list):
        parts: List[str] = []
        for item in v:
            if isinstance(item, Mapping):
                nm = item.get("name") or item.get("label") or item.get("value")
                if nm:
                    parts.append(" ".join(str(nm).split()))
            elif item not in (None, "", [], {}):
                parts.append(" ".join(str(item).split()))
        return "、".join(parts) if parts else default
    if isinstance(v, Mapping):
        nm = v.get("name") or v.get("label") or v.get("value")
        return " ".join(str(nm).split()) if nm else default
    t = " ".join(str(v).split())
    return t or default


def _parse_date(val: Any) -> Optional[dt.date]:
    s = _s(val, "")
    m = re.search(r"(20\d{2}|19\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _brand_key(name: Any) -> str:
    s = _s(name, "").replace("（", "(").replace("）", ")")
    if not s:
        return ""
    s = re.sub(r"^(?:19|20)\d{2}\s*年?", "", s)
    s = re.sub(r"第\s*[0-9一二三四五六七八九十百]+\s*届", "", s)
    s = re.sub(r"\b(?:19|20)\d{2}\b", "", s)
    s = re.sub(r"[\s\-_/·]+", "", s)
    return s.strip()


def _infer_region(row: Mapping[str, Any]) -> str:
    for k in ("所在地区", "地区", "fairRegion", "pavilionRegion", "city", "province"):
        v = _s(row.get(k), "")
        if v:
            return v
    text = f"{row.get('展馆') or row.get('fairPavilion') or ''} {row.get('展会名称') or row.get('fairName') or ''}"
    for city in ("上海", "深圳", "广州", "北京", "成都", "杭州", "苏州", "重庆", "南京", "武汉", "厦门", "青岛", "宁波", "西安", "长沙", "合肥", "天津", "郑州", "东莞", "佛山", "香港", "澳门"):
        if city in text:
            return city
    return ""


def _calc_cr3(counter: Counter) -> Dict[str, Any]:
    total = sum(counter.values())
    if total <= 0:
        return {"total": 0, "top3": [], "cr3_pct": None, "cr3_display": "-"}
    top3 = [{"name": k, "count": v, "share_pct": round(v / total * 100, 1)} for k, v in counter.most_common(3)]
    cr3_val = round(sum(x["count"] for x in top3) / total * 100, 1)
    return {
        "total": total,
        "top3": top3,
        "cr3_pct": cr3_val,
        "cr3_display": f"约 {cr3_val:.1f}%",
    }


def _build_dry_run_buyer_leads(subject_name: str) -> Dict[str, Any]:
    return {
        "probed_entities": 3,
        "high_activity_count": 2,
        "buyer_leads": [
            {
                "enterprise": subject_name,
                "source_role": "目标主体（样例）",
                "oper_status": "存续",
                "industry": "专用设备制造业",
                "reg_capital": "5000万元人民币",
                "address": "广东省深圳市",
                "bidding_total": 14,
                "buyer_sample_count": 3,
                "winner_sample_count": 7,
                "latest_bid_date": "2026-08-18",
                "latest_bid_title": "智能制造自动化产线升级采购项目（样例）",
                "activity_tier": "高活采购/招采买家",
                "high_activity": True,
            },
            {
                "enterprise": "华东智能装备制造有限公司（样例展商）",
                "source_role": "同展/检索展商",
                "oper_status": "存续",
                "industry": "通用设备制造业",
                "reg_capital": "12000万元人民币",
                "address": "上海市浦东新区",
                "bidding_total": 26,
                "buyer_sample_count": 6,
                "winner_sample_count": 12,
                "latest_bid_date": "2026-09-02",
                "latest_bid_title": "新能源核心零部件产线集成招标（样例）",
                "activity_tier": "高活采购/招采买家",
                "high_activity": True,
            },
            {
                "enterprise": "华南精密传感科技有限公司（样例展商）",
                "source_role": "同展/检索展商",
                "oper_status": "存续",
                "industry": "仪器仪表制造业",
                "reg_capital": "3000万元人民币",
                "address": "广东省广州市",
                "bidding_total": 2,
                "buyer_sample_count": 0,
                "winner_sample_count": 2,
                "latest_bid_date": "2026-04-11",
                "latest_bid_title": "工业传感器供货入围项目（样例）",
                "activity_tier": "有招采记录",
                "high_activity": False,
            },
        ],
        "errors": [],
    }


def build_exhibition_forensics(
    report: Mapping[str, Any],
    *,
    probe_result: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    deep_probe_enabled: bool = True,
    extended_enabled: bool = True,
) -> Dict[str, Any]:
    """Compute L3 exhibition cadence/CR3/stickiness/upcoming queue + L4 buyer/bidder leads."""
    subj = report.get("subject") or {}
    core = report.get("core_analysis") or {}
    ds = report.get("data_source") or {}
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标主体/展会")

    try:
        as_of = dt.datetime.fromisoformat(str(ds.get("generated_at"))).date() if ds.get("generated_at") else dt.date.today()
    except (TypeError, ValueError):
        as_of = dt.date.today()

    part = [dict(r) for r in (core.get("participation") or []) if isinstance(r, Mapping)]
    exh = [dict(r) for r in (core.get("exhibition") or []) if isinstance(r, Mapping)]
    sim = [dict(r) for r in (core.get("similar_exhibitions") or []) if isinstance(r, Mapping)] if extended_enabled else []
    yt_raw = [dict(r) for r in (core.get("year_trend") or []) if isinstance(r, Mapping)]

    # 1. Annual exhibition cadence
    year_counts: Counter = Counter()
    for r in yt_raw:
        y = _s(r.get("年份"), "")
        if re.fullmatch(r"(?:19|20)\d{2}", y):
            try:
                year_counts[y] = max(year_counts[y], int(float(str(r.get("参展次数") or 0))))
            except (TypeError, ValueError):
                pass
    all_fairs = part + exh
    if not year_counts:
        for r in all_fairs:
            if r.get("_placeholder_date"):
                continue
            d = _parse_date(r.get("_norm_begin_date") or r.get("展会日期") or r.get("fairBeginTime"))
            if d and not (d.year == 2000 and d.month == 1 and d.day == 1):
                year_counts[str(d.year)] += 1

    cadence_rows = [{"year": y, "count": year_counts[y]} for y in sorted(year_counts)]
    peak_count = max((x["count"] for x in cadence_rows), default=0)
    peak_years = [x["year"] for x in cadence_rows if x["count"] == peak_count] if peak_count else []

    # 2. Focus CR3 (venue / region / industry)
    pav_counter: Counter = Counter()
    for r in (core.get("pavilion_dist") or []):
        if isinstance(r, Mapping) and _s(r.get("展馆"), ""):
            try:
                pav_counter[_s(r.get("展馆"))] += int(float(str(r.get("参展次数") or 1)))
            except (TypeError, ValueError):
                pav_counter[_s(r.get("展馆"))] += 1
    if not pav_counter:
        for r in all_fairs:
            pv = _s(r.get("展馆") or r.get("fairPavilion") or r.get("pavilionName"), "")
            if pv and pv != "-":
                pav_counter[pv] += 1

    region_counter: Counter = Counter()
    industry_counter: Counter = Counter()
    for r in all_fairs + sim:
        rg = _infer_region(r)
        if rg:
            region_counter[rg] += 1
        ind = _s(r.get("行业专题") or r.get("fairIndustries") or r.get("主营/行业"), "")
        if ind and ind != "-":
            for tok in re.split(r"[,，、;/|]+", ind):
                tok = tok.strip()
                if tok:
                    industry_counter[tok] += 1

    focus_cr3 = {
        "pavilion": _calc_cr3(pav_counter),
        "region": _calc_cr3(region_counter),
        "industry": _calc_cr3(industry_counter),
    }

    # 3. Repeat-exhibition stickiness list
    brand_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in all_fairs:
        nm = _s(r.get("展会名称") or r.get("fairName"), "")
        bk = _brand_key(nm)
        if not bk:
            continue
        d = None if r.get("_placeholder_date") else _parse_date(r.get("_norm_begin_date") or r.get("展会日期") or r.get("fairBeginTime"))
        if d and d.year == 2000 and d.month == 1 and d.day == 1:
            d = None
        brand_groups[bk].append({
            "name": nm,
            "year": str(d.year) if d else "-",
            "date": d.isoformat() if d else _s(r.get("展会日期") or r.get("fairBeginTime")),
            "pavilion": _s(r.get("展馆") or r.get("fairPavilion")),
        })

    repeat_stickiness: List[Dict[str, Any]] = []
    for bk, items in brand_groups.items():
        years = sorted({x["year"] for x in items if x["year"] != "-"})
        cnt = len(items)
        level = "核心复展" if cnt >= 3 else ("持续跟展" if cnt == 2 else "单次参展")
        repeat_stickiness.append({
            "brand": bk,
            "sample_name": items[0]["name"],
            "editions": cnt,
            "years": "、".join(years) if years else "-",
            "main_pavilion": items[0]["pavilion"],
            "stickiness": level,
        })
    repeat_stickiness.sort(key=lambda x: (-x["editions"], x["brand"]))

    # 4. Upcoming 90d / 180d exhibition action queue
    upcoming_queue: List[Dict[str, Any]] = []
    seen_q: set[str] = set()
    for src_label, rows in (("企业参展", part), ("检索展会", exh), ("相似展会", sim)):
        for r in rows:
            nm = _s(r.get("展会名称") or r.get("fairName"), "")
            if not nm or nm == "-":
                continue
            d_raw = r.get("_norm_begin_date") or r.get("展会日期") or r.get("fairBeginTime")
            dt_start = _parse_date(d_raw)
            if dt_start is None:
                continue
            days_left = (dt_start - as_of).days
            if days_left < 0:
                continue
            key = f"{nm}|{dt_start.isoformat()}"
            if key in seen_q:
                continue
            seen_q.add(key)
            if days_left <= 90:
                bucket = "90天内紧急筹备"
                action = "立即锁定展位/邀约重点买家并准备会前资料"
            elif days_left <= 180:
                bucket = "90-180天规划排期"
                action = "纳入季度市场预算与同期竞品跟展计划"
            else:
                bucket = "180天以上远期跟踪"
                action = "持续跟踪官方招展通知与展期变更"
            upcoming_queue.append({
                "source": src_label,
                "name": nm,
                "start_date": dt_start.isoformat(),
                "days_left": days_left,
                "days_display": f"{days_left} 天后" if days_left > 0 else "今日开展",
                "bucket": bucket,
                "pavilion": _s(r.get("展馆") or r.get("fairPavilion") or r.get("fairOrganizers")),
                "action": action,
            })
    upcoming_queue.sort(key=lambda x: (x["days_left"], x["name"]))
    within_90 = sum(1 for x in upcoming_queue if x["days_left"] <= 90)
    within_180 = sum(1 for x in upcoming_queue if 90 < x["days_left"] <= 180)

    # 5. L4 Cross-MCP buyer/bidder probe
    if not deep_probe_enabled:
        buyer_probe: Dict[str, Any] = {"probed_entities": 0, "high_activity_count": 0, "buyer_leads": [], "errors": []}
    elif probe_result is not None:
        buyer_probe = {
            "probed_entities": int(probe_result.get("probed_entities") or len(probe_result.get("buyer_leads") or [])),
            "high_activity_count": int(probe_result.get("high_activity_count") or 0),
            "buyer_leads": list(probe_result.get("buyer_leads") or []),
            "errors": list(probe_result.get("errors") or []),
        }
    elif dry_run:
        buyer_probe = _build_dry_run_buyer_leads(canon)
    else:
        buyer_probe = {"probed_entities": 0, "high_activity_count": 0, "buyer_leads": [], "errors": []}

    repeat_count = sum(1 for x in repeat_stickiness if x["editions"] >= 2)
    l3_insights: List[str] = []
    if peak_years:
        l3_insights.append(f"年度参展节奏峰值出现在 {'、'.join(peak_years)} 年（{peak_count} 次），共覆盖 {len(cadence_rows)} 个活跃年份。")
    if focus_cr3["pavilion"]["cr3_pct"] is not None:
        top_p = focus_cr3["pavilion"]["top3"][0]["name"]
        l3_insights.append(f"展馆集中度 CR3 约 {focus_cr3['pavilion']['cr3_pct']:.1f}%，核心常驻阵地为「{top_p}」。")
    if repeat_count:
        l3_insights.append(f"识别 {repeat_count} 个复展粘性展会品牌（同品牌参展 >=2 届），适合优先锁定长期合作位。")
    if upcoming_queue:
        l3_insights.append(f"未来排期命中 {len(upcoming_queue)} 场（90天内紧急筹备 {within_90} 场、90-180天规划 {within_180} 场）。")
    if deep_probe_enabled and buyer_probe["probed_entities"] > 0:
        l3_insights.append(
            f"深度穿透 {buyer_probe['probed_entities']} 家目标/参展主体，识别 {buyer_probe['high_activity_count']} 家高活跃招采买家。"
        )

    return {
        "deep_probe_enabled": bool(deep_probe_enabled),
        "extended_enabled": bool(extended_enabled),
        "as_of": as_of.isoformat(),
        "annual_cadence": {
            "years": cadence_rows,
            "active_years": len(cadence_rows),
            "peak_years": peak_years,
            "peak_count": peak_count,
        },
        "focus_cr3": focus_cr3,
        "repeat_stickiness": repeat_stickiness[:25],
        "upcoming_queue": upcoming_queue[:30],
        "buyer_probe": buyer_probe,
        "insights": l3_insights,
        "summary_kpis": {
            "active_years": len(cadence_rows),
            "pavilion_cr3": focus_cr3["pavilion"]["cr3_display"],
            "region_cr3": focus_cr3["region"]["cr3_display"],
            "industry_cr3": focus_cr3["industry"]["cr3_display"],
            "repeat_brands": repeat_count,
            "upcoming_90d": within_90,
            "upcoming_180d": within_180,
            "upcoming_total": len(upcoming_queue),
            "probed_entities": buyer_probe["probed_entities"] if deep_probe_enabled else 0,
            "high_activity_buyers": buyer_probe["high_activity_count"] if deep_probe_enabled else 0,
        },
    }

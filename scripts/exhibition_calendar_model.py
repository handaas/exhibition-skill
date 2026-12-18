#!/usr/bin/env python3
"""Exhibition Schedule, Countdown & Exhibitor Prospecting model for exhibition-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional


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


def _parse_start_date(val: Any) -> Optional[dt.date]:
    s = _s(val, "")
    m = re.search(r"(20\d{2}|19\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def build_exhibition_calendar_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Extract exhibition schedule, countdowns, pavilion stats & similar exhibitions."""
    subj = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标主体/展会")

    try:
        as_of = dt.datetime.fromisoformat(str(ds.get("generated_at"))).date() if ds.get("generated_at") else dt.date.today()
    except (TypeError, ValueError):
        as_of = dt.date.today()

    en = ds.get("enabled_modules") or {}
    ext_on = bool(en.get("extended_enabled", True))
    part = [dict(r) for r in (core.get("participation") or []) if isinstance(r, Mapping)]
    pav_dist = [dict(r) for r in (core.get("pavilion_dist") or []) if isinstance(r, Mapping)]
    year_trend = [dict(r) for r in (core.get("year_trend") or []) if isinstance(r, Mapping)]
    similar = [dict(r) for r in (core.get("similar_exhibitions") or []) if isinstance(r, Mapping)] if ext_on else []
    fair_exhibitors = [dict(r) for r in (core.get("fair_exhibitors") or core.get("exhibitor_search") or core.get("exhibitor") or []) if isinstance(r, Mapping)]

    events: List[Dict[str, Any]] = []
    for r in part:
        d_raw = r.get("展会日期") or r.get("fairBeginTime")
        dt_start = _parse_start_date(d_raw)
        days_left = (dt_start - as_of).days if dt_start else None
        phase = "已结束" if (days_left is not None and days_left < 0) else ("即将开展" if days_left is not None else _s(r.get("上游开放标记") or r.get("状态")))
        events.append({
            "source": "企业参展记录",
            "name": _s(r.get("展会名称") or r.get("fairName")),
            "date": _s(d_raw),
            "days_left": days_left,
            "days_display": f"{days_left} 天后" if (days_left is not None and days_left >= 0) else (f"已过 {abs(days_left)} 天" if days_left is not None else "-"),
            "pavilion": _s(r.get("展馆") or r.get("pavilionName")),
            "status": phase,
            "highlight": _s(r.get("展会亮点") or r.get("fairIndustries")),
        })
    for r in similar:
        d_raw = r.get("fairBeginTime") or r.get("展会日期")
        dt_start = _parse_start_date(d_raw)
        days_left = (dt_start - as_of).days if dt_start else None
        events.append({
            "source": "相似展会推荐",
            "name": _s(r.get("fairName") or r.get("展会名称")),
            "date": f"{_s(r.get('fairBeginTime'))} ~ {_s(r.get('fairEndTime'))}" if r.get("fairEndTime") else _s(d_raw),
            "days_left": days_left,
            "days_display": _s(r.get("fairCountDown")) if r.get("fairCountDown") not in (None, "") else (f"{days_left} 天后" if (days_left is not None and days_left >= 0) else "-"),
            "pavilion": _s(r.get("fairOrganizers") or "-"),
            "status": _s(r.get("fairIndustries")),
            "highlight": _s(r.get("fairHomepage")),
        })
    events.sort(key=lambda e: (e["days_left"] is None, abs(e["days_left"]) if e["days_left"] is not None else 99999))

    return {
        "subject_name": canon,
        "dry_run": dry_run,
        "as_of": as_of.isoformat(),
        "calendar_note": "日期倒计时仅针对明确返回公历日期的展会计算；具体展期变动与参展商名录以官方主办方实时公告为准。",
        "events": events,
        "pavilion_dist": pav_dist,
        "year_trend": year_trend,
        "similar_exhibitions": similar,
        "fair_exhibitors": fair_exhibitors,
    }

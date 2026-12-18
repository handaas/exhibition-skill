#!/usr/bin/env python3
"""First-step MCP data hygiene (dedup, date normalization, upcoming/past tagging, anomaly audit) for exhibition-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SENTINELS = {"", "-", "—", "--", "null", "none", "n/a", "暂无", "无", "未知"}


def norm_key(val: Any) -> str:
    if val in (None, ""):
        return ""
    s = str(val).strip().replace("（", "(").replace("）", ")").replace("　", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return "" if s.casefold() in _SENTINELS else s.casefold()


def normalize_date_str(val: Any) -> Tuple[str, Optional[dt.date], Optional[str]]:
    """Normalize Unix ms timestamps or date strings to YYYY-MM-DD."""
    if val in (None, "", [], {}):
        return "", None, None
    now_year = dt.datetime.now().year
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        if abs(iv) >= 100_000_000_000:
            try:
                d = dt.datetime.fromtimestamp(iv / 1000.0).date()
                s = d.strftime("%Y-%m-%d")
                if 1950 <= d.year <= now_year + 5:
                    return s, d, None
                return s, d, f"时间戳年份越界({d.year})"
            except (OverflowError, OSError, ValueError):
                return "-", None, f"非法时间戳({iv})"
    s_raw = str(val).strip()
    if s_raw.casefold() in _SENTINELS:
        return "", None, None
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s_raw)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1950 <= y <= now_year + 5) or not (1 <= mo <= 12) or not (1 <= da <= 31):
            return f"{y:04d}-{mo:02d}-{da:02d}", None, f"日期越界({s_raw})"
        try:
            d = dt.date(y, mo, da)
            return d.strftime("%Y-%m-%d"), d, None
        except ValueError:
            return f"{y:04d}-{mo:02d}-{da:02d}", None, f"无效公历日期({s_raw})"
    return s_raw, None, None


def _parse_date_range(row: Mapping[str, Any]) -> Tuple[Optional[dt.date], Optional[dt.date], Optional[str]]:
    """Extract normalized start & end dates from raw MCP fields or formatted range."""
    b_raw = row.get("fairBeginTime") or row.get("beginTime") or row.get("startDate")
    e_raw = row.get("fairEndTime") or row.get("endTime") or row.get("endDate")
    err: Optional[str] = None
    b_dt: Optional[dt.date] = None
    e_dt: Optional[dt.date] = None

    if b_raw not in (None, ""):
        _, b_dt, b_err = normalize_date_str(b_raw)
        err = err or b_err
    if e_raw not in (None, ""):
        _, e_dt, e_err = normalize_date_str(e_raw)
        err = err or e_err

    if b_dt is None and row.get("展会日期"):
        parts = re.split(r"\s*(?:至|~|到)\s*", str(row.get("展会日期")))
        if parts:
            _, b_dt, b_err = normalize_date_str(parts[0])
            err = err or b_err
        if len(parts) >= 2:
            _, e_dt, e_err = normalize_date_str(parts[1])
            err = err or e_err

    if b_dt and e_dt and e_dt < b_dt:
        err = f"结束日期早于开始日期({b_dt} > {e_dt})"
    return b_dt, e_dt, err


def classify_fair_window(
    start_dt: Optional[dt.date],
    end_dt: Optional[dt.date],
    *,
    as_of: Optional[dt.date] = None,
) -> Tuple[str, Optional[int]]:
    ref = as_of or dt.date.today()
    if start_dt is None:
        return "日期待核", None
    days_left = (start_dt - ref).days
    if days_left > 0:
        return "即将开展", days_left
    if end_dt is not None and start_dt <= ref <= end_dt:
        return "开展中", 0
    if days_left == 0:
        return "今日开展", 0
    return "已结束", days_left


def _extract_list_container(payload: Any) -> Tuple[Optional[str], List[Any], bool]:
    if isinstance(payload, list):
        return None, payload, True
    if isinstance(payload, Mapping):
        for k in ("resultList", "list", "items", "records", "data"):
            v = payload.get(k)
            if isinstance(v, list):
                return k, v, True
        res = payload.get("result")
        if isinstance(res, Mapping):
            for k in ("resultList", "list", "items", "records", "data"):
                v = res.get(k)
                if isinstance(v, list):
                    return f"result.{k}", v, True
        elif isinstance(res, list):
            return "result", res, True
    return None, [], False


def _write_back_container(payload: Any, container_key: Optional[str], cleaned: List[Any]) -> Any:
    if isinstance(payload, list) or container_key is None:
        return cleaned
    out = dict(payload)
    if container_key == "result":
        out["result"] = cleaned
    elif container_key.startswith("result."):
        sub_k = container_key.split(".", 1)[1]
        sub = dict(out.get("result") or {})
        sub[sub_k] = cleaned
        out["result"] = sub
    else:
        out[container_key] = cleaned
    return out


def clean_exhibition_payload(
    payload: Any,
    *,
    dataset: str,
    kind: str = "fair",
    as_of: Optional[dt.date] = None,
) -> Tuple[Any, Dict[str, Any]]:
    """Clean fairs, venues, or exhibitors: dedup normalized keys, normalize dates, tag upcoming vs past."""
    empty_audit = {
        "dataset": dataset,
        "raw_count": 0,
        "dedup_removed": 0,
        "clean_count": 0,
        "upcoming_count": 0,
        "past_count": 0,
        "anomaly_count": 0,
        "anomalies": [],
    }
    if payload is None or (isinstance(payload, Mapping) and ("_error" in payload or payload.get("error"))):
        return payload, empty_audit

    ckey, rows, found = _extract_list_container(payload)
    if not found:
        return payload, empty_audit

    ref_date = as_of or dt.date.today()
    raw_count = 0
    dedup_removed = 0
    upcoming_count = 0
    past_count = 0
    seen: set[Tuple[str, ...]] = set()
    cleaned: List[Dict[str, Any]] = []
    anomalies: List[Dict[str, str]] = []

    for raw in rows:
        if not isinstance(raw, Mapping):
            continue
        raw_count += 1
        row = dict(raw)

        if kind == "fair":
            for df in ("fairBeginTime", "fairEndTime", "beginTime", "endTime", "startDate", "endDate"):
                if df in row and row[df] not in (None, ""):
                    ns, _, derr = normalize_date_str(row[df])
                    if ns:
                        row[df] = ns
                    if derr:
                        anomalies.append({
                            "dataset": dataset,
                            "item": str(row.get("fairName") or row.get("展会名称") or "-")[:36],
                            "issue": derr,
                        })
            b_dt, e_dt, r_err = _parse_date_range(row)
            is_placeholder_date = bool(b_dt and b_dt.year == 2000 and b_dt.month == 1 and b_dt.day == 1)
            if is_placeholder_date:
                row["_placeholder_date"] = True
                anomalies.append({
                    "dataset": dataset,
                    "item": str(row.get("fairName") or row.get("展会名称") or "-")[:36],
                    "issue": f"疑似占位日期({b_dt.isoformat()})，已从年度趋势图中隔离并保留明细标注",
                })
            if r_err:
                anomalies.append({
                    "dataset": dataset,
                    "item": str(row.get("fairName") or row.get("展会名称") or "-")[:36],
                    "issue": r_err,
                })
            phase, days_left = ("日期待核", None) if is_placeholder_date else classify_fair_window(b_dt, e_dt, as_of=ref_date)
            row["_temporal_status"] = phase
            row["_days_left"] = days_left
            row["_norm_begin_date"] = "" if is_placeholder_date else (b_dt.strftime("%Y-%m-%d") if b_dt else "")
            row["_norm_end_date"] = "" if is_placeholder_date else (e_dt.strftime("%Y-%m-%d") if e_dt else "")

            fid = norm_key(row.get("_id") or row.get("fairId") or row.get("id"))
            fname = norm_key(row.get("fairName") or row.get("展会名称") or row.get("name"))
            fdate = norm_key(row.get("_norm_begin_date") or row.get("fairBeginTime") or row.get("展会日期"))
            sig: Tuple[str, ...] = ("id", fid) if fid else ("name_date", fname, fdate)
            if any(sig[1:]):
                if sig in seen:
                    dedup_removed += 1
                    continue
                seen.add(sig)
            if phase in ("即将开展", "开展中", "今日开展"):
                upcoming_count += 1
            elif phase == "已结束":
                past_count += 1

        elif kind == "venue":
            vname = norm_key(row.get("pavilionName") or row.get("venueName") or row.get("展馆名称") or row.get("name"))
            vreg = norm_key(row.get("pavilionRegion") or row.get("region") or row.get("所在地区") or row.get("city"))
            sig = ("venue", vname, vreg)
            if any(sig[1:]):
                if sig in seen:
                    dedup_removed += 1
                    continue
                seen.add(sig)

        else:  # exhibitor
            ent_info = row.get("enterprise_info") if isinstance(row.get("enterprise_info"), Mapping) else {}
            latest_fair = row.get("latestFair") if isinstance(row.get("latestFair"), Mapping) else {}
            ename = norm_key(
                ent_info.get("name")
                or row.get("name")
                or row.get("entName")
                or row.get("enterpriseName")
                or row.get("企业名称")
                or row.get("展商名称")
            )
            fair_ref = norm_key(
                latest_fair.get("fairName")
                or row.get("fairName")
                or row.get("latestFair")
                or row.get("最新展会")
            )
            sig = ("exhibitor", ename) if ename else ("exhibitor_fair", ename, fair_ref)
            if any(sig[1:]):
                if sig in seen:
                    dedup_removed += 1
                    continue
                seen.add(sig)
            fcount = row.get("fairCount") or row.get("参展次数")
            if isinstance(fcount, (int, float)) and fcount < 0:
                anomalies.append({"dataset": dataset, "item": ename or "-", "issue": f"负参展次数异常({fcount})"})

        cleaned.append(row)

    audit = {
        "dataset": dataset,
        "raw_count": raw_count,
        "dedup_removed": dedup_removed,
        "clean_count": len(cleaned),
        "upcoming_count": upcoming_count,
        "past_count": past_count,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:10],
    }
    return _write_back_container(payload, ckey, cleaned), audit


def summarize_exhibition_hygiene(audits: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    raw_total = sum(int(a.get("raw_count") or 0) for a in audits)
    dedup_total = sum(int(a.get("dedup_removed") or 0) for a in audits)
    clean_total = sum(int(a.get("clean_count") or 0) for a in audits)
    upcoming_total = sum(int(a.get("upcoming_count") or 0) for a in audits)
    past_total = sum(int(a.get("past_count") or 0) for a in audits)
    anoms: List[Dict[str, str]] = []
    for a in audits:
        anoms.extend(a.get("anomalies") or [])

    parts = [f"核查展会原始记录 {raw_total} 条，去重清洗后有效 {clean_total} 条"]
    if dedup_total:
        parts.append(f"归一化剔除重复 {dedup_total} 条")
    if upcoming_total or past_total:
        parts.append(f"标定即将开展 {upcoming_total} 场 / 历史已结束 {past_total} 场")
    if anoms:
        parts.append(f"拦截标注日期/数值异常 {len(anoms)} 处")
    return {
        "raw_records": raw_total,
        "dedup_removed": dedup_total,
        "clean_records": clean_total,
        "upcoming_fairs": upcoming_total,
        "past_fairs": past_total,
        "anomaly_count": len(anoms),
        "anomalies": anoms[:12],
        "datasets": [dict(a) for a in audits],
        "summary_text": "；".join(parts) + "。",
    }

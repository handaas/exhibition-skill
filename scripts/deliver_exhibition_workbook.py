#!/usr/bin/env python3
"""Generate Exhibition Marketing Calendar, L3 Forensics & Conditional L4 Buyer Workbook (.xlsx)."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from exhibition_calendar_model import build_exhibition_calendar_model
from exhibition_forensics import build_exhibition_forensics


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_GOOD_FILL = PatternFill("solid", fgColor="FFDCFCE7")
_WARN_FILL = PatternFill("solid", fgColor="FFFEF3C7")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(1, 1, title)
    c1.font = _TITLE_FONT
    c2 = ws.cell(2, 1, subtitle)
    c2.font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _fmt_cell(val: Any) -> Any:
    if val in (None, "", [], {}):
        return "-"
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    if isinstance(val, list):
        parts = []
        for item in val:
            if isinstance(item, Mapping):
                nm = item.get("name") or item.get("label") or item.get("value")
                if nm:
                    parts.append(" ".join(str(nm).split()))
            elif item not in (None, "", [], {}):
                parts.append(" ".join(str(item).split()))
        return "、".join(parts) if parts else "-"
    if isinstance(val, Mapping):
        nm = val.get("name") or val.get("label") or val.get("value")
        return " ".join(str(nm).split()) if nm else "-"
    return " ".join(str(val).split()) or "-"


def _table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    empty_msg: str = "当前维度未返回记录。",
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, empty_msg)
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            clean_v = _fmt_cell(val)
            cell = ws.cell(cur, c_i, clean_v)
            txt = str(cell.value)
            if ("高活" in txt or "90天内" in txt or "核心复展" in txt) and c_i in (1, 4, 5, 6, 7):
                cell.fill = _WARN_FILL
            elif ("即将" in txt or "天后" in txt) and c_i in (4, 6):
                cell.fill = _GOOD_FILL
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i in (1, 2) else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(
                horizontal=horiz,
                vertical="top" if c_i in wrap_cols else "center",
                wrap_text=(c_i in wrap_cols),
            )
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(110, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_exhibition_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write Exhibition Marketing Calendar, L3 Forensics & Opt-In L4 Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    en = ds.get("enabled_modules") or {}
    dry_run = bool(ds.get("dry_run"))
    forensics = core.get("exhibition_forensics")
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else en.get("deep_probe_enabled", True)
    )
    ext_on = bool(
        forensics.get("extended_enabled")
        if isinstance(forensics, Mapping) and "extended_enabled" in forensics
        else en.get("extended_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_exhibition_forensics(
            payload, dry_run=dry_run, deep_probe_enabled=deep_on, extended_enabled=ext_on
        )
    model = core.get("exhibition_calendar") or build_exhibition_calendar_model(payload, dry_run=dry_run)
    hygiene = ds.get("data_hygiene") or {}
    hygiene_text = (
        f"原始记录 {hygiene.get('raw_records', 0)} 条，整理后保留 {hygiene.get('clean_records', 0)} 条，"
        f"标注日期或数值异常 {hygiene.get('anomaly_count', 0)} 处。"
        if hygiene.get("summary_text") else ""
    )

    wb = openpyxl.Workbook()

    # Sheet 1: 展会日程与倒计时日历 (+ 未来90/180天行动队列)
    ws1 = wb.active
    ws1.title = "参展日程"
    sub1 = model["calendar_note"] + (f" ｜ {hygiene_text}" if hygiene_text else "")
    r = _banner(ws1, 7, f"{model['subject_name']} · 参展日程", sub1)
    events = [
        e for e in (model.get("events") or [])
        if ext_on or e.get("source") != "相似展会推荐"
    ]
    ev_rows = [
        [x.get("source"), x.get("name"), x.get("date"), x.get("days_display"), x.get("pavilion"), x.get("status"), x.get("highlight")]
        for x in events
    ]
    r = _table(ws1, r, ["来源", "展会名称", "展期/时间", "距开展天数", "展馆/主办", "状态或主题", "展会介绍及网址"], ev_rows, [14, 34, 24, 14, 26, 18, 36], wrap_cols={2, 5, 7}, center_cols={1, 4, 6})
    up_queue = list(forensics.get("upcoming_queue") or [])
    if up_queue:
        ws1.cell(r, 1, "二、未来 90 天及 180 天的展会安排").font = _SEC_FONT
        r += 1
        q_rows = [
            [x.get("bucket"), x.get("name"), x.get("start_date"), x.get("days_display"), x.get("pavilion"), x.get("source"), x.get("action")]
            for x in up_queue
        ]
        _table(ws1, r, ["展期分组", "展会名称", "开始日期", "倒计时", "展馆/主办", "来源", "筹备建议"], q_rows, [18, 34, 14, 12, 26, 14, 38], wrap_cols={2, 5, 7}, center_cols={1, 3, 4, 6})
    ws1.freeze_panes = "A5"

    # Sheet 2: 常驻展馆与深度取证
    ws2 = wb.create_sheet("常去展馆与历年参展")
    kpis = forensics.get("summary_kpis") or {}
    sub2 = f"参展次数最多的三座展馆占比：{kpis.get('pavilion_cr3', '-')} ｜ 参展次数最多的三个区域占比：{kpis.get('region_cr3', '-')} ｜ 复展品牌：{kpis.get('repeat_brands', 0)} 个"
    r = _banner(ws2, 6, f"{model['subject_name']} · 常去展馆、历年参展及多次参展记录", sub2)
    ws2.cell(r, 1, "一、高频展馆分布").font = _SEC_FONT
    r += 1
    pv_rows = [[x.get("展馆"), x.get("参展次数")] for x in (model.get("pavilion_dist") or [])]
    r = _table(ws2, r, ["展馆名称", "参展次数"], pv_rows, [42, 16], center_cols={2})
    ws2.cell(r, 1, "二、历年参展次数").font = _SEC_FONT
    r += 1
    yt_rows = [[x.get("年份"), x.get("参展次数")] for x in (model.get("year_trend") or [])]
    r = _table(ws2, r, ["年份", "参展次数"], yt_rows, [18, 18], center_cols={1, 2})
    ws2.cell(r, 1, "三、按展会统计参展届次").font = _SEC_FONT
    r += 1
    rep_rows = [
        [x.get("brand"), x.get("editions"), x.get("stickiness"), x.get("years"), x.get("main_pavilion"), x.get("sample_name")]
        for x in (forensics.get("repeat_stickiness") or [])
    ]
    _table(ws2, r, ["展会品牌", "参展届次", "复展分级", "覆盖年份", "常用展馆", "代表展会名称"], rep_rows, [28, 12, 14, 18, 26, 34], wrap_cols={1, 5, 6}, center_cols={2, 3, 4})
    ws2.freeze_panes = "A5"

    # Sheet 3 (Opt-in): 相似行业展会推荐 — hidden when --basic-only (ext_on=False)
    if ext_on:
        ws3 = wb.create_sheet("同类展会")
        r = _banner(ws3, 6, f"{model['subject_name']} · 相似展会推荐", "按展会主题整理的同类展会。")
        sim_rows = [
            [
                x.get("fairName") or x.get("展会名称"),
                x.get("fairBeginTime"),
                x.get("fairEndTime"),
                x.get("fairCountDown") or x.get("_temporal_status"),
                x.get("fairIndustries") or x.get("fairPavilion"),
                x.get("fairOrganizers") or x.get("fairPavilion"),
            ]
            for x in (model.get("similar_exhibitions") or [])
        ]
        _table(ws3, r, ["展会名称", "开始日期", "结束日期", "官方倒计时", "行业专题", "主办单位"], sim_rows, [34, 14, 14, 16, 22, 28], wrap_cols={1, 6}, center_cols={2, 3, 4})
        ws3.freeze_panes = "A5"

    # Sheet 4: 参展企业与获客名单
    ws4 = wb.create_sheet("同展企业名单")
    r = _banner(ws4, 5, f"{model['subject_name']} · 参展企业名录", "可按最近参展展会查找参展企业。")
    ex_rows = [
        [x.get("企业名称") or x.get("name"), x.get("最新展会") or x.get("latestFair"), x.get("参展次数") or x.get("fairCount"), x.get("主营/行业") or x.get("fairIndustries"), x.get("地区") or x.get("address")]
        for x in (model.get("fair_exhibitors") or [])
    ]
    _table(ws4, r, ["参展企业名称", "最近参展名称", "参展次数", "行业专题", "所在地区"], ex_rows, [32, 30, 14, 22, 24], wrap_cols={1, 2, 5}, center_cols={3})
    ws4.freeze_panes = "A5"

    # Sheet 5 (Opt-in): L4 跨MCP高活买家与招采穿透 — hidden completely when --no-deep-probe
    if deep_on:
        ws5 = wb.create_sheet("同展企业招投标记录")
        bp = forensics.get("buyer_probe") or {}
        probed_n = int(bp.get("probed_entities") or 0)
        hi_n = int(bp.get("high_activity_count") or 0)
        r = _banner(
            ws5,
            8,
            f"{model['subject_name']} · 同展企业的公开招投标记录",
            f"查阅 {probed_n} 家同展企业的工商及招投标记录，其中 {hi_n} 家达到招采活跃标准。",
        )
        lead_rows = [
            [
                x.get("enterprise"),
                x.get("source_role"),
                x.get("activity_tier"),
                x.get("bidding_total"),
                x.get("buyer_sample_count"),
                x.get("industry"),
                x.get("reg_capital"),
                f"{x.get('latest_bid_date', '-')}｜{x.get('latest_bid_title', '-')}",
            ]
            for x in (bp.get("buyer_leads") or [])
        ]
        empty_l4 = f"已核查 {probed_n} 家企业，暂未查到公开招投标记录。" if probed_n else "未查到可核验的同展企业。"
        _table(
            ws5,
            r,
            ["企业名称", "主体角色", "招采活跃分级", "招投标总数", "采购方记录数", "所属行业", "注册资本", "最近标讯线索"],
            lead_rows,
            [30, 14, 18, 12, 12, 18, 16, 38],
            wrap_cols={1, 6, 8},
            center_cols={2, 3, 4, 5},
            empty_msg=empty_l4,
        )
        ws5.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out

#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into mode-specific confirmed deliverables.

V3 Deliverable Matrix for `exhibition-skill`:
  - `active_exhibitors` & `compare`: Flagship HTML Board (.html) + Word (.docx) + Excel (.xlsx) + data.json
  - `fair_leads` & `enterprise` (`default`): Word (.docx) + Excel (.xlsx) + data.json
    (Charts are rendered purely in memory for 2x Retina Word figure rasterization; ZERO .html written to disk!)

Retired formats (all `.md` and `.pdf`, plus `.html` in `fair_leads`/`enterprise` modes and legacy
`report.html`/`report.md`) are automatically purged from `output_dir`. `--pdf` is retained as a
harmless CLI compatibility no-op. Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Set

from common import json_dumps, print_json
from v2_visual_kit import enhance_flagship_html, sanitize_scope_copy
from verify_gate import verify_directory

MODE_EMITS_HTML: Set[str] = {"active_exhibitors", "compare"}


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights.get("data_insights"), list) and insights["data_insights"]:
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


_REPORT_COPY = (
    ('本次实采线索池', '本次查阅的参展商'),
    ('本次本次查阅线索池', '本次查阅的参展商'),
    ('实采高活展商数', '本次查阅的高频参展企业'),
    ('多页实采覆盖约', '约占公开名录的 '),
    ('本次多页实采', '本次查阅了其中'),
    ('完整实采', '本次查阅'),
    ('受单次实时核验预算控制，本次对首批重点参展商执行招投标与工商档案交叉核查并输出 B2B 评分，其余展商已按企业形态与细分赛道归档待分批核查。', '首批展商已核对招投标和工商档案，其他展商仅按企业类型和细分行业列示。'),
    ('各方高频参展城市圈与公开招投标强势省域高度联动，建议结合重合展会排期与对手独占区域展提前卡位重点省市医院采购周期。', '可按城市对照参展日期和采购公告，核实展会期间是否有同类项目在招标。'),
    ('已完整拉取各方全量公开参展记录（无分页截断），便于准确研判线下营销投入强度与年度扩张节奏。', '本次已查阅各方检索范围内的全部公开参展记录。参展次数与实际营销支出需分别核实。'),
    ('地域与赛道标签口径：指定展会参展商接口仅返回企业全称与主体标识', '地区及行业：主办方名录列示企业名称和主体标识'),
    ('识别多方在同一年度同届展会上正面竞争的核心展会战场', '查找多家企业共同参展的展会'),
    ('高频线下参展与高密度公开招采形成双向共振', '参展和公开招采记录均较多'),
    ('高频线下参展与高密度公开招采', '多次参展和公开招采记录'),
    ('参展全景指标与四维可视化对标', '参展次数、地区和共同参展情况'),
    ('参展商 B2B 获客线索池', '参展商及联系线索'),
    ('C级建档线索（常规触达）', 'C级（常规联系）'),
    ('参展全景指标横向对照表', '参展情况比较'),
    ('锁定上海旗舰大展', '选取上海展会'),
    ('产业链细分赛道', '细分行业'),
    ('当前锁定旗舰展', '本次重点展会'),
    ('自动锁定旗舰展', '本次选取的重点展会为'),
    ('供需对接切入点', '供需匹配情况'),
    ('同赛道行业展', '同行业展'),
    ('同赛道医疗展', '同类医疗展'),
    ('形成双向共振', '均有记录'),
    ('实务推进上应', '建议'),
    ('A级高潜线索', 'A级（优先核实）'),
    ('产业链赛道', '所属行业'),
    ('锁定旗舰展', '选取的重点展会'),
    ('高价值潜客', '重点联系企业'),
    ('细分赛道', '细分行业'),
    ('优势印证', '比较结果'),
    ('研判维度', '分析项目'),
    ('赛道标签', '行业分类'),
    ('同赛道', '同类'),
    ('锁定「', '本次查阅「'),
    ('赛道', '行业'),
    ('实采', '本次查阅'),
    ('提纯', '筛选'),
)
_REPORT_FIELDS = frozenset({
    "summary", "abstract", "executive_summary", "headline", "body", "feature", "evidence",
    "interpretation", "topic", "sentence", "conclusion", "tag", "scope_note", "data_scope",
    "attention_points", "attention_text", "reference_basis", "limit", "hint", "label", "match_type",
    "action", "summary_text", "summary_line", "action_takeaway", "methodology_note", "fto_disclaimer",
    "executive_judgment", "source_tag", "pool_tag", "处理方式", "发现情况", "问题类型",
    'lead_tier', 'score_basis',
})


def _refresh_report_copy(bundle: Dict[str, Any]) -> None:
    """Update earlier report prose only. Keep record titles, source text, codes and totals intact."""
    def rewrite(value, field):
        if isinstance(value, str) and field in _REPORT_FIELDS:
            for old, new in _REPORT_COPY:
                value = value.replace(old, new)
            return value
        if isinstance(value, list):
            for index, item in enumerate(value):
                value[index] = rewrite(item, field)
            return value
        if isinstance(value, dict):
            for key, item in value.items():
                value[key] = rewrite(item, key)
            return value
        return value

    # Titles in original records (news, patents, projects) and all identifier fields stay as supplied.
    for key in ("title", "subtitle", "summary", "abstract", "executive_summary", "executive_highlights",
                "insights", "data_insights", "decision_evidence", "metrics", "caliber", "caliber_formal",
                "synthesized_conclusions", "core_analysis"):
        if key in bundle:
            bundle[key] = rewrite(bundle[key], "headline" if key in ("title", "subtitle") else key)
    core = bundle.get("core_analysis") or {}
    for section in (bundle, core.get("fair_leads"), core.get("exhibition_compare")):
        for item in (section or {}).get("executive_highlights") or []:
            if isinstance(item, dict) and "title" in item:
                item["title"] = rewrite(item["title"], "headline")
    for key in ("quality_report", "data_hygiene"):
        source = bundle.get("data_source") or {}
        if key in source:
            source[key] = rewrite(source[key], key)


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "scenario_mode", "keywordType", "schema_version",
        "report_type", "domain", "kind", "path", "url",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v3"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def _purge_retired_files(
    out_dir: pathlib.Path,
    *,
    emit_html: bool,
    keep_paths: set[pathlib.Path],
) -> None:
    """Purge retired formats (.md, .pdf, plus .html when retired for the mode) and stale outputs."""
    for legacy_name in ("report.html", "report.md"):
        leg = out_dir / legacy_name
        if leg.is_file():
            leg.unlink()
    for ext in ("*.md", "*.pdf"):
        for fp in out_dir.glob(ext):
            if fp.is_file():
                fp.unlink()
    for fp in out_dir.glob("*.html"):
        if fp.is_file() and (not emit_html or fp.resolve() not in keep_paths):
            fp.unlink()
    for ext in ("*.docx", "*.xlsx"):
        for fp in out_dir.glob(ext):
            if fp.is_file() and fp.resolve() not in keep_paths:
                fp.unlink()


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # Retained as harmless V3 CLI compatibility no-op (PDF retired in favor of Word .docx)
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="exhibition-skill", domain_label="行业展会与参展商获客")

    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bundle = _clean_v2_bundle(payload)
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, ai_insights)

    from report_evidence import enrich_report
    enrich_report(bundle, "exhibition")
    _refresh_report_copy(bundle)

    from data_insights_engine import build_data_insights as _build_di
    bundle["data_insights"] = _build_di(bundle)

    from exhibition_scenarios import get_scenario_meta, resolve_scenario_mode
    from deliver_exhibition_scenarios import (
        build_active_exhibitors_workbook,
        build_compare_workbook,
        build_exhibition_docx,
        build_fair_leads_workbook,
        render_active_exhibitors_html,
        render_compare_html,
        render_fair_leads_html,
    )
    from report_layout_flow import (
        apply_institutional_docx_flow as _apply_docx_flow,
        apply_institutional_html_flow as _apply_html_flow,
    )

    scen_mode = resolve_scenario_mode(bundle)
    meta = get_scenario_meta(scen_mode)
    emit_html = scen_mode in MODE_EMITS_HTML
    subj = bundle.get("subject") or {}
    safe_name = _safe_filename(
        str(subj.get("enterprise") or subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "展会分析")
    )

    deliverables: List[Dict[str, str]] = []
    keep_paths: set[pathlib.Path] = set()

    if scen_mode in ("fair_leads", "active_exhibitors", "compare"):
        xlsx_path = out_dir / f"{meta['xlsx_prefix']}_{safe_name}.xlsx"
        docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"

        if scen_mode == "fair_leads":
            cockpit_html = render_fair_leads_html(bundle)
            build_fair_leads_workbook(bundle, xlsx_path)
        elif scen_mode == "active_exhibitors":
            cockpit_html = render_active_exhibitors_html(bundle)
            build_active_exhibitors_workbook(bundle, xlsx_path)
        else:
            cockpit_html = render_compare_html(bundle)
            build_compare_workbook(bundle, xlsx_path)

        cockpit_html = _apply_html_flow(cockpit_html, bundle)

        if emit_html:
            html_path = out_dir / f"{meta['html_prefix']}_{safe_name}.html"
            html_path.write_text(cockpit_html, encoding="utf-8")
            keep_paths.add(html_path.resolve())
            deliverables.append({"kind": "cockpit_html", "title": f"{meta['html_prefix']}（交互看板）", "path": str(html_path)})

        # Render charts from in-memory cockpit_html into high-DPI Word figures
        build_exhibition_docx(bundle, docx_path, cockpit_html=cockpit_html)
        keep_paths.add(docx_path.resolve())
        keep_paths.add(xlsx_path.resolve())
        deliverables.append({"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)})
        deliverables.append({"kind": "xlsx", "title": f"{meta['xlsx_prefix']}（Excel）", "path": str(xlsx_path)})
    else:
        # Standard enterprise mode: Word + Excel + data.json (charts rendered in memory ONLY; ZERO .html written!)
        from deliver_exhibition_calendar import render_exhibition_calendar_html
        import compose_report as _domain_entry

        raw_delivs = list(_domain_entry.generate_deliverables(bundle, out_dir) or [])
        for item in raw_delivs:
            p = pathlib.Path(str(item.get("path") or ""))
            if p.is_file() and p.suffix.lower() == ".xlsx":
                keep_paths.add(p.resolve())
                deliverables.append(dict(item))

        raw_html = render_exhibition_calendar_html(bundle)
        enhanced_html = enhance_flagship_html(raw_html, bundle)

        docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"
        build_exhibition_docx(bundle, docx_path, cockpit_html=enhanced_html)
        keep_paths.add(docx_path.resolve())
        deliverables.insert(0, {"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)})

    # Purge retired & stale files so disk matches V3 mode matrix 100%
    _purge_retired_files(out_dir, emit_html=emit_html, keep_paths=keep_paths)

    data_path = out_dir / "data.json"
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    # Apply institutional Word reading flow (top colored Data Insights + clean bottom Appendices, zero hygiene block)
    for _dx_p in sorted(out_dir.glob("*.docx")):
        if _dx_p.is_file() and not _dx_p.name.startswith("~$"):
            _apply_docx_flow(_dx_p, bundle)

    from workbook_metric_sheet import add_workbook_metrics
    add_workbook_metrics(deliverables, bundle, sanitize_scope_copy=sanitize_scope_copy)

    from html_report_style import apply_html_style
    apply_html_style(deliverables, bundle)

    from workbook_style import style_deliverables
    style_deliverables(deliverables, bundle)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "output_dir": str(out_dir),
        "scenario_mode": scen_mode,
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into mode-confirmed deliverables.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()

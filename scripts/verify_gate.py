#!/usr/bin/env python3
"""V3 Step 3 — Deliverable Quality Gate for `exhibition-skill`.

Enforces the exact mode-specific V3 deliverable matrix:
  - `active_exhibitors` & `compare`: REQUIRED `data.json`, `*.html`, `*.docx`, `*.xlsx`; RETIRED `*.md`, `*.pdf`
  - `fair_leads` & `enterprise`: REQUIRED `data.json`, `*.docx`, `*.xlsx`; RETIRED `*.html`, `*.md`, `*.pdf`
  - Deep Word (.docx) checks across ALL modes: `docx_images >= 1`, `docx_tables >= 4`, `数据洞察`,
    `口径与边界`, `术语注释`, zero `数据问题发现以及处理方式`, zero raw `**`, zero MCP/Skill-meta/forbidden leaks.
  - Deep HTML checks for `active_exhibitors` & `compare`: `#v2-data-insights`, directly expanded `#v2-appendix`
    (ONLY `口径与边界` + `指标口径与专业术语注释`), zero `数据问题发现以及处理方式`, working `.row-extra`
    expand/filter JS hooks, and zero JS syntax errors (`node --check`).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, List

from report_layout_flow import has_ordered_insight_copy

_VISIBLE_MCP_RE = re.compile(r"(?:\bMCP\b|[a-z]+(?:-[a-z]+)*-mcp-server)", re.I)


def _find_visible_mcp_leaks(text: str) -> List[str]:
    if not text or "mcp" not in text.lower():
        return []
    hits: List[str] = []
    for m in _VISIBLE_MCP_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


_VISIBLE_SKILL_META_RE = re.compile(
    r"(?:智能模式识别|当前自动启用|自动路由依据|识别依据：自动识别"
    r"|\b[a-z]+(?:-[a-z]+)+-skill\b|本\s*Skill|专项\s*Skill"
    r"|--max-pages|--deep-probe|--sweep-top|china-geo\.json|无外链\s*CDN|回归审查工具)",
    re.I,
)


def _find_visible_skill_meta_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_SKILL_META_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _strip_html_for_text(html_txt: str) -> str:
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", " ", html_txt, flags=re.S | re.I)
    cleaned = re.sub(r"<style\b[^>]*>.*?</style>", " ", cleaned, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", cleaned)


FORBIDDEN_PHRASES = (
    "MCP 回数质检与清洗",
    "回数质检与清洗",
    "MCP回数质检与清洗",
    "不能据此推断总体",
    "明细含未完整采集的来源",
    "数据草稿（待AI语义审校）",
    "严禁将样本金额",
    "V2 旗舰",
    "旗舰出版级",
    "出版级",
    "作战驾驶舱",
    "按需模块直隐",
    "未选即直隐",
    "零空壳",
    "严禁甩锅",
    "草稿黄条",
    "宿主 AI",
    "跨源核验",
    "跨源穿透",
    "上游开放标记",
    "-公开数据源",
    "AI 潜在机会",
    "AI 机会排雷",
    "多因子智能研判",
    "客户心智占位",
    "商业落地抓手",
)

_VISIBLE_TIER_LEAK_RE = re.compile(
    r"(?:(?:穿透|核验|核查|投资|股东|关联|风控|传导|取证)\s*[（(]L[1-4][)）]"
    r"|(?<![A-Za-z0-9/-])L[34](?![店层楼号铺室区座馆期门])(?=[\u4e00-\u9fff]{2}))"
)


def _find_visible_tier_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_TIER_LEAK_RE.finditer(text):
        s = max(0, m.start() - 8)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _resolve_mode(data: Dict[str, Any]) -> str:
    ds = data.get("data_source") or {}
    core = data.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in ("active_exhibitors", "compare", "fair_leads", "enterprise", "default"):
        return "enterprise" if raw in ("enterprise", "default") else raw
    if core.get("fair_leads"):
        return "fair_leads"
    if core.get("active_exhibitors"):
        return "active_exhibitors"
    if core.get("exhibition_compare"):
        return "compare"
    return "enterprise"


def _check_inline_js_syntax(html_txt: str) -> List[str]:
    """Syntax-check all inline <script> blocks via `node --check` when node is available."""
    node = shutil.which("node") or ("/opt/homebrew/bin/node" if pathlib.Path("/opt/homebrew/bin/node").is_file() else None)
    if not node:
        return []
    errs: List[str] = []
    scripts = re.findall(r"<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html_txt, flags=re.I)
    for idx, sc in enumerate(scripts):
        if not sc.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(sc)
            tp = pathlib.Path(tf.name)
        try:
            proc = subprocess.run([node, "--check", str(tp)], capture_output=True, text=True, timeout=15)
            if proc.returncode != 0:
                errs.append(f"script#{idx}: {(proc.stderr or 'syntax error').strip().splitlines()[-1][:140]}")
        finally:
            tp.unlink(missing_ok=True)
    return errs


def verify_directory(out_dir: pathlib.Path, *, require_ai_insights: bool = False) -> Dict[str, Any]:
    out_dir = out_dir.expanduser().resolve()
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    data_json = out_dir / "data.json"
    html_files = sorted(p for p in out_dir.glob("*.html") if p.is_file())
    md_files = sorted(p for p in out_dir.glob("*.md") if p.is_file())
    pdf_files = sorted(p for p in out_dir.glob("*.pdf") if p.is_file())
    xlsx_files = sorted(p for p in out_dir.glob("*.xlsx") if p.is_file() and not p.name.startswith("~$"))
    docx_files = sorted(p for p in out_dir.glob("*.docx") if p.is_file() and not p.name.startswith("~$"))

    data: Dict[str, Any] = {}
    is_dry = False
    scen_mode = "enterprise"
    if data_json.is_file():
        data = json.loads(data_json.read_text(encoding="utf-8"))
        ds = data.get("data_source") or {}
        is_dry = bool(ds.get("dry_run"))
        scen_mode = _resolve_mode(data)
        checks["scenario_mode"] = scen_mode
        checks["schema_version"] = data.get("schema_version") or "v3"
        checks["ai_insights_applied"] = bool(ds.get("ai_insights_applied"))
        if require_ai_insights and not checks["ai_insights_applied"]:
            errors.append("未检测到宿主 AI 深度研判注入（ai_insights_applied=false）")
    else:
        errors.append("缺少 V3 必需交付物：data.json")

    expect_html = scen_mode in ("active_exhibitors", "compare")
    checks["expect_html"] = expect_html

    files_found = {
        "data_json": str(data_json) if data_json.is_file() else None,
        "flagship_html": str(html_files[0]) if html_files else None,
        "docx": str(docx_files[0]) if docx_files else None,
        "xlsx": str(xlsx_files[0]) if xlsx_files else None,
        "html_all": [str(p) for p in html_files],
        "md": [str(p) for p in md_files],
        "pdf": [str(p) for p in pdf_files],
    }

    # --- V3 Exact Mode-Specific Presence & Absence Enforcement ---
    if not docx_files:
        errors.append("缺少 V3 必需交付物：Word 专报 (.docx)")
    if not xlsx_files:
        errors.append("缺少 V3 必需交付物：Excel 线索台账 (.xlsx)")
    if md_files:
        errors.append(f"存在已退场格式 Markdown 文件（V3 不再交付 .md）：{', '.join(p.name for p in md_files)}")
    if pdf_files:
        errors.append(f"存在已退场格式 PDF 文件（V3 不再交付 .pdf）：{', '.join(p.name for p in pdf_files)}")

    if expect_html:
        if not html_files:
            errors.append(f"模式 `{scen_mode}` 缺少 V3 必需交付物：交互看板 HTML (.html)")
        if (out_dir / "report.html").is_file():
            errors.append("存在已废除的 V1 历史模板文件：report.html")
    else:
        if html_files:
            errors.append(
                f"模式 `{scen_mode}` 已退场 HTML（V3 仅交付 Word + Excel + data.json），存在多余文件：{', '.join(p.name for p in html_files)}"
            )

    if data:
        retired_exts = {".md", ".pdf"} if expect_html else {".html", ".md", ".pdf"}
        bad_delivs = [
            str(d.get("path") or "")
            for d in (data.get("deliverables") or [])
            if isinstance(d, dict) and pathlib.Path(str(d.get("path") or "")).suffix.lower() in retired_exts
        ]
        if bad_delivs:
            errors.append(f"data.json 的 deliverables 清单仍引用已退场格式：{', '.join(bad_delivs)}")


    # --- Deep HTML Verification (ONLY for `active_exhibitors` & `compare`) ---
    if expect_html and html_files:
        txt = html_files[0].read_text(encoding="utf-8")
        vis_html = _strip_html_for_text(txt)
        checks["html_svg_count"] = txt.count("<svg")
        checks["html_highlight_count"] = txt.count('class="hl-')
        checks["html_empty_tbody_count"] = len(re.findall(r"<tbody\b[^>]*>\s*</tbody>", txt, re.I))
        if checks["html_empty_tbody_count"] > 0:
            errors.append(f"交互看板 HTML 存在空表格壳（{checks['html_empty_tbody_count']} 个空 <tbody>）")
        if re.search(r'<div class="bv-cal-attn"[^>]*>\s*<div class="bv-cal-k">需要注意的点</div>\s*<div class="bv-attn-grid">\s*</div>\s*</div>', txt):
            errors.append("交互看板 HTML 存在空的「需要注意的点」容器")
        if checks["html_svg_count"] < 1:
            errors.append("交互看板 HTML 未检测到离线内嵌静态 SVG 图表")
        if checks["html_highlight_count"] < 3:
            errors.append(f"交互看板 HTML 结论性关键词语义高亮不足（{checks['html_highlight_count']}）")
        for marker, label in (
            ('id="v2-data-insights"', "数据洞察板块"),
            ('id="v2-appendix"', "直接展开的底部附录"),
            ("bv-bento-caliber", "正式口径与边界组件"),
            ("v2-appendix-box", "底部附录容器"),
            ("bv-gloss-item", "专业术语注释"),
            ("toggleFoldRows", "表格展开交互函数"),
            ("filterTableRows", "表格实时筛选函数"),
            ("@media print", "A4 打印样式"),
        ):
            if marker not in txt:
                errors.append(f"交互看板 HTML 缺少 {label}（{marker}）")

        if "数据问题发现以及处理方式" in vis_html:
            errors.append("交互看板 HTML 可见正文残留已精简板块「数据问题发现以及处理方式」")
        if not is_dry and "样例演练" in vis_html:
            errors.append("交互看板 HTML 残留演练占位文本（样例演练），与实采 data.json 不一致")

        # Verify data insights block & zero redundant exec-strip
        has_old_exec = bool(re.search(r'<(?:section|div)\b[^>]*class="[^"]*\bexec-strip\b[^"]*"', vis_html, flags=re.I))
        ins_items = re.findall(
            r'<div\s+class="v2-ins-item\s+tone-[^"]*"[^>]*>[\s\S]*?(?=<div\s+class="v2-ins-item\s+tone-|</div>\s*</section>)',
            re.sub(r"<(?:style|script)\b[^>]*>[\s\S]*?</(?:style|script)>", "", txt, flags=re.I),
            flags=re.I,
        )
        checks["data_insights_html_count"] = len(ins_items)
        checks["redundant_exec_strip_removed"] = not has_old_exec
        if has_old_exec:
            errors.append("交互看板 HTML 仍保留重复的旧 exec-strip 核心研判摘要条")
        if not ins_items:
            from data_insights_engine import INSIGHTS_INSUFFICIENT_NOTICE
            if INSIGHTS_INSUFFICIENT_NOTICE not in vis_html:
                errors.append("交互看板 HTML「数据洞察」缺少条目或证据不足说明")

        js_errs = _check_inline_js_syntax(txt)
        checks["html_js_syntax_errors"] = js_errs
        if js_errs:
            errors.append(f"交互看板 HTML 存在 JS 语法错误：{'；'.join(js_errs)}")

        for bad in FORBIDDEN_PHRASES:
            if bad in txt:
                errors.append(f"交互看板 HTML 残留禁用旧文案：{bad}")
        mcp_leaks = _find_visible_mcp_leaks(vis_html)
        if mcp_leaks:
            errors.append(f"交互看板 HTML 可见正文残留底层术语 MCP：{'；'.join(mcp_leaks)}")
        meta_leaks = _find_visible_skill_meta_leaks(vis_html)
        if meta_leaks:
            errors.append(f"交互看板 HTML 可见正文残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
        tier_leaks = _find_visible_tier_leaks(vis_html)
        if tier_leaks:
            errors.append(f"交互看板 HTML 可见正文残留内部层级标签：{'；'.join(tier_leaks)}")

    # --- Excel Verification ---
    if xlsx_files:
        try:
            import openpyxl
            wb = openpyxl.load_workbook(xlsx_files[0])
            checks["excel_sheets"] = len(wb.sheetnames)
            checks["excel_sheetnames"] = list(wb.sheetnames)
            if len(wb.sheetnames) < 2:
                errors.append("Excel 工作表数量过少（须 ≥2 表）")
            x_parts = list(wb.sheetnames)
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    for cell in row:
                        if isinstance(cell, str):
                            x_parts.append(cell)
            x_joined = "\n".join(x_parts)
            if not is_dry and "样例演练" in x_joined:
                errors.append("Excel 台账残留演练占位文本（样例演练），与实采 data.json 不一致")
            mcp_leaks = _find_visible_mcp_leaks(x_joined)
            if mcp_leaks:
                errors.append(f"Excel 台账残留底层术语 MCP：{'；'.join(mcp_leaks)}")
            meta_leaks = _find_visible_skill_meta_leaks(x_joined)
            if meta_leaks:
                errors.append(f"Excel 台账残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
            tier_leaks = _find_visible_tier_leaks(x_joined)
            if tier_leaks:
                errors.append(f"Excel 台账残留内部层级标签：{'；'.join(tier_leaks)}")
            for bad in FORBIDDEN_PHRASES:
                if bad in x_joined:
                    errors.append(f"Excel 台账残留禁用文案：{bad}")
        except Exception as exc:
            errors.append(f"Excel 打开校验失败：{exc}")

    # --- Deep Word (.docx) Verification (ALL 4 modes) ---
    if docx_files:
        try:
            import docx
            d = docx.Document(str(docx_files[0]))
            checks["docx_paragraphs"] = len(d.paragraphs)
            checks["docx_tables"] = len(d.tables)
            checks["docx_images"] = len(d.inline_shapes)

            if checks["docx_images"] < 1:
                errors.append(f"Word 专报缺少嵌入高清图表（docx_images={checks['docx_images']}，须 ≥1）")
            if checks["docx_tables"] < 4:
                errors.append(f"Word 专报结构化表格不足（docx_tables={checks['docx_tables']}，须 ≥4）")

            para_joined = "\n".join(
                [p.text for p in d.paragraphs if p.text]
                + [c.text for t in d.tables for r in t.rows for c in r.cells if c.text]
            )
            d_parts = [p.text for p in d.paragraphs if p.text]
            for tb in d.tables:
                for row in tb.rows:
                    for c in row.cells:
                        if c.text:
                            d_parts.append(c.text)
            d_joined = "\n".join(d_parts)

            from data_insights_engine import INSIGHTS_INSUFFICIENT_NOTICE

            has_dx_di = "数据洞察" in para_joined and (
                has_ordered_insight_copy(para_joined, data)
                or INSIGHTS_INSUFFICIENT_NOTICE in para_joined
            )
            checks["data_insights_docx_ok"] = has_dx_di
            if not has_dx_di:
                errors.append("Word 专报缺少「数据洞察」先事实后判断的条目")
            if "口径与边界" not in d_joined:
                errors.append("Word 专报缺少「口径与边界」附录")
            if "术语注释" not in d_joined:
                errors.append("Word 专报缺少「术语注释」附录")
            if "数据问题发现以及处理方式" in d_joined:
                errors.append("Word 专报可见正文残留已精简板块「数据问题发现以及处理方式」")
            if "**" in d_joined:
                errors.append("Word 专报残留未渲染的 Markdown 粗体符号（**）")
            if not is_dry and "样例演练" in d_joined:
                errors.append("Word 专报残留演练占位文本（样例演练），与实采 data.json 不一致")

            mcp_leaks = _find_visible_mcp_leaks(d_joined)
            if mcp_leaks:
                errors.append(f"Word 文档残留底层术语 MCP：{'；'.join(mcp_leaks)}")
            meta_leaks = _find_visible_skill_meta_leaks(d_joined)
            if meta_leaks:
                errors.append(f"Word 文档残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
            tier_leaks = _find_visible_tier_leaks(d_joined)
            if tier_leaks:
                errors.append(f"Word 文档残留内部层级标签：{'；'.join(tier_leaks)}")
            for bad in FORBIDDEN_PHRASES:
                if bad in d_joined:
                    errors.append(f"Word 文档残留禁用文案：{bad}")
        except Exception as exc:
            errors.append(f"Word DOCX 校验失败：{exc}")

    # Universal V3 30-point Word (.docx) + HTML JS hard-gate (cover, font, insights, appendices, zero leaks)
    _vg_scripts_dir = str(pathlib.Path(__file__).resolve().parent)
    if _vg_scripts_dir not in sys.path:
        sys.path.insert(0, _vg_scripts_dir)
    from report_layout_flow import enforce_v3_directory_quality
    enforce_v3_directory_quality(out_dir, checks, errors, files_map=files_found)

    return {
        "ok": len(errors) == 0,
        "dir": str(out_dir),
        "files": files_found,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target_dir", nargs="?", help="V3 deliverable output directory (positional)")
    parser.add_argument("--dir", dest="opt_dir", help="V3 deliverable output directory")
    parser.add_argument("--require-ai-insights", action="store_true")
    args = parser.parse_args()
    raw_dir = args.opt_dir or args.target_dir
    if not raw_dir:
        parser.error("请提供输出目录（位置参数或 --dir）")
    res = verify_directory(pathlib.Path(raw_dir), require_ai_insights=args.require_ai_insights)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()

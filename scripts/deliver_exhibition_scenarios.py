#!/usr/bin/env python3
"""Multi-format V2 deliverables for exhibition-skill scenarios & editable Word memos.

Generates synchronized institutional deliverables:
  1. Flagship Dual-Mode HTML (Interactive Board + native @media print A4/PDF + offline ECharts SVG)
  2. Multi-sheet Excel Workbook (.xlsx)
  3. Editable Word Report (.docx) with styled cover, callouts, tables & 2x Retina figures
  4. Executive IM Markdown Brief (.md)

Supports `fair_leads`, `active_exhibitors`, `compare`, and Word memo generation for `enterprise`.
"""
from __future__ import annotations

import html
import io
import json
import math
import pathlib
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from exhibition_scenarios import get_scenario_meta, resolve_scenario_mode
from static_charts import embed_static_charts
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    DOMAIN_REF_BASIS,
    V2_ENHANCE_CSS,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

# --------------------------------------------------------------------------- #
# Scenario-specific glossaries
# --------------------------------------------------------------------------- #

SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "fair_leads": [
        ("旗舰展会ID精确映射", "指定展会参展企业接口要求传入唯一展会业务ID；先经行业展会检索锁定目标届次ID，再分页提取参展商，避免同名不同届错配。"),
        ("B2B线索质量综合评分", "结合公开招投标频次与角色（最高45分）、企业注册资本与股份/高新资质（最高30分）及旗舰大展参展活跃度（最高25分）生成的0–100分透明规则评分。"),
        ("A/B/C级线索分层", "75分及以上列为「A级核心大客（优先约见）」，50–74分列为「B级高潜线索（重点跟进）」，50分以下为「C级（常规联系）」。"),
        ("地域与产业链标签推算", "参展商名录接口返回企业规范全称与主体标识，地域分布与细分行业基于企业名称前缀及行业关键词规则推算，正式建档前请以工商注册信息复核。"),
        ("同类展 vs 关联推荐展", "同类展取自目标关键词全库检索结果，聚焦本垂直行业；同馆/关联推荐展来自展会相似推荐引擎，覆盖同展馆或跨界相邻档期大展。"),
        ("展期变动核验", "部分展会存在临时改期、合并或换馆可能，差旅预订与展位签约前请以主办方最新官方通知为准。"),
    ],
    "active_exhibitors": [
        ("高频活跃参展企业池", "按地区与参展次数档位（如「上海 · 10-20场」）筛选的长期活跃线下参展主体，具备持续市场投放预算与强B2B拓客意愿。"),
        ("防报文截断稳定分页", "高活展商接口单条附带完整工商与最新展期嵌套档案，采用20条/页稳定分页可完整拉取扫描范围内的全部命中企业，避免响应截断漏数。"),
        ("2026现役活跃占比", "最新参展开始日期落在2026年的企业占比，用于区分当前仍在持续出展的现役活跃客群与历史停展主体。"),
        ("高新技术企业与规模标签", "基于公开工商及科技资质档案识别的高新技术企业标识、注册资本与人员规模分档，辅助快速筛选具备制造/研发实力的优质B2B客户。"),
        ("重点展商招采转化核查", "对参展频次与企业实力靠前的代表展商交叉核查公开招投标记录，评估其招采活跃度与潜在供需匹配情况。"),
        ("B2B线索分级策略", "综合参展频次、2026出展时效、高新/资本实力及招采活跃度形成A/B/C分级线索池，支持按行政区与二级行业快速分配跟进。"),
    ],
    "compare": [
        ("全量公开参展覆盖", "采用50条/页多页拉取各对标企业的全部公开参展记录，确保年度走势、城市布局与展馆集中度基于完整公开历史而非单页截断样本。"),
        ("占位日期（2000-01-01）隔离", "部分历史旧条目缺少真实展期而登记为2000-01-01占位日期；系统自动将其隔离出年度趋势曲线与同届匹配，并在明细中保留标注。"),
        ("同展正面交锋（重合展会）", "通过「年份+去届次规范品牌名」统一对齐跨企业参展记录，查找多家企业共同参展的展会。"),
        ("展级结构与境内外口径", "将展会划分为国家级/国际大展（境内）、区域/省市专业展（境内）与境外/海外展；当前公开库以境内展会为主，海外展需另行结合境外名录核验。"),
        ("展招协同转化对照", "将企业历年参展城市分布与近期公开招投标活跃省域及中标体量并列对照，评估线下布展对区域招采转化的支撑力度。"),
        ("五维竞争力相对雷达", "以参与对标企业中各维度最高值为100分进行相对归一化，反映同行间相对强弱结构而非全行业绝对排名。"),
    ],
}

# --------------------------------------------------------------------------- #
# HTML Utilities & Interactive Shell
# --------------------------------------------------------------------------- #

_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? td.textContent.trim().indexOf(sv) >= 0 : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '20';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c);
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      var st = frame.querySelector('.chart-status');
      if(st) st.textContent = '';
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "-"), quote=True)


def _sec_header_html(num: str, title: str, sub: str = "", badge: str = "") -> str:
    b_html = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    s_html = f'<p class="bv-sec-sub">{_esc(sub)}</p>' if sub else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{s_html}</div>{b_html}</div>'
    )


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, tag_label: str) -> str:
    parts: List[str] = []
    for c in cards[:4]:
        tone = str(c.get("tone") or "navy")
        cls = f"exec-card tone-{tone}" if tone in ("accent", "warn", "ok") else "exec-card"
        parts.append(
            f'<article class="{cls}">'
            f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag", "核心结论"))}</span>'
            f'<strong class="exec-title">{_esc(c.get("title", ""))}</strong></div>'
            f'<div class="exec-body">{highlight_conclusion_html(c.get("body", ""))}</div>'
            '</article>'
        )
    return (
        '<section class="exec-strip" id="v2-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(tag_label)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 多维交叉核验</span>'
        '</div>'
        f'<div class="exec-grid">{"".join(parts)}</div>'
        '</section>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    pts = [str(p).strip() for p in (cf.get("attention_points") or []) if str(p).strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    attn_html = (
        f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_cards}</div></div>'
        if attn_cards else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope") or "-")}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis") or "-")}</div></div>'
        '</div>'
        f'{attn_html}</div>'
    )


def _hygiene_section_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or hyg.get("raw_count") or 0)
    cln_c = int(hyg.get("clean_records") or hyg.get("clean_count") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or hyg.get("placeholder_date_isolated") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始核查记录</div><div class="bv-fval">{raw_c:,} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c:,} 条</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重归并拦截</div><div class="bv-fval">{ded_c:,} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">校准/隔离异常</div><div class="bv-fval">{ano_c:,} 处</div></div>'
        '</div>'
    )
    findings = list(hyg.get("findings_and_actions") or [])
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型") or "数据核查")}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况") or "-")}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式") or "-")}</div>'
        '</article>'
        for it in findings
    )
    return f'{funnel}<div class="bv-issue-grid">{cards}</div>'


def _glossary_html(glossary: Sequence[Tuple[str, str]]) -> str:
    items = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(t)}</div><div class="bv-gloss-def">{_esc(d)}</div></div>'
        for t, d in glossary
    )
    return f'<div class="bv-gloss-grid">{items}</div>'


def _chart_card_html(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">ECharts</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _tier_pill(tier: str) -> str:
    t = str(tier or "-")
    t = t.replace("同展交锋", "同届参展")
    if t.startswith("A级") or "同届参展" in t or "当前锁定" in t:
        return f'<span class="pill-ok">{_esc(t)}</span>'
    if t.startswith("B级") or "高新技术" in t:
        return f'<span class="pill-warn">{_esc(t)}</span>'
    return f'<span class="badge">{_esc(t)}</span>'


def _scenario_html_shell(
    *,
    title: str,
    subject_name: str,
    hero_sub: str,
    hero_pill: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块快速导航"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0f3a6e; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-title-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:20px;letter-spacing:.2px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.92;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
body.theme-dark .kpi .val{{color:var(--accent);}}
.kpi .hint{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;scroll-margin-top:56px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14.5px;margin-bottom:8px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:300px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12.2px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;}}
{V2_ENHANCE_CSS}
@media print{{
  .btn-mini,.filter-bar{{display:none !important;}}
  .chart-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important;}}
  .chart-frame{{height:245px !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">切换显示主题</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)} · 生成时间 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1. HTML Renderers (`fair_leads`, `active_exhibitors`, `compare`)
# --------------------------------------------------------------------------- #

def render_fair_leads_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("fair_leads") or {}
    sf = m.get("selected_fair") or {}
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    probed = list(m.get("probed_leads") or [])
    pool = list(m.get("exhibitor_pool") or [])
    peers = list(m.get("peer_fairs") or [])
    sims = list(m.get("similar_fairs") or [])
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    fname = str(sf.get("name") or m.get("keyword") or "旗舰展会")

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "旗舰展会获客线索核心研判"))

    # 01 Caliber
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_header_html("01", "口径与边界", "明确旗舰展会锁定逻辑、参展商多页采集覆盖率及招采核查边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    # 02 Data Issues
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_header_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 线索筛选")
        + _hygiene_section_html(m.get("data_hygiene") or {})
        + '</section>'
    )
    # 03 KPI + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">旗舰展公开参展商</div><div class="val">{int(kpis.get("exhibitors_total") or 0):,} 家</div><div class="hint">展期：{_esc(sf.get("date"))} ｜ {_esc(sf.get("pavilion"))}</div></div>'
        f'<div class="kpi"><div class="label">本次查阅的参展商</div><div class="val">{int(kpis.get("exhibitors_pulled") or 0)} 家</div><div class="hint">覆盖约 {kpis.get("coverage_pct", 0):.1f}% ｜ 股份制 {kpis.get("joint_stock_count", 0)} 家</div></div>'
        f'<div class="kpi"><div class="label">Top 展商招采命中</div><div class="val">{kpis.get("bid_hit_count", 0)} / {kpis.get("probed_count", 0)} 家</div><div class="hint">A级核心大客 {kpis.get("a_tier_count", 0)} 家 · 关联标讯 {int(kpis.get("total_bids_probed") or 0):,} 条</div></div>'
        f'<div class="kpi"><div class="label">同类 / 关联展会</div><div class="val">{int(kpis.get("search_total") or 0):,} 场</div><div class="hint">梳理 {kpis.get("peer_fairs_count", 0)} 场同类展 + {kpis.get("similar_fairs_count", 0)} 场推荐展</div></div>'
        '</div>'
    )
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("Top 重点参展商公开招投标体量（条）", "交叉核查首批代表参展商历史公开招采规模", charts.get("lead_bidding_hbar") or {})
        + _chart_card_html("已采参展商注册地分布 TOP 10（家）", "基于已采展商规范企业名称前缀推算", charts.get("region_hbar") or {})
        + _chart_card_html("参展商细分产业链结构分布", "识别上游精密制造/新材料与终端医疗器械占比", charts.get("subtrack_pie") or {})
        + _chart_card_html(f"「{m.get('keyword', '')}」2026同类展会月份排期热度", "基于同类代表展会开展月份聚合", charts.get("schedule_bar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-charts">'
        + _sec_header_html("03", "参展企业分布与展会时间", "公开招采记录、地区、行业和 2026 年展会日程", "参展企业分布")
        + kpi_html
        + charts_html
        + '</section>'
    )
    # 04 Top Probed B2B Leads Table
    pr_trs = "".join(
        f'<tr><td>{i}</td><td><strong>{_esc(p["enterprise"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(p.get("region_inferred"))} · {_esc(p.get("subtrack"))}</div></td>'
        f'<td class="num-col">{p.get("lead_score", 0)}</td>'
        f'<td>{_tier_pill(p.get("lead_tier", "-"))}</td>'
        f'<td class="num-col">{int(p.get("bidding_total") or 0):,}</td>'
        f'<td>{_esc(p.get("reg_capital"))}<div style="font-size:11px;color:var(--muted);">成立：{_esc(p.get("found_time"))}</div></td>'
        f'<td>{_esc(p.get("latest_bid_date"))} ｜ {_esc(p.get("latest_bid_title"))}</td></tr>'
        for i, p in enumerate(probed, start=1)
    ) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">暂未执行重点展商招采交叉核查。</td></tr>'
    blocks.append(
        '<section class="card" id="sec-probed">'
        + _sec_header_html("04", f"Top {len(probed)} 重点参展商招采核查与 B2B 线索评分", "联动公开招投标与主体注册资本评估大客户优先约见次序", f"A级大客 {kpis.get('a_tier_count', 0)} 家")
        + '<div class="card-head-row"><div></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'probedLeadTable\',\'重点展商招采评分_{_esc(m.get("keyword", ""))}.csv\')">导出 CSV</button></div>'
        + '<table id="probedLeadTable"><thead><tr><th>#</th><th>参展企业名称</th><th>线索分</th><th>B2B分级</th><th>公开标讯数</th><th>注册资本与成立</th><th>最近公开标讯线索</th></tr></thead>'
        + f'<tbody>{pr_trs}</tbody></table>'
        + '</section>'
    )
    # 05 Full Pulled Exhibitor B2B Pool (collapsible + filterable + CSV)
    pool_limit = 25
    tracks = sorted({r["subtrack"] for r in pool if r.get("subtrack")})
    pl_parts: List[str] = []
    for idx, r in enumerate(pool):
        ec = ' class="row-extra"' if idx >= pool_limit else ""
        pl_parts.append(
            f'<tr{ec}><td class="num-col">{r["pool_rank"]}</td>'
            f'<td><strong>{_esc(r["enterprise"])}</strong></td>'
            f'<td>{_esc(r["region_inferred"])}</td>'
            f'<td><span class="badge">{_esc(r["subtrack"])}</span></td>'
            f'<td>{_esc(r["entity_form"])}</td>'
            f'<td class="num-col">{_esc(r["bidding_display"])}</td>'
            f'<td>{_tier_pill(r["lead_tier"])}</td></tr>'
        )
    pl_trs = "".join(pl_parts) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前未采集到参展企业记录。</td></tr>'
    trk_opts = "".join(f'<option value="{_esc(t)}">{_esc(t)}</option>' for t in tracks)
    pl_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(pool)}" data-limit="{pool_limit}" '
        f'onclick="toggleFoldRows(\'poolBody\',this)">展开全部 {len(pool)} 条</button>'
        if len(pool) > pool_limit else ""
    )
    blocks.append(
        '<section class="card" id="sec-pool">'
        + _sec_header_html("05", f"参展商及联系线索（本次查阅 {len(pool)} / {int(kpis.get('exhibitors_total') or 0):,} 家）", "支持按企业名、推断地域、细分行业实时筛选与 CSV 导出", "获客名单 · 可导CSV")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{pl_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'poolTable\',\'参展商B2B获客线索池_{_esc(m.get("keyword", ""))}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="poolFilter" type="search" placeholder="筛选企业名称、省份、股份制或分级..." oninput="filterTableRows(\'poolFilter\',\'poolBody\',\'poolTrkSel\',3)">'
        + f'<select id="poolTrkSel" onchange="filterTableRows(\'poolFilter\',\'poolBody\',\'poolTrkSel\',3)"><option value="">全部所属行业</option>{trk_opts}</select>'
        + f'<span class="cnt-pill" id="poolBody_cnt">当前显示 {min(len(pool), pool_limit)} 条</span></div>'
        + '<table id="poolTable"><thead><tr><th>序</th><th>参展企业全称</th><th>推断地域</th><th>细分行业</th><th>企业形态</th><th>招采核查</th><th>B2B线索分级</th></tr></thead>'
        + f'<tbody id="poolBody">{pl_trs}</tbody></table>'
        + '</section>'
    )
    # 06 Peer & Similar Fairs
    pf_trs = "".join(
        f'<tr><td>{_tier_pill(f["source_tag"])}</td><td><strong>{_esc(f["fair_name"])}</strong></td>'
        f'<td style="white-space:nowrap;">{_esc(f["date_range"])}</td><td>{_esc(f["city"])}</td><td>{_esc(f["pavilion"])}</td></tr>'
        for f in (peers[:15] + sims[:8])
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无同类及关联展会排期。</td></tr>'
    blocks.append(
        '<section class="card" id="sec-fairs">'
        + _sec_header_html("06", "同行业展会与同馆关联推荐排期", "统筹全年医疗器械参展与同行走访日历", f"共 {len(peers) + len(sims)} 场")
        + '<table><thead><tr><th>推荐类别</th><th>展会名称</th><th>展期</th><th>城市</th><th>举办展馆</th></tr></thead>'
        + f'<tbody>{pf_trs}</tbody></table>'
        + '</section>'
    )
    # 07 Glossary
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_header_html("注释", "指标口径与专业术语注释", "便于市场与大客户销售团队对齐评分口径与边界", "术语注释")
        + _glossary_html(SCENARIO_GLOSSARY["fair_leads"])
        + '</section>'
    )
    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-charts", "画像与图表"),
        ("#sec-probed", "招采评分"),
        ("#sec-pool", "线索池"),
        ("#sec-fairs", "关联排期"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="展会参展商B2B获客线索看板",
        subject_name=fname,
        hero_sub=f"生成时间：{gen_date} ｜ 展期：{sf.get('date', '-')} ｜ 展馆：{sf.get('pavilion', '-')} ｜ 公开参展商：{int(kpis.get('exhibitors_total') or 0):,} 家（本次查阅 {kpis.get('exhibitors_pulled', 0)} 家）",
        hero_pill="旗舰展会B2B线索开发",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_active_exhibitors_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("active_exhibitors") or {}
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    probed = list(m.get("probed_leads") or [])
    cohort = list(m.get("cohort") or [])
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    subj = f"{m.get('region', '全国')}（{m.get('fair_filter', '高频')}）高活展商"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "区域高频活跃展商核心研判"))

    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_header_html("01", "口径与边界", "明确区域与频次筛选口径、无截断分页覆盖及招采核查边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_header_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 稳定分页")
        + _hygiene_section_html(m.get("data_hygiene") or {})
        + '</section>'
    )
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">本次查阅高频B2B企业</div><div class="val">{int(kpis.get("cohort_count") or 0)} 家</div><div class="hint">无截断完整采集（全库该档 {int(kpis.get("upstream_total") or 0):,} 家）</div></div>'
        f'<div class="kpi"><div class="label">每家平均参展次数</div><div class="val">{kpis.get("avg_fair_count", 0):.1f} 场</div><div class="hint">2026 年有参展记录 {kpis.get("active_2026_count", 0)} 家（约 {kpis.get("active_2026_pct", 0):.1f}%）</div></div>'
        f'<div class="kpi"><div class="label">高新技术 / 千万资本</div><div class="val">约 {kpis.get("high_tech_pct", 0):.1f}%</div><div class="hint">高新 {kpis.get("high_tech_count", 0)} 家 ｜ ≥1000万资本 {kpis.get("cap_10m_count", 0)} 家</div></div>'
        f'<div class="kpi"><div class="label">前 {kpis.get("probed_count", 0)} 家的招投标记录</div><div class="val">{kpis.get("bid_hit_count", 0)} / {kpis.get("probed_count", 0)} 家</div><div class="hint">累计关联公开标讯 {int(kpis.get("total_bids_probed") or 0):,} 条</div></div>'
        '</div>'
    )
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("高频展商二级行业分布 TOP 10（家）", "按工商与行业分类档案聚合", charts.get("industry_hbar") or {})
        + _chart_card_html("累计参展场次精细分布（家）", f"筛选档位：{m.get('fair_filter', '-')}", charts.get("fair_count_bar") or {})
        + _chart_card_html("企业人员规模结构分布", "已自动归并 51-100人/101-300人 等同义口径", charts.get("scale_pie") or charts.get("recency_bar") or {})
        + _chart_card_html(f"{m.get('region', '')}行政区集聚分布 TOP 10（家）", "便于园区片区集中安排客户拜访", charts.get("district_hbar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-charts">'
        + _sec_header_html("03", "高频展商行业、频次、时效与空间画像", "按行业和园区比较各地参展企业的分布", "参展次数与地区分布")
        + kpi_html
        + charts_html
        + '</section>'
    )
    pr_trs = "".join(
        f'<tr><td>{i}</td><td><strong>{_esc(p["enterprise"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(p.get("district"))} · {_esc(p.get("second_industry"))} · {_esc(p.get("scale"))}</div></td>'
        f'<td class="num-col">{p.get("fair_count", 0)} 场</td>'
        f'<td class="num-col">{p.get("lead_score", 0)}</td>'
        f'<td>{_tier_pill(p.get("lead_tier", "-"))}</td>'
        f'<td class="num-col">{int(p.get("bidding_total") or 0):,}</td>'
        f'<td>{_esc(p.get("reg_capital"))}</td>'
        f'<td>{_esc(p.get("latest_bid_date"))} ｜ {_esc(p.get("latest_bid_title"))}</td></tr>'
        for i, p in enumerate(probed, start=1)
    ) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">暂无重点展商招采核查记录。</td></tr>'
    blocks.append(
        '<section class="card" id="sec-probed">'
        + _sec_header_html("04", f"重点展商的招投标记录（核对 {len(probed)} 家）", "按参展频次、2026 年参展情况与企业规模选取代表展商，核对公开招标和中标记录。", f"查到记录 {kpis.get('bid_hit_count', 0)} / {len(probed)} 家")
        + '<div class="card-head-row"><div></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'actProbedTable\',\'高活展商招采核查_{_esc(m.get("region", ""))}.csv\')">导出 CSV</button></div>'
        + '<table id="actProbedTable"><thead><tr><th>#</th><th>企业名称与园区行业</th><th>参展数</th><th>评分</th><th>线索分级</th><th>公开标讯</th><th>注册资本</th><th>最近标讯线索</th></tr></thead>'
        + f'<tbody>{pr_trs}</tbody></table>'
        + '</section>'
    )
    c_limit = 25
    dists = sorted({r["district"] for r in cohort if r.get("district") and r["district"] != "未披露"})
    c_parts: List[str] = []
    for idx, r in enumerate(cohort):
        ec = ' class="row-extra"' if idx >= c_limit else ""
        c_parts.append(
            f'<tr{ec}><td class="num-col">{r["rank"]}</td>'
            f'<td><strong>{_esc(r["enterprise"])}</strong><div style="font-size:11px;color:var(--muted);">最近参展：{_esc(r["latest_fair_date"])} ｜ {_esc(r["latest_fair_name"][:28])}</div></td>'
            f'<td>{_esc(r["district"])}</td>'
            f'<td>{_esc(r["second_industry"])}</td>'
            f'<td class="num-col">{r["fair_count"]} 场</td>'
            f'<td>{_tier_pill(r["high_tech_tag"])}<div style="font-size:11px;color:var(--muted);">{_esc(r["scale"])} · {_esc(r["reg_capital"])}</div></td>'
            f'<td class="num-col">{_esc(r["bidding_display"])}</td>'
            f'<td>{_tier_pill(r["lead_tier"])}</td></tr>'
        )
    c_trs = "".join(c_parts) or '<tr class="empty-row"><td colspan="8" style="color:var(--muted);">暂无高活展商明细。</td></tr>'
    dist_opts = "".join(f'<option value="{_esc(d)}">{_esc(d)}</option>' for d in dists)
    c_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(cohort)}" data-limit="{c_limit}" '
        f'onclick="toggleFoldRows(\'cohortBody\',this)">展开全部 {len(cohort)} 条</button>'
        if len(cohort) > c_limit else ""
    )
    blocks.append(
        '<section class="card" id="sec-cohort">'
        + _sec_header_html("05", f"高频参展企业名录（共 {len(cohort)} 家）", "支持按行政区、行业、企业名与分级实时检索及导出 CSV", "全量可筛 · CSV导出")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{c_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cohortTable\',\'高活展商获客线索池_{_esc(m.get("region", ""))}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="cohortFilter" type="search" placeholder="筛选企业名、行业、最近展会或高新标签..." oninput="filterTableRows(\'cohortFilter\',\'cohortBody\',\'cohortDistSel\',2)">'
        + f'<select id="cohortDistSel" onchange="filterTableRows(\'cohortFilter\',\'cohortBody\',\'cohortDistSel\',2)"><option value="">全部行政区</option>{dist_opts}</select>'
        + f'<span class="cnt-pill" id="cohortBody_cnt">当前显示 {min(len(cohort), c_limit)} 条</span></div>'
        + '<table id="cohortTable"><thead><tr><th>序</th><th>企业名称与最新参展</th><th>行政区</th><th>所属行业</th><th>参展数</th><th>资质与规模</th><th>招采核查</th><th>B2B线索分级</th></tr></thead>'
        + f'<tbody id="cohortBody">{c_trs}</tbody></table>'
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_header_html("注释", "指标口径与专业术语注释", "统一解释高频展商筛选、稳定分页与评分分级规则", "术语注释")
        + _glossary_html([
            ("高频参展企业", "按地区和参展次数筛选，如上海地区参展 10–20 场的企业。"),
            ("2026 年有参展记录的企业占比", "最新参展开始日期为 2026 年的企业数占本次所列企业数的比例。"),
            ("企业资质和规模", "企业高新技术资质、注册资本及人员规模以公开记录为准。"),
            ("重点展商招投标记录", "对部分重点展商核对公开招标和中标记录。"),
            ("线索分级", "按参展频次、2026 年参展情况、企业资质及招投标记录划分跟进等级。"),
        ])
        + '</section>'
    )
    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-charts", "画像与图表"),
        ("#sec-probed", "招采核查"),
        ("#sec-cohort", "高活线索池"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="区域高活参展企业获客画像看板",
        subject_name=subj,
        hero_sub=f"生成时间：{gen_date} ｜ 筛选口径：{m.get('region')} · {m.get('fair_filter')} ｜ 本次查阅：{len(cohort)} 家高频B2B参展企业",
        hero_pill="区域高频B2B展商画像",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_compare_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("exhibition_compare") or {}
    comps = list(m.get("competitors") or [])
    overlaps = list(m.get("overlapping_fairs") or [])
    ov_brands = list(m.get("overlapping_brands") or [])
    exclusives = list(m.get("exclusive_fairs") or [])
    ledger = list(m.get("full_ledger") or [])
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "竞品参展对标")

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "竞品参展横向对标核心研判"))

    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_header_html("01", "口径与边界", "明确对标主体范围、全量参展历史采集口径与境内外边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_header_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 占位日期隔离")
        + _hygiene_section_html(m.get("data_hygiene") or {})
        + '</section>'
    )
    comp_fairs_hint = " ｜ ".join(f"{c['short_name']} {c['total_fairs']}场" for c in comps)
    comp_names_hint = " ｜ ".join(c["short_name"] for c in comps)
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">对标竞品主体</div><div class="val">{kpis.get("competitor_count", len(comps))} 家</div><div class="hint">{_esc(comp_names_hint)}</div></div>'
        f'<div class="kpi"><div class="label">全量历史参展合计</div><div class="val">{kpis.get("combined_total_fairs", 0)} 场</div><div class="hint">{_esc(comp_fairs_hint)}</div></div>'
        f'<div class="kpi"><div class="label">同届共同参展</div><div class="val">{kpis.get("overlap_fair_count", 0)} 场</div><div class="hint">共涉及 {kpis.get("overlap_brand_count", 0)} 个重合展会品牌</div></div>'
        f'<div class="kpi"><div class="label">近三年出展合计</div><div class="val">{kpis.get("combined_recent_3y", 0)} 场</div><div class="hint">2024–2026年线下布展动能对照</div></div>'
        '</div>'
    )
    comp_trs = "".join(
        f'<tr><td><strong>{_esc(c["name"])}</strong><div style="font-size:11px;color:var(--muted);">简称：{_esc(c["short_name"])} ｜ 成立：{_esc(c["found_time"])} ｜ 注册资本：{_esc(c["reg_capital"])}</div></td>'
        f'<td class="num-col">{c["total_fairs"]} 场<div style="font-size:11px;color:var(--muted);">跨度 {c["year_span"]}</div></td>'
        f'<td class="num-col">{c["fairs_2024"]} / {c["fairs_2025"]} / {c["fairs_2026"]}</td>'
        f'<td class="num-col">{c["domestic_flagship"]} / {c["domestic_regional"]} / {c["overseas_count"]}</td>'
        f'<td><strong>{c["city_count"]} 城</strong><div style="font-size:11px;color:var(--muted);">{_esc(c["top_cities_display"])}</div></td>'
        f'<td class="num-col">{c["overlap_fair_count"]} 场（约 {c["overlap_ratio_pct"]:.1f}%）</td>'
        f'<td><strong>{c["bidding_total"]:,} 条</strong><div style="font-size:11px;color:var(--muted);">样本中标 {c["bidding_sample_wins"]} 次 · {_esc(c["top_bid_provs"])}</div></td></tr>'
        for c in comps
    ) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">暂无对标主体数据。</td></tr>'
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("多竞品年度参展频次走势对比", "按公开记录统计各年参展次数，日期不明的记录仅在明细中列示。", charts.get("yearly_line") or {})
        + _chart_card_html("重点参展城市分布对标 TOP 10（场）", "对比各方全国线下展会城市布局重镇", charts.get("city_bar") or {})
        + _chart_card_html("展会级别与同届参展情况（场）", "按展会级别和是否同届参展列示。", charts.get("structure_bar") or {})
        + _chart_card_html("参展与招投标指标对比", "每项指标以对比组中的最高值计 100 分，其余企业按比例折算。", charts.get("radar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-matrix">'
        + _sec_header_html("03", "竞品参展次数、地区和共同参展情况", "覆盖全量规模、2024–2026趋势、境内外展级、城市版图与招采转化", "全量历史 · 横向对标")
        + kpi_html
        + '<div class="card-head-row" style="margin-top:14px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>竞品综合指标横向对照表</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpExhTable\',\'竞品参展综合对照_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpExhTable"><thead><tr><th>对标企业</th><th>全量参展</th><th>24/25/26年</th><th>国展/区展/境外</th><th>城市覆盖与重镇</th><th>同展重合</th><th>招采体量与主力省</th></tr></thead>'
        + f'<tbody>{comp_trs}</tbody></table>'
        + charts_html
        + '</section>'
    )
    # 04 Overlapping Co-Exhibited Fairs + Brands + Exclusive Strongholds
    ov_limit = 20
    ov_parts: List[str] = []
    for idx, o in enumerate(overlaps):
        ec = ' class="row-extra"' if idx >= ov_limit else ""
        ov_parts.append(
            f'<tr{ec}><td style="white-space:nowrap;">{_esc(o["begin_date"])}</td>'
            f'<td><strong>{_esc(o["fair_name"])}</strong></td>'
            f'<td>{_esc(o["city"])}</td>'
            f'<td>{_esc(o["pavilion"])}</td>'
            f'<td><span class="badge">{_esc(o["tier"])}</span></td>'
            f'<td><span class="pill-ok">{_esc(o["participants_display"])}</span></td></tr>'
        )
    ov_trs = "".join(ov_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">当前对标主体间暂未发现同届重合参展展会。</td></tr>'
    ov_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(overlaps)}" data-limit="{ov_limit}" '
        f'onclick="toggleFoldRows(\'ovFairBody\',this)">展开全部 {len(overlaps)} 场</button>'
        if len(overlaps) > ov_limit else ""
    )
    br_chips = "".join(f'<span class="badge" style="margin:2px 5px 2px 0;">{_esc(b["brand"])}（{_esc(b["breakdown_display"])}）</span>' for b in ov_brands[:12])
    br_strip = f'<div style="margin:10px 0 16px;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:8px;font-size:12px;"><strong>高频重合展会品牌 Top {min(len(ov_brands), 12)}：</strong>{br_chips}</div>' if br_chips else ""

    ex_trs = "".join(
        f'<tr><td><span class="badge">{_esc(e["owner"])}</span></td>'
        f'<td style="white-space:nowrap;">{_esc(e["begin_date"])}</td>'
        f'<td><strong>{_esc(e["fair_name"])}</strong></td>'
        f'<td>{_esc(e["city"])}</td>'
        f'<td>{_esc(e["pavilion"])}</td>'
        f'<td>{_esc(e["tier"])}</td></tr>'
        for e in exclusives[:24]
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无独自参展代表展会。</td></tr>'
    blocks.append(
        '<section class="card" id="sec-overlap">'
        + _sec_header_html("04", f"同届共同参展（{len(overlaps)} 场）与仅一家对比企业参展", "对照参展日期、城市、展馆和同届参展企业。", "同届参展")
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">'
        + f'<span>同届共同参展展会清单（共 {len(overlaps)} 场）</span></div>'
        + f'<div style="display:flex;gap:6px;">{ov_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'ovFairTable\',\'同届参展清单_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<table id="ovFairTable"><thead><tr><th>开展日期</th><th>重合展会名称</th><th>城市</th><th>展馆</th><th>展会能级</th><th>共同参展主体</th></tr></thead>'
        + f'<tbody id="ovFairBody">{ov_trs}</tbody></table>'
        + br_strip
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;">'
        + f'<span>近期仅一家对比企业参展的展会（展示前 {min(len(exclusives), 24)} 场）</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'exclFairTable\',\'单方参展展会_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="exclFairTable"><thead><tr><th>参展主体</th><th>开展日期</th><th>展会名称</th><th>城市</th><th>展馆</th><th>展会能级</th></tr></thead>'
        + f'<tbody>{ex_trs}</tbody></table>'
        + '</section>'
    )
    # 05 Full Participations Ledger
    led_limit = 20
    led_parts: List[str] = []
    for idx, r in enumerate(ledger):
        ec = ' class="row-extra"' if idx >= led_limit else ""
        led_parts.append(
            f'<tr{ec}><td><span class="badge">{_esc(r["competitor"])}</span></td>'
            f'<td style="white-space:nowrap;">{_esc(r["begin_date"])}</td>'
            f'<td><strong>{_esc(r["fair_name"])}</strong></td>'
            f'<td>{_esc(r["city"])}</td>'
            f'<td>{_esc(r["pavilion"])}</td>'
            f'<td>{_tier_pill(r["overlap_tag"])}</td></tr>'
        )
    led_trs = "".join(led_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无参展明细记录。</td></tr>'
    comp_opts = "".join(f'<option value="{_esc(c["short_name"])}">仅看 {_esc(c["short_name"])}</option>' for c in comps)
    led_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(ledger)}" data-limit="{led_limit}" '
        f'onclick="toggleFoldRows(\'cmpLedBody\',this)">展开全部 {len(ledger)} 条</button>'
        if len(ledger) > led_limit else ""
    )
    blocks.append(
        '<section class="card" id="sec-ledger">'
        + _sec_header_html("05", f"全量参展历史明细台账（合计 {len(ledger)} 场）", "支持按竞品、展会名、城市与展馆实时检索与 CSV 导出", "全量无截断")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{led_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cmpLedTable\',\'竞品全量参展台账_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="cmpLedFilter" type="search" placeholder="按展会名称、城市、展馆或共同参展情况筛选..." oninput="filterTableRows(\'cmpLedFilter\',\'cmpLedBody\',\'cmpCompSel\',0)">'
        + f'<select id="cmpCompSel" onchange="filterTableRows(\'cmpLedFilter\',\'cmpLedBody\',\'cmpCompSel\',0)"><option value="">全部对标企业</option>{comp_opts}</select>'
        + f'<span class="cnt-pill" id="cmpLedBody_cnt">当前显示 {min(len(ledger), led_limit)} 条</span></div>'
        + '<table id="cmpLedTable"><thead><tr><th>主体</th><th>开展日期</th><th>展会名称</th><th>城市</th><th>展馆</th><th>共同参展情况</th></tr></thead>'
        + f'<tbody id="cmpLedBody">{led_trs}</tbody></table>'
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_header_html("注释", "指标口径与专业术语注释", "便于市场与竞争情报团队统一理解口径与数据边界", "术语注释")
        + _glossary_html([
            ("参展记录范围", "统计本次取得的对比企业公开参展记录。"),
            ("日期不明的记录", "部分记录以 2000-01-01 代记缺失日期，仅在明细中标注，不计入年度趋势或同届匹配。"),
            ("同届参展", "按年份和规范展会名称匹配，统计多家对比企业同时有参展记录的展会。"),
            ("展会级别及举办地", "分别列出境内国家级、国际性展会，境内区域专业展及境外展。公开记录以境内展会为主。"),
            ("参展地与招投标地区", "并列展示参展城市、主要招投标省份与中标规模。"),
            ("对比评分", "每项指标以参与比较企业的最高值计 100 分，其余企业按比例折算。"),
        ])
        + '</section>'
    )
    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-matrix", "全景与图表"),
        ("#sec-overlap", "同届参展"),
        ("#sec-ledger", "全量台账"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="竞品参展布局横向对标看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 对标主体：{'、'.join(m.get('full_names') or [])} ｜ 全量参展合计：{kpis.get('combined_total_fairs', 0)} 场",
        hero_pill="多竞品参展横向对标",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 2. Multi-Sheet Excel Workbooks (`.xlsx`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_SUB_FILL = PatternFill("solid", fgColor="FF1E4E8C")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_OK_FILL = PatternFill("solid", fgColor="FFDCFCE7")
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


def _xl_banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(1, 1, sanitize_scope_copy(title))
    c1.font = _TITLE_FONT
    c2 = ws.cell(2, 1, sanitize_scope_copy(subtitle))
    c2.font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 22
    return 4


def _xl_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    fill=_NAVY_FILL,
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = fill
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, "本次查阅未取得明细。")
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 22
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            clean_v = sanitize_scope_copy(val) if isinstance(val, str) else (val if val not in (None, "") else "-")
            cell = ws.cell(cur, c_i, clean_v)
            txt = str(cell.value)
            if "A级" in txt or txt == "同届参展":
                cell.fill = _OK_FILL
            elif "B级" in txt or "高新技术" in txt:
                cell.fill = _WARN_FILL
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i in (1, 2) else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(21, min(95, max_ln * 15 + 7))
        cur += 1
    return cur + 1


def _excel_exhibition_narrative(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    value = re.sub(r"展会ID[：:]\s*[^，、；）]+[，、；]?", "", value)
    if value.startswith("实采「"):
        value = "本次查阅" + value[2:]
    replacements = {
        "扫描覆盖边界：展商地区/频次组合筛选在扫描范围内命中": "查阅范围：按地区及参展次数筛得",
        "本次已查阅全部": "本次查阅了全部",
        "家代表参展商联动招投标与主体档案交叉核验": "家参展商核对工商信息和招投标公告",
        "累计关联标讯": "涉及招投标公告",
        "对标主体": "参与比较的企业",
        "公开招投标维度采用近期前": "招投标记录取最近的",
        "家命中记录": "家企业的记录",
        "完整采集命中高活展商": "查阅了符合条件的参展企业",
        "查阅命中高活展商": "查阅了符合条件的参展企业",
        "并对 Top ": "并对前 ",
        "重点展商执行公开招投标交叉核验": "家重点展商核对公开招投标记录",
        "样本池中持有高新技术企业认证主体": "已查阅企业中有高新技术企业资质的共",
        "全量参展规模与近三年节奏": "历史参展次数及近三年变化",
        "完整拉取各方全量公开参展记录": "查阅各家企业的公开参展记录",
        "并联动公开招投标近期样本与企业基础工商档案执行横向对标": "，并比较近期公开招投标记录及工商登记信息",
        "企业历年公开参展参与全量记录": "历年公开参展记录",
        "全量采集口径": "公开参展记录范围",
        "公开招投标维度采用近期前 100 条明细样本结合公开总量（上限 1,000+）进行转化对照": "招投标比较结合近期前 100 条明细和公开总量（上限 1,000+）",
        "上游库中少量历史记录": "少量历史记录",
        "全库命中": "查询匹配",
        "采集参展商": "查阅参展商",
        "全库检索命中": "查询匹配",
        "已采 ": "已查阅的 ",
        "，呈现上游精密装备/新材料与终端器械高度聚集特征": "",

        "（采用单页 20 条分页规避报文截断）": "",
        "（无截断）": "",
        "完成全量分页拉取": "纳入比较",
        "本次已无截断采集全部": "本次已查阅全部",
        "完整采集": "查阅",
        "本次多页采集": "本次查阅",
        "完整全量外呼清单可按需继续翻页补齐。": "其余企业未纳入本表。",
        "受单次实时核验预算控制，": "",
        "指定展会参展商接口仅返回企业全称与主体标识": "本届展商名录列有企业名称",
        "接口公开总量": "公开总量",
        "Top 高频重点企业": "参展次数较多且纳入核查的企业",
        "已自动隔离出年度趋势曲线并单列标注": "不计入年度趋势，明细中另作标注",
        "旗舰展会锁定与线索覆盖": "参展商查询范围",
        "Top 展商招采含金量核查": "重点展商招采记录",
        "同类联动排期建议": "同类及关联展会",
        "建议围绕 2026 年春秋季核心展期提前 60 天启动 A/B 级线索定向邀约，并在 Excel「参展商B2B获客线索池」按地域分配销售跟进。": "确认展期后，可按企业所在地区安排邀约。",
        "高频活跃展商池全貌": "高频参展企业",
        "人均累计参展": "平均每家参展",
        "仍在持续出展的现役活跃企业": "有参展记录的企业",
        "兼顾高展会预算与真实技术制造实力，适合作为 B2B 大客户拓展、展陈服务或供应链合作重点客群。": "可按已披露的注册资本和高新技术企业资质筛选待联系的企业。",
        "高新与企业资本质量": "高新资质及注册资本",
        "空间聚焦": "主要行政区为",
        "代表标杆": "例如",
        "建议优先切入跟进": "可先核对其采购公告",
        "头部展商招采转化核查": "重点展商公开招投标",
        "同展正面交锋与重叠度": "同届参展及重合度",
        "正面交锋共": "共同参展共",
        "境内国家级大展与省域医博会双轮驱动": "境内国家级展会和地方展会",
        "展招协同与区域转化对照": "参展地区与招投标记录",
        "五维雷达相对口径：雷达图得分以参与对标企业中的各维度最高值为 100 分进行相对归一化，用于直观对比竞品间相对强弱，不代表行业绝对排名。": "比较得分以本次纳入企业的各项最高值为 100 分。",
    }
    for original, edited in replacements.items():
        value = value.replace(original, edited)
    return value


def _excel_exhibition_highlights(model: Mapping[str, Any]) -> List[List[Any]]:
    return [[_excel_exhibition_narrative(item.get(field)) for field in ("tag", "title", "body")]
            for item in (model.get("executive_highlights") or [])]


def _append_caliber_sheet(wb, subject: str, cf: Mapping[str, Any], glossary: Sequence[Tuple[str, str]]) -> None:
    ws = wb.create_sheet("分页覆盖与数据口径")
    r = _xl_banner(ws, 2, f"{subject} · 数据来源与统计说明", "")
    r = _xl_table(
        ws, r,
        ["口径项", "详细说明"],
        [
            ["数据范围", _excel_exhibition_narrative(cf.get("data_scope", "-"))],
            ["参考依据", _excel_exhibition_narrative(cf.get("reference_basis", "-"))],
            ["需要注意的点", _excel_exhibition_narrative(cf.get("attention_text", "-"))],
        ],
        [24, 78],
        wrap_cols={2},
    )
    ws.cell(r, 1, "术语及指标").font = _SEC_FONT
    r += 1
    _xl_table(ws, r, ["专业术语 / 指标", "说明"], [[t, d] for t, d in glossary], [26, 78], wrap_cols={2})
    ws.freeze_panes = "A5"


def build_fair_leads_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("fair_leads") or {}
    sf = m.get("selected_fair") or {}
    fname = str(sf.get("name") or "旗舰展会")
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "展会与参展企业概况"
    r = _xl_banner(ws1, 3, f"{fname} · 参展企业概况", f"展期：{sf.get('date')} ｜ 展馆：{sf.get('pavilion')} ｜ 公开参展商：{sf.get('exhibitors_total', 0)} 家（本次查阅 {sf.get('exhibitors_pulled', 0)} 家）")
    r = _xl_table(
        ws1, r, ["事项", "主要发现", "依据及建议"],
        _excel_exhibition_highlights(m),
        [22, 30, 62], wrap_cols={2, 3},
    )
    ws1.cell(r, 1, "参展商细分行业统计").font = _SEC_FONT
    r += 1
    r = _xl_table(ws1, r, ["细分行业", "展商家数", "样本占比(%)"], [[x["name"], x["count"], x["pct"]] for x in (m.get("subtrack_dist") or [])], [28, 14, 14], center_cols={2, 3}, fill=_SUB_FILL)
    ws1.cell(r, 1, "参展商推断地区分布（前 10 位）").font = _SEC_FONT
    r += 1
    _xl_table(ws1, r, ["推断省市", "展商家数", "样本占比(%)"], [[x["name"], x["count"], x["pct"]] for x in (m.get("region_dist") or [])], [28, 14, 14], center_cols={2, 3})
    ws1.freeze_panes = "A5"

    # Sheet 2: Explicitly named "参展企业名录"
    ws2 = wb.create_sheet("参展企业名录")
    r = _xl_banner(ws2, 9, f"{fname} · 参展企业名录", f"本表列出 {len(m.get('exhibitor_pool') or [])} 家企业，按跟进评分排序。")
    pool_rows = [
        [x["pool_rank"], x["enterprise"], x["region_inferred"], x["subtrack"], x["entity_form"], x["lead_score"], x["lead_tier"], x["bidding_display"], x["latest_bid"]]
        for x in (m.get("exhibitor_pool") or [])
    ]
    _xl_table(ws2, r, ["序", "参展企业全称", "推断地域", "所属行业", "企业形态", "跟进评分", "跟进分级", "招采核查", "最近公开标讯线索"], pool_rows, [7, 36, 12, 22, 16, 10, 22, 14, 42], wrap_cols={2, 9}, center_cols={1, 3, 6, 7})
    ws2.freeze_panes = "A5"

    # Sheet 3: Top Probed Bidding Cross-check
    ws3 = wb.create_sheet("重点展商招采记录")
    r = _xl_banner(ws3, 9, f"{fname} · {len(m.get('probed_leads') or [])} 家重点展商的招采与资质记录", "对照公开招投标记录及工商登记信息。")
    pr_rows = [
        [i, p["enterprise"], p["lead_score"], p["lead_tier"], p["bidding_total"], p["buyer_sample_count"], p["reg_capital"], p["found_time"], f"{p['latest_bid_date']}｜{p['latest_bid_title']}"]
        for i, p in enumerate(m.get("probed_leads") or [], start=1)
    ]
    _xl_table(ws3, r, ["#", "参展企业全称", "跟进评分", "跟进分级", "公开标讯数", "采购角色样本", "注册资本", "成立日期", "最近公开标讯"], pr_rows, [6, 36, 10, 22, 12, 12, 18, 13, 44], wrap_cols={2, 9}, center_cols={1, 3, 4, 5, 6, 8})
    ws3.freeze_panes = "A5"

    # Sheet 4: Peer & Similar Exhibitions
    ws4 = wb.create_sheet("同类及关联展会")
    r = _xl_banner(ws4, 5, f"「{m.get('keyword', '')}」同类及同馆展会日程", "")
    f_rows = [[x["source_tag"], x["fair_name"], x["date_range"], x["city"], x["pavilion"]] for x in list(m.get("peer_fairs") or []) + list(m.get("similar_fairs") or [])]
    _xl_table(ws4, r, ["类别", "展会名称", "展期", "城市", "举办展馆"], f_rows, [18, 42, 24, 12, 30], wrap_cols={2, 5}, center_cols={1, 4})
    ws4.freeze_panes = "A5"

    _append_caliber_sheet(wb, fname, m.get("caliber_formal") or {}, [
        ("展会届次", "展期和展馆用于区分同名的不同届次。"),
        ("跟进评分", "满分 100 分。公开招投标频次及角色 45 分，注册资本及资质 30 分，参展活跃度 25 分。"),
        ("跟进分级", "75 分及以上为 A 级，50–74 分为 B 级，低于 50 分为 C 级。"),
        ("地区与行业", "按企业名称和行业关键词推断，正式建档时请核对工商登记地及官网产品线。"),
        ("同类及关联展会", "同类展会按关键词选取，关联展会按展馆、主题或档期选取。"),
        ("展期变动", "预订差旅或展位前，以主办方最新公告为准。"),
    ])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_active_exhibitors_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("active_exhibitors") or {}
    frequency = m.get("fair_filter")
    subject = f"参展{frequency}的企业" if frequency and frequency != "高频参展" else "高频参展企业"
    subj = f"{m.get('region', '全国')} · {subject}"
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "高频参展企业概况"
    kpis = m.get("kpis") or {}
    r = _xl_banner(ws1, 3, f"{subj}概况", f"本次查阅 {kpis.get('cohort_count', 0)} 家（平均每家参展 {kpis.get('avg_fair_count', 0):.1f} 场，高新技术企业占约 {kpis.get('high_tech_pct', 0):.1f}%，2026 年有参展记录的企业占约 {kpis.get('active_2026_pct', 0):.1f}%）。")
    _xl_table(ws1, r, ["事项", "主要发现", "依据及建议"], _excel_exhibition_highlights(m), [22, 32, 64], wrap_cols={2, 3})
    ws1.freeze_panes = "A5"

    ws2 = wb.create_sheet("高频参展企业名录")
    r = _xl_banner(ws2, 10, f"{subj} · 参展企业名录", f"本表列出 {len(m.get('cohort') or [])} 家企业，按跟进评分排序。")
    c_rows = [
        [x["rank"], x["enterprise"], x["district"], x["second_industry"], x["fair_count"], x["latest_fair_date"], x["high_tech_tag"], x["scale"], x["reg_capital"], x["lead_tier"]]
        for x in (m.get("cohort") or [])
    ]
    _xl_table(ws2, r, ["序", "企业全称", "行政区", "二级行业", "参展数", "最近参展", "高新属性", "人员规模", "注册资本", "跟进分级"], c_rows, [7, 36, 12, 24, 10, 13, 14, 13, 16, 22], wrap_cols={2, 4}, center_cols={1, 3, 5, 6, 7, 10})
    ws2.freeze_panes = "A5"

    ws3 = wb.create_sheet("重点展商招投标记录")
    r = _xl_banner(ws3, 9, f"{subj} · {len(m.get('probed_leads') or [])} 家重点展商的招投标记录", "列出公开标讯数量及最近一条公开标讯。")
    p_rows = [
        [i, p["enterprise"], p.get("fair_count", 0), p["lead_score"], p["lead_tier"], p["bidding_total"], p["reg_capital"], p.get("district", "-"), f"{p['latest_bid_date']}｜{p['latest_bid_title']}"]
        for i, p in enumerate(m.get("probed_leads") or [], start=1)
    ]
    _xl_table(ws3, r, ["#", "企业全称", "参展数", "评分", "跟进分级", "公开标讯", "注册资本", "行政区", "最近公开标讯"], p_rows, [6, 36, 10, 10, 22, 12, 16, 12, 44], wrap_cols={2, 9}, center_cols={1, 3, 4, 5, 6, 8})
    ws3.freeze_panes = "A5"

    ws4 = wb.create_sheet("行业、地区及参展时间")
    r = _xl_banner(ws4, 3, f"{subj} · 行业、行政区及参展时间分布", "")
    ws4.cell(r, 1, "一、二级行业分布（前 10 位）").font = _SEC_FONT
    r += 1
    r = _xl_table(ws4, r, ["二级行业", "企业数", "占比(%)"], [[x["name"], x["count"], x["pct"]] for x in (m.get("industry_dist") or [])], [30, 14, 14], center_cols={2, 3})
    ws4.cell(r, 1, "二、行政区分布（前 10 位）").font = _SEC_FONT
    r += 1
    r = _xl_table(ws4, r, ["行政区", "企业数", "占比(%)"], [[x["name"], x["count"], x["pct"]] for x in (m.get("district_dist") or [])], [30, 14, 14], center_cols={2, 3}, fill=_SUB_FILL)
    ws4.cell(r, 1, "三、最近参展时间分布").font = _SEC_FONT
    r += 1
    _xl_table(ws4, r, ["最近参展时间", "企业数", "占比(%)"], [[x["period"], x["count"], x["pct"]] for x in (m.get("recency_dist") or [])], [30, 14, 14], center_cols={2, 3})
    ws4.freeze_panes = "A5"

    _append_caliber_sheet(wb, subj, m.get("caliber_formal") or {}, [
        ("高频参展企业", "按地区和参展次数区间筛选。"),
        ("样本范围", "以本次查阅的企业名录为准。"),
        ("2026 年参展企业占比", "最近一届展会开始日期在 2026 年的企业占比。"),
        ("高新技术企业及规模", "参考公开资质、注册资本和人员规模。"),
        ("重点展商招采记录", "查阅部分参展次数或企业规模靠前的展商的公开招投标记录。"),
        ("跟进分级", "综合参展次数、最近参展日期、资质及注册资本，另参考已核查的招投标记录。"),
    ])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_compare_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("exhibition_compare") or {}
    comps = list(m.get("competitors") or [])
    sname = str(m.get("subject_name") or "竞品参展对标")
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "企业参展情况比较"
    r = _xl_banner(ws1, 8, f"{sname} · 参展情况比较", f"参与比较的企业：{'、'.join(m.get('full_names') or [])} ｜ 历年公开参展记录")
    r = _xl_table(
        ws1, r,
        ["对标企业", "公开参展数", "2024/25/26年", "国展/区展/境外", "覆盖城市", "同展重合场次", "公开标讯总数", "注册资本"],
        [[c["name"], c["total_fairs"], f"{c['fairs_2024']}/{c['fairs_2025']}/{c['fairs_2026']}", f"{c['domestic_flagship']}/{c['domestic_regional']}/{c['overseas_count']}", f"{c['city_count']}城", f"{c['overlap_fair_count']}场（{c['overlap_ratio_pct']:.1f}%）", c["bidding_total"], c["reg_capital"]] for c in comps],
        [34, 11, 15, 16, 11, 18, 13, 16], wrap_cols={1}, center_cols={2, 3, 4, 5, 6, 7},
    )
    ws1.cell(r, 1, "参展情况摘要").font = _SEC_FONT
    r += 1
    _xl_table(ws1, r, ["事项", "主要发现", "依据及建议"], _excel_exhibition_highlights(m), [24, 30, 62], wrap_cols={2, 3}, fill=_SUB_FILL)
    ws1.freeze_panes = "A5"

    ws2 = wb.create_sheet("历年参展及城市分布")
    r = _xl_banner(ws2, 1 + len(comps), f"{sname} · 年度参展趋势与重点城市布局对比", "标为 2000-01-01 的占位日期不计入年度统计。")
    ws2.cell(r, 1, "一、年度参展频次对比（场）").font = _SEC_FONT
    r += 1
    yrs = list(m.get("shared_years") or [])
    r = _xl_table(ws2, r, ["年份"] + [c["short_name"] for c in comps], [[y] + [c["year_map"].get(y, 0) for c in comps] for y in yrs], [16] + [18] * len(comps), center_cols=set(range(1, 2 + len(comps))))
    ws2.cell(r, 1, "二、主要参展城市（前 10 位）").font = _SEC_FONT
    r += 1
    cities = list(m.get("top10_cities") or [])
    _xl_table(ws2, r, ["城市"] + [c["short_name"] for c in comps], [[ct] + [c["city_map"].get(ct, 0) for c in comps] for ct in cities], [16] + [18] * len(comps), center_cols=set(range(1, 2 + len(comps))), fill=_SUB_FILL)
    ws2.freeze_panes = "A5"

    ws3 = wb.create_sheet("同届参展记录")
    r = _xl_banner(ws3, 6, f"{sname} · 同届展会参展记录", f"共识别 {len(m.get('overlapping_fairs') or [])} 场同届重合展会与 {len(m.get('overlapping_brands') or [])} 个重合展会品牌。")
    ov_rows = [[o["begin_date"], o["fair_name"], o["city"], o["pavilion"], o["tier"], o["participants_display"]] for o in (m.get("overlapping_fairs") or [])]
    r = _xl_table(ws3, r, ["开展日期", "重合展会名称", "城市", "举办展馆", "展会能级", "共同参展主体"], ov_rows, [13, 42, 11, 28, 22, 26], wrap_cols={2, 4}, center_cols={1, 3, 5})
    ws3.cell(r, 1, "共同参展品牌及历届次数").font = _SEC_FONT
    r += 1
    _xl_table(ws3, r, ["展会品牌", "合计届次", "各方参展届次对照"], [[b["brand"], b["total_editions"], b["breakdown_display"]] for b in (m.get("overlapping_brands") or [])], [38, 12, 34], wrap_cols={1}, center_cols={2}, fill=_SUB_FILL)
    ws3.freeze_panes = "A5"

    ws4 = wb.create_sheet("各企业参展明细")
    r = _xl_banner(ws4, 6, f"{sname} · 各企业公开参展明细", f"合计 {len(m.get('full_ledger') or [])} 条公开参展记录，标注本次比较对象是否同届参展。")
    l_rows = [[x["competitor"], x["begin_date"], x["fair_name"], x["city"], x["pavilion"], {"同展交锋": "同届参展", "独自参展": "仅一家参展"}.get(x["overlap_tag"], x["overlap_tag"])] for x in (m.get("full_ledger") or [])]
    _xl_table(ws4, r, ["主体", "开展日期", "展会名称", "城市", "展馆", "同届参展情况"], l_rows, [16, 18, 44, 11, 28, 14], wrap_cols={3, 5}, center_cols={1, 2, 4, 6})
    ws4.freeze_panes = "A5"

    _append_caliber_sheet(wb, sname, m.get("caliber_formal") or {}, [
        ("参展记录范围", "包含本次查询取得的各家企业历年公开参展记录。"),
        ("占位日期", "日期记为 2000-01-01 的记录保留在明细中，年度统计和同届比较不计入这些记录。"),
        ("同届参展", "按年份和展会品牌匹配各家企业的参展记录。"),
        ("展会类型", "按国家级或国际大展、区域展及境外展分类。公开记录以境内展会为主。"),
        ("招投标记录", "列出公开标讯总量，结合近期明细核对中标及采购情况。"),
        ("组内相对得分", "以本次纳入企业的各项最高值为 100 分。"),
    ])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word Report (`.docx`) — All 4 Modes + 2x Retina Figures
# --------------------------------------------------------------------------- #

_DOC_NAVY = "0B3768"
_DOC_ACCENT = "0369A1"
_DOC_INK = "0F172A"
_DOC_SLATE = "334155"
_DOC_MUTED = "64748B"
_DOC_ZEBRA = "F8FBFF"
_DOC_TONE = {
    "navy": (_DOC_NAVY, "E8F1FA"),
    "accent": (_DOC_ACCENT, "E8F1FA"),
    "warn": ("B45309", "FEF3C7"),
    "ok": ("047857", "ECFDF5"),
}


def _doc_clean(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    txt = sanitize_scope_copy(str(val))
    txt = re.sub(r"\*\*([^*]+)\*\*", r"\1", txt).replace("**", "")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


def _doc_shade(cell, hex_col: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    tc_pr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{hex_col}"/>'))


def _doc_margins(cell, *, top: int = 65, bottom: int = 65, left: int = 95, right: int = 95) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        n = OxmlElement(f"w:{side}")
        n.set(qn("w:w"), str(v))
        n.set(qn("w:type"), "dxa")
        tc_mar.append(n)
    tc_pr.append(tc_mar)


def _doc_run(run, *, size: float = 9.0, bold: bool = False, color: str = _DOC_INK) -> None:
    run.font.name = "PingFang SC"
    r_pr = run._r.get_or_add_rPr()
    rf = r_pr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        r_pr.insert(0, rf)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rf.set(qn(attr), "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _doc_cover(doc: docx.Document, *, tag: str, subject: str, subtitle: str, gen_date: str, kpis: Sequence[Tuple[str, str]]) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    c = tbl.rows[0].cells[0]
    c.width = Cm(17.0)
    _doc_shade(c, "0B2545")
    _doc_margins(c, top=220, bottom=220, left=220, right=220)
    p0 = c.paragraphs[0]
    p0.paragraph_format.space_after = Pt(6)
    _doc_run(p0.add_run(tag), size=9.5, bold=True, color="E2C17A")
    p1 = c.add_paragraph()
    p1.paragraph_format.space_after = Pt(6)
    _doc_run(p1.add_run(_doc_clean(subject)), size=17.5, bold=True, color="FFFFFF")
    p2 = c.add_paragraph()
    p2.paragraph_format.space_after = Pt(6)
    _doc_run(p2.add_run(_doc_clean(subtitle)), size=9.5, color="CBD5E1")
    p3 = c.add_paragraph()
    p3.paragraph_format.space_after = Pt(0)
    _doc_run(p3.add_run(f"生成日期：{gen_date} ｜ 公开行业展会与招采交叉核验"), size=8.5, color="94A3B8")

    if kpis:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(4)
        kt = doc.add_table(rows=1, cols=min(4, len(kpis)))
        kt.alignment = WD_TABLE_ALIGNMENT.CENTER
        kt.autofit = False
        w_each = round(17.0 / min(4, len(kpis)), 2)
        for i, (lbl, val) in enumerate(kpis[:4]):
            kc = kt.rows[0].cells[i]
            kc.width = Cm(w_each)
            _doc_shade(kc, "F1F5F9")
            _doc_margins(kc, top=80, bottom=80, left=90, right=90)
            kp0 = kc.paragraphs[0]
            kp0.paragraph_format.space_after = Pt(2)
            _doc_run(kp0.add_run(lbl), size=8.0, color=_DOC_MUTED)
            kp1 = kc.add_paragraph()
            kp1.paragraph_format.space_after = Pt(0)
            _doc_run(kp1.add_run(_doc_clean(val)), size=12.0, bold=True, color=_DOC_NAVY)
    sp2 = doc.add_paragraph()
    sp2.paragraph_format.space_after = Pt(6)


def _doc_heading(doc: docx.Document, title: str, sub: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _doc_run(p.add_run(title), size=11.5, bold=True, color=_DOC_NAVY)
    p._p.get_or_add_pPr().append(
        parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_DOC_NAVY}"/></w:pBdr>')
    )
    if sub:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        sp.paragraph_format.keep_with_next = True
        _doc_run(sp.add_run(_doc_clean(sub, "")), size=8.4, color=_DOC_MUTED)


def _doc_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _doc_run(p.add_run(title), size=9.8, bold=True, color=_DOC_ACCENT)


def _doc_callout(doc: docx.Document, title: str, body: str, tone: str = "navy") -> None:
    bd, bg = _DOC_TONE.get(tone, _DOC_TONE["navy"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl._tbl.tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}><w:top w:val="none"/><w:left w:val="single" w:sz="24" w:space="0" w:color="{bd}"/>'
        '<w:bottom w:val="none"/><w:right w:val="none"/></w:tblBorders>'
    ))
    c = tbl.rows[0].cells[0]
    c.width = Cm(17.0)
    _doc_shade(c, bg)
    _doc_margins(c, top=75, bottom=75, left=130, right=115)
    p0 = c.paragraphs[0]
    p0.paragraph_format.space_after = Pt(3)
    _doc_run(p0.add_run(_doc_clean(title)), size=9.4, bold=True, color=bd)
    p1 = c.add_paragraph()
    p1.paragraph_format.space_after = Pt(0)
    _doc_run(p1.add_run(_doc_clean(body)), size=8.6, color=_DOC_SLATE)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(3)


def _doc_table(doc: docx.Document, headers: Sequence[str], rows: Sequence[Sequence[Any]], widths: Sequence[float]) -> None:
    deduped: List[List[str]] = []
    seen_rows: set[Tuple[str, ...]] = set()
    for rv in rows:
        cleaned = [_doc_clean(v) for v in rv]
        key = tuple(cleaned)
        if key not in seen_rows:
            seen_rows.add(key)
            deduped.append(cleaned)
    rows_to_render: Sequence[Sequence[Any]] = deduped if deduped else [["暂无记录"] + ["-"] * (len(headers) - 1)]
    tbl = doc.add_table(rows=1 + len(rows_to_render), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl._tbl.tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}><w:top w:val="single" w:sz="6" w:space="0" w:color="{_DOC_NAVY}"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_DOC_NAVY}"/>'
        '<w:left w:val="none"/><w:right w:val="none"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/></w:tblBorders>'
    ))
    hr = tbl.rows[0]
    hr._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for i, h in enumerate(headers):
        c = hr.cells[i]
        c.width = Cm(widths[i])
        _doc_shade(c, _DOC_NAVY)
        _doc_margins(c, top=65, bottom=65, left=80, right=80)
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = c.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        _doc_run(p.add_run(str(h)), size=8.6, bold=True, color="FFFFFF")
    for r_i, rv in enumerate(rows_to_render):
        row = tbl.rows[r_i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _DOC_ZEBRA if r_i % 2 == 1 else "FFFFFF"
        for c_i, v in enumerate(rv):
            c = row.cells[c_i]
            c.width = Cm(widths[c_i])
            _doc_shade(c, bg)
            _doc_margins(c, top=55, bottom=55, left=80, right=80)
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            txt = _doc_clean(v)
            _doc_run(p.add_run(txt), size=8.2, bold=(c_i == 0), color=_DOC_INK if txt != "-" else _DOC_MUTED)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def _extract_chart_svgs(cockpit_html: str) -> List[Tuple[str, str, str]]:
    out: List[Tuple[str, str, str]] = []
    if not cockpit_html or "<svg" not in cockpit_html:
        return out
    pattern = re.compile(
        r'<div class="chart-card">[\s\S]*?<div class="panel-title">(?:<span>)?([^<]+)(?:</span>)?[\s\S]*?(<svg[\s\S]*?</svg>)'
    )
    for idx, m in enumerate(pattern.finditer(cockpit_html), start=1):
        out.append((f"fig_{idx}", html.unescape(m.group(1)).strip(), m.group(2)))
    return out


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs(svgs: Sequence[Tuple[str, str, str]]) -> Dict[str, bytes]:
    if not svgs:
        return {}
    try:
        from playwright.sync_api import sync_playwright
        blocks = "".join(
            f'<div id="{cid}" style="display:inline-block;background:#fff;padding:8px;width:920px;box-sizing:border-box;">{svg}</div>'
            for cid, _, svg in svgs
        )
        page_html = f'<!doctype html><html><body style="margin:0;background:#fff;">{blocks}</body></html>'
        pngs: Dict[str, bytes] = {}
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            page = browser.new_page(viewport={"width": 1020, "height": 800}, device_scale_factor=2)
            page.set_content(page_html, wait_until="load")
            for cid, _, _ in svgs:
                loc = page.locator(f"#{cid}")
                if loc.count() > 0:
                    pngs[cid] = loc.screenshot(type="png")
            browser.close()
        return pngs
    except Exception:
        return {}


def build_exhibition_docx(payload: Mapping[str, Any], output_path: pathlib.Path, *, cockpit_html: str = "") -> pathlib.Path:
    mode = resolve_scenario_mode(payload)
    meta = get_scenario_meta(mode)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)

    chart_svgs = _extract_chart_svgs(cockpit_html)
    png_map = _rasterize_svgs(chart_svgs)

    def _embed_charts_inline() -> None:
        if not chart_svgs:
            return
        for idx, (cid, ctitle, _) in enumerate(chart_svgs, start=1):
            b = png_map.get(cid)
            if not b:
                continue
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            _doc_run(p.add_run(f"图 {idx}：{ctitle}"), size=9.0, bold=True, color=_DOC_ACCENT)
            ip = doc.add_paragraph()
            ip.paragraph_format.space_after = Pt(6)
            ip.add_run().add_picture(io.BytesIO(b), width=Cm(15.6))

    def _embed_charts(sec_title: str) -> None:
        if not chart_svgs:
            return
        _doc_heading(doc, sec_title, "高清离线矢量可视化图表")
        _embed_charts_inline()

    if mode == "fair_leads":
        m = core.get("fair_leads") or {}
        sf = m.get("selected_fair") or {}
        kpis = m.get("kpis") or {}
        fname = str(sf.get("name") or "旗舰展会")
        subtrack_dist = list(m.get("subtrack_dist") or [])
        region_dist = list(m.get("region_dist") or [])
        probed = list(m.get("probed_leads") or [])
        pool = list(m.get("exhibitor_pool") or [])
        peers = list(m.get("peer_fairs") or [])
        sims = list(m.get("similar_fairs") or [])
        _doc_cover(
            doc, tag=meta["cover_tag"], subject=fname,
            subtitle=f"展期：{sf.get('date')} ｜ 展馆：{sf.get('pavilion')} ｜ 参展商B2B线索开发与招采核查",
            gen_date=gen_date,
            kpis=[
                ("旗舰展参展商", f"{int(kpis.get('exhibitors_total') or 0):,} 家"),
                ("本次查阅的参展商", f"{kpis.get('exhibitors_pulled', 0)} 家"),
                ("重点招采命中", f"{kpis.get('bid_hit_count', 0)}/{kpis.get('probed_count', 0)} 家"),
                ("A级核心大客", f"{kpis.get('a_tier_count', 0)} 家"),
            ],
        )
        _doc_heading(
            doc,
            "一、展会客群产业链结构、地域分布与四维可视化画像",
            f"基于本次查阅 {len(pool)} 家参展商的细分行业、注册地域与招采体量聚合统计",
        )
        sub1 = 1
        if subtrack_dist:
            _doc_sub_heading(doc, f"1.{sub1} 参展商细分所属行业分布（共 {len(subtrack_dist)} 类）")
            sub1 += 1
            _doc_table(
                doc,
                ["#", "细分行业", "参展商家数", "样本占比（推算）"],
                [
                    [str(i), x.get("name"), f"{int(x.get('count') or 0)} 家", f"约 {float(x.get('pct') or 0):.1f}%"]
                    for i, x in enumerate(subtrack_dist[:10], start=1)
                ],
                [1.2, 8.6, 3.6, 3.6],
            )
        if region_dist:
            _doc_sub_heading(doc, f"1.{sub1} 已采参展商推断注册地分布（Top {min(len(region_dist), 10)}）")
            sub1 += 1
            _doc_table(
                doc,
                ["#", "推断注册省市", "参展商家数", "样本占比（推算）"],
                [
                    [str(i), x.get("name"), f"{int(x.get('count') or 0)} 家", f"约 {float(x.get('pct') or 0):.1f}%"]
                    for i, x in enumerate(region_dist[:10], start=1)
                ],
                [1.2, 8.6, 3.6, 3.6],
            )
        if chart_svgs:
            _doc_sub_heading(doc, f"1.{sub1} 展会客群结构与招采四维可视化图谱")
            _embed_charts_inline()

        _doc_heading(
            doc,
            f"二、Top {len(probed)} 重点参展商招采评分与优先约见清单",
            f"交叉核查代表参展商历史公开招投标体量与注册资本实力（A级大客 {kpis.get('a_tier_count', 0)} 家）",
        )
        _doc_table(
            doc, ["#", "参展企业全称", "评分", "分级", "标讯数", "注册资本", "最近标讯"],
            [[str(i), p["enterprise"], str(p["lead_score"]), p["lead_tier"], f"{int(p.get('bidding_total') or 0):,}", p["reg_capital"], f"{p['latest_bid_date']} {str(p.get('latest_bid_title') or '')[:22]}"] for i, p in enumerate(probed, start=1)],
            [0.8, 4.6, 1.1, 2.7, 1.3, 2.2, 4.3],
        )

        # Deduplicate exhibitor_pool cleanly by enterprise name and take Top 35
        seen_pool: set[str] = set()
        top_pool: List[Mapping[str, Any]] = []
        for r in pool:
            ent_k = _doc_clean(r.get("enterprise"))
            if ent_k and ent_k != "-" and ent_k not in seen_pool:
                seen_pool.add(ent_k)
                top_pool.append(r)
            if len(top_pool) >= 35:
                break
        _doc_heading(
            doc,
            f"三、参展商 B2B 获客线索精选名录（前 {len(top_pool)} / 共 {len(pool)} 家）",
            "按 B2B 线索质量评分降序排列，覆盖推断地域、细分行业与企业形态，支持会前约见分工",
        )
        _doc_table(
            doc,
            ["序", "参展企业全称", "推断地域", "细分行业", "企业形态", "招采核查", "B2B线索分级"],
            [
                [
                    str(r.get("pool_rank") or idx_p),
                    r.get("enterprise"),
                    r.get("region_inferred"),
                    r.get("subtrack"),
                    r.get("entity_form"),
                    r.get("bidding_display"),
                    r.get("lead_tier"),
                ]
                for idx_p, r in enumerate(top_pool, start=1)
            ],
            [0.8, 4.7, 1.5, 3.1, 2.1, 1.8, 3.0],
        )
        p_pn = doc.add_paragraph()
        p_pn.paragraph_format.space_before = Pt(0)
        p_pn.paragraph_format.space_after = Pt(5)
        _doc_run(
            p_pn.add_run(f"注：本表精选按 B2B 线索评分排序的前 {len(top_pool)} / 共 {len(pool)} 家参展商（全展公开参展商 {int(kpis.get('exhibitors_total') or len(pool)):,} 家），完整线索池明细详见同目录 Excel 台账。"),
            size=8.2,
            color=_DOC_MUTED,
        )

        # Chapter 4: Peer & Similar Fairs Schedule
        combined_fairs: List[Mapping[str, Any]] = []
        seen_fairs: set[Tuple[str, str]] = set()
        for f in (peers[:15] + sims[:8]):
            fk_key = (_doc_clean(f.get("fair_name")), _doc_clean(f.get("date_range")))
            if fk_key not in seen_fairs:
                seen_fairs.add(fk_key)
                combined_fairs.append(f)
        if combined_fairs:
            _doc_heading(
                doc,
                f"四、同行业展会与同馆关联推荐排期（共 {len(combined_fairs)} 场）",
                "统筹全年同类参展节点与同馆相邻档期走访日历",
            )
            _doc_table(
                doc,
                ["推荐类别", "展会名称", "展期", "城市", "举办展馆"],
                [[f.get("source_tag"), f.get("fair_name"), f.get("date_range"), f.get("city"), f.get("pavilion")] for f in combined_fairs],
                [2.6, 5.8, 3.2, 1.6, 3.8],
            )

        cf = m.get("caliber_formal") or {}
        _doc_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _doc_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope")], ["参考依据", cf.get("reference_basis")], ["需要注意的点", cf.get("attention_text")]], [3.2, 13.8])
        _doc_heading(doc, "附录二：指标口径与专业术语注释")
        _doc_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in SCENARIO_GLOSSARY["fair_leads"]], [4.2, 12.8])

    elif mode == "active_exhibitors":
        m = core.get("active_exhibitors") or {}
        kpis = m.get("kpis") or {}
        cohort = list(m.get("cohort") or [])
        ind_dist = list(m.get("industry_dist") or [])
        dist_dist = list(m.get("district_dist") or [])
        probed = list(m.get("probed_leads") or [])
        region_lbl = str(m.get("region") or "目标区域")
        subj = f"{region_lbl}（{m.get('fair_filter')}）高频活跃B2B参展企业"
        _doc_cover(
            doc, tag=meta["cover_tag"], subject=subj,
            subtitle="区域高预算参展企业产业结构、活跃时效、园区分布与招采转化专报",
            gen_date=gen_date,
            kpis=[
                ("本次查阅高频企业", f"{kpis.get('cohort_count', 0)} 家"),
                ("人均累计参展", f"{kpis.get('avg_fair_count', 0):.1f} 场"),
                ("高新技术占比", f"约 {kpis.get('high_tech_pct', 0):.1f}%"),
                ("2026现役活跃", f"约 {kpis.get('active_2026_pct', 0):.1f}%"),
            ],
        )
        _doc_heading(
            doc,
            "一、行业、参展频次、时效与行政区分布画像",
            f"基于 {region_lbl}（{m.get('fair_filter', '高频')}）本次查阅 {len(cohort)} 家高频活跃参展企业聚合统计",
        )
        sub1 = 1
        if ind_dist:
            top_ind = ind_dist[:10]
            _doc_sub_heading(doc, f"1.{sub1} 二级行业分布统计（Top {len(top_ind)}）")
            sub1 += 1
            _doc_table(
                doc,
                ["#", "二级行业", "企业数", "样本占比（推算）"],
                [
                    [str(i), _doc_clean(x.get("name")), f"{int(x.get('count') or 0)} 家", f"约 {float(x.get('pct') or 0):.1f}%"]
                    for i, x in enumerate(top_ind, start=1)
                ],
                [1.2, 8.6, 3.6, 3.6],
            )
        if dist_dist:
            top_dist = dist_dist[:10]
            _doc_sub_heading(doc, f"1.{sub1} {region_lbl}行政区集聚分布（Top {len(top_dist)}）")
            sub1 += 1
            _doc_table(
                doc,
                ["#", "行政区", "企业数", "样本占比（推算）"],
                [
                    [str(i), _doc_clean(x.get("name")), f"{int(x.get('count') or 0)} 家", f"约 {float(x.get('pct') or 0):.1f}%"]
                    for i, x in enumerate(top_dist, start=1)
                ],
                [1.2, 8.6, 3.6, 3.6],
            )
        if chart_svgs:
            _doc_sub_heading(doc, f"1.{sub1} 四维结构可视化图谱")
            _embed_charts_inline()

        _doc_heading(
            doc,
            "二、Top 高频展商招采穿透核查",
            f"按参展频次、2026 活跃度与企业体量遴选代表主体核验公开招投标（命中 {kpis.get('bid_hit_count', 0)}/{len(probed)} 家）",
        )
        _doc_table(
            doc,
            ["#", "企业全称", "参展", "评分", "分级", "标讯数", "行政区/行业"],
            [
                [str(i), p["enterprise"], f"{p.get('fair_count', 0)}场", str(p["lead_score"]), p["lead_tier"], str(p["bidding_total"]), f"{p.get('district')} · {p.get('second_industry')}"]
                for i, p in enumerate(probed, start=1)
            ],
            [0.8, 4.8, 1.3, 1.1, 2.7, 1.4, 4.9],
        )

        top_cohort = cohort[:40]
        _doc_heading(
            doc,
            f"三、高频活跃参展企业获客线索精选名录（前 {len(top_cohort)} / 共 {len(cohort)} 家）",
            f"按 B2B 线索质量评分与参展频次排序，精选前 {len(top_cohort)} 家用于园区片区拜访与销售分配（全量共 {len(cohort)} 家）",
        )
        cohort_rows: List[List[str]] = []
        for idx_c, r in enumerate(top_cohort, start=1):
            ent_s = _doc_clean(r.get("enterprise"))
            lf_d = _doc_clean(r.get("latest_fair_date"))
            lf_n = _doc_clean(r.get("latest_fair_name"))
            if lf_d != "-" or lf_n != "-":
                ent_cell = f"{ent_s}（最近：{lf_d} {lf_n}）"
            else:
                ent_cell = ent_s
            tag_bits = [x for x in (_doc_clean(r.get("high_tech_tag")), _doc_clean(r.get("reg_capital")), _doc_clean(r.get("scale"))) if x != "-"]
            cohort_rows.append([
                str(r.get("rank") or idx_c),
                ent_cell,
                _doc_clean(r.get("district")),
                _doc_clean(r.get("second_industry")),
                f"{int(r.get('fair_count') or 0)} 场",
                " · ".join(tag_bits) if tag_bits else "-",
            ])
        _doc_table(
            doc,
            ["序", "企业名称与最新参展", "行政区", "行业", "参展数", "高企或资本标签"],
            cohort_rows,
            [0.9, 5.8, 1.8, 2.9, 1.4, 4.2],
        )
        p_cn = doc.add_paragraph()
        p_cn.paragraph_format.space_before = Pt(0)
        p_cn.paragraph_format.space_after = Pt(5)
        _doc_run(
            p_cn.add_run(f"注：本表精选按综合评分排序的前 {len(top_cohort)} / 共 {len(cohort)} 家高频活跃参展企业（全库该筛选档位共 {int(kpis.get('upstream_total') or len(cohort)):,} 家）。"),
            size=8.2,
            color=_DOC_MUTED,
        )

        cf = m.get("caliber_formal") or {}
        _doc_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _doc_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope")], ["参考依据", cf.get("reference_basis")], ["需要注意的点", cf.get("attention_text")]], [3.2, 13.8])
        _doc_heading(doc, "附录二：指标口径与专业术语注释")
        _doc_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in SCENARIO_GLOSSARY["active_exhibitors"]], [4.2, 12.8])

    elif mode == "compare":
        m = core.get("exhibition_compare") or {}
        kpis = m.get("kpis") or {}
        overlaps = list(m.get("overlapping_fairs") or [])
        ov_brands = list(m.get("overlapping_brands") or [])
        exclusives = list(m.get("exclusive_fairs") or [])
        ledger = list(m.get("full_ledger") or [])
        sname = str(m.get("subject_name") or "竞品参展对标")
        _doc_cover(
            doc, tag=meta["cover_tag"], subject=sname,
            subtitle=f"对标主体：{'、'.join(m.get('full_names') or [])} ｜ 全量参展轨迹与同展交锋分析",
            gen_date=gen_date,
            kpis=[
                ("对标主体", f"{kpis.get('competitor_count', 0)} 家"),
                ("全量参展合计", f"{kpis.get('combined_total_fairs', 0)} 场"),
                ("同届重合交锋", f"{kpis.get('overlap_fair_count', 0)} 场"),
                ("重合展会品牌", f"{kpis.get('overlap_brand_count', 0)} 个"),
            ],
        )
        _doc_heading(doc, "一、竞品综合指标对照与可视化", "覆盖全量规模、2024–2026趋势、境内外展级、城市版图与招采转化")
        _doc_sub_heading(doc, "1.1 竞品参展情况比较")
        _doc_table(
            doc, ["对标企业", "全量参展", "24/25/26", "国/区/境", "覆盖城市", "同展重合", "公开标讯"],
            [[c["short_name"], f"{c['total_fairs']}场", f"{c['fairs_2024']}/{c['fairs_2025']}/{c['fairs_2026']}", f"{c['domestic_flagship']}/{c['domestic_regional']}/{c['overseas_count']}", f"{c['city_count']}城", f"{c['overlap_fair_count']}场", f"{c['bidding_total']:,}条"] for c in (m.get("competitors") or [])],
            [3.2, 1.8, 2.2, 2.2, 1.8, 2.4, 3.4],
        )
        if chart_svgs:
            _doc_sub_heading(doc, "1.2 多维度横向对比可视化图表")
            _embed_charts_inline()

        _doc_heading(
            doc,
            f"二、同展正面交锋清单与各方独占重点展会阵地",
            f"共识别 {len(overlaps)} 场同届共同参展交锋（涉及 {len(ov_brands)} 个重合品牌）及 {len(exclusives)} 场各方独自参展代表阵地",
        )
        _doc_sub_heading(doc, f"2.1 同届正面交锋展会完整清单（共 {len(overlaps)} 场）")
        _doc_table(
            doc,
            ["开展日期", "重合展会名称", "城市", "举办展馆", "展会能级", "共同参展主体"],
            [
                [o["begin_date"], o["fair_name"], o["city"], o["pavilion"], o.get("tier", "-"), o["participants_display"]]
                for o in overlaps
            ],
            [2.0, 5.2, 1.4, 3.2, 2.4, 2.8],
        )
        if ov_brands:
            br_txt = "；".join(f"{_doc_clean(b.get('brand'))}（{_doc_clean(b.get('breakdown_display'))}）" for b in ov_brands[:12])
            p_br = doc.add_paragraph()
            p_br.paragraph_format.space_before = Pt(1)
            p_br.paragraph_format.space_after = Pt(5)
            _doc_run(p_br.add_run(f"高频重合展会品牌 Top {min(len(ov_brands), 12)}："), size=8.5, bold=True, color=_DOC_NAVY)
            _doc_run(p_br.add_run(br_txt), size=8.3, color=_DOC_SLATE)

        top_excl = exclusives[:24]
        _doc_sub_heading(doc, f"2.2 各方独占重点展会阵地对比清单（前 {len(top_excl)} / 共 {len(exclusives)} 场）")
        _doc_table(
            doc,
            ["参展主体", "开展日期", "展会名称", "城市", "举办展馆", "展会能级"],
            [
                [e["owner"], e["begin_date"], e["fair_name"], e["city"], e["pavilion"], e.get("tier", "-")]
                for e in top_excl
            ],
            [2.3, 2.0, 5.3, 1.4, 3.4, 2.6],
        )

        top_led = ledger[:35]
        _doc_heading(
            doc,
            f"三、全量参展历史代表明细台账（前 {len(top_led)} / 共 {len(ledger)} 场）",
            f"精选近期前 {len(top_led)} / 共 {len(ledger)} 场公开参展记录，标注同展交锋与独自参展状态",
        )
        _doc_table(
            doc,
            ["主体", "开展日期", "展会名称", "城市", "举办展馆", "竞争状态"],
            [
                [r["competitor"], r["begin_date"], r["fair_name"], r["city"], r["pavilion"], r.get("overlap_tag", "-")]
                for r in top_led
            ],
            [2.3, 2.0, 5.5, 1.4, 3.6, 2.2],
        )
        p_ln = doc.add_paragraph()
        p_ln.paragraph_format.space_before = Pt(0)
        p_ln.paragraph_format.space_after = Pt(5)
        _doc_run(
            p_ln.add_run(f"注：本表精选展示近期前 {len(top_led)} / 共 {len(ledger)} 场公开参展历史明细（全量合并共 {len(ledger)} 场）。"),
            size=8.2,
            color=_DOC_MUTED,
        )

        cf = m.get("caliber_formal") or {}
        _doc_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _doc_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope")], ["参考依据", cf.get("reference_basis")], ["需要注意的点", cf.get("attention_text")]], [3.2, 13.8])
        _doc_heading(doc, "附录二：指标口径与专业术语注释")
        _doc_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in SCENARIO_GLOSSARY["compare"]], [4.2, 12.8])

    else:  # Standard enterprise mode Word Memo
        subj = payload.get("subject") or {}
        ent = str(subj.get("enterprise") or subj.get("match_raw") or "目标企业")
        forensics = core.get("exhibition_forensics") or {}
        fk = forensics.get("summary_kpis") or {}
        metrics = [x for x in (payload.get("metrics") or []) if isinstance(x, Mapping)]
        part_rows = list(core.get("participation") or [])
        pav_dist = list(core.get("pavilion_dist") or [])
        yt_rows = list(core.get("year_trend") or [])
        rep = list(forensics.get("repeat_stickiness") or [])
        bp = forensics.get("buyer_probe") or {}
        leads = list(bp.get("buyer_leads") or [])
        fair_exh = [x for x in (core.get("fair_exhibitors") or []) if isinstance(x, Mapping)]
        sim_exhs = [x for x in (core.get("similar_exhibitions") or []) if isinstance(x, Mapping)]
        cal = payload.get("caliber") if isinstance(payload.get("caliber"), Mapping) else {}
        _doc_cover(
            doc, tag=meta["cover_tag"], subject=ent,
            subtitle="企业历年公开参展轨迹、常驻展馆分布、复展黏性与同展高活招采买家专报",
            gen_date=gen_date,
            kpis=[
                ("公开参展记录", f"{len(part_rows)} 场"),
                ("展馆集中度CR3", str(fk.get("pavilion_cr3") or "-")),
                ("复展粘性品牌", f"{fk.get('repeat_brands', 0)} 个"),
                ("高活招采买家", f"{fk.get('high_activity_buyers', 0)}/{fk.get('probed_entities', 0)} 家"),
            ],
        )
        _doc_heading(doc, "一、核心量化指标与参展布局可视化", "覆盖历年公开参展频次、常驻展馆集中度、复展粘性与同展招采买家体量")
        _doc_sub_heading(doc, "1.1 核心量化指标一览")
        _doc_table(doc, ["指标", "数值", "口径说明"], [[x.get("label"), x.get("value"), x.get("hint")] for x in metrics[:12]], [4.0, 3.8, 9.2])
        if pav_dist:
            _doc_sub_heading(doc, f"1.2 常驻参展展馆分布统计（Top {min(len(pav_dist), 10)}）")
            total_pav = sum(int(float(r.get("参展次数") or 0)) for r in pav_dist) or 1
            _doc_table(
                doc,
                ["#", "常驻展馆名称", "参展次数", "占已披露展馆次比例（推算）"],
                [
                    [str(i), r.get("展馆"), f"{int(float(r.get('参展次数') or 0))} 次", f"约 {int(float(r.get('参展次数') or 0)) * 100.0 / total_pav:.1f}%"]
                    for i, r in enumerate(pav_dist[:10], start=1)
                ],
                [1.2, 9.2, 2.8, 3.8],
            )
        if yt_rows:
            _doc_sub_heading(doc, f"1.3 历年公开参展频次明细（覆盖 {len(yt_rows)} 个活跃年份）")
            _doc_table(
                doc,
                ["参展年份", "公开参展场次", "参展年份", "公开参展场次"],
                [
                    [
                        yt_rows[i].get("年份"),
                        f"{yt_rows[i].get('参展次数')} 场",
                        yt_rows[i + 1].get("年份") if i + 1 < len(yt_rows) else "-",
                        f"{yt_rows[i + 1].get('参展次数')} 场" if i + 1 < len(yt_rows) else "-",
                    ]
                    for i in range(0, len(yt_rows), 2)
                ],
                [3.5, 5.0, 3.5, 5.0],
            )
        if chart_svgs:
            _doc_sub_heading(doc, f"1.4 参展布局、复展粘性与同展买家可视化图谱（共 {len(chart_svgs)} 图）")
            _embed_charts_inline()

        cn_idx = 2
        cn_nums = ["一", "二", "三", "四", "五", "六", "七", "八"]
        if rep:
            _doc_heading(
                doc,
                f"{cn_nums[cn_idx - 1]}、复展粘性核心展会品牌矩阵（Top {min(len(rep), 15)} / 共 {len(rep)} 个）",
                "按归一化展会品牌统计连续参展届次与常驻展馆，识别企业高复投营销阵地",
            )
            cn_idx += 1
            _doc_table(
                doc,
                ["#", "规范展会品牌", "参展届次", "粘性评级", "覆盖年份", "主要展馆"],
                [[str(i), x.get("brand"), f"{x.get('editions')} 届", x.get("stickiness"), x.get("years"), x.get("main_pavilion")] for i, x in enumerate(rep[:15], start=1)],
                [0.9, 4.7, 1.7, 2.1, 3.2, 4.4],
            )

        if part_rows:
            seen_part: set[Tuple[str, str, str]] = set()
            top_part: List[Mapping[str, Any]] = []
            for r in part_rows:
                pk = (_doc_clean(r.get("展会名称")), _doc_clean(r.get("展会日期")), _doc_clean(r.get("展馆")))
                if pk not in seen_part:
                    seen_part.add(pk)
                    top_part.append(r)
                if len(top_part) >= 30:
                    break
            _doc_heading(
                doc,
                f"{cn_nums[cn_idx - 1]}、历年代表参展履历明细（前 {len(top_part)} / 共 {len(part_rows)} 场）",
                "按展期倒序精选近期重点公开参展记录，完整历年排期详见同目录 Excel 日历台账",
            )
            cn_idx += 1
            _doc_table(
                doc,
                ["序", "展会名称", "展会日期", "举办展馆", "排期状态"],
                [[str(i), r.get("展会名称"), r.get("展会日期"), r.get("展馆"), r.get("排期状态")] for i, r in enumerate(top_part, start=1)],
                [0.9, 6.8, 3.4, 4.1, 1.8],
            )

        if leads or fair_exh:
            _doc_heading(
                doc,
                f"{cn_nums[cn_idx - 1]}、同展高活招采买家核查与同展获客名录",
                f"已核查代表同展主体 {bp.get('probed_entities', len(leads))} 家（高活招采 {bp.get('high_activity_count', 0)} 家），同步梳理同展参展企业 {len(fair_exh)} 家",
            )
            cn_idx += 1
            if leads:
                _doc_sub_heading(doc, f"{cn_idx - 1}.1 同展高活招采买家核查明细（共 {len(leads)} 家）")
                _doc_table(
                    doc,
                    ["企业名称", "活跃分级", "标讯数", "注册资本", "最近标讯线索"],
                    [[x.get("enterprise"), x.get("activity_tier"), f"{int(x.get('bidding_total') or 0):,}", x.get("reg_capital"), f"{x.get('latest_bid_date')} {str(x.get('latest_bid_title') or '')[:22]}"] for x in leads[:12]],
                    [4.8, 2.5, 1.6, 2.5, 5.6],
                )
            if fair_exh:
                probed_names = {_doc_clean(x.get("enterprise")) for x in leads}
                seen_fe: set[str] = set()
                fe_rows: List[List[str]] = []
                for idx_fe, x in enumerate(fair_exh, start=1):
                    enm = _doc_clean(x.get("企业名称") or x.get("enterprise") or x.get("name"))
                    if enm != "-" and enm not in seen_fe:
                        seen_fe.add(enm)
                        tag_s = "已招采核查（高活买家）" if enm in probed_names else "同展参展商线索"
                        fe_rows.append([str(len(fe_rows) + 1), enm, tag_s])
                    if len(fe_rows) >= 20:
                        break
                if fe_rows:
                    _doc_sub_heading(doc, f"{cn_idx - 1}.2 同展参展企业精选名录（前 {len(fe_rows)} / 共 {len(fair_exh)} 家）")
                    _doc_table(doc, ["序", "同展参展企业名称", "线索状态"], fe_rows, [1.2, 11.2, 4.6])

        if sim_exhs:
            seen_sim: set[Tuple[str, str]] = set()
            sim_rows: List[List[str]] = []
            for s in sim_exhs:
                nm = _doc_clean(s.get("fairName") or s.get("展会名称") or s.get("name"))
                b_d = _doc_clean(s.get("_norm_begin_date") or s.get("fairBeginTime"), "")
                e_d = _doc_clean(s.get("_norm_end_date") or s.get("fairEndTime"), "")
                dr = f"{b_d} 至 {e_d}" if b_d and e_d else (b_d or e_d or "-")
                pav = _doc_clean(s.get("fairPavilion") or s.get("展馆"))
                st = _doc_clean(s.get("_temporal_status") or s.get("排期状态"))
                if nm != "-" and (nm, dr) not in seen_sim:
                    seen_sim.add((nm, dr))
                    sim_rows.append([str(len(sim_rows) + 1), nm, dr, pav, st])
                if len(sim_rows) >= 20:
                    break
            if sim_rows:
                _doc_heading(
                    doc,
                    f"{cn_nums[cn_idx - 1]}、同馆与相似行业展会推荐排期（前 {len(sim_rows)} / 共 {len(sim_exhs)} 场）",
                    "基于主力展馆及行业关联推荐引擎筛选，辅助规划年度延伸参展与客户走访行程",
                )
                cn_idx += 1
                _doc_table(doc, ["序", "推荐展会名称", "展期", "举办展馆", "排期状态"], sim_rows, [0.9, 6.8, 3.4, 4.1, 1.8])

        _doc_heading(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _doc_table(
            doc,
            ["口径项", "详细说明"],
            [
                ["数据范围", cal.get("data_scope") or "企业历年公开参展记录、常驻展馆与复展品牌分析、代表展会同展参展商及高活招采买家核查。"],
                ["参考依据", cal.get("reference_basis") or DOMAIN_REF_BASIS],
                ["需要注意的点", cal.get("limit") or "当前公开展会库以境内展会为主，展期变动请以主办方最新官方通知为准。"],
            ],
            [3.2, 13.8],
        )
        _doc_heading(doc, "附录二：指标口径与专业术语注释")
        _doc_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in DOMAIN_GLOSSARY], [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 4. Executive IM Markdown Briefs (`.md`)
# --------------------------------------------------------------------------- #

def render_scenario_brief_markdown(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    metrics = [x for x in (payload.get("metrics") or []) if isinstance(x, Mapping) and x.get("value") not in (None, "", "-")]

    if mode == "fair_leads":
        m = core.get("fair_leads") or {}
        sf = m.get("selected_fair") or {}
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        probed = list(m.get("probed_leads") or [])
        lines: List[str] = [
            f"# 展会获客线索速报 · {sf.get('name', m.get('keyword', '旗舰展会'))}",
            "",
            "## 一、核心决策研判",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag')}】{c.get('title')}**：{highlight_conclusion_markdown(c.get('body'))}")
        lines.extend([
            "", "## 二、口径与边界", "",
            f"- **数据范围**：{cf.get('data_scope', '-')}",
            f"- **参考依据**：{cf.get('reference_basis', '-')}",
            f"- **需要注意的点**：{cf.get('attention_text', '-')}",
            "", "## 三、核心量化指标一览", "",
            "| 指标 | 数值 | 口径说明 |", "| --- | --- | --- |",
        ])
        for mt in metrics:
            lines.append(f"| **{mt['label']}** | `{mt['value']}` | {sanitize_scope_copy(mt.get('hint', '-'))} |")
        lines.extend(["", f"## 四、Top {len(probed)} 重点参展商招采核查与 B2B 评分", ""])
        for i, p in enumerate(probed[:8], start=1):
            lines.append(f"{i}. **{p['enterprise']}**｜评分 `{p['lead_score']}`（{p['lead_tier']}）｜公开标讯 `{p['bidding_total']:,} 条`｜注册资本 `{p['reg_capital']}`")
        lines.extend(["", "## 五、数据问题发现以及处理方式", "", f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}"])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型')}**：{fa.get('发现情况')} → 处理方式：{fa.get('处理方式')}")
        lines.extend(["", "## 六、指标口径与专业术语注释", ""])
        for t, d in SCENARIO_GLOSSARY["fair_leads"]:
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式线索看板、250–300家参展商线索池 Excel 与 Word 专报请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成时间：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    if mode == "active_exhibitors":
        m = core.get("active_exhibitors") or {}
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        probed = list(m.get("probed_leads") or [])
        subj = f"{m.get('region')}（{m.get('fair_filter')}）高活展商"
        lines = [
            f"# 区域高活展商速报 · {subj}",
            "",
            "## 一、核心决策研判",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag')}】{c.get('title')}**：{highlight_conclusion_markdown(c.get('body'))}")
        lines.extend([
            "", "## 二、口径与边界", "",
            f"- **数据范围**：{cf.get('data_scope', '-')}",
            f"- **参考依据**：{cf.get('reference_basis', '-')}",
            f"- **需要注意的点**：{cf.get('attention_text', '-')}",
            "", "## 三、核心量化指标一览", "",
            "| 指标 | 数值 | 口径说明 |", "| --- | --- | --- |",
        ])
        for mt in metrics:
            lines.append(f"| **{mt['label']}** | `{mt['value']}` | {sanitize_scope_copy(mt.get('hint', '-'))} |")
        lines.extend(["", f"## 四、Top {len(probed)} 高频展商招采转化核查", ""])
        for i, p in enumerate(probed[:8], start=1):
            lines.append(f"{i}. **{p['enterprise']}**（{p.get('district', '-')} · {p.get('second_industry', '-')}）｜参展 `{p.get('fair_count', 0)} 场`｜公开标讯 `{p['bidding_total']:,} 条`｜评分 `{p['lead_score']}`（{p['lead_tier']}）")
        lines.extend(["", "## 五、数据问题发现以及处理方式", "", f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}"])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型')}**：{fa.get('发现情况')} → 处理方式：{fa.get('处理方式')}")
        lines.extend(["", "## 六、指标口径与专业术语注释", ""])
        for t, d in SCENARIO_GLOSSARY["active_exhibitors"]:
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式高活展商画像看板、全量线索池 Excel 与 Word 专报请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成时间：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    # compare
    m = core.get("exhibition_compare") or {}
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    comps = list(m.get("competitors") or [])
    overlaps = list(m.get("overlapping_fairs") or [])
    sname = str(m.get("subject_name") or "竞品参展对标")
    lines = [
        f"# 竞品参展对标速报 · {sname}",
        "",
        "## 一、核心竞争研判",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag')}】{c.get('title')}**：{highlight_conclusion_markdown(c.get('body'))}")
    lines.extend([
        "", "## 二、口径与边界", "",
        f"- **数据范围**：{cf.get('data_scope', '-')}",
        f"- **参考依据**：{cf.get('reference_basis', '-')}",
        f"- **需要注意的点**：{cf.get('attention_text', '-')}",
        "", "## 三、核心量化指标与竞品横向对照", "",
        "| 指标 | 数值 | 口径说明 |", "| --- | --- | --- |",
    ])
    for mt in metrics:
        lines.append(f"| **{mt['label']}** | `{mt['value']}` | {sanitize_scope_copy(mt.get('hint', '-'))} |")
    lines.extend([
        "",
        "| 对标企业 | 全量参展 | 24/25/26年 | 国展/区展/境外 | 覆盖城市 | 同展重合 | 公开标讯 |",
        "| --- | ---: | --- | --- | ---: | --- | ---: |",
    ])
    for c in comps:
        lines.append(
            f"| **{c['short_name']}** | `{c['total_fairs']} 场` | `{c['fairs_2024']}/{c['fairs_2025']}/{c['fairs_2026']}` | `{c['domestic_flagship']}/{c['domestic_regional']}/{c['overseas_count']}` | `{c['city_count']} 城` | `{c['overlap_fair_count']} 场（约{c['overlap_ratio_pct']:.1f}%）` | `{c['bidding_total']:,} 条` |"
        )
    lines.extend(["", f"## 四、同届重合正面交锋展会（共 {len(overlaps)} 场，摘录近10场）", ""])
    for o in overlaps[:10]:
        lines.append(f"- `{o['begin_date']}` **{o['fair_name']}**（{o['city']} · {o['pavilion']}）｜{o['participants_display']}")
    lines.extend(["", "## 五、数据问题发现以及处理方式", "", f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}"])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型')}**：{fa.get('发现情况')} → 处理方式：{fa.get('处理方式')}")
    lines.extend(["", "## 六、指标口径与专业术语注释", ""])
    for t, d in SCENARIO_GLOSSARY["compare"]:
        lines.append(f"- **{t}**：{d}")
    lines.extend(["", "---", f"注：完整交互式横向对标看板、全量对标台账 Excel 与 Word 专报请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成时间：{gen_date}）。"])
    return "\n".join(lines).rstrip() + "\n"

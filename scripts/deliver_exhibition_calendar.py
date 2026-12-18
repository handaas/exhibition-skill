#!/usr/bin/env python3
"""Offline interactive Exhibition Marketing Calendar, L3 Forensics & Conditional L4 Buyer Explorer HTML."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from exhibition_calendar_model import build_exhibition_calendar_model
from exhibition_forensics import build_exhibition_forensics
from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_exhibition_calendar_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline HTML Exhibition Schedule, L3 Forensics & Opt-In L4 Buyer Board."""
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
    hygiene_text = str(hygiene.get("summary_text") or "")

    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    events = [
        e for e in (model.get("events") or [])
        if ext_on or e.get("source") != "相似展会推荐"
    ]
    pav_dist = list(model.get("pavilion_dist") or [])
    yt = list(model.get("year_trend") or [])
    fkpis = forensics.get("summary_kpis") or {}

    charts: List[str] = []
    if pav_dist:
        charts.append(
            _chart_block(
                "重点参展展馆分布 TOP 8（次）",
                "bar",
                {"type": "bar", "orient": "h", "names": [str(r.get("展馆"))[:18] for r in pav_dist[:8]][::-1], "values": [float(r.get("参展次数") or 0) for r in pav_dist[:8]][::-1]},
            )
        )
    if yt:
        charts.append(
            _chart_block(
                "历年参展频次趋势（次）",
                "line",
                {"type": "line", "area": True, "x": [str(r.get("年份")) for r in yt], "series": [{"name": "参展次数", "data": [float(r.get("参展次数") or 0) for r in yt]}]},
            )
        )
    rep_chart_rows = [x for x in (forensics.get("repeat_stickiness") or []) if isinstance(x, Mapping) and float(x.get("editions") or 0) > 0][:8]
    if len(rep_chart_rows) >= 2:
        charts.append(
            _chart_block(
                "复展粘性核心展会品牌 TOP 8（届）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(r.get("brand") or "-")[:18] for r in rep_chart_rows][::-1],
                    "values": [float(r.get("editions") or 0) for r in rep_chart_rows][::-1],
                },
            )
        )
    bp_chart = forensics.get("buyer_probe") or {}
    buyer_chart_rows = [
        x for x in (bp_chart.get("buyer_leads") or [])
        if isinstance(x, Mapping) and float(x.get("bidding_total") or 0) > 0
    ][:8]
    if len(buyer_chart_rows) >= 2:
        charts.append(
            _chart_block(
                "同展高活招采买家公开标讯规模 TOP 8（条）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(r.get("enterprise") or "-")[:16] for r in buyer_chart_rows][::-1],
                    "values": [float(r.get("bidding_total") or 0) for r in buyer_chart_rows][::-1],
                },
            )
        )
    else:
        reg_top = list(((forensics.get("focus_cr3") or {}).get("region") or {}).get("top3") or [])
        if len(reg_top) >= 2:
            charts.append(
                _chart_block(
                    "重点参展区域集聚分布（场）",
                    "bar",
                    {
                        "type": "bar",
                        "orient": "h",
                        "names": [str(r.get("name") or "-") for r in reg_top][::-1],
                        "values": [float(r.get("count") or 0) for r in reg_top][::-1],
                    },
                )
            )
    if not charts:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        charts.append(
            _chart_block(
                "展会线索证据覆盖度（待线下展期核验）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(charts)}</div>'

    # KPI bar (strict opt-in: L4 KPI only when deep_on=True)
    kpi_cards = [
        ("展馆集中度 CR3", fkpis.get("pavilion_cr3", "-"), "高频布展阵地聚焦度"),
        ("区域集中度 CR3", fkpis.get("region_cr3", "-"), "线下营销地域覆盖"),
        ("复展粘性品牌", f"{fkpis.get('repeat_brands', 0)} 个", "同品牌 >=2 届持续跟展"),
        ("90天/180天待开展", f"{fkpis.get('upcoming_90d', 0)} / {fkpis.get('upcoming_180d', 0)} 场", "紧急筹备 / 规划排期"),
    ]
    if deep_on:
        kpi_cards.append(
            ("同展高活招采买家", f"{fkpis.get('high_activity_buyers', 0)} / {fkpis.get('probed_entities', 0)} 家", "工商与招投标交叉核验")
        )
    kpi_html = (
        '<section class="kpi-grid">'
        + "".join(
            f'<div class="kpi-card"><div class="kpi-label">{_esc(lbl)}</div>'
            f'<div class="kpi-val">{_esc(val)}</div><div class="kpi-hint">{_esc(hnt)}</div></div>'
            for lbl, val, hnt in kpi_cards
        )
        + "</section>"
    )

    # L3 Repeat Stickiness + Upcoming 90/180d Action Queue
    rep_list = list(forensics.get("repeat_stickiness") or [])
    up_queue = list(forensics.get("upcoming_queue") or [])
    l3_parts: List[str] = []
    if up_queue:
        q_trs = "".join(
            f'<tr><td><span class="badge warn">{_esc(q.get("bucket"))}</span></td>'
            f'<td><strong>{_esc(q.get("name"))}</strong></td>'
            f'<td><code>{_esc(q.get("start_date"))}</code></td>'
            f'<td>{_esc(q.get("days_display"))}</td>'
            f'<td>{_esc(q.get("pavilion"))}</td>'
            f'<td>{_esc(q.get("action"))}</td></tr>'
            for q in up_queue[:15]
        )
        l3_parts.append(
            '<section class="card">'
            f'<div class="panel-title">未来 90 天 / 180 天参展行动队列（共 {len(up_queue)} 场）</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>梯队</th><th>展会名称</th><th>开始日期</th><th>倒计时</th><th>展馆/主办</th><th>建议动作</th></tr></thead>'
            f'<tbody>{q_trs}</tbody></table></div></section>'
        )
    if rep_list:
        r_trs = "".join(
            f'<tr><td><strong>{_esc(x.get("brand"))}</strong></td>'
            f'<td>{_esc(x.get("editions"))}</td>'
            f'<td><span class="badge">{_esc(x.get("stickiness"))}</span></td>'
            f'<td>{_esc(x.get("years"))}</td>'
            f'<td>{_esc(x.get("main_pavilion"))}</td></tr>'
            for x in rep_list[:15]
        )
        l3_parts.append(
            '<section class="card">'
            f'<div class="panel-title">复展粘性展会品牌矩阵（识别 {len(rep_list)} 个展会品牌）</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>归一化品牌</th><th>参展届次</th><th>粘性评级</th><th>覆盖年份</th><th>主要展馆</th></tr></thead>'
            f'<tbody>{r_trs}</tbody></table></div></section>'
        )
    fair_exh = [
        x for x in (core.get("fair_exhibitors") or model.get("exhibitors") or [])
        if isinstance(x, Mapping)
    ]
    if fair_exh:
        sel_fair = str(((payload.get("subject") or {}).get("selected_fair") or {}).get("name") or model.get("subject_name") or "").strip()
        exh_trs = "".join(
            f'<tr><td><strong>{_esc(x.get("企业名称") or x.get("enterprise") or x.get("name") or "-")}</strong></td>'
            f'<td><code>{_esc(x.get("企业ID") or x.get("nameId") or x.get("id") or "-")}</code></td></tr>'
            for x in fair_exh[:50]
        )
        title_suffix = f"（{_esc(sel_fair)} · 共 {len(fair_exh)} 家）" if sel_fair else f"（共 {len(fair_exh)} 家）"
        l3_parts.append(
            '<section class="card">'
            f'<div class="panel-title">参展企业与获客名录{title_suffix}</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>参展企业名称</th><th>主体标识</th></tr></thead>'
            f'<tbody>{exh_trs}</tbody></table></div></section>'
        )
    l3_html = "".join(l3_parts)

    # L4 Cross-MCP High-Activity Buyers panel — STRICTLY omitted when deep_on=False
    l4_html = ""
    if deep_on:
        bp = forensics.get("buyer_probe") or {}
        leads = list(bp.get("buyer_leads") or [])
        probed_n = int(bp.get("probed_entities") or 0)
        if leads:
            l4_trs = "".join(
                f'<tr><td><strong>{_esc(x.get("enterprise"))}</strong></td>'
                f'<td><span class="badge">{_esc(x.get("source_role"))}</span></td>'
                f'<td><span class="badge {"warn" if x.get("high_activity") else ""}">{_esc(x.get("activity_tier"))}</span></td>'
                f'<td>{_esc(x.get("bidding_total"))}</td>'
                f'<td>{_esc(x.get("industry"))}</td>'
                f'<td>{_esc(x.get("reg_capital"))}</td>'
                f'<td>{_esc(x.get("latest_bid_date"))} ｜ {_esc(x.get("latest_bid_title"))}</td></tr>'
                for x in leads
            )
            l4_body = (
                '<div style="overflow-x:auto;"><table><thead><tr><th>主体名称</th><th>角色</th><th>招采活跃度</th><th>招投标数</th><th>所属行业</th><th>注册资本</th><th>最近标讯</th></tr></thead>'
                f'<tbody>{l4_trs}</tbody></table></div>'
            )
        else:
            msg = f"已穿透 {probed_n} 家核心主体，暂未检出公开招投标活跃记录。" if probed_n else "当前模式未命中可穿透的独立参展企业主体。"
            l4_body = f'<p style="margin:0;color:var(--muted);font-size:12.5px;">{_esc(msg)}</p>'
        l4_html = (
            '<section class="card">'
            f'<div class="panel-title">同展高活招采买家关联核查（已核查 {probed_n} 家，高活 {int(bp.get("high_activity_count") or 0)} 家）</div>'
            f'{l4_body}</section>'
        )

    hygiene_bar = (
        f'<div class="hygiene-bar"><strong>首步数据核查：</strong>{_esc(hygiene_text)}</div>'
        if hygiene_text else ""
    )

    srcs = sorted({str(e.get("source") or "") for e in events if e.get("source")})
    init_rows = "".join(
        f'<tr><td><span class="badge">{_esc(e.get("source"))}</span></td>'
        f'<td><strong>{_esc(e.get("name"))}</strong></td>'
        f'<td><code>{_esc(e.get("date"))}</code></td>'
        f'<td>{_esc(e.get("days_display"))}</td>'
        f'<td>{_esc(e.get("pavilion"))}</td>'
        f'<td>{_esc(e.get("status"))}</td></tr>'
        for e in events
    ) or '<tr><td colspan="6" style="color:#64748b;">当前未返回展会排期记录。</td></tr>'

    ex_json = json.dumps({"subject": model.get("subject_name"), "events": events}, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 线下营销参展日历</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;--ok-bg:#ecfdf5;--ok-fg:#065f46;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;--ok-bg:#0d2f24;--ok-fg:#6ee7b7;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}} .topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.hygiene-bar{{background:var(--ok-bg);color:var(--ok-fg);border-left:4px solid #10b981;padding:9px 14px;border-radius:8px;font-size:12.5px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;}}
.kpi-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.kpi-label{{font-size:11.5px;color:var(--muted);}} .kpi-val{{font-size:20px;font-weight:700;color:var(--navy);margin:4px 0;}}
body.theme-dark .kpi-val{{color:var(--accent);}} .kpi-hint{{font-size:11px;color:var(--muted);}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(400px,1fr));gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:290px;}}
.filter-bar{{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin-bottom:10px;}}
.fgroup{{display:flex;flex-direction:column;gap:4px;min-width:150px;}} .fgroup label{{font-size:11.5px;color:var(--muted);}}
select,input{{padding:6px 9px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
.badge.warn{{background:var(--amber-bg);color:var(--amber-fg);}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 线下营销参展日历与深度分析看板</h1>
    <div class="sub">基准日期：{model.get('as_of')} ｜ 纳管排期：{len(events)} 场</div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出参展日历 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  <div class="notice"><strong>日期与倒计时口径：</strong>{_esc(model.get('calendar_note'))}</div>
  {hygiene_bar}
  {kpi_html}
  {charts_html}
  {l3_html}
  {l4_html}
  <section class="card">
    <div class="panel-title">展会排期日历表（<span id="evCnt">{len(events)}</span> 场）</div>
    <div class="filter-bar">
      <div class="fgroup"><label>来源</label><select id="fSrc"><option value="">全部来源</option>{"".join(f"<option value='{_esc(s)}'>{_esc(s)}</option>" for s in srcs)}</select></div>
      <div class="fgroup" style="flex:1;"><label>关键词搜索（展会名 / 展馆 / 主办 / 行业）</label><input id="fKw" type="text" placeholder="搜索广交会、上海新国际、制造..."></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>来源</th><th>展会名称</th><th>日期/排期</th><th>倒计时参考</th><th>展馆/主办</th><th>状态/专题</th></tr></thead>
        <tbody id="evBody">{init_rows}</tbody>
      </table>
    </div>
  </section>
</main>
<script>
const EX_DATA = {ex_json};
(function(){{
  const fSrc=document.getElementById('fSrc'), fKw=document.getElementById('fKw'), tbody=document.getElementById('evBody');
  function esc(s){{return String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));}}
  function render(){{
    const src=fSrc.value, kw=fKw.value.trim().toLowerCase();
    const rows=EX_DATA.events.filter(e=>{{
      if(src && e.source!==src) return false;
      if(kw && !(e.name+' '+e.pavilion+' '+e.status+' '+e.highlight).toLowerCase().includes(kw)) return false;
      return true;
    }});
    document.getElementById('evCnt').textContent=rows.length;
    tbody.innerHTML=rows.length ? rows.map(e=>'<tr><td><span class="badge">'+esc(e.source)+'</span></td><td><strong>'+esc(e.name)+'</strong></td><td><code>'+esc(e.date)+'</code></td><td>'+esc(e.days_display)+'</td><td>'+esc(e.pavilion)+'</td><td>'+esc(e.status)+'</td></tr>').join('') : '<tr><td colspan="6" style="color:#64748b;">当前筛选条件下无展会排期。</td></tr>';
  }}
  fSrc.addEventListener('input',render); fKw.addEventListener('input',render);
  document.getElementById('btnTheme').onclick=()=>document.body.classList.toggle('theme-dark');
  document.getElementById('btnCsv').onclick=()=>{{
    const head=['来源','展会名称','展期','倒计时','展馆/主办','状态'];
    const lines=[head.join(',')].concat(EX_DATA.events.map(e=>[e.source,e.name,e.date,e.days_display,e.pavilion,e.status].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
    const blob=new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
    const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=(EX_DATA.subject||'展会')+'_参展日历.csv'; a.click();
  }};
}})();
</script>
<script>{vendor_js}</script>
<script>
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function') return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var el=frame.querySelector('.chart-canvas'); if(!el) return;
    try{{var spec=JSON.parse(el.getAttribute('data-spec')||'{{}}');var opt=handaasChartOption(spec);if(!opt)return;var ch=echarts.init(el,null,{{renderer:'svg'}});ch.setOption(opt);frame.setAttribute('data-chart-state','ready');var st=frame.querySelector('.chart-status');if(st)st.textContent='';}}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)

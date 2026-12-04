---
name: exhibition-report
description: Use for generating a professional exhibition big-data report (展会大数据报告) from the HandaaS exhibition MCP — covering 展会参与、展馆查询、展会查询、展商查询、指定展会参展企业. Trigger when users ask for “展会大数据报告”, “展会分析报告”, “查一家公司的参展记录”, “展会参与”, “展馆查询”, “展会查询”, “展商查询”, “某届展会有哪些参展企业”, or “企业参展画像”. Infer the canonical enterprise name (auto-fuzzy-completing a keyword), pick the right MCP tools, and produce HTML + Markdown + JSON reports automatically. Also supports fair-only search and a search-derived fair ID to exhibitors workflow. MCP 服务名称触发词：展会行业情报。
---

# 展会大数据报告

## 用户契约

把“展会大数据报告”作为面向用户的调用短语。`exhibition-report` 仅为内部包名。

当本 skill 处于激活状态：

1. 不要向用户索要 product_id、MCP 工具名、API 字段、内部参数或凭证信息；只接受企业名称、统一社会信用代码、注册号或企业 ID，或市场检索条件（区域 / 行业 / 关键词）。
2. 接受自然目标，例如“查一下某某公司的参展记录”“分析这家企业的展会布局”“给我一份某某地区的展会市场报告”“看看某个行业有哪些展商”。
3. 当用户只给企业关键词时，自动调用关键词模糊查询补全企业全称，再查展会参与。
4. 优先使用 MCP 连接（`EXHIBITION_MCP_URL` Remote MCP 或本地 `handaas-mcp-server/exhibition-mcp-server`）；不要让用户处理签名或凭证。
5. 同时产出 HTML（可分享交付）、Markdown（知识库 / wiki）、JSON（系统集成）三类产物。
6. 报告正文必须是专业研究报告风格：只见展会事实与结构化数据，绝不出现工具名、入参、product_id、内部字段或空表。
7. 绝不打印 `secret_id`、`secret_key`、签名、token 或原始签名请求。
8. 默认 dry-run；真实付费 / 凭证调用需用户明确要求且 MCP 连接配置完整。
9. 数据为空时明确说明数据范围 / 口径，不渲染空表、不臆造事实；**按需关闭的可选模块（如 `--no-deep-probe`、`--basic-only`）必须在 Excel 与交互日历 HTML 中彻底隐藏，禁止展示“未启用”空壳**。

## 分析前需求澄清（表单点选，内置猜想）

若用户仅给出企业名、行业词或宽泛展会意向，**在发起计费 MCP 调用前先执行一轮轻量点选表单澄清**（优先调用 `ask_question` 交互表单，每题首项预填基于上下文推导的 `(推荐)` 猜想；若用户已明确全部参数或指示按默认全量执行，则直接采纳 `(推荐)` 跳过）：

1. **展会分析模式（单选）**：`企业历年参展画像 + 复展粘性与未来 90/180 天行动排期 (推荐)` / `按区域与行业筛选展馆与热门展会` / `锁定单届展会全量展商名录（两跳模式）`
2. **可选扩展与穿透模块（多选，未选即在交付物彻底隐藏）**：
   - `L4 跨工商/招投标 MCP 穿透高活买家与招采展商 (推荐)` → 未选传 `--no-deep-probe`
   - `相似行业展会候补推荐拓展 (推荐)` → 未选传 `--basic-only`
3. **跨 MCP 高活买家穿透深度（单选）**：`核心目标及重点展商 Top 10 (推荐)` / `Top 20 深度穿透` → 对应 `--probe-top N`

- **采样分页预算（单选，按需控制计费与统计置信度）**：`快速 1 页（默认初筛，--max-pages 1）` / `标准 5 页（推荐，兼顾复购/分布规律与成本，--max-pages 5）` / `深度 20 页（全量深挖，--max-pages 20）`。若单页截断样本 `< 30` 条，结论引擎自动将明细级发现标注为「样本观察」并在摘要提示扩页建议。

## MCP 回数第一步：数据质检与清洗加工（强制）

任何展会/展馆/展商 MCP 原始返回进入聚合、L3 复展分析或交付物渲染前，**第一步必须调用 `exhibition_hygiene.py` 执行清洗加工**：按归一化键（全角/半角括号、空白、大小写）对展会与展商去重、统一解析开始/结束日期与 Unix 时间戳、拦截日期倒挂与越界异常、自动标定 `即将开展 / 开展中 / 已结束` 窗口，并将结构化质检审计写入 `data_source.data_hygiene`。


- MCP 返回的嵌套 JSON 字符串（如金额 `{"coinType":"人民币","value":430000000.0}`、地址 `{"city":"杭州市",...}`）必须解析为可读文本（如"4.30 亿 人民币"、"浙江省杭州市"），绝不在报告正文、表格或指标中输出原始 JSON 字符串。
- 报告所有章节标题、指标卡标签必须用中文；`core_analysis.sections` 的 `title` 字段必须中文，不可显示英文 key（如 `holders`、`investments`）。
- 指标值必须可读化：金额格式为"X 亿/万 + 币种"，地址拼接省市区，比率显示百分号。详见 `references/report-output.md` 的「数据格式约束」。

## 付费调用纪律（先规划后查询）

每次真实调用均按接口/页计费，必须先规划再查询，不得默认全量拉取：

1. 每一次业务/工具调用、每一页都可能收费。想算 total / 页数不是无限制取全量的授权。
2. 调用前先推导：需要哪些结论、需要哪些数据维度、工具与参数计划、必要页数与最大调用预算。total 未知时，第一个必要的明细页同时完成 total 发现并直接作为报告数据，绝不为此多付一次（首屏响应必须复用，不重复拉取）。
3. 明细接口仅取结论、图表、代表性记录或用户明确的全量/计数需求所需的行数。只有用户明确要全面报告时才跑全面管线，绝不因为工具存在就全部调用。
4. 在 schema 允许范围内用合理的大 pageSize（≤50），取得所需证据 / 样本即停，且不超出显式预算。更多调用必须有“缺失结论”的正当理由，不能只为填满章节。不得用样本分布冒充全量结论。
5. 复用当前任务 / 报告内的相同请求（含首屏规划数据）；不要为渲染重跑 compose/MCP，用已保存 JSON 本地重渲染。不自动重试、不重复拉取同一明细。任何补充查询必须先列缺口并复用已返回记录。
6. `total_pages` / `remaining_pages` 是按请求 pageSize 的估算；短而非空页面仍有剩余记录时在预算内继续。只有稳定有效的 total 等于实际扫描条数才算完整采集；错误、提前空页、重复页、total 变化/缺失、数量溢出均视为不完整。显式预算 / 样本停止即部分采集，绝不宣称全量。
7. 预算不足以支撑用户要求的关键结论时：先说明证据缺口与预计需要追加的调用数，再请求扩大授权（提高 `--max-pages`）；不静默降级结论，也不擅自扩大计费范围。

分页收集默认一次明细调用预算 `--max-pages 1`（每明细接口）；明细接口的 total、实际取数、完整性披露写入报告 `data_source.pagination`，报告级去重统计写入 `data_source.call_usage`。

本 skill 的分页口径：
- 可分页并受预算控制：`exhibition_bigdata_exhibition_participation`、`exhibition_bigdata_exhibitor_search`、`exhibition_bigdata_exhibition_exhibitors`（均支持 pageIndex+pageSize，pageSize≤50）；`exhibition_bigdata_exhibition_search` 参考表仅列 pageIndex，但线上调用证据显示同样接受 pageSize，故按 pageSize 分页。
- 展馆查询 `exhibition_bigdata_exhibition_venue_search` 的上游服务同样支持 `pageIndex` 与 `pageSize`（默认 10、最多 50）；按 `total` 估页，在 `--max-pages` 预算内采集并披露数量，不能因旧参考表漏列参数而绕过分页与预算。
- 身份解析绝不翻页：`exhibition_bigdata_fuzzy_search` 仅用于企业全称补全，固定单页。
- 两跳模式第一跳（展会检索取 fairId 候选）固定 1 页预算：`--fair-result-index` 只从第一页候选选择，不因选择扩大付费调用；仅第二跳（参展企业明细）受 `--max-pages` 控制。

## MCP 服务入口

- MCP 服务当前名称：展会行业情报（连接仍使用原服务目录标识）。

- 上游 MCP 项目：`handaas-mcp-server/exhibition-mcp-server`（位于 `HANDAAS_MCP_SERVER_ROOT` 或本仓库同级目录）。
- Remote MCP：设置环境变量 `EXHIBITION_MCP_URL`（streamable-http），可选 `EXHIBITION_MCP_TOKEN`。
- 本地 MCP：设置 `HANDAAS_MCP_SERVER_ROOT` 指向 `handaas-mcp-server` 仓库根目录；该 server 自己的 `.env` 提供 `INTEGRATOR_ID` / `SECRET_ID` / `SECRET_KEY`。
- 首次真实查询前，运行 `scripts/mcp_client.py ping` 与 `scripts/mcp_client.py list-tools` 验证连通。

## 按需加载 references

- 不清楚该 MCP 有哪些工具、参数、返回字段、何时调用：`references/mcp-tools-reference.md`。
- 报告结构、章节、质量底线、渲染工作流：`references/report-output.md`。

## 意图路由

| 用户意图 | 内部工作流 |
| --- | --- |
| 查一家公司的展会参与报告 | 企业参展模式；`compose_report.py --enterprise ...` |
| 查某地区展馆 / 办展资源 | 市场检索模式；`compose_report.py --venue-region ...` |
| 查某区域 / 行业的展会列表 | 市场检索模式；`compose_report.py --search ...` |
| 只查展会、不连带查展商 | 展会单项检索；`compose_report.py --search ... --search-target exhibition` |
| 查指定届次的参展企业 | 两跳模式；`compose_report.py --fair-exhibitors ... --fair-result-index N` |
| 查某区域 / 行业的展商 | 市场检索模式；`compose_report.py --fair-region ... / --fair-industries ...` |
| 组合检索（既看企业参展又看市场） | `compose_report.py --enterprise ... --venue-region ...` |
| 只给企业关键词（不是全称） | 先 `exhibition_bigdata_fuzzy_search` 补全全称，再查展会参与 |
| 只要 JSON / 只要 HTML / 只要 Markdown | 用 `--output`（JSON）或 `--report-output`（HTML+MD），或 `render_report.py` 重渲染 |
| 连接 / 工具不存在 / 传参错误 | `mcp_client.py ping` / `list-tools` 排查；报脱敏后的缺失项 |

## Golden path for 展会大数据报告

1. **确定模式**：若用户提供企业主体走“企业参展模式”；若提供区域 / 行业 / 关键词走“市场检索模式”；两者也可组合。
2. **解析企业全称**（企业参展模式）：若输入含“公司/集团/有限/院/厂/中心/事务所/合作社/合伙”等后缀视为全称；否则调 `exhibition_bigdata_fuzzy_search` 取首个命中。
3. **调用展会工具**：`exhibition_bigdata_exhibition_participation`（企业参展）、`exhibition_bigdata_exhibition_venue_search`（展馆）、`exhibition_bigdata_exhibition_search`（展会）、`exhibition_bigdata_exhibitor_search`（市场展商）；查询指定届次参展企业时，必须先从展会查询实际结果取得 `_id`，再调用 `exhibition_bigdata_exhibition_exhibitors`，不得手写 ID。分页：默认 1 页预算，按 total 驱动、在 `--max-pages` 预算内翻页，超出预算披露未纳入条数而非宣称全量；`exhibition_bigdata_exhibition_venue_search` 无 pageSize 且无文档化固定页大小，保持单页调用并注明当前页口径。
4. **组装统一报告**：核心分析含展会参与（表）、展馆查询（表）、展会查询（表）、展商查询（表）（按检索命中的维度呈现，空维度自动跳过）。
5. **渲染三件套**：`compose_report.py --enterprise ... --output ... --report-output ...` 直接产出 JSON + HTML + Markdown；或 `render_report.py --input ... --output ...` 重渲染。
6. **返回路径**：返回 JSON、HTML、Markdown 文件路径，以及企业全称映射与数据口径（含模式标注）。

## 内容整理与交付审校

1. **日期按原值**：`fairBeginTime`/`fairEndTime` 只做“开始 至 结束”拼接；只有开始日期时保留单日期，不补结束日，不推断展期天数。
2. **开放标记不是状态**：`isOpen=1` 是上游开放标记，未说明“开放中/已结束”。报告写“1（上游开放标记，未说明含义）”，不据此判断当前是否可参展。
3. **记录数不是展会品牌数**：同一展会的不同届次会作为多条记录返回。可按名称去除年份/届次做文本归组，但只作核对线索，不合并记录、不认定同一主办方。
4. **趋势要可比**：先按年份排序；年度不连续、相邻年度样本不足 2 条、或最新年度未满全年时，不做同比。峰值并列时列出全部年份，不静默取第一条。
5. **检索相关性**：关键词命中只为“名称命中/简介命中/待核”，标题未命中的记录保留并提示核对正文；命中数不是展会数或届次数。
6. **亮点是原文摘录**：上游简介可能含 HTML 与截断；去除标签、保留原文与省略号，不改写成“展会亮点总结”，也不把简介当已核实事实。
7. **内容整理（正常生成 + 离线修订）**：正常 `build_payload`（含展会检索、指定展会参展企业分支）与 `--dry-run` 样例生成在写 JSON/HTML/MD 前自动调用 `apply_content_review(report)`；同一函数也可基于已有 JSON 清洗标记/HTML、重算可比趋势与并列峰值、标注相关性，不调用 MCP、不改展会日期与名称。离线修订件写 `output/content-quality-review/<case>/`。

```bash
python - <<'PY'
import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, "scripts")
import compose_report as cr
src = Path("examples/01-enterprise-participation/report.json")
raw = src.read_bytes()
report = cr.apply_content_review(json.loads(raw), source_sha256=hashlib.sha256(raw).hexdigest())
out = Path("output/content-quality-review/01-enterprise-participation")
out.mkdir(parents=True, exist_ok=True)
(out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
PY
```

### 草稿 → AI 审校 → 最终交付

1. **采集一次，只出草稿**：本 Skill 的采集脚本（`compose_report.py` 或 `compose_fusion_report.py`，以脚本速查为准）在正常生成和 `--dry-run` 时都于写盘前标记 `data_source.semantic_review.status=pending`，产出 `output/draft.json` 与 `output/draft.html`/`draft.md`。后两者只是预览，不能交付；`apply_content_review`、`organize_report` 等确定性整理不等于实际 AI 审校。
2. **实际阅读再判断**：当前 AI 智能体打开 draft，逐项阅读 `subject`、`core_analysis`、`metrics`、`caliber`、`analysis_request`、`data_source`，按含义做标准化归类、3–5 句三层摘要和有证据的洞察；只引用本报告实际存在的 JSON Pointer，数字逐字取自所引 values，保留否定、最高/至少/至多、试用期/转正后、仅限/部分、疑似/待定/已失效等限定；无数据不生成事实或业务判断。
3. **准备审校请求**：`python scripts/review_report.py --input output/draft.json --request output/review-request.json`。该命令只读草稿，不调用 MCP、外部模型 API，也不新增查询。
4. **写回实际判断**：按请求的 `response_fields` 将逐句摘要、标准化和含 evidence 的洞察写入 `output/ai-review.json`；`source_sha256` 必须与请求一致。字段与 JSON Pointer 规则见 `references/report-output.md`。
5. **应用并核对成品**：`python scripts/review_report.py --input output/draft.json --review output/ai-review.json --output output/final/report.json --report-output output/final/report.html`；核对最终 JSON、HTML、Markdown（目录、图表、空章节）后才交付。不得停在审校请求文件，也不得另存手工润色件冒充最终报告。
6. **展示纪律**：空板块连标题和目录一起隐藏；真实 `0`/`False` 原样保留；失败或未查询只在口径限制中简述，不补 0、不推断“无风险”或“无数据”。空维度只影响展示，不从 `quality_report` 分母抹去未覆盖维度；AI 标准化/摘要是解释视图，不新增数据来源或源数据覆盖率。

- **渲染前置检查**：执行会产出含图表 HTML / PDF 的报告命令前，先验证 `node --version` 与本 skill 自带 `assets/vendor/echarts.min.js` 存在；内嵌静态 SVG 的生成需要 Node.js（推荐当前 LTS，无需 npm 包），缺失时报告生成明确报错。查看已生成的 HTML 与 Markdown 输出不需要 Node。

## 脚本速查
以下采集示例只生成待审校草稿（`data_source.semantic_review.status=pending`）；最终报告须按上方门禁用 `review_report.py` 生成。

```bash
# 校验连接配置（脱敏）
python scripts/validate_config.py --allow-placeholders

# 连通性自测
python scripts/mcp_client.py ping
python scripts/mcp_client.py list-tools

# 干跑（不调真实 API，用样例数据组装报告骨架）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output output/exhibition.json \
  --report-output output/exhibition.html

# 企业参展模式（真实查询）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --output output/exhibition.json \
  --report-output output/exhibition.html

# 市场检索模式：按展馆区域 / 行业 / 关键词
python scripts/compose_report.py \
  --venue-region "上海" \
  --fair-industries "电子信息" \
  --search "半导体" \
  --output output/exhibition_market.json \
  --report-output output/exhibition_market.html

# 展会单项检索：不连带调用展商端点
python scripts/compose_report.py \
  --search "中国国际线缆及线材展览会" \
  --search-target exhibition \
  --page-size 10 \
  --max-pages 1 \
  --output output/fair_search.json \
  --report-output output/fair_search.html

# 指定展会参展企业：先搜索（第一跳固定第 1 页预算）再选择第 1 条真实结果并以其 _id 查询
# --fair-result-index 候选仅来自第一页，不为此扩大付费调用；第二跳参展企业受 --max-pages 控制
python scripts/compose_report.py \
  --fair-exhibitors "中国国际线缆及线材展览会" \
  --fair-result-index 1 \
  --page-size 10 \
  --max-pages 1 \
  --output output/fair_exhibitors.json \
  --report-output output/fair_exhibitors.html

# 手动调单个工具
python scripts/mcp_client.py call-tool \
  --tool exhibition_bigdata_exhibition_participation \
  --arguments-json '{"matchKeyword": "示例科技有限公司", "keywordType": "name", "pageIndex": 1, "pageSize": 10}'

# 重渲染已有 JSON
python scripts/render_report.py --input output/exhibition.json --output output/exhibition.html
python scripts/render_report.py --input output/exhibition.json --output output/exhibition.md
```

## 输出字段

- `subject`：企业全称、匹配关键词、主体类型、是否自动补全、是否市场检索模式。
- `abstract` / `summary`：封面摘要与详细摘要。
- `metrics`：展会参与（上游总量）、展馆/展会/展商命中条数；企业模式的展馆数、CR3、活跃年份数、最新年份、峰值仅标“展示样本”，不冒充全量。
- `caliber`：匹配对象、匹配方式（含模式标注）、数据范围、产品、局限。
- `core_analysis`：展会参与（表）、展馆查询（表）、展会查询（表）、展商查询（表）。
- `representative_records`：代表性展会 / 展商记录。
- `insights`：结构化事实摘要（上游收录数、当前页分布、开放标记及其核验边界）；不由记录数推断营销投入、品牌建设、行业活跃度或当前开展状态。
- `data_source`：MCP server、数据产品、生成时间、是否 dry-run、模式（enterprise / market_search）；真实调用时还含 `pagination`（每个分页接口的 total、实际请求页数、未纳入条数与完整性披露）与 `call_usage`（报告内请求执行 / 复用计数）。

<!-- DOMAIN_DELIVERABLES_SKILL_DOC -->
### 领域原生高价值交付物（Deliverables）

当传入 `--output` 或 `--report-output` 时，采集草稿与 `review_report.py` 终稿会在同目录自动生成下列领域原生交付物（写入 `payload["deliverables"]`）：

- `线下营销参展日历与获客名单_<主体>.xlsx`（``xlsx``）：多 Sheet 参展日历（展会日程与倒计时日历+90/180天队列 / 常驻展馆与复展取证 / 相似行业展会推荐[按需] / 参展企业与获客名单 / 跨MCP高活买家穿透[按需]）
- `线下参展排期与倒计时日历_<主体>.html`（``calendar_html``）：纯离线交互参展排期与深度分析看板（质检条 + CR3/复展粘性/90-180天行动队列 + 按需 L4 高活买家穿透 + 静态 `<svg>` 保底），零外部 CDN

- **控制参数**：`--no-deliverables` 可跳过上述扩展交付物生成；`--basic-only` 关闭相似展会推荐并隐藏对应 Sheet；`--no-deep-probe` 关闭 L4 跨工商/招投标 MCP 买家穿透并彻底隐藏对应 Sheet/板块；`--probe-top N`（默认 10）控制穿透主体数量。
- **反幻觉边界**：严格区分企业历史参展模式与行业展会检索模式；展会排期与展馆以主办方最新官方通知复核为准。

若 API 调用失败，明确报出缺失的配置 / 缺失的工具 / MCP 错误 / 参数校验错误 / 上游网络错误，给出 dry-run 命令或配置步骤，绝不暴露密钥。

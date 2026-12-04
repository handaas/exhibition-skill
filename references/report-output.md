# 报告输出 — 展会大数据报告

本文件规定 `exhibition-report` skill 产出的报告结构、质量底线与渲染工作流。所有产物遵循 `AGENTS.md` 的统一 JSON 骨架与本 skill 的领域裁剪。

## 默认展示模式

- HTML：可分享 / 可交付的可视化报告；独立本地文件，内嵌 CSS，无调试 / 内部段落。
- Markdown：知识库 / wiki / PRD / 后续手工编辑。
- JSON：系统集成或二次处理。

`compose_report.py` 通过 `--report-output <path>` 同时产出 HTML + Markdown；`--output <path>` 产出 JSON。`render_report.py` 可基于已有 JSON 重渲染。

## 报告结构（7 章）

1. **报告摘要**：分析对象 / 检索范围、数据覆盖范围、核心发现、关键指标卡。
2. **查询对象与口径**：企业全称（企业参展模式）或检索条件（市场检索模式）、匹配方式、数据范围、产品、局限。
3. **数据总览**：展会参与、展馆、展会、展商、指定展会参展企业命中条数等指标卡。
4. **核心分析**（展会专属子章节，由 `core_analysis.sections` 驱动渲染，按命中维度呈现，空维度自动跳过）：
   - 展会参与（表：展会名称 / 行业 / 区域 / 日期 / 展馆 / 参展身份 / 展位号）。
   - 展馆查询（表：展馆名称 / 区域 / 地址 / 面积 / 展厅数）。
   - 展会查询（表：展会名称 / 行业 / 区域 / 日期 / 展馆 / 主办单位）。
   - 展商查询（表：展商名称 / 参展展会 / 行业 / 区域 / 展位号）。
   - 指定展会参展企业（表：企业名称 / 企业 ID；仅对应报告中所选展会 ID 与届次）。
5. **代表性记录**：关键展会 / 展商记录 Top N。
6. **特征与洞察**：结构化事实摘要（上游收录数、当前页分布、开放标记及核验边界），每条含 `feature` / `evidence` / `interpretation`。记录数不得用于推断营销投入、品牌建设、区域/行业活跃度或当前开展状态。
7. **数据口径与来源**：MCP server、数据产品、生成时间、是否 dry-run、模式（enterprise / market_search）。

分页结果必须同时披露“上游总量”和“当前页展示数”；当前页派生的展馆集中度或年度分布不得冒充全量统计。展会关键词查询不支持地区过滤时，必须标为全国关键词口径，不能承接指定城市结论。未请求的维度不是调用失败，不进入 `tool_errors`。

展会关键词检索必须保留上游当前页全部记录，并逐条标记“名称命中 / 简介命中 / 待核”；上游关键词返回不等于每条记录都与主题直接相关，不得静默丢弃疑似误匹配记录。`isOpen` 只呈现为“上游开放标记=值”，当前状态须结合实际起止日期另行核验。

## 质量底线

- 报告脱离 Skill 上下文也可独立阅读；正文只见展会事实与结构化数据。
- 绝不出现工具名、入参（如 `matchKeyword=...`）、product_id、内部字段名、空表、调试信息。
- HTML 采用研究报告视觉风格：A4 风、灰色顶部条纹、蓝色报告横幅、左侧目录 / 范围侧栏、深蓝章节标题、深蓝表头、浅蓝斑马行、打印友好分页。
- 数据为空时明确说明数据范围 / 口径，不渲染空表、不臆造事实。
- 绝不打印 `secret_id` / `secret_key` / 签名 / token / 原始签名请求。
- 自动补全企业全称时，在报告口径中说明“由关键词模糊查询补全”。
- 市场检索模式下，口径章节明确说明“市场检索模式：与特定企业主体无关”。

### 数据格式约束（铁律）

以下约束适用于 compose_report.py 组装数据与 render_report.py 渲染输出的全过程：

1. **嵌套 JSON 字符串必须解析**：MCP 返回的某些字段（如 `regCapital`、`addressValue`、`subscriptionDetail`）可能是 JSON 字符串（例：`{"coinType":"人民币","value":430000000.0}`）。compose 层必须调用 `_unwrap_json_str()` / `_parse_reg_capital()` / `_flatten_addr()` 解析为可读文本（如"4.30 亿 人民币"、"浙江省杭州市滨江区..."）。绝不在报告正文、表格单元格或指标值中输出原始 JSON 字符串。

2. **section 标题必须用中文**：`core_analysis.sections` 数组中每个 section 的 `title` 字段必须使用中文（如"企业基本信息"、"对外投资"、"股东信息"）。`key` 字段用英文 snake_case 供程序索引，但 `title` 绝不可显示英文 key。即使缺少 sections 数组，渲染器回退逻辑也内置了 `_TITLE_MAP` 映射。

3. **指标值可读化**：所有 `metrics` 的 `value` 字段必须格式化为人类可读形式：
   - 金额：`10995210218.0` → `109.95 亿 人民币`（≥1 亿用亿，≥1 万用万）
   - 地址：嵌套 dict → 省+市+区拼接 或取 `value` 字段
   - 比率：`0.8858` → `88.58%`
   - 日期：保持 `yyyy-MM-dd` 格式
   - "-" 表示字段缺失（MCP 未返回）；`0` 表示真实为零

4. **企业画像指标提取**：有 fuzzy_search 的 skill 必须从返回的 record 中提取 `regCapitalValue` / `foundTime` / `operStatus` / `enterpriseType` / `legalRepresentative`，通过 `_enrich_metrics_with_profile()` 追加为指标卡。

5. **分布派生指标**：`_derive_core_metrics()` 从 core_analysis 各 section 计算分布指标（CR3 集中度、覆盖城市/平台/类目数、价格区间、正面占比等），确保指标总数 M ≥ 6。

## 内容口径与 AI 整理

- **日期原值**：展会日期只拼接开始/结束；缺结束日不补，不推断展期。
- **open 标记**：`isOpen` 是未解释的上游标记，不是“开放中/已结束”；不据此判断当前可参展。
- **记录 vs 品牌**：同展会多届次按条返回；名称去年份/届次只作归组线索，不合并记录、不认定主办方。
- **趋势可比**：年度不连续、相邻年样本 <2、最新年未满全年时不做同比；并列峰值列全。
- **相关性**：名称/简介命中与待核分开；命中数不是展会数；标题未命中保留并提示核正文。
- **亮点原文**：去 HTML 标签，保留原文与截断省略号，不改写成总结。
- **内容整理**：正常 `build_payload` 与 `--dry-run` 样例生成在写盘前自动调用 `apply_content_review(report)`；对既有 JSON 也可离线调用同一函数，只清洗标记/HTML、重算趋势与峰值、标注相关性，不查询 MCP、不改日期与名称。离线修订件写 `output/content-quality-review/<case>/`。

## AI 审校交付门禁（草稿 → final）

`compose_*` 正常生成与 `--dry-run` 只产出草稿：JSON 标记 `data_source.semantic_review.status=pending`，同名 HTML/Markdown 带“数据草稿（待AI语义审校）”提示，不能交付。`apply_content_review`/`organize_report` 是确定性整理，不是 AI 审校。

```bash
python scripts/review_report.py --input output/draft.json --request output/review-request.json
# 当前 AI 阅读请求中的 report 后写 output/ai-review.json
python scripts/review_report.py --input output/draft.json --review output/ai-review.json \
  --output output/final/report.json --report-output output/final/report.html
```

请求含 `source_sha256`、`report`、`visible_section_keys`、`instructions`、`response_fields`；响应：

```json
{
  "source_sha256": "<与请求一致>",
  "summary": [{"text": "逐句摘要", "sources": ["/core_analysis/..."], "kind": "fact"}],
  "normalizations": [{"sources": ["/core_analysis/..."], "category": "类别", "normalized": "规范表达", "evidence": "原文摘录", "reason": "理由"}],
  "insights": [{"feature": "特征", "evidence": "证据摘录", "interpretation": "解读", "sources": ["/metrics/0"]}]
}
```

- `source_sha256` 必须与请求一致；不一致须重新请求，不能沿用旧判断。
- `sources` 使用 JSON Pointer，只能指向本报告实际存在的 `/subject/…`、`/core_analysis/…`、`/metrics/…`、`/caliber/…`、`/data_source/…`、`/analysis_request/…`；`/core_analysis/sections`、`/data_source/semantic_review` 与旧 `abstract`/`summary`/`insights` 不是事实依据。
- 每项至少一个来源且不能重复路径；同一来源可支持多项判断；不能借其他企业、案例、记录或常识补本记录。
- `summary` 写 3–5 句有信息量的逐句摘要，`kind` 只能是 `fact`/`interpretation`/`limitation`；无数据依据只能写 `limitation`。`normalizations` 是独立视图，原文不改写；`evidence` 必填，由当前 AI 选择简洁可读的原文摘录作为“原文依据”列，并由同项 `sources` 支撑，完整原值仍保留在 draft/request 与来源 SHA 记录中；必须保留否定、最高、至少、至多、试用期、转正后、仅限、部分、疑似、待定、已失效等限定；不同主体、互斥金额或比例不能合并；没有实际归类需要时可为空；`insights` 的 `feature`、`evidence`、`interpretation` 都须由同一 `sources` 支撑；`evidence` 是实际 AI 写的简洁可读证据摘录，保留来源数字、单位与限定。
- 所有文本（含 `normalized`、`category`、`reason`、`evidence`、洞察）中的数字必须逐字出现在所引 values 中，不新造派生数字、不改精度；需要派生指标先在脚本计算再引用。
- 只使用本次数据，不调用 MCP/外部模型 API/新增查询。应用后 `status=reviewed` 并记录来源 SHA-256、原 `generated_at`、审校时间与判断证据；原查询时间和原件不变。`summary` 写入 `abstract`/`summary`/`executive_summary`，`normalizations` 写入 `core_analysis.ai_normalization`（独立表格），`insights` 写入 `insights`；原始字段不改写。

**展示与交付**：空板块连标题和目录一起隐藏，但只能影响展示，不能从 `quality_report` 分母抹去未覆盖维度或提高覆盖率；真实 `0`/`False` 保留，缺失/未查询不等于 0；失败只写口径限制，不推断“无风险”。AI 标准化/摘要是解释视图，不新增数据来源或覆盖率。核对最终 JSON/HTML/Markdown 后才交付；请求文件、草稿或手工润色件不算完成。

## 工作流

```bash
# 1. 干跑（不调真实 API，用样例数据组装报告骨架）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output output/exhibition.json \
  --report-output output/exhibition.html

# 2. 企业参展模式（真实查询）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --output output/exhibition.json \
  --report-output output/exhibition.html

# 3. 市场检索模式
python scripts/compose_report.py \
  --venue-region "上海" \
  --fair-industries "电子信息" \
  --search "半导体" \
  --output output/exhibition_market.json \
  --report-output output/exhibition_market.html

# 4. 重渲染已有 JSON
python scripts/render_report.py --input output/exhibition.json --output output/exhibition.html
python scripts/render_report.py --input output/exhibition.json --output output/exhibition.md

# 5. 只查展会（不会调用展商查询）
python scripts/compose_report.py \
  --search "半导体" --search-target exhibition --page-size 10 \
  --output output/fair_search.json --report-output output/fair_search.html

# 6. 展会搜索 -> 真实展会 ID -> 参展企业
python scripts/compose_report.py \
  --fair-exhibitors "中国国际线缆及线材展览会" --fair-result-index 1 --page-size 10 \
  --output output/fair_exhibitors.json --report-output output/fair_exhibitors.html
```

返回：JSON 路径、HTML 路径、Markdown 路径，以及企业全称映射 / 检索条件与数据口径摘要（含模式标注）。

审校复核：完整保留有来源的摘要句子及采集层“数据缺口／主体解析受阻”提示；重审不得引用 `/core_analysis/ai_normalization` 等既有 AI 视图作为原始证据。HTML 与 Markdown 应使用一致的样本数量、趋势顺序及数据列，单元格中的竖线和换行不得破坏表格结构。

<!-- DOMAIN_DELIVERABLES_REFOUT_DOC -->
## 领域原生交付物契约

除统一骨架报告外，`compose_*.py` 在 `prepare_draft()` 后与 `review_report.py` 在 `apply_review()` 后均会在同目录触发领域交付物渲染，并将元数据写入顶层 `deliverables` 列表（每项含 `kind` / `path` / `title`）：

- **`线下营销参展日历与获客名单_<主体>.xlsx`**（`deliverables[].kind = "`xlsx`"`）：4-Sheet 参展日历（展会日程与倒计时日历 / 常驻展馆与年度频次 / 相似行业展会推荐 / 参展企业与获客名单）。
- **`线下参展排期与倒计时日历_<主体>.html`**（`deliverables[].kind = "`calendar_html`"`）：纯离线交互参展排期与倒计时日历（来源筛选 + 年度参展趋势 + 静态 `<svg>` 保底），零外部 CDN。

- **开关与依赖**：需安装 `openpyxl`（及本机 Node.js 用于静态 SVG 预渲染）；支持 `--no-deliverables` 抑制交付件写入；`--basic-only` 关闭扩展 MCP 探测工具（`exhibition_bigdata_similar_exhibitions`）。
- **离线与空值保底**：所有 Office 产物需通过 OOXML Schema 校验；所有 HTML 交付物零外部 CDN，稀疏/空数据回退渲染真实证据覆盖率仪表盘 `<svg>`，不编造业务数值。
- **领域防幻觉底线**：严格区分企业历史参展模式与行业展会检索模式；展会排期与展馆以主办方最新官方通知复核为准。

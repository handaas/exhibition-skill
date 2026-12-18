---
name: exhibition-skill
description: >-
  基于公开行业展会排期、展馆记录、历届参展商名录、高频参展企业档案与关联招投标数据的展会线索与竞品分析工具。
  支持四大场景：企业全量参展轨迹与同展高活招采买家核查、旗舰行业展会参展商B2B获客线索开发（--mode fair_leads）、区域高频活跃B2B展商画像与筛选（--mode active_exhibitors）、多竞品参展布局与同展交锋横向对标（--compare）。
  按场景精准交付：active_exhibitors 与 compare 输出交互 HTML 看板 + 可编辑 Word 专报 + 多表 Excel + data.json；fair_leads 与企业默认模式输出可编辑 Word 专报（含高清图表）+ 多表 Excel + data.json。
  触发词：展会查询、参展记录、行业展会、展会日历、参展商名单、展会获客、高活展商、竞品参展对比、同展交锋、展馆查询、同类展会推荐。
---

# 行业展会线索、高活展商与竞品对标（`exhibition-skill`）

围绕公开行业展会排期、参展企业全量名录、高频参展企业画像及关联公开招投标数据，提供从**企业参展追踪 → 旗舰展会B2B获客线索开发 → 区域高频展商画像 → 多竞品参展横向对标**的按场景定制交付。

## 1. 四大核心业务场景

- **企业全量参展轨迹（默认 `--enterprise`）**：默认 50 条/页多页完整拉取企业历年参展记录（自动隔离 `2000-01-01` 占位日期异常）、分析常驻展馆 CR3 与复展品牌黏性，自动定位代表旗舰展拉取同展展商并核查 Top 8 高活招采买家。
- **旗舰展会参展商 B2B 线索开发（`--mode fair_leads`）**：按行业关键词与地区自动检索并锁定 2026 旗舰展真实展会 ID，多页提取 200–300+ 参展商名录、梳理同赛道与关联推荐展会，并对 Top 8 重点展商交叉核查公开招投标与工商资质输出 0–100 分 A/B/C 线索评级与「参展商B2B获客线索池」。
- **区域高频活跃 B2B 展商画像（`--mode active_exhibitors`）**：按地区与参展频次档位（如 `上海` + `10-20场`）采用 20 条/页防截断稳定分页完整提取高频参展企业，解构二级行业、行政区集聚、人员规模、高新技术企业占比与 2026 现役活跃度，并对 Top 8 重点展商交叉核查公开招采转化。
- **多竞品参展布局横向对标（`--compare`）**：支持 2–5 家企业全量公开参展历史横向对比，呈现年度出展走势、重点城市分布、国家级大展/区域展/境外展结构、同届正面交锋展会清单、各方独占阵地、展招协同转化与五维竞争力相对雷达。

## 2. 命令参数示例

```bash
# 1. 企业全量参展轨迹 + 同展高活买家核查（Word + Excel + data.json）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "深圳迈瑞生物医疗电子股份有限公司" \
  --max-pages 6 \
  --output-dir <输出目录> \
  --build

# 2. 旗舰展会参展商 B2B 获客线索开发（Word + Excel + data.json）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --mode fair_leads \
  --search "医疗器械" \
  --fair-region "上海" \
  --probe-top 8 \
  --output-dir <输出目录> \
  --build

# 3. 区域高频活跃 B2B 展商画像与筛选（HTML 看板 + Word + Excel + data.json）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --mode active_exhibitors \
  --fair-region "上海" \
  --fair-filter "10-20场" \
  --max-pages 8 \
  --probe-top 8 \
  --output-dir <输出目录> \
  --build

# 4. 多竞品参展布局与同展交锋横向对标（HTML 看板 + Word + Excel + data.json）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --compare "深圳迈瑞生物医疗电子股份有限公司,上海联影医疗科技股份有限公司" \
  --max-pages 6 \
  --output-dir <输出目录> \
  --build

# 离线样例演练（全部 4 种模式均支持 --dry-run，不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py --mode fair_leads --search "医疗器械" --dry-run --output-dir <输出目录> --build
```

已有 `data.json` 时可单独重编译与执行复核交付质量：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录>
python3 <SKILL_DIR>/scripts/verify_gate.py <输出目录>
```

### 常用可选参数

- 旗舰展商名录常规最多采集 6 页。总量稳定且少量补页可取全时，默认最多追加 2 页。填写 `--max-pages` 可限定明细页数并关闭补页。可通过环境变量 `HANDAAS_TAIL_PAGES` 将补页上限设为 0 至 10 页。
- `fair_leads` 的行业展会检索默认最多 2 页。需要扩大行业明细范围时用 `--fair-search-max-pages` 单独指定 1 至 100 页，每页 20 条。
- `--fair-id <展会ID>`：在 `--mode fair_leads` 中确定指定展会 ID。
- `--fair-filter <档位>`：在 `--mode active_exhibitors` 中设置参展次数档位（`5场以下` / `5-10场` / `10-20场` / `20-50场` / `50-100场` / `100场以上`）。
- `--fair-industries <专题>` / `--venue-region <省市>`：按行业专题或展馆地区筛选。
- `--probe-top N` / `--no-deep-probe`：控制重点展商招采交叉核查家数（默认 8）或关闭核查。
- `--basic-only`：仅在默认企业模式下跳过相似展会与同展展商探测。

## 3. 按场景交付物矩阵（V3 规范）

**Word 版式**随业务场景确定。区域参展企业、同展企业对照、参展轨迹采用会展场馆，展商与潜在客户采用人群插图。同一场景沿用对应的构图和配色。A4 封面文字用可编辑段落排版，禁用表格和文本框。正文表格不设可见边框，保留业务图表、数据来源和统计口径。按 `requirements.txt` 安装依赖，Pillow 用于绘制封面插图。使用 `scripts/build_deliverables.py` 生成，并由 `scripts/verify_gate.py` 校验。

**HTML 阅读顺序**　区域展商按参展频次和企业特征组织，注明地域、频次区间及查阅企业数。企业对照先列各方历史参展记录和确认同届共同参展的展会。共同参展只说明出席了同一届展会，不能据此认定存在直接竞争。

通过 `build_deliverables.py` 生成网页。首段和关键数字取自本次数据，缺失项省略，零值保留。验收时检查窄屏排版、页内链接、关闭脚本时的静态图及 A4 打印效果。

| 场景模式 | 交互 HTML 看板（`.html`） | 可编辑 Word 专报（`.docx`） | 多工作表 Excel（`.xlsx`） | 结构化数据 |
| --- | --- | --- | --- | --- |
| `active_exhibitors` | `区域高活参展企业获客画像看板_<主题>.html` | `区域高活参展企业画像专报_<主题>.docx`（含 4 张高清图） | `区域高活参展企业获客线索池_<主题>.xlsx` | `data.json` |
| `compare` | `竞品参展布局横向对标看板_<主体>.html` | `竞品参展布局横向对标专报_<主体>.docx`（含 4 张高清图） | `竞品参展布局对标台账_<主体>.xlsx` | `data.json` |
| `fair_leads` | — | `展会参展商B2B获客线索专报_<主题>.docx`（含 4 张高清图） | `展会参展商B2B获客线索池_<主题>.xlsx` | `data.json` |
| 默认企业模式 | — | `企业参展策略与同展线索专报_<主体>.docx`（含 2 张高清图） | `线下营销参展日历与获客名单_<主体>.xlsx` | `data.json` |

- **V3 可编辑 Word 专报（全 4 模式）**：配备**独立 A4 报告封面**（首页隐藏页眉页脚，采用场景插图）、**中文字体使用微软雅黑，语言设为 `zh-CN`**、**场景摘要、关键数字和「数据洞察」**（先列事实，再写结论）、2x Retina 高清嵌入图表（无 HTML 模式下纯内存光栅化嵌入）以及**文末两个附录**（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`）。
- **交互 HTML 看板（仅 `active_exhibitors` / `compare`）**：离线自包含，内嵌离线 ECharts 静态 SVG 图表、场景摘要、关键数字和「数据洞察」、交互筛选/展开/CSV 导出、文末直展两个附录及原生 `@media print` A4 排版。
- **质量检查（`verify_gate.py`）**：已退场格式不再生成并在编译时自动清理；内置 **V3 检查项**强制校验按模式文件白名单、独立封面、全包字体锁定、顶部洞察、文末两个附录、高清图表嵌入、跨文件一致与防泄露，并对含 HTML 看板的场景同步执行 `node --check` JS 语法校验。

**Excel 阅读重点**　按场景先看参展频次、同届展会、展商线索或企业参展日程。详见 [Excel 阅读重点及格式](references/deliverable-spec.md#excel-阅读重点及格式)。

## 4. 数据口径与边界

- **占位日期隔离**：对上游历史条目中登记为 `2000-01-01` 的疑似占位日期记录自动隔离出年度趋势与同届重合统计，并在 Excel 台账与口径说明中透明标注。
- **境内外覆盖边界**：当前公开展会库以中国境内展会为主，境外海外展（如 MEDICA/RSNA 等）需结合海外展商名录补充核验。
- **空值与比例约定**：`-` 表示未披露，`0` 表示确认为零；推断地域、赛道标签与 B2B 规则评分均在底部术语注释中透明披露口径。

## 5. 运行依赖、配置与无数据早退

- **运行环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）；Word 高清图表光栅化需 Chromium/Playwright。执行 `pip install -r exhibition-skill/requirements.txt` 安装依赖。
- **服务配置**：仅连接本域专属展会数据服务，配置 `EXHIBITION_MCP_URL`（可选 `EXHIBITION_MCP_TOKEN`）；未设置时自动连接本地 `handaas-mcp-server/exhibition-mcp-server/server/mcp_server.py`。令牌严禁提交仓库、写入 URL 或打印日志。详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。
- **无数据早退约定**：若实时查询全库 0 命中（含主体未匹配或竞品对比中任一方无数据），脚本直接终止报告生成（不产出空壳文件），输出 `status="no_data"` 并以退出码 `2` 结束；此时向用户说明原因与排查建议，严禁编造数据。

## 报告写法

Excel 中有可列示的指标时，另附「指标口径」表。区分公布的参展商总数、已查阅的名录和有招投标记录的企业。按企业统计参展次数，保留展会全称、届次和举办日期。

列出展会日期、地点、参展角色和展品。参展记录仅能说明参展经历，采购品类、数量和时间需另行确认。

标题直接写所查事项。正文先列事实与统计范围，再写判断或待核实的材料。保留原始名称和披露精度，避免用颜色代替具体建议。

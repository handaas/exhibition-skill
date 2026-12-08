---
name: exhibition-skill
description: >-
  基于公开行业展会排期、展馆记录、历届参展商名录与关联招投标数据的展会线索分析工具，支持按企业追踪参展轨迹与常驻展馆、按地区与行业检索展会排期与倒计时日历、导出指定展会参展商名单，以及核查同展高活跃招采买家。
  输出交互式 HTML 展会日历看板（支持 A4 打印与 PDF 导出）、多工作表 Excel 获客名单、Markdown 摘要速报与结构化 data.json。
  触发词：展会查询、参展记录、行业展会、展会日历、参展商名单、展馆查询、同类展会推荐、展会获客。
---

# 行业展会线索与参展商追踪（exhibition-skill）

基于公开展会排期、展馆信息、历届参展企业名录与关联招投标活跃度记录，辅助市场与销售团队规划参展行程、梳理同赛道展会及筛选高活跃参展买家。

## 1. 适用业务场景

- **企业参展轨迹与复展分析**：追踪目标企业或竞品历年参加的展会、核心常驻展馆与复展黏性，判断其线下重点获客阵地。
- **行业展会排期与倒计时日历**：按地区、行业或关键词检索展会，自动依据当前日期划分「即将开展」「开展中」「已闭幕历史参考」，并生成 90/180 天跟进队列。
- **同类展会推荐与展商名单导出**：扩展同赛道关联展会目录，并提取指定展会的参展企业名录。
- **同展高活跃招采买家核查**：按需关联参展企业的近期招投标记录与基础工商信息，优先锁定存在实际采购动态的参展主体。

## 2. 支持的查询模式与命令参数示例

```bash
# 1. 按企业追踪参展记录、常驻展馆与相似展会推荐
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir <输出目录> \
  --build

# 2. 按行业/关键词与地区检索展会排期
python3 <SKILL_DIR>/scripts/collect_data.py \
  --search "工业自动化" \
  --fair-region "上海市" \
  --max-pages 2 \
  --output-dir <输出目录> \
  --build --pdf

# 3. 提取指定展会的参展企业名录
python3 <SKILL_DIR>/scripts/collect_data.py \
  --fair-exhibitors "<展会名称>" \
  --max-pages 3 \
  --output-dir <输出目录> \
  --build

# 可选参数：
#   --venue-region "<省/市>"      按地区筛选展馆
#   --fair-industries "<行业>"    按展会行业过滤
#   --basic-only                  仅采集基础展会记录
#   --no-deep-probe               关闭同展高活招采买家关联核查
#   --probe-top N                 控制核查参展企业数量上限（默认 10）

# 离线样例验证（不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir <输出目录> \
  --build
```

已有 `data.json` 时可单独编译与复检：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录> [--pdf]
python3 <SKILL_DIR>/scripts/verify_gate.py --dir <输出目录>
```

## 3. 交付物清单及用途

| 文件名 | 用途 |
| --- | --- |
| `线下参展排期与倒计时日历_<主体>.html` | 离线交互式 HTML 日历看板，展示展期状态倒计时、复展品牌矩阵、展商筛选与高活买家核查，支持 A4 打印 |
| `线下营销参展日历与获客名单_<主体>.xlsx` | 4–5 工作表 Excel 台账（含 `展会日程与倒计时日历`、`常驻展馆与复展取证`、`相似行业展会推荐`、`参展企业与获客名单`、`同展高活招采买家核查`（启用时）） |
| `展会线索速报_<主体>.md` | 适合团队群聊与会前准备的 Markdown 摘要 |
| `data.json` | 清洗后的结构化展会数据与 `quality_report` |
| `线下参展排期与倒计时日历_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |

## 4. 数据口径与边界

- **展期变动核验**：部分行业展会存在临时改期、合并或更换展馆情况，预订展位或差旅前请以主办方最新官方通知为准。
- **分页采样范围**：展馆、展会与参展商明细按 `--max-pages` 分页采集，公开记录总量与本次展示条数在口径说明中同步列明。
- **空值约定**：`-` 表示未披露，`0` 表示确认为零。

## 5. 运行依赖与配置说明

- **运行环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）；导出 PDF 需 Chromium 或 Playwright。执行 `pip install -r exhibition-skill/requirements.txt` 安装依赖。
- **服务配置**：远程模式配置专属环境变量 `EXHIBITION_MCP_URL` 与 `EXHIBITION_MCP_TOKEN`；未配置时自动连接本地 `handaas-mcp-server/exhibition-mcp-server/server/mcp_server.py`。
- **凭证安全**：令牌仅通过受控环境变量或客户端密钥设置注入，切勿提交到 Git 仓库、写入 URL 或打印到日志中。

详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。

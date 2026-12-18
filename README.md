# 行业展会线索、高活展商与竞品对标（`exhibition-skill`）

基于公开行业展会排期、展馆记录、历届参展商名录、高频参展企业档案与关联招投标数据的 B2B 展会情报工具，支持**企业全量参展追踪、旗舰展会参展商 B2B 线索开发、区域高频活跃展商画像筛选、多竞品参展布局横向对标**四大场景，按场景精准输出**交互 HTML 看板（`active_exhibitors` / `compare`）+ 可编辑 Word 专报（`.docx`）+ 多工作表 Excel 线索台账（`.xlsx`）+ 结构化 `data.json`**。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 exhibition-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/exhibition-skill
   国内环境：https://gitee.com/handaas/exhibition-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 EXHIBITION_MCP_URL（默认地址 https://mcp.handaas.com/exhibition/exhibition_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 EXHIBITION_MCP_TOKEN 仅作为本 Skill 专属环境变量 EXHIBITION_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 离线交互 HTML 看板、Word 专报（.docx）、Excel 台账（.xlsx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts 5.5.0（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

EXHIBITION_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 exhibition-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r exhibition-skill/requirements.txt
python3 exhibition-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export EXHIBITION_MCP_URL="https://mcp.handaas.com/exhibition/exhibition_bigdata"
export EXHIBITION_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `exhibition-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 5.5.0 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `EXHIBITION_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 5.5.0 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `EXHIBITION_MCP_URL` 与 `EXHIBITION_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

```bash
python3 exhibition-skill/scripts/validate_config.py --allow-placeholders

# 默认企业模式 / 旗舰展会线索 / 区域高活展商 / 竞品对标 均支持 --dry-run
python3 exhibition-skill/scripts/collect_data.py --enterprise "示例科技有限公司" --dry-run --output-dir exhibition-skill/output/dry_ent --build
python3 exhibition-skill/scripts/collect_data.py --mode fair_leads --search "医疗器械" --dry-run --output-dir exhibition-skill/output/dry_fair --build
python3 exhibition-skill/scripts/collect_data.py --mode active_exhibitors --fair-region "上海" --fair-filter "10-20场" --dry-run --output-dir exhibition-skill/output/dry_act --build
python3 exhibition-skill/scripts/collect_data.py --compare "示例医疗甲股份有限公司,示例医疗乙股份有限公司" --dry-run --output-dir exhibition-skill/output/dry_cmp --build
```

### 2. 四大场景实采命令

```bash
# 场景 1：企业全量参展轨迹与同展高活招采买家核查（Word + Excel + data.json）
python3 exhibition-skill/scripts/collect_data.py \
  --enterprise "深圳迈瑞生物医疗电子股份有限公司" \
  --max-pages 6 \
  --output-dir exhibition-skill/output/v2/exh_mindray \
  --build

# 场景 2：旗舰行业展会参展商 B2B 获客线索开发（Word + Excel + data.json）
python3 exhibition-skill/scripts/collect_data.py \
  --mode fair_leads \
  --search "医疗器械" \
  --fair-region "上海" \
  --probe-top 8 \
  --output-dir exhibition-skill/output/v2/exh_fair_med_sh2026 \
  --build

# 场景 3：区域高频活跃 B2B 展商画像与筛选（HTML 看板 + Word + Excel + data.json）
python3 exhibition-skill/scripts/collect_data.py \
  --mode active_exhibitors \
  --fair-region "上海" \
  --fair-filter "10-20场" \
  --max-pages 8 \
  --probe-top 8 \
  --output-dir exhibition-skill/output/v2/exh_active_shanghai_10plus \
  --build

# 场景 4：多竞品参展布局与同展交锋横向对标（HTML 看板 + Word + Excel + data.json）
python3 exhibition-skill/scripts/collect_data.py \
  --compare "深圳迈瑞生物医疗电子股份有限公司,上海联影医疗科技股份有限公司" \
  --max-pages 6 \
  --output-dir exhibition-skill/output/v2/exh_compare_mindray_uih \
  --build
```

旗舰展商名录常规最多采集 6 页。总量稳定且少量补页可取全时，默认最多追加 2 页。填写 `--max-pages` 可限定明细页数并关闭补页。可通过环境变量 `HANDAAS_TAIL_PAGES` 将补页上限设为 0 至 10 页。

在 `fair_leads` 场景可用 `--fair-search-max-pages 55` 单独采集行业展会检索，每页 20 条，接受 1 至 100 页。展商名录采用自己的页数预算。自动选择旗舰展仍依据原检索窗口。要指定更后面的展会，可提供 `--fair-result-index` 或 `--fair-id`。

### 3. 重编译与复核交付质量

```bash
python3 exhibition-skill/scripts/build_deliverables.py \
  --input exhibition-skill/output/v2/exh_fair_med_sh2026/data.json \
  --output-dir exhibition-skill/output/v2/exh_fair_med_sh2026

python3 exhibition-skill/scripts/verify_gate.py exhibition-skill/output/v2/exh_fair_med_sh2026
```

## 按场景交付物清单（V3 规范）

**HTML 阅读顺序**　区域展商按参展频次和企业特征组织，注明地域、频次区间及查阅企业数。企业对照先列各方历史参展记录和确认同届共同参展的展会。共同参展只说明出席了同一届展会，不能据此认定存在直接竞争。

全场景严格按 V3 矩阵输出确认在役文件（已退场历史格式不再生成）。Word 专报统一遵循 V3 排版要求：独立 A4 报告封面（首页隐藏页眉页脚，采用场景插图）、中文字体使用微软雅黑，语言设为 `zh-CN`、场景摘要、关键数字和「数据洞察」、2x Retina 高清嵌入图表与文末两个附录（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`），并由 `verify_gate.py` 执行 V3 交付检查（对含 HTML 看板的场景同步执行 `node --check` JS 语法校验）。

| 场景模式 | 交互 HTML 看板（`.html`） | 可编辑 Word 专报（`.docx`） | 多工作表 Excel（`.xlsx`） | 结构化数据包 |
| --- | --- | --- | --- | --- |
| 区域高活展商（`active_exhibitors`） | 离线交互看板（离线 SVG + 顶部数据洞察 + 筛选/展开/CSV导出 + 文末双附录） | 独立 A4 封面、数据洞察、4 张高清图表、表格与两个附录 | 5 工作表获客线索池 | `data.json` |
| 竞品横向对标（`compare`） | 离线交互看板（离线 SVG + 顶部数据洞察 + 同展交锋筛选/展开 + 文末双附录） | 独立 A4 封面、数据洞察、4 张高清图表、表格与两个附录 | 5 工作表竞品对标台账 | `data.json` |
| 旗舰展会线索（`fair_leads`） | —（图表内存光栅化嵌入 Word） | 独立 A4 封面、数据洞察、4 张高清图表、表格与两个附录 | 5 工作表参展商 B2B 获客线索池 | `data.json` |
| 企业参展追踪（默认） | —（图表内存光栅化嵌入 Word） | 独立 A4 封面、数据洞察、2 张高清图表、表格与两个附录 | 4–5 工作表线下营销参展日历与获客名单 | `data.json` |

## 目录结构与延伸阅读

```text
exhibition-skill/
├── README.md                      # 安装、配置与使用指南
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── references/
│   ├── deliverable-spec.md        # 交付物规范与数据口径
│   └── mcp-tools-reference.md     # MCP 工具参考 — exhibition-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按 V3 场景清单离线编译交付物
    ├── verify_gate.py             # V3 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 5.5.0 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [`exhibition-skill` 交付物规范与数据口径](references/deliverable-spec.md)
- [MCP 工具参考 — exhibition-mcp-server](references/mcp-tools-reference.md)

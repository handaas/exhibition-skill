# 行业展会线索与参展商追踪（exhibition-skill）

基于公开展会排期、展馆记录与历届参展商数据的展会线索分析工具，支持企业参展追踪、行业展会检索、倒计时排期日历与同展高活招采买家核查，输出交互式 HTML 日历看板、多工作表 Excel 获客名单、Markdown 摘要速报与结构化 `data.json`。

## 一句话安装

```bash
pip install -r exhibition-skill/requirements.txt
# （可选）配置远程服务专属环境变量；未配置时自动连接本地 handaas-mcp-server
export EXHIBITION_MCP_URL="https://mcp.handaas.com/exhibition/exhibition_bigdata"
export EXHIBITION_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `EXHIBITION_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

`--dry-run` 仅使用内置示例数据验证脚本与输出流程，不调用真实数据接口：

```bash
python3 exhibition-skill/scripts/validate_config.py --allow-placeholders
python3 exhibition-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir exhibition-skill/output/dry_demo \
  --build
```

### 2. 真实展会查询（含可选 PDF）

```bash
# 按企业追踪参展轨迹与同展高活买家
python3 exhibition-skill/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir exhibition-skill/output/case1 \
  --build --pdf

# 按行业关键词检索展会排期
python3 exhibition-skill/scripts/collect_data.py \
  --search "工业自动化" \
  --fair-region "上海市" \
  --output-dir exhibition-skill/output/case_fair \
  --build

# 基于已有 data.json 重编译与质量复检
python3 exhibition-skill/scripts/build_deliverables.py \
  --input exhibition-skill/output/case1/data.json \
  --output-dir exhibition-skill/output/case1 \
  --pdf

python3 exhibition-skill/scripts/verify_gate.py --dir exhibition-skill/output/case1
```

## 交付物清单

| 文件 | 用途 |
| --- | --- |
| `线下参展排期与倒计时日历_<主体>.html` | 离线交互式展会日历看板（内嵌 SVG 图表，支持 A4 打印） |
| `线下营销参展日历与获客名单_<主体>.xlsx` | 4–5 工作表 Excel 台账（展会日程、常驻展馆、相似展会、参展商名单与高活买家核查） |
| `展会线索速报_<主体>.md` | 精简 Markdown 摘要速报 |
| `data.json` | 清洗后的结构化展会数据与 `quality_report` |
| `线下参展排期与倒计时日历_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |

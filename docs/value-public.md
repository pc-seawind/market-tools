# 港美公开披露：两个独立的年度样本

在 home-ubuntu 的 market-tools 目录使用原入口，无定时任务、无交易或推荐写入：

```bash
V="$HOME/work/data/market-tools/value-v2"
python3 -m mt1.value_public --statements "$V/public/2026-12-13/HK/00388/titles.items.json" \
    --out "$V/revision-2/public"
```

命令逐个读取 `HK/00388/statement.json`、`US/AAPL/statement.json`。再次执行直接交回已登记结果。
初次运行用已存 HK 标题索引定位年报，读取发行人 PDF（仅首次取件）、用 pdftotext -layout
提取指定报表行。美国的 `US/AAPL/edgar.json` 是从公开检索得到的 SEC 官方 HTML 指定表格
抽取的结构化字段和两份索引时间，须与试点材料一起保留，**不是** data.sec.gov 的原响应。
程序把它与发行人原 PDF 逐项比较，不把差异改写成一致。仅适用于这两份已核对版式，不是
全市场财报导入器。登记时间、年报披露与业绩公告时点分别记录，不做历史前瞻回放。

## 原始材料与口径

- **00388，Hong Kong Exchanges and Clearing Limited**：[HKEXnews 年报](https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0316/2026031600319.pdf)
  来自原索引新闻 12052683；发布于 2026-03-16 12:00 香港时间，系年报发布而非业绩首发。
  截至 2025-12-31 全年，原 PDF 第 143、147 页（印刷页 141、145），单位百万港元。
  收入 23,745，与包含其他收入的 29,161 分列；全年利润 17,837，经营现金净流入 25,627。
  不混用仅主要经营活动的非 HKFRS 口径。HKD 是报表币种，不从交易柜台或代码推断。
- **AAPL，Apple Inc.**：[业绩公告](https://www.apple.com/newsroom/2025/10/apple-reports-fourth-quarter-results/)及
  [发行人财务报表](https://www.apple.com/newsroom/pdfs/fy2025-q4/FY25_Q4_Consolidated_Financial_Statements.pdf)
  第 1、3 页采用截至 2025-09-27 的全年栏，不取单季度数。单位百万美元：净销售 416,161、
  营业利润 133,050、净利润 112,010、经营活动现金流 111,482。四项与
  [SEC 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm)
  第 29、33 页一致。[业绩 8-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000077/0000320193-25-000077-index.htm)
  受理于 2025-10-30 16:30:35、[年报 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/0000320193-25-000079-index.html)
  受理于 2025-10-31 06:01:26（均美东时间）。索引 Accepted 是受理时钟，不能据此声称精确传播时刻。

## SEC 访问边界

原试点 `public/2026-12-13/sources.json` 中 AAPL、MSFT 的四次 403 原样保留，不重复请求。
当前 shell 和运行 worker 没有已指定的 SEC 声明身份，不借用个人邮箱，也不模拟浏览器。
[官方季度公开集](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets)
是按申报批次整理的结构化数据，非发布时钟；本次没有用脚本下载整包，采用官方原披露网页
与发行人 PDF 交叉验证。日常 `--through` 取数若需单独启用 SEC 自动访问，所有者须在本机
自行给调用进程提供 `SEC_USER_AGENT`（主体名、空格、允许向 SEC 披露的真实联系邮箱），
遵守 [SEC Fair Access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)，
使用新的独立输出目录；无需在聊天或 Git 暴露身份。每次调用串行且间隔至少一秒，收到拒绝
即记录该项失败；配置身份不保证解除 403。年度样本命令不使用该身份。

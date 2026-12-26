# V2.5 中报自动补证（仅研究）

本期分母为 2026-12-25 四路命中去重 450 家。新公司 431 家均为窄表，原三家和歌尔分别对照，15 家金融只登记、不执行工业公式；池外腾景不入分母。名单来自研究端只读交接，不是选股条件。新公司按行业轮转取证，不改变排序、工作分配、原冻结和已有人工底稿。

## 已登记环境的运行入口

在 market-tools 仓库运行。下列命令不调用行情供应商、不产生跟踪任务或消息。不要用重跑 value-daily 的方式测试。

```bash
E=user-reset-20260911T120928Z
D=$HOME/work/data/market-tools
B=$D/value-v2/financial/$E/v25
A=$D/value-1af3
cat "$B/active.json" "$B/summary.json"
# 仅处理已就绪原件；已登记字段、底稿不再提取或核算
python3 -m mt1.value_notes --epoch "$E" --seconds 180 --limit 0
# 有网络的有界接续，走原 daily 同一提交函数；同名单元不可重叠
python3 -c 'from mt1.value_inventory import launch_notes; from mt1.value_daily import ROOT; import sys; print(launch_notes(ROOT,sys.argv[1]))' "$E"
journalctl --user -u mt1-value-notes --no-pager -n 8
```

原工作日 16:45 北京时间的 investment-cron-value-daily.timer → mt1_job.py value-daily --with-shadow，原 priority 和 idle 交接后，由 mt1.py 独立提交一次性 systemd-run --no-block。无新定时器；只在 active.json 存在且 pending 非零的协调端提交。不走原 150 次/300 秒通道。独立锁、进程、目录和失败回执。每片 60 次/600 秒，单元硬限 720 秒；只由本机串行请求巨潮，开始时间间隔不少于 5 秒，北京自然日预扣上限 500 次，跨日仍保留间隔。401、403、429 停 24 小时。整片不足时不发新请求。没有主动外发、推送或下单。

仅空目录首次登记（原环境**不要重复**）：`python3 -m mt1.value_notes --epoch "$E" --register "$D/value-97fe/v25-cohort/cohort.json" --seeds "$A/seeds.json" --stocks "$A/stocks.json" --limit 0`。stocks 是巨潮 new/data/szse_stock.json；seeds 按代码登记 doc、source、ann_date、pdf、text、first_seen_at 和旧登记出处，不含答案。已有原件首见依原登记，下载新件后另记首见；不能以公告、文件时间、别件时间补填。缺可靠时钟不能发布数值。原件、工作数据和验证输出只在 data。

## 处理口径

- [巨潮公告查询](https://www.cninfo.com.cn/new/commonUrl?url=disclosure/list/search)：冻结代码和 orgId 每组十家，逐页取截至检索日的公告；按代码、期别和版本筛中文全文，排除摘要、英文版、说明公告等。更正公告无对应新版时列待核，不用旧版补列。保存索引、版本链和 URL。已取件不循环扫站，后续新披露需定向登记，不是持续监控全站更正。
- 协调端 pdftotext -layout 或直接复用已有文本。按可用 CPU、租约、运行环境分发只读文本解析；主机名在逐件回执，远端不请求公开站点。只发三个本地 stdlib 模块和正文，不发人工数值。单项原子落盘，按就绪、提取、核算、发布分别续接。只列账龄、单位或期别不明、合并折旧未拆、无文本层等关系不靠猜测填零。
- 原冻结和本次补证分列，已知三季报另见 latest_statement_period。合并资产负债表 2025-12-31 → 2026-06-30，利润、现金流 2026 年 1–6 月；只取相同期的归档列作对照，非三表齐备门槛。按页序、表名、行、列、币种和原单位保留原值，金额折为元。空项只有明确不适用或可由同列分类合计勾平才排除，保留原空与排除依据。
- 沿用 value_intrinsic.history 的 h1：营业利润 + 利息费用 − 利息收入 − 其他收益 − 投资收益 − 公允变动 − 处置收益；经营税代理为所得税费用/税前利润。历史 FCFF = NOPAT + 现金流补充资料四项折摊 − 现金购建 − 使用权新增 − 经营营运资本变动。使用权增加剥离汇兑，租赁变更和终止分列；应付从总额剔除工程设备并核材料服务款。背书购建只做单列敏感性。CFO 减购建仅为代理。
- 沿用 bridge 的六月账面边界：短借、长借、债券、一年内到期和非流动租赁，流动租赁不再加；核现等、剔除项、少数权益和三项非经营资产。未查明经营留存、分配和公司专属前瞻条件，不输出每股价值。桥与历史缺项分开，折旧计提和补充资料差额单列。

## 回执与验收

`companies.csv` 恰为 450 行，`outside.csv` 单列池外；`groups.csv` 按行业、路线、对照分层，跨路不相加。`audit.md` 中文审计；`history.csv` 可复算历史。每个代码在 companies/ 有状态；workpapers/ 保存原件、证据、勾稽、差异与计算结果。requests.jsonl、errors/、compute-errors/、hosts/、runs/ 为请求、失败、执行记录，失败恢复不覆盖历史。resume.csv 同时列自动接续及需补证的缺列；已解析但字段不齐不会重新下载或重复解析，扫描件无 OCR。原公司包 note_research 与 financial_facts 并列，报告只读 note_audit。

```bash
python3 -m mt1.value_note_review "$B" "$D/value-97fe/independent-002241/isolated-note.json" "$A"
MT1_TRACKING_SCOPE="$HOME/work/investment/reference/tracking-scope.json" \
python3 -m mt1.value_financial_report "$A/replay-$(date +%s)" \
  600276.SH 000568.SZ 600132.SH 002241.SZ 688195.SH 600309.SH 002468.SZ
~/work/homespace/.venv/bin/python -m pytest -q tests/test_value_note*.py
```

review 只在开发对照阶段读取原人工案例及歌尔独立底稿。comparison.csv 对原始核心列、历史、桥、使用权和资本资料逐项列差异与未覆盖。独立手核用另外的 pdftotext -raw 输出和 Decimal，见 data 下 value-1af3/independent.json，不参与运行。消费者回放只写指定的独立新目录，不发布原研究报告。

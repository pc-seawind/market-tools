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

原工作日 16:45 北京时间的 investment-cron-value-daily.timer → mt1_job.py value-daily --with-shadow，原 priority 和 idle 交接后，由 mt1.py 独立提交一次性 systemd-run --no-block。无新定时器；只在 active.json 存在且 pending 非零的协调端提交。不走原 150 次/300 秒通道。独立锁、进程、目录和失败回执。每片 60 次/600 秒，单元硬限 720 秒；只由本机串行请求巨潮，按 5 秒间隔预留请求槽，北京自然日预扣上限 500 次，跨日仍保留间隔。401、403、429 停 24 小时。整片不足时不发新请求。没有主动外发、推送或下单。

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

## 版本与定向补证

无状态变化不重写登记时钟。公司行和审计汇总切换前先归档到 `versions/`，截点读取整版，绝不拿另一版补列。当前底稿取 `companies/<代码>.json` 的 `evidence`，初次 `workpapers/` 不随补证覆盖。旧逐行时钟已丢失时，只有原批回执和队列、索引及失败记录能共同证明的状态才可恢复，`at_basis` 标明是回执截点而非逐行首见。回放命令：

```bash
MT1_TRACKING_SCOPE="$HOME/work/investment/reference/tracking-scope.json" \
python3 -m mt1.value_financial_report "$A/cut-$(date +%s)" 920067.BJ 002768.SZ 600210.SH \
  --note-at '2026-12-26T22:12:40.266629+08:00'
python3 -m mt1.value_note_amend "$B" "$A/r2/changes.json"
```

第二条按变更单号幂等，已执行则返回 `reused=true`。新单格式为 `{"id":"唯一英文单号","items":{"代码":{"base_at":"原公司行at","kind":"payables"}}}`。仅本地登记，沿用原 CPU 调度和单写锁，分项检查点在 `amendments/<id>/`，中断以同一单号续接。新变更须基于当前行，过期目标不能覆盖新版本。

- `payables`：只补未核算的应付拆分，未知其他款不认定为材料服务款。纯采购/服务列示必须两期均与附注合计及合并表勾平，原值仍空，单记排除依据。
- `classify_payables`：只对变更单点名的旧核算底稿，从两期 `ap_operating.components` 派生 `ap_other`、`ap_known_operating`。任一期单列「其他／其它」非零且性质未分，改为冲突待核；原算法「其他全部按经营性处理」的结果原样留在 `conditional_history`，不计历史或兼具数。原字段、提取时间、独立账面桥和旧版不改；不调用解析器或重新计算现金流。已执行单可用 `python3 -m mt1.value_note_amend "$B" "$A/r3/changes.json"` 核对幂等。
- 「材料款及其他」「服务费及其他」是合并金额，不等于独立的「其他」行。保留原行和分类，不拆分、不推断其中的其他为零，也不凭混合行证明没有工程设备款。
- `debt_purchase`：债务购建单列，标注与工程款余额可能重叠，不调现金口径，不作背书替代。
- `identity`：只重试身份识别失败的原件；`replacement`：另附 `document`（同已登记原件字段，含新 doc、公告日、来源、独立首见、PDF 与文本路径），重新识别并仅从新全文生成底稿。明确更正只在补证截点生效，不改变冻结。

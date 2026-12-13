# 持仓外研究：发现、处理与报告

- `parallel-cycle` 在发现结果落盘后、计划绑定或 20/40/60 日收益前，从已冻结的全体记录
  生成价值研究排序，登记 `<state>/research-handoff/<epoch>/value-latest.json`。
  个股正 P/E TTM 对比相同行业正值样本中位数，辅以可比盈利同比、年报 ROE 和同一期
  每股经营现金流对 EPS；估值单项权重最大，缺项按中性排序并明示，不用短期涨跌、
  技术信号、板块热度或短期催化。这是 V1 对照与补位顺序，不能代替对现金流、周期利润、
  行业领先性或实质风险的判断；原 MT11 技术队列及绩效留档不改。
- 晚报及周日 21:00 收口用实际 cron run_id 认领。每轮最多两只：先一项旧复核，
  再一项新发现；单来源时可用两项。仍按原逾期规则让位，不自动重开旧证券。
  同一 run_id 冻结分配与六分钟的研究时限，即使后来登记了新快照；
  后续调度再消费新快照。
- 研究推荐看跨财报周期的长期价值，不等交易签审或价位触发。证据支持判断即可推荐；
  缺项可公开请求信源，不因缺项自动拒绝或降级。缺项影响多大要说清，不能把缺失当优势。
- 新推荐先讲明哪块业务赚钱、价格可能低估哪项经营价值（或高估哪项风险）、证据及反证。
  估值倍数、历史中位数和单季增速只作证据，不能替代这一判断。估值场景是明示假设，不冒充已证实的市场共识。
- 已入账的推荐由 `research-status` 的 `recommendation_watchlist` 和现行 `daily-track`
  消费，逾期仅标复核，不删关注。关注不是持仓、不写外部自选、不启动 MT13 模拟交易。
  技术策略与正式计划仍另走各自契约，不改阈值。

## 操作（工作目录任意）

```bash
MT=/home/emox/work/projects/market-tools/mt1.py
/usr/bin/python3 "$MT" research-work assign --run-id "$RUN" > "$OUT/research-assignment.json"
/usr/bin/python3 "$MT" research-work record --run-id "$RUN" --input "$OUT/verdict.json"
/usr/bin/python3 "$MT" research-work report --run-id "$RUN" --out "$OUT/research-outcomes.json"
```

如续跑，先运行 report，复用已结案或已写处置，不覆写已提交输入。record 期望
`{code,kind,result}`，code 必须在分配里。助手只填写真实判断；作用域、版本与
稳定 request_id 由 CLI 按分配填好。一个标的每轮各最多一次 start、研究结论和任务处置。
同一输入可原样重试，版本冲突须如实报告，不能换 ID 绕过。

`kind: "research"`，`result` 内容：

|结果|字段（共用 reviewer、reviewed_at、reason）|
|---|---|
|watch|state、business_logic、risk、price_condition、invalidation、next_review、milestones、sources；无合理估值时价格条件写清缺口，不把观察当买入|
|recommended|state、business_logic、mispricing_case（可验证的低估理由）、valuation、risk、invalidation、next_review、milestones、missing_information（具体缺什么，确认无缺项才填空数组）；建议写 growth、leadership。实际可得原文附 sources；不强制 price_condition 或交易签审|
|rejected / exited|state、gap_or_exit_basis；rejected 另需 research_outcome=completed_not_qualified、business_logic、risk、sources；曾准入的证伪走 exited|
|pending|state、research_outcome、gap_or_exit_basis、next_action、check_at（未来时点）；有核验材料附 sources|

- `reviewed_at`、`next_review`、`check_at` 用真实带时区时间；节点为
  `{description,at}`，来源为 `{url,path,sha256,published_at,fetched_at}`，取实际原文。
  用真实 reviewer，例如 `investment:<本轮实际 run_id>`。保留已有 episode 的原评估窗口，
  不把近期复核期限当投资期限。推荐可看多个财报周期，再约一个近期复核日。
- 若实质启动后需留检查点，`kind: "task"` 的 result 用原
  [任务契约](research-task-disposition.md) 的 `action:start`（具体 open_gaps、next_action、due）。
  等待/受阻/搁置用原 `wait/block/archive` 或强制复核 `review + decision`；
  排队不记为 start，等待/归档不记为不合格。
- 报告必须附 `research-outcomes.json.md` 的逐股结果，不用“未有新推荐”概括未执行。
  保存分配、原文、结论及原渠道投递回执。真实新观察和非证券任务处置要明确分开。

一次切换可显式用 `research-work register --source <现有真实 parallel-run 路径>` 接上
已完成批次。只在部署执行，不回溯触发，不覆盖更新的登记，不重复跑扫描。回退恢复报告
任务的原 prompt 和对应代码版本，原始计划、研究事件、归档和回执均保留。

## 价值研究独立生产者与公司包

当前首选生产入口是 [value-daily](investment-cron-runtime.md)，不是 parallel-cycle。
旧入口只可接未登记的完整批次，不得覆盖同日或更新的指针。正式分配按 V2 四路全量轮取去重，跳过
已启动、已研究和持仓标的，非持仓积压达到 20 项逾期时优先复核。到期推荐、watch 优先用
既有复核槽位。assignment 的 items[].value_research 附公司研究包（旧判断、主营与同业原文、
实际披露日、盈利预测、现价反推、明确假设下的熊基牛敏感性、负债等风险和证伪问题）。
新研究没有人工结论时字段留缺，原始供应商资料不冒充公告或机构全文；用原 record 入口
按真实证据和责任人写判断，不把机筛命中当推荐。

## 正式队列切换（2026-12-13）

- 原 value-daily --with-shadow 保留命令名。V1 先登记；同 epoch、同日、同来源的
  forward 日批成功才在同一把交接锁下原子发布 research-priority.json。activated_at 是
  真正切换时刻，published_at 是本批发布时刻，frozen_at 不是上线时间。
  新 V1 先到或 V2 异常时继续取上个完整批并标 pending_v1，不拿新 V1 拼旧 V2。
  未激活的旧环境明确显示 V1 未登记 V2；缺件、错批和采集失败不能发布为正常 V2。
- repair → growth → cycle → expectation，各路按代码轮取、首见去重，保留全部理由与风险。
  先扣除旧规则排除项；全部可分配命中耗尽才按同批 V1 原序补位。selection.source 标示
  review、v2、v1_fill_after_v2 或 v1，status 区分 uncovered 和 evaluated_miss。
  非随机覆盖，闲时登记不回填；前十对照和同池前瞻均不按实配名单重建。
- 在 market-tools 下执行 `python3 mt1.py research-work priority v1` 显式持久回退；
  `python3 mt1.py research-work priority v2` 从已完成当前批恢复，不重跑 seed。
  两者都只作用于新 run_id，既有分配、公司包、时限和实录不动。

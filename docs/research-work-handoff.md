# 持仓外研究：发现、处理与报告

- `parallel-cycle` 在发现结果落盘后、计划绑定或 20/40/60 日收益前登记
  `<state>/research-handoff/<epoch>/latest.json`。记录的是候选、数据日与原产物，
  不是投资结论。即使后序失败，此阶段仍可消费。读登记路径，不扫历史目录。
- 晚报及周日 21:00 收口用实际 cron run_id 认领。每轮最多两只：先一项旧复核，
  再一项新发现；单来源时可用两项。仍按原逾期规则让位，不自动重开旧证券。
  同一 run_id 冻结分配与六分钟的研究时限，即使后来登记了新快照；
  后续调度再消费新快照。
- CLI 不替代研究，不改持仓、真实交易、外部自选、策略或阈值。重点研究推荐仍需原
  估值／风险签审，正式计划仍走 `finalize`；MT13 技术信号是另一路。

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
|recommended|同 watch，外加 valuation、risk_signoff 和 valuation_signoff；必须真实完成|
|rejected / exited|state、gap_or_exit_basis；rejected 另需 research_outcome=completed_not_qualified、business_logic、risk、sources；曾准入的证伪走 exited|
|pending|state、research_outcome、gap_or_exit_basis、next_action、check_at（未来时点）；有核验材料附 sources|

- `reviewed_at`、`next_review`、`check_at` 用真实带时区时间；节点为
  `{description,at}`，来源为 `{url,path,sha256,published_at,fetched_at}`，取实际原文。
  用真实 reviewer，例如 `investment:<本轮实际 run_id>`。保留已有 episode 原期限。
- 若实质启动后需留检查点，`kind: "task"` 的 result 用原
  [任务契约](research-task-disposition.md) 的 `action:start`（具体 open_gaps、next_action、due）。
  等待/受阻/搁置用原 `wait/block/archive` 或强制复核 `review + decision`；
  排队不记为 start，等待/归档不记为不合格。
- 报告必须附 `research-outcomes.json.md` 的逐股结果，不用“未有新推荐”概括未执行。
  保存分配、原文、结论及原渠道投递回执。真实新观察和非证券任务处置要明确分开。

一次切换可显式用 `research-work register --source <现有真实 parallel-run 路径>` 接上
已完成批次。只在部署执行，不回溯触发，不覆盖更新的登记，不重复跑扫描。回退恢复两个
既有 cron 的旧 prompt 即停用消费者；原始计划、研究事件、归档和回执均保留。

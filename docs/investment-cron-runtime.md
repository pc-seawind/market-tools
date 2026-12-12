# investment cron：调度与产物交接

- 原 16 项调度不改时点和飞书目标。三项纯脚本在 home-ubuntu 的
  `investment-cron-*.timer` 启动；其 Gateway 同名配置禁用并留作回退，
  其余 13 项由 Gateway 运行。
- 17:00 预筛归档三源原文、候选及可用 HTSC 线索；17:15 radar 读本日已登记路径、
  负责原文核验及研究判断。HTSC 不是一手证据。
- 18:00 持仓跟踪运行已登记的 `mt1_job.py daily-track`，不调用模型；17:30
  thesis 保持 dry-run，并在完成归档后登记原 summary。18:30 晚报通过
  `investment_cron.py evening` 只读本日两个交接；真实缺失与不同采样口径
  按报告原契约处理，不扫旧目录，也不复制或补造 KDJ、成本与技术动作。
- 19:45 T+N 使用明确当日目标；行情失败同日最多再试一次，原有写入幂等
  跳过已成功的 pair。无异常不发消息；原静默任务的异常发送到原群，保留回执。
- 三个脚本任务的 `registered/YYYY-MM-DD.json` 是当日运行终态；
  结果目录按 job 和发生时点唯一，不补跑既有生产结果。
- 价值研究从已登记的发现输入独立排序，晚报和周日收口消费
  [逐股研究交接](research-work-handoff.md)，不等后续绩效核验，不把扫描当完成。
  五份日报/周报从 `research-status.recommendation_watchlist` 展示研究推荐，回复缺口，
  与技术卡、既有交易门槛、实际持仓及外部券商自选分开。
- 早报正文只发布隔夜外盘、大盘判断、重大信号，以及一张逐股预判表。不另发逐股华泰详报。
  早晚报的技术亮点从 MT13 已登记结果用中文提炼，技术原卡、TA 明细及回执只留档。
  晚报消费者登记华泰本次原结果并提供上一份晚间分析指针；作者比较真实结论后用
  docs/mt13/deployment/report-consumers.sh 的 evening-view 子命令生成发布包。
  判断未变只留一句简析和日期，有变只详述差异；前日缺失不假称维持，不重发咨询。
- 前瞻清单在配置发布时集中生成并登记到
  `investment/reference/operations/investment-cron/expected-executions.json`。
  仅覆盖登记的窗口；排程/scope epoch 变更或期满在部署侧更新，不追认历史。
  weekly 索引直接读取归档 manifest，不重新哈希已提交的 blob；
  开发排查可单独调用 `mt1.longitudinal.audit_archived_bytes`。
- 切换/回退：留存完整 Gateway 前态、计划及回执；仅在不临近触发的时段，
  用 Gateway cron lock 比对前态再切换。回退先确认三个本机 timer 停止且没有
  同名运行，再按记录恢复对应 Gateway 定义；不删已有结果，不补跑历史。

## 中长期价值生产与影子观察（2026-12-13）

上述原 16 项时刻、消息和预算不变。home-ubuntu 另接本机无投递的上游
`investment-cron-value-daily.timer`（工作日上海时间 16:45、Persistent），执行
`/usr/bin/python3 mt1_job.py value-daily --with-shadow`。仅本机使用原有行情权限。
安装文件在 docs/deployment/；用 systemctl --user 查看 timer 下个窗口和 service 终态。
只回退新增任务时停用此 timer，保留注册、输入、观察和正式研究历史。

1. SSE 日历取最新收盘日，休市复用该日回执。按日锁和每股断点续跑；
   每秒至多启动 3 个财务请求、并发 4、首轮最多 3 次；此前耗尽的失败项下次只追加
   1 次。常规 sweep 保留原尝试上限。服务上限 7200 秒，3 小时内至多两次启动。
   `sweeps/<日>/summary.json`、`symbols/<代码>.json` 保留旧筛查分母、结构性缺失与失败历史。
   缺 PE 不等于接口失败。实际披露日期区间为 [上个成功交易日, 本次交易日)，含节假日；
   新上市、披露变更才取新财务。数据源失败、截面空、未收齐时不推进指针。
2. 先发布 V1 至 `.cron_state/mt1/research-handoff/<epoch>/value-latest.json`，
   并登记 daily/<日>.json。完整未研究队列保留原顺序。新指针和成功批次不被旧任务覆盖。
   不等技术面板、V2 或晚报。生产者不调用 assign/record，实际的晚报和周日运行才认领。
3. V2 仅在 `~/work/data/market-tools/value-v2`：按日登记 sessions；先冻结
   forward/<epoch>/<日>/selection.json，再分股取证。增强范围：V1 前 12、旧复核前 2、
   推荐及观察、旧组新披露、近七日研报机构覆盖前 10、按代码每日轮转 24。
   初次已有 samples.json 时用既有样本替代轮转；可传 `--seed <已有seed目录>` 复用对应
   panel。详见 [数据说明](value-evidence.md)。部分失败逐股存档并非零退出，不影响 V1。
4. receipt.json 以真实冻结时点登记同一候选范围：V1 正式前十、V2 独立四路全集和等预算
   轮取子集。未增强公司保留在分母中，不视为已研究失败。observations/<日>.json 单列
   发现、启动、推荐、撤回和退出；市场缺日、未到期、未核公司行动均保留缺口。
   reconstruction 命名空间不进入前瞻统计。不会自动发布、晋级或写交易。
5. `python3 -m mt1.value_public --through YYYY-MM-DD --out <独立目录>` 仅试探
   EDGAR 美股 10-K/10-Q 与 USD 事实、HKEXnews 港股公告标题，保留来源和访问失败。
   不混入 A 股。失败非零退出；不增加定时任务。

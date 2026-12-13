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

## 中长期价值生产与研究优先队列（2026-12-13）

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
3. V2 冻结在 `~/work/data/market-tools/value-v2`：按日登记 sessions；先冻结
   forward/<epoch>/<日>/selection.json，再分股取证。增强范围：V1 前 12、旧复核前 2、
   推荐及观察、旧组新披露、近七日研报机构覆盖前 10、[FIFO 每批最多轮转 24](value-coverage.md)，
   优先组不占轮转名额。12/11 首批指定样本不回改；可传 `--seed <已有seed目录>` 复用对应
   panel。详见 [数据说明](value-evidence.md)。部分失败逐股存档并非零退出，不影响 V1。
4. receipt.json 以真实冻结时点登记同一候选范围：V1 对照前十、V2 独立四路全集和等预算
   轮取子集。未增强公司保留在分母中，不视为已研究失败。observations/<日>.json 单列
   发现、启动、推荐、撤回和退出；市场缺日、未到期、未核公司行动均保留缺口。
   reconstruction 命名空间不进入前瞻统计。完整日批由原 CLI 切换[新研究队列](research-work-handoff.md)，不自动发布推荐、晋级或写交易。
5. `python3 -m mt1.value_public --through YYYY-MM-DD --out <独立目录>` 仅试探
   EDGAR 美股 10-K/10-Q 与 USD 事实、HKEXnews 港股公告标题，保留来源和访问失败。
   不混入 A 股。失败非零退出；不增加定时任务。

**12/13 追加修订（原调度不变）**

- 16:45 新批次另存 `coverage.json`，分母、选样偏差和等预算交集见
  [轮转说明](value-coverage.md)。旧冻结批不写回；`observations/<日>.json` 按发现日和证券
  记录 `quarters[]`，`quarter` 指最近已披露期（无披露则为待观察期）。除冻结后的季末，
  还纳入冻结时已结期但尚未公布、有冻结预测的期间，例如元旦后的上一财年。
  合并累计收入、净利润（非归母）按利润表披露日，经营现金流按现金流量表披露日；
  仅有公告日期时次日可见，同日无法证明预测在先，不计兑现差额。两表分次披露时分别判断。
  使用原预测时钟（未单列时沿用批次冻结时钟），只对发布前已冻结且期间、指标、单位、口径
  一致的唯一预测计算差额。保留首次取得的报表，缺表按后续披露补入。
  原 12/11 批仅有部分公司全年利润估算，不反填其他两项，不用全年数抵下一年一季度。
  以后冻结时可用本年已披露累计＋上年剩余期间实际数，逐项留存输入；这是机械参照，
  与分配时的[独立经营情景](value-business.md)及卖方研报分列。
- 18:00 原 `daily-track` 消费同日 `evidence/raw/<日>/membership.json`（成分最后一页可见时点、
  当日上市池，不按是否有价筛选），并读取原 `.cron_state/mt1/forward/issuer-clearances.json`。
  以原事件 ID 登记 `peer_origins`，按证券及核查时间登记 `action_reviews`；
  只向 scope 旁的 `.value-v2.sqlite3` 追加，不修改事件、旧 origins、旧 sessions。
  早、晚、周报沿用 report-cycle 下的 `value-tracking` 和 `research-performance` 两组材料。
- 一次性补录入口：`python3 -m mt1.value_supplements --scope <已登记scope> --membership <上市成分JSON> --out <新回执路径>`。
  无需采集行情、注册研究或重跑跟踪。已有的冻结分组不会更新。按真实登记时间标记重建；
  晚于事件才可见的同业，只以首见后的实际个股可用收盘起算，并保留原事件自己的观察起点。
  撤回与退出分别单列。计算剔除自身的等权不复权两端变动，缺任一成员价格只列覆盖，
  不冒充官方指数；还没到收盘不填零。
- 可改用 `--clearances <文件>` 附加有来源的核查。沿用 MT11 证券→核查记录，要求 code、
  start_date、end_date、checked_at、sources、listing_status=listed、
  suspension_status=none_verified、actions_status=none_verified。只取最新相交记录，
  须覆盖完整区间且核查不早于终点收盘。价格或因子缺口、因子变化、核查不全不计费用后净情景。
  仅按冻结费用契约估算，不等于实盘成交或含红利总收益。
- 港美已存标题到年报、发行人原件、SEC 访问限制及提取命令见[独立试点](value-public.md)。

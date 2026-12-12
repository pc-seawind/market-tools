# 公司研究包：独立经营情景

入口为既有 `mt1.value_shadow.company_pack`，由 `research-work assign` 调用。原研究判断、
`valuation_model` 历史敏感性和 `independent` 机械外推均保留。新增 `operating_case`
使用单独的经营假设，不读卖方估算或历史估值倍数，不用于排名、不改研究事件。

**输入**：研究人员在分配前按价格截面登记一份底稿
`~/work/data/market-tools/value-v2/business/<scope_epoch>/YYYY-MM-DD/<code>.json`。
仅取当批路径；无底稿标明 not_registered，未取得收盘价为 missing_price。
同一 run_id 的既有分配不重新装配。底稿登记时间不是价格日，后补底稿不得追记原冻结预测。
实际的业务判断、竞争优势、错价分析、证伪条件、复核日仍由 investment 决定；
材料内的复核提议不登记为任务。

## 显式追加

在 market-tools 目录执行。以下用已获授权的两份底稿示例；登记人须明确采用这些
演示假设作为研究资料，不将其当作投资域签审的结论。

```bash
set -e
scope="$HOME/work/investment/reference/tracking-scope.json"
inputs="$HOME/work/data/market-tools/value-v2/revision-2/business/isolated/business/user-reset-20260911T120928Z/2026-12-11"
for code in 920067.BJ 002241.SZ; do
  python3 -m mt1.value_business register --scope "$scope" --asof 2026-12-11 --input "$inputs/$code.json"
done
```

此入口使用与分配器相同的 `value_daily.ROOT`，从 scope 读取 epoch，从底稿读取 code。
首次写入前要求三类经营实绩均有可定位的披露日期、原链接、摘录，使用指定截面的
`forward/<epoch>/<日期>/evidence.json` 中的实际收盘价核对三种经营假设能否计算。
不调行情或研报接口。首次发布返回 `registered`；相同 epoch、价格日、证券再次提交
返回 `already_registered` 和首份登记的路径与时间，**不会采用替换稿**。

`value_research.operating_case.registration` 保留实际 `registered_at`、价格日、
输入路径和研究用途，`source_material.recorded_at` 仍是原制表时间。制表和登记
可以晚于价格日。只有新分配读取新增底稿，不更改既有分配、发现组预测或兑现差额。

## 底稿字段

- `recorded_at` 是真实制表时间，`sources[]` 逐项列文件名、原链接、日期、页码及摘录，
  `facts` 中的 source 为该数组从零开始的序号。所有金额为人民币元，比例用小数。
- `facts.ytd`：合并年初至今的 end_date（YYYYMMDD）、revenue、n_income_attr_p（归母）。
  `facts.shares.count` 为披露股本。实验仅针对自然年财务期。
- `facts.driver.kind=units`：披露的 units、sales、cost 为同一业务和期间。
  情景给 volume_factor、price_factor、unit_cost_factor，分别作用于披露数量、
  平均售价和平均单位成本；另给其他业务余期收入 other_sales 与毛利 other_gross。
- `facts.driver.kind=projects`：披露的 orders_cny 仅作合同规模参照，余期收入为该数
  乘以情景 recognition_factor，毛利按 gross_margin 计算。注明订单时点、含税与验收
  口径限制；不能把在手订单总额直接加到累计收入。
- `scenarios.bear/base/bull` 各自给经营参数及 gross_to_parent_drag（毛利到归母的净扣减率，
  含费用、税、少数股东与其他损益）、incremental_shares（新增稀释股数）、
  distributable_fraction（正常利润可分配比例）、cost_of_equity、growth，并在底稿说明依据。
  余期归母＝毛利－收入×扣减率；全年＝已披露累计＋余期，不重复计入已披露季。
- 将全年归母作为下一正常年度利润代理，直接估算权益价值＝正常归母×可分配比例÷
  （股权成本－永续增速）。不从企业价值转换，不重复减债。现价反推时先解所需全年归母，
  再扣除累计归母，按各情景其他变量不变解余期所需销量或验收系数。边际贡献非正不反推量。
  正利润才资本化；每股价值按稀释后股数计，安全边际＝1－现价/正情景价；任一价格缺失
  不生成完整区间。实验参数非市场一致预期、目标价或投资判断。

## 隔离实样（2026-12-13 取证，价格日 2026-12-11）

`~/work/data/market-tools/value-v2/revision-2/business/` 下的 `isolated/business/`
保存两份输入，`pack-*.json`、`receipt.txt` 保存输出，`sources/` 留存披露原件。
该轮隔离验证只读使用已冻结研究池与行情，调用实际分配函数及公司包函数；
原验证不等于默认路径已登记，后续显式追加以独立的 `registered_at` 为准。

- 歌尔股份：按[2025 年报](https://static.cninfo.com.cn/finalpage/2026-04-24/1225160177.PDF#page=15)
  的电子元器件收入、成本及混合销量建立量价基准，接[前三季合并报表](https://static.cninfo.com.cn/finalpage/2026-10-24/1225619737.PDF#page=9)
  和[权益分派公告股数](https://static.cninfo.com.cn/finalpage/2026-10-27/1225626226.PDF)。
  [工信部生产数据](https://www.miit.gov.cn/gxsj/tjfx/dzxx/art/2026/art_92806ace120f403b8c87cb703721520f.html)
  与[信通院国内出货](https://gma.caict.ac.cn/plat/news/caict-release-china-mobile-phone-market-analysis-report-december-2025)
  提供手机产业供需背景。前者网页正文可核，本机直接下载为 403。生产含外销，国内出货
  不是全部需求；不相减推库存，不直接外推公司份额。未取得行业价差。
- 华晟智能：[招股说明书](https://dataclouds.cninfo.com.cn/sjother2/documents/2026/2026-11-09/e2e2cfc9e5c8129609b2820573a367dc.pdf#page=30)
  的期末订单、期间毛利率和前三季累计值支持项目验收测算。按超额配售全额行使做稀释压力，
  不推定实际行使。未覆盖行业全量订单和价差；保留已登记的杠杆风险。

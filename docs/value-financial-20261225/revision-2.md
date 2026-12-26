# 第二次交付：跨日中断与采集状态

基线 `700261c`，修复 `293400b`、`eda5201`。[逐次隔离回执](revision-2-receipts.json)由两版的游标、原始页、目录、公司包和原报告生成。下列 1 月日期都是隔离样本。未调用真实供应商、未申请额外额度、未重跑远端或生产批、未推送报告。

## 1. 已写页在次日接续

在 `income` 第一页原子写入后、登记前抛出 `KeyboardInterrupt`。不重入 1/05，直接走 `recover → freeze → 1/06 value-idle`。表内是两天合并的模拟外调 offset，不是文件访问次数。

| 1/05 入口 | 原页 | 修复前 | 修复后 | 修复后两日总请求分别计数（含其他接口） |
|---|---|---|---|---|
| idle | 完整 | 0, 0 | 0 | 1、4 |
| supplement | 完整 | 0, 0 | 0 | 1、4 |
| idle | 还有下一页 | 0, 0 | 0, 1 | 1、5 |
| supplement | 还有下一页 | 0, 0 | 0, 1 | 1、5 |

四种情况均保留原始第一页路径和首见时钟 `2026-01-06T09:00:00+08:00`。分页时第二天的第 5 次调用取下一页，不再是重复取首页。仅靠计数看不出这个差别。

原来主批 `recover` 只收覆盖任务，追加任务只读当天进度。现在 [空闲写入者](../../mt1/value_financial_archive.py) 通过目录登记的 `active_side` 读取上一笔 `selection + progress.pending`，在采纳新披露版本前收取已落盘页。已进目录但游标未写时只推进原断点，不重复加行、计费或移走首见。未落盘的沿原任务接续，受当批剩余额度约束。行情分页保留原价格日。主批不承担补采网络请求。

## 2. 报告按可见时间区分当前与历史

| 模拟故障 | 基线 | 修复后 |
|---|---|---|
| 1/06 请求 `dividend(imp_ann_date=20260105)` 失败 | 只报失败 0 家 | 截面未恢复 1，列接口、实施日和错误；逐股失败仍为 0 |
| 1/07 上述实施日重采成功 | 无此事件记录可见 | 截面未恢复 0，历史失败 1、已恢复 1 |
| 1/05 逐股分红失败；1/06 同股成功 | 仍报失败 1 家，旧错误仍为缺项 | 逐股失败 1→0；历史失败 1、已恢复 1，当前缺项移除旧错误 |

原来日期错误没有对应公司行；逐股则把任何历史失败都当成当前失败。现在按接口和请求对象（代码、行情日或实施日）分别处理：

- 公司包 `financial_facts.collection` 为该股请求，`sections` 为独立截面；报告 `financial_audit` 内两者按 `before/after` 给出。各自的 `failed`、`paginated`、`history` 分别记录当前未恢复、未完分页和逐次失败。历史保留失败时间和错误，恢复另记 `recovered_at/recovered_path`。
- 逐股计数以公司为分母，截面按请求对象单列。实施日即使返回同股的行也不能解除该股历次分红请求的失败。仅看到后续请求第一页不算完整恢复。按原截点重读，恢复前看不到恢复记录。
- 两类场景各自沿原 `company_pack → value_material → report_sections` 读取三天，每天读冻结和增补两个时点；修复后 6 份报告回执均为 `not_published=true`。修复前后合计 12 份。

## 复现与交付范围

在项目目录运行以下隔离测试。新增 22 项：中断接续 18 项，采集状态 4 项。原始 6 个复现场景在基线全部失败，在修复版全部通过。含新增用例的相关回归共 217 项通过。

```bash
cd ~/work/projects/market-tools
T=~/work/homespace/.venv/bin/python
"$T" -m pytest -sq tests/test_value_archive_recovery.py tests/test_value_collection_status.py
"$T" -m pytest -q tests/test_value*.py tests/test_research_observations.py tests/test_research_work.py
```

本机 `~/work/data/market-tools/value-97fe/r2/` 保留 `repro-before.log`、`repro-after.log`、`regression.log`、`receipts.json` 和 `repro-after/` 下的隔离原报告与公司包。

[首批真实回执及数据边界](README.md)沿用不变。12/25 冻结池 5,435 家、命中 450 家、110 个行业；实采 30 家新公司、23 个行业，另补 5 家，130+20 次、156.300 秒。三表列齐 35 家，历史 FCFF 3 家，前瞻仅重啤。714 家待齐列、745 家待分红史，两组可重叠；正常空闲批在覆盖用掉 148 次时仅余 2 次。附注待逐项取证，未来自然调度不计作本次实绩。

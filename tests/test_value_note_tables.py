"""自由生成小表；不依赖公司代码、手工样本、联网或磁盘原件。"""

from mt1.value_note_tables import extract


GROUP = "七、合并财务报表项目注释\n"
CF = """（1）现金流量表补充资料
单位：万元 币种：人民币
补充资料                本期金额         上期金额
固定资产折旧、油气资产折耗
\f某某股份有限公司2026 年半年度报告
                          100.25           6.00
生产性生物资产折旧
使用权资产摊销              (2.1)          0.80
无形资产摊销                0.00           0.30
长期待摊费用摊销                           6.99
经营活动产生的现金流量净额  －25.55          5.30
"""


def test_supplement_columns_scope_blank_negative_and_explicit_zero():
    wrong = CF.replace("100.25", "30.04")
    assert not extract(wrong)["cells"]
    c = extract(wrong + GROUP + CF + "十九、母公司财务报表主要项目注释\n" + wrong)["cells"]
    fa = c["depr_fa_coga_dpba"]
    assert (fa["page"], fa["label_page"], fa["unit"], fa["raw"], fa["value"]) == (
        3, 2, "万元", "100.25", 1002500
    )
    assert c["use_right_asset_dep"]["value"] == -21000
    assert c["amort_intang_assets"]["value"] == 0
    assert c["lt_amort_deferred_exp"]["value"] is None
    assert not c["lt_amort_deferred_exp"]["excluded"]
    assert c["supplement_cfo"]["value"] == -255500
    for unit in ("美元", "人民币千克"):
        assert not extract(GROUP + CF.replace("万元", unit))["cells"]
    assert not extract(GROUP + CF.replace("人民币", "美元"))["cells"]


def test_excluded_requires_express_na():
    excluded = "28、长期待摊费用\n□适用 √不适用\n"
    c = extract(GROUP + excluded + CF)["cells"]
    v = c["lt_amort_deferred_exp"]
    assert v["value"] is None and v["excluded"] and "不适用" in v["evidence"]


AP = """应付账款列示
单位：元
项目               期末余额               期初余额
应付材料款           250.00                 360.00
设备款             1,222.00               2,000.10
                     42 / 120
\f某某股份有限公司2026年半年度报告
工程款                20.35                  12.30
其他                   1.00                   0.00
合计               1,493.35               2,372.40
"""


def test_payables_cross_page_subtotals_and_conflict():
    parsed = extract(GROUP + AP)
    c = parsed["cells"]
    assert not parsed["conflicts"]
    assert c["ap_operating"]["value"] == 251
    assert c["ap_project"]["value"] == 1242.35
    assert c["opening.ap_project"]["value"] == 2012.40
    assert [p["page"] for p in c["ap_project"]["components"]] == [1, 2]
    bad = extract(GROUP + AP.replace("2,372.40", "2,372.41"))
    assert bad["conflicts"] and "opening.ap_project" not in bad["cells"]
    assert "ap_project" not in extract(GROUP + AP.replace("工程款", "一年以上"))["cells"]
    assert "ap_project" not in extract(GROUP + AP.replace("设备款", "工程设备及材料款"))["cells"]


ROU = """(1) 使用权资产情况
单位：元
项目           土地        厂房          合计
一、账面原值
1.期初余额     80.00       80.00       160.00
2.本期增加金额 －2.00      26.00        24.00
（1）新增租赁              25.00        25.00
（2）租赁变更               1.00         1.00
（3）外币报表折算差额 -2.00            -2.00
3.本期减少金额             10.00        10.00
（1）到期或提前终止         9.00         9.00
（2）汇率变动               1.00         1.00
4.期末余额     78.00       96.00       174.00
二、累计折旧
2.本期增加金额  5.00        6.00        11.00
（1） 计提      4.00        7.20        11.20
三、减值准备
（1）计提       7.00        9.00        16.00
"""


def test_rou_original_addition_fx_modification_termination_and_depreciation():
    c = extract(GROUP + ROU)["cells"]
    assert c["rou_net"]["value"] == 26
    assert c["rou_fx"]["value"] == -2
    assert c["rou_fx_reduction"]["value"] == 1
    assert c["rou_termination"]["value"] == 9
    assert c["rou_accrued"]["value"] == 11.2
    bad = extract(GROUP + ROU.replace("外币报表折算差额", "其他"))
    assert bad["conflicts"] and "rou_net" not in bad["cells"]


def test_payments_and_current_lease_are_distinct():
    text = """43、一年内到期的非流动负债
单位：元
项目                   期末余额         期初余额
1 年内到期的租赁负债     32.00            31.00
一年内到期的预计负债     12.00            11.00
合计                     44.00            42.00
47、租赁负债
单位：元
项目                   期末余额         期初余额
租赁付款额              100.00            97.00
减：未确认融资费用       -5.00            -6.00
一年内到期的租赁负债    -32.00           -31.00
合计                     63.00            60.00
公司本期票据背书金额为 900.00 元，用于支付材
料款项 500.00 元，支付购置固定资产款项 400.00 元。
"""
    c = extract(GROUP + text)["cells"]
    assert c["current_lease"]["value"] == 32
    assert c["current_provision"]["value"] == 12
    assert c["lease_total"]["value"] == 63
    assert c["lease_unrecognized"]["value"] == -5
    assert c["noncash_purchase"]["value"] == 400


def test_restricted_cash_total_does_not_duplicate_details():
    text = """（6） 不属于现金及现金等价物的货币资金
单位：千元
项目                 本期金额                 上期金额               理由
银行存款             10.50                    6.00
其中：定期存款利息   10.50                    6.00                 流动性受限
其他货币资金          2.00                    4.00                 保证金
其他货币资金                                  1.00                 冻结款
合计                 12.50                   11.00
"""
    c = extract(GROUP + text)["cells"]
    assert c["excluded_total"]["value"] == 12500
    assert sum(v["value"] for k,v in c.items() if k.startswith("excluded_cash.")) == 12500
    assert "定期存款利息" in c["excluded_cash.1.银行存款"]["evidence"]


def test_statement_unit_date_columns_and_combined_depreciation():
    text = """财务报表及附注的单位为：千元
（五）合并财务报表主要项目注释
（1）现金流量表补充资料
截至 2026 年 6 月 30 日     截至 2025 年 6 月 30 日
  止 6 个月期间               止 6 个月期间
1、将净利润调节为经营活动现金流量：
固定资产折旧、投资性房地产折旧
               1,200         900
及使用权资产摊销
无形资产摊销      35          22
"""
    c = extract(text)["cells"]
    assert c["combined_depreciation"]["value"] == 1200000
    assert c["amort_intang_assets"]["value"] == 35000
    assert "depr_fa_coga_dpba" not in c and "use_right_asset_dep" not in c


def test_exchange_only_rou_addition_is_derived_zero_not_missing():
    text = """（1）使用权资产情况
单位：元
项目             土地        合计
一、账面原值
2.本期增加金额   -66.00     -66.00
（1）汇率变动    -66.00     -66.00
3.本期减少金额
二、累计折旧
"""
    c = extract(GROUP + text)["cells"]
    assert c["rou_net"]["value"] == 0
    assert c["rou_fx"]["value"] == c["rou_additions"]["value"] == -66
    assert "rou_net" not in extract(GROUP + text.replace("-66.00", ""))["cells"]

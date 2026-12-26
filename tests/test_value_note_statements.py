"""小型合成片段，数字与已登记人工底稿无关。"""

from mt1.value_note_statements import extract


BS = """合并资产负债表
2026 年 06 月 30 日
单位：元 币种：人民币
项目               期末余额              期初余额
"""
PL = """3、合并利润表
单位：万元
项目              2026年半年度          2025年半年度
"""
CF = """合并现金流量表
单位：元
项目             2026 年半年度         2025 年半年度
"""


def test_same_name_scope_signed_scaled_and_prior_flow_not_opening():
    rows = extract(PL + """一、营业总收入       8.00        9.00
其中：营业收入         5.00        6.00
利息收入              3.00        3.00
财务费用              0.30        0.40
其中：利息费用        0.90        0.80
利息收入              0.60        0.40
投资收益（损失以“-”号
\f填列）               （1.20）        0.10
其中：对联营企业和合营企业的投资收益     4.01       3.20
三、营业利润          −2.40       8.60
（一）基本每股收益(元/股)    -0.004      0.005
4、母公司利润表
单位：元
项目          2026 年半年度       2025 年半年度
投资收益          900.00       300.00
""")
    c = rows["cells"]
    assert not rows["conflicts"]
    assert c["fin_exp_int_inc"]["value"] == 6000
    assert c["invest_income"]["value"] == -12000
    assert c["invest_income"]["raw"] == "（1.20）"
    assert c["invest_income"]["unit"] == "万元"
    assert c["invest_income"]["page"] == 2
    assert c["operate_profit"]["value"] == -24000
    assert c["basic_eps"]["value"] == -0.004
    assert "opening.invest_income" not in c


def test_blank_zero_only_opening_and_subtotals_exclude_children():
    rows = extract(BS + """货币资金              70.00               45.00
交易性金融资产                            21.00
其他应收款            30.00               40.00
其中：应收股利        15.00               35.00
应收票据               0.00                0.00
合同资产
流动资产合计         100.00              106.00
应付账款              20.00               35.00
应付票据
流动负债合计          30.00               50.00
""")
    c = rows["cells"]
    assert c["notes_receiv"]["value"] == 0 and not c["notes_receiv"]["excluded"]
    assert c["trad_asset"]["value"] is None and "勾平" in c["trad_asset"]["excluded"]
    assert c["opening.trad_asset"]["value"] == 21
    assert c["opening.contract_assets"]["excluded"]
    assert c["notes_payable"]["value"] is None and not c["notes_payable"]["excluded"]


def test_never_shift_blank_to_adjacent_row_or_equity_investment_detail():
    result = extract(PL + """营业总收入        100.00        90.00
营业总成本        80.00         70.00
投资收益（损失以“-”号填列）
其中：对联营企业和合营企业的投资收益       5.00        6.00
资产处置收益
三、营业利润        20.00        20.00
""")
    c = result["cells"]
    assert c["invest_income"]["value"] is None and c["invest_income"]["excluded"]
    assert c["asset_disp_income"]["value"] is None and c["asset_disp_income"]["excluded"]
    assert "fin_exp_int_inc" not in c


def test_layout_split_label_offset_values_and_reversed_periods():
    c = extract(CF + """经营活动产生的现金流
                      700.00       800.00
量净额
购建固定资产、无形资产和其       900.00
                                         910.00
他长期资产支付的现金
""" + BS.replace("期末余额              期初余额", "期初余额              期末余额") + """一年内到期的非流动
七、43
负债             80.00         21.00
实收资本（或股本）       150.00        250.00
""")["cells"]
    assert c["n_cashflow_act"]["value"] == 700
    assert c["c_pay_acq_const_fiolta"]["value"] == 900
    assert c["non_cur_liab_due_1y"]["value"] == 21
    assert c["opening.non_cur_liab_due_1y"]["value"] == 80
    assert c["capital"]["value"] == 250
    assert "total_share" not in c


def test_duplicate_nonempty_is_a_conflict():
    result = extract(BS + """应付账款              20.00            30.00
应付账款              10.00            30.00
""")
    assert len(result["conflicts"]) == 1
    assert "应付账款" in result["conflicts"][0]
    conflict = result["cells"]["acct_payable"]
    assert conflict["value"] is None and not conflict["excluded"]
    assert [x["value"] for x in conflict["alternatives"]] == [20, 10]


def test_do_not_mix_period_currency_or_unknown_unit():
    text = (BS.replace("06 月", "09 月") + "货币资金   10.00    20.00\n"
            + BS.replace("人民币", "美元") + "应付账款   10.00    20.00\n"
            + PL.replace("万元", "美元") + "营业利润  10.00   20.00\n"
            + CF.replace("半年度", "第三季度") + "期末现金及现金等价物余额  10.00   20.00\n")
    assert not extract(text)["cells"]


def test_dual_panel_balance():
    c = extract("""合并资产负债表
2026年6月30日    单位：元
项目   期末余额  期初余额       项目    期末余额   期初余额
流动资产：                     流动负债：
货币资金    7.00     1.00     短期借款    2.00    3.00
""")["cells"]
    assert c["money_cap"]["value"] == 7
    assert c["opening.st_borr"]["value"] == 3


def test_shared_thousand_unit_and_six_month_header():
    c = extract("""财务报表及附注的单位为：千元
1、合并资产负债表
资产     附注七      2026年6月30日    2025年12月31日
货币资金      1         1,105         2,123
2、合并利润表
            截至2026年       截至2025年
             6月30日止        6月30日止
    附注七    6个月期间         6个月期间
投资(损失)/收益    10         (1,022)      250
4、合并现金流量表
              截至2026年       截至2025年
                6月30日止        6月30日止
      附注七    6个月期间         6个月期间
购建固定资产、无形资产和其他长期资产支付的现金   882      876
5、公司现金流量表
购建固定资产、无形资产和其他长期资产支付的现金   772      776
""")["cells"]
    assert c["money_cap"]["value"] == 1105000
    assert c["opening.money_cap"]["value"] == 2123000
    assert c["invest_income"]["value"] == -1022000
    assert c["c_pay_acq_const_fiolta"]["unit"] == "千元"
    assert c["c_pay_acq_const_fiolta"]["value"] == 882000


def test_subsidiary_line_wrap_does_not_overwrite_parent_investment_income():
    out = extract(PL + """投资收益（损失以“-”号填列）   3.41    8.95
其中：对联营企业和合营企业的
投资收益                      2.45    3.14
""")
    assert out["cells"]["invest_income"]["value"] == 34100
    assert not out["conflicts"]


def test_conflicting_unit_on_continuation_not_rescaled_silently():
    out = extract(BS + """应付账款     3.22        3.42
\f单位：千元
应付职工薪酬    3.23       4.50
""")
    assert out["cells"]["acct_payable"]["value"] == 3.22
    assert "payroll_payable" not in out["cells"]
    assert "续表单位" in out["conflicts"][0]


def test_restated_opening_header_above_current_end():
    out = extract("""合并资产负债表
单位：元
                            2025 年 12 月 31 日
项目   附注   2026 年 6 月 30 日
                                 （重述）
应收账款    1     3.00            18.95
""")["cells"]
    assert out["accounts_receiv"]["value"] == 3
    assert out["opening.accounts_receiv"]["value"] == 18.95
    assert "重述" in out["opening.accounts_receiv"]["column"]


def test_bse_heading_and_standalone_rmb_unit():
    balance = BS.replace("合并", "（一）合并") + "货币资金           80.40             60.30\n"
    cash = """（五）合并现金流量表
2026年1-6月
人民币千元
附注五    2026年1-6月    2025年1-6月
经营活动产生的现金流量净额     15.80      16.90
"""
    cells = extract(balance + cash)["cells"]
    assert cells["opening.money_cap"]["value"] == 60.3
    assert cells["n_cashflow_act"]["value"] == 15800

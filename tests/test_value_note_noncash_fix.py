"""凭合并补充表分栏取数，债务购建与票据背书、期末工程应付不可混加。"""

from mt1.value_note_calculation import CORE, calculate
from mt1.value_note_tables import _debt_purchase, _rows, extract

GROUP = "七、合并财务报表项目注释\n"
CF = """（1）现金流量表补充资料
单位：万元 币种：人民币
补充资料                 本期金额                     上期金额
经营活动产生的现金流量净额  30.00                      20.00
\f甲股份有限公司2026年半年度报告
2．不涉及现金收支的重大投资和筹资活动：
以债务购建固定资产           2.50                       6.00
3．现金及现金等价物净变动情况：
"""


def test_debt_purchase_cross_page_and_ap_overlap():
    ap = """应付账款列示
单位：元
项目                期末余额             期初余额
应付采购款           120.00               190.00
应付工程款         25,000.00            2,000.00
合计               25,120.00            2,190.00
"""
    c = extract(GROUP + ap + CF)["cells"]
    d = c["noncash_debt_purchase"]
    assert (d["raw"], d["value"], d["unit"], d["column"]) == ("2.50", 25000, "万元", "本期金额")
    assert (d["header_page"], d["page"], d["line"]) == (1, 2, 3)
    assert d["overlap_with"] == "ap_project" and "应付工程款" in d["note"]
    assert "noncash_purchase" not in c


def test_debt_purchase_scope_empty_and_zero():
    absent = CF.replace("2.50", "    ")
    wrong = GROUP + absent + "十九、母公司财务报表主要项目注释\n" + CF
    assert "noncash_debt_purchase" not in extract(wrong)["cells"]
    assert "noncash_debt_purchase" not in extract(GROUP + CF.replace("人民币", "美元"))["cells"]
    zero = CF.replace("2.50", "0.00").replace("2．", "2、")
    assert extract(GROUP + zero)["cells"]["noncash_debt_purchase"]["value"] == 0


def test_only_debt_gap_added_without_changing_cash_flow_or_bills():
    cells = {k: dict(value=1) for k in CORE}
    cells["noncash_purchase"] = dict(value=7)
    data = dict(cells=cells, conflicts=[])
    before = calculate(data)["history"]
    old = dict(cells)
    _debt_purchase(list(_rows(GROUP + CF)), cells)
    assert set(cells) - set(old) == {"noncash_debt_purchase"}
    assert all(cells[k] == v for k, v in old.items())
    assert "overlap_with" not in cells["noncash_debt_purchase"]
    after = calculate(data)["history"]
    assert after["fcff"] == before["fcff"]
    assert after["fcff_after_bills"] == before["fcff"] - 7

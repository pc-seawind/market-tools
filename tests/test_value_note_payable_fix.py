"""应付账款列示：只补附注，不以未知余额替代购建。"""

import pytest

from mt1.value_note_tables import extract, extract_payables


HEAD = """七、合并财务报表项目注释
（1） 应付账款列示
单位：元 币种：人民币
项目                     期末余额                       期初余额
"""


def balances(end, opening):
    return {
        p + "acct_payable": dict(value=v, table="合并资产负债表", evidence="应付账款")
        for p, v in (("", end), ("opening.", opening))
    }


def test_purchase_of_long_lived_assets_reconciles_to_cost_and_goods():
    text = HEAD.replace("元 ", "万元 ") + """应付材料商品服务采购货款   80.20        70.50
应付费用                    4.30         5.50
应付长期资产购置款          7.50         6.10
合计                       92.00        82.10
"""
    main = balances(920000, 821000)
    delta = extract_payables(text, main)
    assert delta == extract(text, main)
    assert not delta["conflicts"]
    c = delta["cells"]
    assert c["ap_project"]["raw"] == "7.50"
    assert c["ap_project"]["value"] == 75000
    assert c["opening.ap_project"]["value"] == 61000
    assert c["opening.ap_project"]["column"] == "期初余额"
    assert c["ap_operating"]["value"] == 845000
    assert c["opening.ap_operating"]["value"] == 760000
    assert [x["row"] for x in c["ap_operating"]["components"]] == ["应付材料商品服务采购货款", "应付费用"]


def test_cross_page_blank_project_is_not_a_zero_or_a_second_opening_item():
    text = HEAD + """材料款                  140.50                          153.50
设备款                   18.80                           20.70
广告费                    0.00                            2.50
其他                      0.10                            1.01
工程款                    4.20
                96
\f股份有限公司 2026 年半年度报告全文
合计                    163.60                          177.71
"""
    delta = extract_payables(text, balances(163.6, 177.71))
    assert not delta["conflicts"]
    c = delta["cells"]
    assert c["ap_total"]["page"] == 2
    assert c["ap_project"]["value"] == 23
    assert c["opening.ap_project"]["row"] == "设备款"
    assert c["opening.ap_project"]["value"] == 20.7
    blank = c["opening.ap_blank.工程款"]
    assert blank["page"] == 1 and blank["value"] is None and not blank["excluded"]
    assert blank["raw"] == "" and blank["column"] == "期初余额" and "4.20" in blank["evidence"]
    assert c["ap_known_operating"]["components"][1]["raw"] == "0.00"
    assert c["opening.ap_known_operating"]["value"] == 156
    assert c["opening.ap_other"]["value"] == 1.01
    assert "性质未明" in c["ap_operating"]["row"]


PURE = HEAD + """应付货款及服务费       50.20       40.11
合计                   50.20       40.11
"""


def test_goods_and_services_only_require_both_consolidated_balances():
    main = balances(50.2, 40.11)
    delta = extract_payables(PURE, main)
    assert delta == extract(PURE, main)
    for prefix in ("", "opening."):
        v = delta["cells"][prefix + "ap_project"]
        assert v["value"] is None and v["raw"] == "" and v["excluded"]
        assert [x["row"] for x in v["components"][:-1]] == ["应付货款及服务费", "合计"]
        assert v["components"][-1] == main[prefix + "acct_payable"]
    for source in ({}, balances(None, 40.11), balances(50.20, 40.10)):
        c = extract_payables(PURE, source)["cells"]
        assert "ap_project" not in c and "opening.ap_project" not in c


@pytest.mark.parametrize("label", ["应付账款", "账龄1年以内", "其他", "材料及设备款", "应付其他服务费"])
def test_undifferentiated_or_mixed_rows_do_not_prove_no_project(label):
    text = PURE.replace("应付货款及服务费", label)
    c = extract_payables(text, balances(50.2, 40.11))["cells"]
    assert "ap_project" not in c and "opening.ap_project" not in c


def test_other_and_agreeing_total_are_not_evidence_of_zero_project():
    text = PURE.replace("合计", "其他                     2.00        1.00\n合计")
    text = text.replace("合计                   50.20       40.11", "合计      52.20     41.11")
    c = extract_payables(text, balances(52.2, 41.11))["cells"]
    assert c["ap_other"]["value"] == 2
    assert "ap_project" not in c and "opening.ap_project" not in c


def test_unassigned_amounts_are_not_evidence_of_blanks():
    text = PURE.replace("合计", "工程款       3.00    4.00    5.00\n合计")
    c = extract_payables(text, balances(50.2, 40.11))["cells"]
    assert not any(k.endswith(("ap_project", "ap_blank.工程款")) for k in c)

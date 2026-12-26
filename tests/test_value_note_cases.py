"""手算复核：直接取披露的材料/服务款和租赁总额，区别于生产路径的扣除法。"""

from copy import deepcopy

import pytest

from mt1.value_intrinsic_data import DATA
from mt1.value_note_cases import B, H, L, T, notes_for


def yuan(value):
    return pytest.approx(value, abs=0.005, rel=0)


def test_hengrui_half_cash_flow_and_claims():
    n, = notes_for(H)
    h, b = n["history"], n["bridge"]
    # p137 应付材料/服务采购款，不含工程；合同负债仅取p75流动部分
    start = (5146562124 + 132124343.32 + 630721780.54 + 1056558368.54
             + 2878412496.88 - 1994826515 - 1912553216.24 - 6544072.74)
    end = (4920299209.76 + 53360805.09 + 1272661810.81 + 1149850704.56
           + 2993971049.37 - 1740833252.63 - 949214435.81 - 4185125.14)
    assert h["start_wc"] == yuan(start)
    assert h["end_wc"] == yuan(end)
    assert h["delta_wc"] == yuan(1765455456.71)
    assert h["ebit"] == yuan(3427505651.89)
    op = 3427505651.89 * (1 - 487135047.96 / 4952417467.84)
    assert h["nopat"] == yuan(op)
    assert h["fcff"] == yuan(op + 535512724.79 - 1577505322.86 - 9600140.34 - (end - start))
    assert h["fcff_after_bills"] == yuan(-429386182.40)
    # p141 租赁付款总额扣未确认融资费用，已含一年内到期
    assert b["net_debt"] == yuan(69682354.39 - 1698652.50 - 38031524933.81)
    assert b["nonop"] == yuan(908017236.88)
    assert b["nci"] == yuan(523310211.35)
    cap = n["capital"]
    assert b["shares"] == cap["a"] + cap["h"] == cap["dividend_base"] + 6896450
    assert "paid_dividends" not in n


def test_luzhou_half_cash_flow_and_claims():
    n, = notes_for(L)
    h, b = n["history"], n["bridge"]
    # p97 材料及服务款。工程应付不能抵主业资金占用
    start = (6075570.66 + 1466494973.96 + 145596475.65 + 15396031707.35
             - 671000882.43 - 3367443727.83 - 481722380.36)
    end = (22775760.83 + 1259916564.02 + 209001469.33 + 15680512860.04
           - 485730121.93 - 2437295608.51 - 393837011.30)
    assert h["start_wc"] == yuan(start)
    assert h["end_wc"] == yuan(end)
    assert h["delta_wc"] == yuan(1361312175.48)
    assert h["ebit"] == yuan(5341512423.61)
    op = 5341512423.61 * (1 - 1343880854.63 / 5720831188.21)
    assert h["nopat"] == yuan(op)
    assert h["lease"] == 0
    assert h["fcff"] == yuan(op + 390570573.21 - 713743846.14 - (end - start))
    # p100–101 全部长期借款本金 + 应付息，租金总额扣未确认融资费用
    debt = 3001758333.34 + 3340059966.73 + 1748151.38 + 24764441.61 - 2717256.70
    assert b["net_debt"] == yuan(debt - 25688909342.18)
    assert b["nonop"] == yuan(5185295232.32)
    assert b["nci"] == yuan(150056579.80)
    assert b["shares"] == 1471941963 - 40500
    paid, = n["paid_dividends"]
    assert paid["pay_date"] == "20260130"
    assert paid["amount"] == yuan(1471941963 * 1.358)
    assert paid["cash_div_tax"] != n["capital"]["declared_per_share"]


def test_excluded_items_tie_out_to_published_totals():
    # 泸州 p37–38 排除应付票据（两期）、债券（期末），不能凭空行推为零。
    assert sum([3001758333.34, 1280907734.39, 1094194.82, 2437295608.51, 393837011.30,
                463959026.69, 6946531808.09, 1518137222.49, 316173918.11]) == yuan(16359694857.74)
    assert sum([1413421175.80, 2014696.36, 3367443727.83, 481722380.36, 1612884069.81,
                615753466.88, 4074199213.05, 436920270.99]) == yuan(12004359001.08)
    assert sum([1831359966.73, 14358113.80, 87011078.05, 149912575.65]) == yuan(2082641734.23)
    # 腾景 p65 期末流动资产不含期初的交易金融
    assert sum([125283507.48, 8928097.68, 279889645.29, 6773539.29, 8681231.38, 2160685.01,
                146298125.02, 15489322.61, 68325122.27]) == yuan(661829276.03)


def test_reuse_h1_only_and_preserve_legacy():
    original = deepcopy(DATA)
    t, = notes_for(T)
    b, = notes_for(B)
    assert t["history"]["fcff"] == yuan(-401961945.76)
    assert b["history"]["fcff"] == yuan(2283917447.96)
    assert t["bridge"]["net_debt"] == yuan(440647508.81)
    assert b["bridge"]["net_debt"] == yuan(-2154665499.42)
    assert b["raw"]["da"][3] is None
    assert t["raw"]["h1"][6] is None
    assert t["capital_events"][1]["first_seen_at"] > t["first_seen_at"]
    assert t["bridge"]["shares"] == 129350000 + 51740000
    assert t["paid_dividends"][0]["amount"] == yuan(129350000 * 0.164)
    assert [e["scheduled_pay_date"] for e in b["capital_events"]] == ["20260618", "20261218"]
    assert "paid_dividends" not in b
    assert DATA == original
    assert notes_for("000001.SZ") == []


@pytest.mark.parametrize("code", [H, L, T, B])
def test_canonical_units_and_cash_boundary(code):
    n, = notes_for(code)
    b = n["bridge"]
    assert (n["opening_period"], n["period"], b["period"]) == ("20251231", "20260630", "20260630")
    assert (n["scope"], n["currency"], n["unit"], n["flow_basis"]) == ("合并", "CNY", "元", "年初累计")
    assert b["money"] - b["cash"] == yuan(sum(b["excluded_cash"].values()))
    assert b["excess_cash"] is None
    assert b["excess_cash_bounds"] == [0, b["cash"]]

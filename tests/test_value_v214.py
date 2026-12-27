"""独立合成输入，禁止在生产目录造预测或回填历史。"""

from decimal import Decimal as D
import pytest

from mt1 import value_v214_forward as fw, value_v213_forward as prior
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_v214_notes import nature, reconcile, VERSION
from mt1.value_v214_pricing import long_claim
from mt1.value_note_statements import BS
from mt1.value_v214_assets import sale, break_even, compare, book
from mt1.value_v214_windows import pattern, portfolio, state
from mt1.value_v212_evidence import admission
from test_value_v213_actions import sample, check, OLD, NEW, CLEAR, NET, CUT


def part(label, end, opening):
    return dict(
        kind=nature(label), pair={"": {"value": end}, "opening.": {"value": opening}}
    )


def test_ap_exact():
    rows = [
        part("应付货款", 80, 90),
        part("购买设备及工程款", 20, 0),
        part("合计", 100, 90),
    ]
    totals = {"acct_payable": {"value": 100}, "opening.acct_payable": {"value": 90}}
    r = reconcile(rows, totals)
    assert not any(i["reasons"] for i in r.values())
    assert r["20251231"]["explicit"] == {"采购服务": "90", "购建": "0"}
    rows[1]["pair"]["opening."]["value"] = None
    assert reconcile(rows, totals)["20251231"]["reasons"]
    rows[1]["pair"].pop("opening.")
    assert reconcile(rows, totals)["20251231"]["reasons"]
    rows[1] = part("工程款", 19.99, 0)
    assert reconcile(rows, totals)["20260630"]["residual"] == "0.01"
    rows[1] = part("工程款", 20, 0)
    assert reconcile(rows + [rows[2]], totals)["20260630"]["reasons"]


@pytest.mark.parametrize(
    "label",
    ["设备及材料款", "其他", "应付账款其中采购款", "暂估工程款", "一年以内", "租赁费"],
)
def test_no_unsplit(label):
    assert nature(label) == "待拆"


def test_blank_claim():
    q = {"cells": {}, "headers": {BS: [[1, 1, "表"]]}}
    text = "长期借款        10.12        5.00\n长期应付款\n非流动负债合计  10.12        5.00"
    amount, reason = long_claim(text, q)
    assert amount == 0 and reason["excluded"]
    with pytest.raises(ValueError):
        long_claim(text.replace("合计  10.12", "合计  10.13"), q)
    with pytest.raises(ValueError):
        long_claim("长期应付款\n非流动负债合计", q)


def test_restatement_not_spliced():
    p = dict(
        bridge=dict(restated=True),
        driver=dict(fail="同一控制"),
        reviewed_at="x",
        cash_reviewed_at="y",
        prior_gate={},
    )
    assert admission(p, ("同控", None))["layer"] == "仅财务"


def test_tax_cost_and_distribution():
    t = D(".25")
    assert sale(100, 60, t, 2, D(".80")) == D("70.4")
    assert sale(40, 60, t, 2, 1) == 38
    assert sale(40, 60, t, None, 1) is None
    for x in (0, 30, 70, 110):
        price = break_even(D(x), D(10), D(60), t, 10)
        assert sale(price * 10, 60, t, 0, 1) == pytest.approx(D(max(0, x - 10)))
    data = dict(
        rate=".25",
        tax=dict(h1="5", gain="20"),
        market=dict(shares=10, h1_gain="10"),
        remainder=dict(price="2", shares=20, sold=40, h1_gain="10"),
        excluded=[["到账股利", "5"], ["处置回款", "80"], ["经营性贷款", "400"]],
    )
    prices = [
        dict(row=dict(trade_date=d, close=4))
        for d in ("20260630", "20260930", "20261225")
    ]
    calc, nets = book(data, dict(details=dict(bank=prices)))
    assert calc["executable_net"] is None
    assert nets["20261225逐项税后"] == 75
    assert nets["20261225银行独立税后"] == D("37.5")


def test_assistance_before_surplus():
    data = dict(recognize_cash="False", free=10, adjustment=-10, ev=35, price=3)
    r = compare(data, 10, 5, "试验", occupation=6)
    assert r["value"] == 2 and r["required_net"] == 15
    r = compare(data, 10, 5, "试验", occupation=14)
    assert r["value"] == 1.6 and r["required_net"] == 19
    r = compare(data, 10, -20, "试验")
    assert r["value"] < 0 and r["safety"] is None and r["upside"] < -1


def test_no_vote():
    def run(values):
        return pattern([dict(state=state(v, 2)) for v in values])

    valid = dict(value=3)
    miss = run([valid, valid, None, dict(value=None)])
    good = run([valid] * 4)
    assert not miss["all_cover"] and miss["flip"] is None
    assert run([valid, dict(value=0), dict(value=-1), valid])["flip"]
    rows = [dict(layer="条件", code="a", stress="联合", **p) for p in (good, miss)]
    g = portfolio(rows)[-1]
    assert g["companies"] == 1 and g["profiles"] == 2 and not g["unanimous_companies"]


def test_separate_late_clock(tmp_path, monkeypatch):
    root = tmp_path / "reader"
    data = sample(tmp_path)
    data.update(
        version=VERSION,
        published_at=data["observation_start"],
        summary={},
        text="模型",
        items={},
    )
    for k in ("capital", "condition", "recheck"):
        data[k] = dict(items={})
    atomic_json(root / "published.json", data)
    monkeypatch.setattr(prior, "ROOT", tmp_path)
    monkeypatch.setattr(prior, "now", lambda: CUT)
    for action, expected, net in (
        (NEW, NEW, None),
        (OLD, NEW, None),
        (OLD, NEW, None),
        (CLEAR, CLEAR, NET),
    ):
        fw.publish(root, clearances=[action])
        view = read(root / "forward/reader/published.json")
        after = view["observation"]["items"]["A"]
        assert after["version"] == VERSION
        check(after["progress"]["market"]["horizons"]["20d"], expected, net)
        assert read(root / "published.json") == data
    assert len(read(root / "forward/actions.json")) == 3


def test_two_period_match():
    from mt1.value_v214_supplement import matched

    def row(x):
        return dict(explicit={"购建": str(x)}, reasons=[])

    cases = [
        dict(open_project=10, end_project=20),
        dict(open_project=10, end_project=19.99),
    ]
    periods = {"20251231": row(10), "20260630": row(20)}
    assert [i["index"] for i in matched(cases, periods)] == [0]
    periods["20251231"]["reasons"] = ["其他未分类"]
    assert not matched(cases, periods)

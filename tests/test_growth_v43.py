"""八股研究层的独立边界，包括时钟、分部、现金、股权桥和经营曲线。"""

import math
from pathlib import Path
import json

import pytest
from mt1.growth_v43_worker import (
    history43,
    logistic43,
    phase43,
    solve43,
    slope43,
    cash43,
    hurdle43,
    price43,
)
from mt1.growth_v43_cross import reallocate43, compare43
from mt1.growth_v44_worker import continuation44, invert44, ramp44, scale44, stock44
from mt1.growth_v44 import scenarios
from mt1.growth_v45 import inputs45
from mt1.growth_v45_worker import calculate as hk, claims45
from mt1.growth_v46_collect import latest46
from mt1.growth_v46_worker import fit46, combine46, memory46, operating46
from mt1.growth_v48_read import columns48, variants48
from mt1.growth_v48_worker import reference48, split48, pair48, summary48, return48
from mt1.growth_v49_hk import march49
from mt1.growth_v49_cost import costs49
from mt1.growth_v49_worker import project49, bridge49

DOC = Path(__file__).resolve().parents[1] / "docs"


def obj(key):
    return json.loads((DOC / key).read_text())


def frame(c):
    source = obj("growth-v43/anchors.json")
    x = dict(
        ticker=c,
        f=obj("growth-v40/inputs.json")[c]["f"],
        details=obj("growth-v34/assumptions.json")[c]["firm"],
        cached={},
    )
    if c in source:
        x["assets"] = source[c]
    return x


def test_earliest_disclosure_and_merger():
    h = dict(id="other", held=False, year=2022, date="20241228", scope=None)
    a = [
        h,
        dict(h, year=2024),
        dict(h, scope="20241228"),
        dict(h, held=True),
        dict(h, date=None),
        dict(h, date="20241229"),
    ]
    assert history43(a, 2024) == [h]
    assert history43([dict(h, scope="20250105")], 2024)


def test_probability_numerical_extremes():
    assert logistic43(-900) == 0
    assert logistic43(900) == 1
    assert logistic43(0) == 0.5
    assert solve43([[2.0, 1.0], [1.0, 3.0]], [3.0, 4.0]) == pytest.approx([1.0, 1.0])


def test_prior_only_cash_and_delayed_labels():
    base = dict(
        group="memory",
        task="FY",
        gm=0.25,
        scope=None,
        year=2020,
        u=0.4,
        gm1=0.45,
        cashrate=0.2,
        z=[0.3] * 12,
    )
    a = dict(base, held=False, id="past", date="20220102")
    test = dict(base, id="held", year=2023, held=True, date=None)
    pred = [dict(ticker="held", year=2023, prior=0.35, joint=0.6, both=0.5)]
    rows, coef = cash43([a, dict(a, date="20240101"), test], pred)
    assert coef["observations"] == 1 and 0 < rows[0]["p_all"] < 0.6
    assert rows[0]["real"] is None and rows[0]["last_label"] == "20220102"


def test_partition_and_empirical_support():
    cells = [dict(state=k, weight=0.25) for k in range(4)]
    assert reallocate43(cells, 0.5, 0.1) == pytest.approx([0.25, 0.25, 0.4, 0.1])
    assert reallocate43(cells[:3], 0.5, 0.1) is None
    assert reallocate43(cells[:3], 0.5, 0) == [0.25, 0.25, 0.5]


def test_compare_arg_order_and_probabilities():
    train = [
        dict(u=math.log(v), gm1=0.33, gm=0.25, cashrate=c, z=[i] * 12)
        for i, (v, c) in enumerate(((1.1, -1), (1.5, 1)))
    ]
    target = dict(train[0], u=0.0)
    q = compare43(train, target, dict(p_dual=1, p_all=0.8), dict(lam=0, sales=0.3))
    assert q["new_growth"] == pytest.approx(0.42)


def test_asymmetric_fade_and_cross():
    assert phase43(0.4, 0.2, 0.3) == "partial"
    assert phase43(0.1, 0.2, 0.21) == "cross"
    assert phase43(0.1, 0.2, 0.08) == "extend"
    assert phase43(0.2, 0.2, 0.3) is None
    assert slope43([dict(gm=0.21, center=0.20, target=0.19)]) == pytest.approx(-1)
    assert slope43([dict(gm=0.1, center=0.1, target=0.8)]) is None


@pytest.mark.parametrize("kind", ["cost", "price"])
def test_margin_bridge_and_disjoint_paths(kind):
    f = frame("603986.SH")["f"]
    p = {"sales": f["run"], "core": 0.43 * f["run"], "cash": 5e9}
    req = hurdle43(f, p, [0.43, 0.44, 0.45], kind, 0.1)
    value, lines = price43(f, p, [0.43, 0.44, req], kind, 0.1)
    assert value == pytest.approx(f["price"])
    var = "sales" if kind == "cost" else "cost"
    assert lines[1][var] == pytest.approx(lines[0][var])
    assert price43(f, p, [-0.2], kind, 0.10)[0] is None
    with pytest.raises(ValueError):
        price43(f, p, [1], kind, 0.1)


@pytest.mark.parametrize("annual", [1, 20, 1000])
def test_quarterly_delivery(annual):
    k = ramp44(5, annual)
    assert sum(5 * (1 + k) ** i for i in range(1, 5)) == pytest.approx(annual)


def test_reinvestment_equals_cost():
    for g in (0, 0.1, 0.3):
        assert continuation44(100, 0.1, 0.1, g, 5) == 1000
    assert invert44(1100, 100, 0.10, 0.10, 5) is None
    assert invert44(1100, -100, 0.10, 0.60, 5) is None
    assert invert44(800, 100, 0.10, 0.20, 5) == 0


def test_cash_investment_timing():
    g = 0.23
    w = 0.12
    r = 0.2
    # 五次先付资金：零时刻首次投、第五年以后不再扩张。
    own = sum((10 * (1 + g) ** i * (1 - g / r)) / (1 + w) ** i for i in range(1, 5))
    own += -10 * g / r + (10 * (1 + g) ** 5 / w) / (1 + w) ** 4
    assert continuation44(10, w, r, g, 5) == pytest.approx(own)
    assert invert44(own, 10, w, r, 5) == pytest.approx(g)


def test_incentive_cumulative_not_additive():
    c = "688256.SH"
    x = frame(c)
    paths = scenarios(c, x["assets"], x["details"], x["f"], 11e9, 13e9, [])
    p = next(a for a in paths if a["id"] == "incentive")
    assert p["sales"] == [27e9, 59.5e9, 59.5e9]
    assert x["details"]["nine"] + p["q4"] + sum(p["sales"][:2]) == 100e9


def test_wc_supplier_or_bank_not_both():
    c = "688195.SH"
    x = frame(c)
    spec = dict(price_factor=1.0, q4=x["details"]["q4"], sales=[1.8e9, 2.7e9, 4e9])
    base, bank, slow = [scale44(x, spec, k) for k in ("scale", "bank", "slow")]
    note = x["assets"]["pay_bills"]
    assert base[0]["bridge"] - bank[0]["bridge"] == pytest.approx(note)
    assert base[0]["inputs"] + note == pytest.approx(bank[0]["inputs"])
    assert sum(v["cash"] for v in base) - sum(v["cash"] for v in slow) == pytest.approx(
        4e9 * 30 / 365
    )
    assert stock44(x, base, 0.1, 0.20)["back"] == pytest.approx(x["f"]["price"])


def test_metal_component_not_incremental_profit():
    x = frame("301511.SZ")
    p = dict(
        price_factor=1,
        q4=x["details"]["q4"],
        tons=[220000],
        fee=0,
        metal=0,
        sales=[None],
    )
    base = scale44(x, p, "scale")[0]
    metal = scale44(x, dict(p, metal=10000), "scale")[0]
    assert metal["cost"] - base["cost"] == pytest.approx(2.2e9)
    assert metal["sales"] - base["sales"] == pytest.approx(2.2e9)
    assert metal["core"] < base["core"] and metal["cash"] < base["cash"]
    assert operating46(x, metal["sales"], "metal")["tons"] == pytest.approx(220000)


@pytest.mark.parametrize("case", ["01810.HK-q3", "00992.HK-q3"])
def test_hk_restore_q3(case):
    j = inputs45()[case]
    d = j["source"]
    out = hk(dict(j, code=case))
    assert out["hk"][0]["sales"] == pytest.approx(4000 * sum(d["sales"]))
    assert sum(v["profit"] for v in out["groups"]) == pytest.approx(
        out["hk"][0]["core"]
    )
    if case.startswith("01810"):
        assert out["hk"][0]["core"] == pytest.approx(
            4000 * (sum(d["sales"]) - sum(d["cost"]) - sum(d["opex"]))
        )


def test_investment_not_counted_twice():
    a = inputs45()["01810.HK-600000_sales"]
    d = a["source"]
    claims = {s: b for s, b, _, _ in claims45(a["ticker"], d, a["f"])}
    assert claims["reported"] - claims["cash"] == pytest.approx(
        1000 * (d["management"] - d["cash"] - d["restricted"])
    )
    assert claims["reported"] == claims["reported_diluted"]


def test_warrant_or_issue_timing_and_required():
    a = inputs45()["00992.HK-10_sep"]
    d = a["source"]
    quotes = {s: (b, q) for s, b, q, _ in claims45(a["ticker"], d, a["f"])}
    assert quotes["issue28"][1] - quotes["issue"][1] == d["conv28"]
    assert quotes["issue28"][0] - quotes["issue"][0] == pytest.approx(
        1000 * d["conv28_book"]
    )
    r = hk(dict(a, code="x"))
    v = next(q for q in r["hkvalue"] if q["claim"] == "issue28" and q["w"] == 0.10)
    spec = dict(a["spec"], isg_margin=v["driver_threshold"], cost_rule="input")
    r = hk(dict(a, code="x", spec=spec))
    corrected = next(
        q for q in r["hkvalue"] if q["claim"] == "issue28" and q["w"] == 0.10
    )
    assert corrected["value"] == pytest.approx(corrected["price"])


def test_hk_calendar():
    j = inputs45()["00992.HK-q3"]
    a = obj("growth-v43/notes-hk.json")[j["ticker"]]
    march, share, sim = march49(j["source"], a, 30237557000)
    assert march == 27401120000
    assert share == pytest.approx(march / 114819e6)
    assert sim == pytest.approx(march + 130909e6 * (1 - share))
    assert sim != a["next"] * 1e6


def test_forecast_dedup_disclosure_and_wrong_issuer():
    a = dict(
        stockCode="600000",
        publishDate="2023-10-30",
        infoCode="AP11",
        orgCode="one",
        orgSName="机构一",
        title="X",
    )
    group = [
        dict(a, infoCode="AP13"),
        a,
        dict(a, infoCode="AP14", orgCode="two"),
        dict(a, infoCode="AP99", publishDate="2023-12-29"),
        dict(a, infoCode="AP98", orgCode="", orgSName=""),
        dict(a, infoCode="AP96", stockCode="999999"),
    ]
    picked = latest46(group, "20231030", "20231228", "600000.SH")
    assert [r["key"] for r in picked] == ["AP14", "AP13"]


def test_cross_fit_no_own_history_or_late():
    x = dict(ticker="a", origin=2024, v41=50, broker=100, base=40)
    row = dict(x, ticker="b", origin=2022, actual_at="20241228", actual=60)
    a = fit46(
        [
            row,
            dict(row, ticker="a", actual=1000),
            dict(row, actual_at="20241229", actual=150),
        ],
        x,
    )
    assert a["train"] == 1
    assert a["alpha"] == pytest.approx(0.2)
    assert a["blend"] == 60
    assert combine46([]) is None
    assert combine46([dict(row, actual=300)]) == 1
    assert combine46([dict(row, actual=10)]) == 0


def test_resolve_storage_held_price():
    x = frame("603986.SH")
    r = obj("growth-v37/drivers.json")["603986.SH"]["hold"]
    q = memory46(x, 35e9, r)
    assert q["sales"] == pytest.approx(35e9)
    with pytest.raises(ValueError):
        memory46(x, 10, r)


def test_broker_locator_discontinuous_years_and_units():
    assert not columns48("2021A 2022A 2024E 2025E", 2024)
    res = list(
        variants48(
            "2022A 2023A 2024E 2025E 2026E\n营业收入（百万元） 157 1,000 1,154.50 1,255 1,426",
            2024,
        )
    )[0]
    assert res["line"] == 2 and res["page"] == 1 and res["scale"] == 1_000_000
    assert res["current"] == "1154.50" and res["next"] == "1255"


def test_shapley_signed_reconciliation():
    for x, y, s, t in [(100, 120, 90, 120), (40, 100, 60, 95), (50, 60, 44, 90)]:
        a, b = split48(x, y, s, t)
        assert a + b == pytest.approx(t / y - 1)


def test_transfer_eligibility():
    x = dict(held=True, origin=2024, ticker="a", group="x", covered=True)
    h = dict(
        x,
        held=False,
        ticker="b",
        origin=2022,
        available="20241228",
        scope=None,
        eligible=True,
    )
    rivals = [
        h,
        dict(h, ticker="a"),
        dict(h, group="y"),
        dict(h, available="20241229"),
        dict(h, scope="20241228"),
        dict(h, covered=False),
        dict(h, eligible=False),
        dict(h, held=True),
    ]
    assert reference48(rivals, x) == [h]


def test_preserve_paired_basis_and_ratio_of_expectations():
    x = dict(nine=100, s0=200, s1=240)
    h = dict(
        x, origin=2022, ticker="b", available="20240304", actual_base=300, actual=360
    )
    g = dict(h, actual_base=125, actual=240, ticker="c")
    y = [pair48(x, r) for r in (h, g)]
    z = summary48([h, g], x, y)
    assert z["base_mean"] == 212.5 and z["next_mean"] == 300
    assert z["growth_mean"] == pytest.approx((0.2 + 0.92) / 2)
    assert z["ratio_growth"] != pytest.approx(z["growth_mean"])
    assert summary48([], x, [])["growth_mean"] is None


def test_inverse_negative_or_zero_growth():
    x = return48(dict(price=5), 0.1, 0.2, 10, 10, 2, 10, 0, 1)
    assert x["required_g"] == 0 and x["flat"] > 5
    y = return48(dict(price=5), 0.1, 0.2, -1, -1, 2, 10, 0, 1)
    assert y["required_g"] is None and y["flat"] is None


def fake49():
    return dict(
        held=False,
        origin=2020,
        ticker="test",
        group="m",
        covered=True,
        eligible=True,
        available="20220420",
        scope=None,
        gm=0.3,
        gm1=0.4,
        nine=70.0,
        s0=100.0,
        s1=130.0,
        actual_base=90.0,
        actual=104.0,
        gross_at="20220421",
        paired1=130.0,
        pairgm1=0.38,
        cost_n=1,
        cashrate=0.12,
        now_cash=-0.1,
        base=100.0,
        v41=104.0,
        complete=True,
        selected=1,
    )


def test_v48_prior_peer_time_and_regime():
    h = fake49()
    candidates = [
        h,
        dict(h, ticker="q"),
        dict(h, held=True),
        dict(h, scope="20211231"),
        dict(h, scope="20250101"),
        dict(h, available="20221229"),
        dict(h, group="other"),
        dict(h, covered=False),
        dict(h, eligible=False),
    ]
    target = dict(h, origin=2022, ticker="q")
    assert reference48(candidates, target) == [h, candidates[4]]
    assert not reference48(candidates, dict(target, origin=2021))


def test_v48_attribute_amount_not_yoy():
    u, v = split48(200, 260, 100, 130)
    assert (u, v) == pytest.approx((-0.5, 0))
    u, v = split48(200, 260, 179, 221)
    assert u + v == pytest.approx(221 / 260 - 1)
    u, v = split48(200, 260, 200, 130)
    assert (u, v) == pytest.approx((0, -0.5))


def test_v48_pairs_keep_known_nine_months_and_joint_residuals():
    h = fake49()
    t = dict(h, nine=80, s0=110, s1=150, ticker="x", origin=2025)
    p = pair48(t, h)
    assert (p["s0"], p["s1"], p["g"]) == pytest.approx((100, 120, 0.2))
    second = dict(h, ticker="two", actual_base=120, actual=130)
    r = summary48([h, second], t, [p, pair48(t, second)])
    assert r["ratio_growth"] != pytest.approx(r["growth_mean"])
    assert r["min_next"] == 120 and r["max_next"] == 150
    assert r["base_mean"] == 115
    zero = summary48([], t, [])
    assert zero["growth_mean"] is None and zero["next_mean"] is None


def test_v48_price_inverse_and_reinvestment():
    a = return48({"price": 14}, 0.1, 0.2, 3, 2, 1, 2, 1, 1)
    assert a["back"] == pytest.approx(14)
    assert a["reinvest"] == pytest.approx(a["required_g"] / 0.2)
    b = return48({"price": 2}, 0.1, 0.2, 3, 2, 1, 2, 1, 1)
    assert b["required_g"] == 0 and b["back"] > 2
    assert return48({"price": 14}, 0.1, 0.1, 3, 2, 1, 2, 1, 1)["required_g"] is None
    assert return48({"price": 14}, 0.1, 0.2, -3, -3, -6, 2, 1, 1)["required_g"] is None


def test_v49_raw_margin_only_when_matching_revenues():
    s = "2023A 2024E 2025E 2026E  2023A 2024E 2025E 2026E\n营业收入（百万元） 87 93 117 132\n营业成本 (75) (77) (86) (97)"
    assert columns48(s.splitlines()[0], 2024) == [2023, 2024, 2025, 2026]
    f = list(variants48(s, 2024))[0]
    assert (f["current"], f["next"], f["scale"]) == ("93", "117", 10**6)
    c = costs49(s, 2024, ["0.93", "1.17"], 10**8)
    assert (float(c["base"]), float(c["next"])) == (77, 86)
    assert costs49(s, 2024, ["0.93", "1.21"], 10**8) is None
    assert (
        costs49(s.replace("营业成本", "营业总成本"), 2024, ["93", "117"], 10**6) is None
    )


def test_v49_joint_error_holds_sales_margin_dependence_and_cutoff():
    h = fake49()
    t = dict(h, ticker="new", origin=2022)
    b = dict(h, ticker="two", actual=156, gm1=0.30)
    q, paths = project49(t, [h, b, dict(h, gross_at="20221229")])
    assert q["matched"] == 2 and len(paths) == 2
    assert q["calibrated"] == pytest.approx((104 * 0.4 + 156 * 0.3) / 2)
    assert q["cross_term"] < 0
    assert q["cf"] == pytest.approx(0.12 * 130)
    assert not project49(dict(t, cost_n=0), [h])[1]
    no_source = dict(t, selected=0, covered=False, cost_n=0)
    assert (
        project49(no_source, [dict(h, selected=0, covered=False, cost_n=0)])[0]["graw"]
        == 0.3
    )
    assert not project49(dict(no_source, complete=False), [h])[1]


def test_v49_cash_propagates_cost_once():
    x = dict(
        ticker="x",
        f={"tax": 0.25},
        details={"stock": 30, "ap": 8, "cost": 100},
        assets={"prepaid": 1, "pay_bills": 3},
    )
    a = dict(sales=100, cost=60, core=8, cash=1)
    b = bridge49(x, a, 0.3, "raw")
    assert b["core"] == -2 and b["net"] == -2
    assert b["fixed_wc"] == -7 and b["flex_wc"] == -9
    c = bridge49(x, a, 0.4, "raw")
    assert c["flex_wc"] == a["cash"]


def test_v410_shocks_keep_known_sales_and_link_years():
    from mt1.growth_v410_worker import distribution410, loss410

    p = dict(fake49(), base=90.0, raw_growth=0.30, actual_growth=104 / 90 - 1)
    a = dict(p, origin=2023, base=100.0, ticker="own")
    d = distribution410([p, dict(p, available="20240101"), dict(p, held=True)], a)
    assert len(d) == 1 and d[0]["s0"] == pytest.approx(100.0)
    assert d[0]["s1"] == pytest.approx(100 * 104 / 90)
    assert d[0]["margin"] == pytest.approx(0.4)
    assert distribution410([dict(p, gross_at="20240101")], a)[0]["margin"] is None
    assert distribution410([dict(p, base=70)], a) == []
    assert loss410(17, [14]) == 3
    assert loss410(2, [1, 3]) == 0.5
    assert loss410(1, [1, 1, 1]) == 0


def test_v410_break_even_tax_and_cash():
    from mt1.growth_v410_worker import break410

    f = dict(price=10.0, shares=1.0, bridge=2.0)
    p = dict(ticker="test", sales=20.0, margin=0.4, cash=-1.0, core=5.0)
    a = break410(f, p, 0.15, 0.2)
    assert len(a) == 6
    for q in a:
        w = q["w"]
        assert q["costs"] == pytest.approx(3.0)
        assert (
            2 + (-1 + (q["required_margin"] * 20 - 3) * 0.8 / w) / (1 + w)
        ) == pytest.approx(10.0)
    assert [r["per_share"] for r in a if r["case"] == "history"] == pytest.approx(
        [2 - 1 / (1 + w) for w in (0.08, 0.10, 0.12)]
    )
    assert len(break410(f, p, None, 0.2)) == 3


def test_v49_only_recover_confirmed_oversize(tmp_path, monkeypatch):
    from mt1 import growth_v46_collect as fetch
    from types import SimpleNamespace

    def rec(k, n):
        return dict(key=k, url="https://example.org/" + k, status="200", rc=n)

    log = [
        rec("good", 0),
        rec("network", 28),
        rec("big", 63),
        rec("twice", 63),
        rec("twice", 63),
    ]
    (tmp_path / "requests.jsonl").write_text("".join(json.dumps(r) + "\n" for r in log))
    request = fetch.client46(tmp_path, resume_oversize=True)
    for k in ("network", "good", "twice"):
        assert not request(k, "https://example.org/" + k, pdf=True)
    calls = []

    def save(cmd, **kw):
        calls.append(cmd)
        Path(cmd[cmd.index("--output") + 1]).write_bytes(b"%PDF-1.5\n")
        return SimpleNamespace(stdout="200", returncode=0, stderr="")

    monkeypatch.setattr(fetch.time, "sleep", lambda delay: None)
    monkeypatch.setattr(fetch.subprocess, "run", save)
    assert not request("big", "https://example.org/new", pdf=True)
    assert request("big", "https://example.org/big", pdf=True)
    assert request("big", "https://example.org/big", pdf=True)
    assert len(calls) == 1 and "36000000" in calls[0]

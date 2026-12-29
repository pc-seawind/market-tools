"""V4.11–15 财务研究：边界、时点及代数回代，纯合成与隔离小样本。"""

import math
from copy import deepcopy

import pytest

from mt1.growth_v411_sources import adjacent411, read_pair411
from mt1.growth_v411_panel import clean411
from mt1.growth_v411_fit import fit411, slope411
from mt1.growth_v412_worker import (
    begin412,
    next412,
    pv412,
    earnings412,
    years412,
    scale_pv412,
    trajectory412,
    cycle412,
)
from mt1.growth_v413_worker import project413, runs413
from mt1.growth_v414_worker import fits414, funding414, summarize414
from mt1.growth_v415_worker import half415, cross415, memory415, fixed415, transfer415


def setup411():
    return dict(
        sales=100.0,
        s0=90.0,
        g1=1 / 9,
        net=24.0,
        core=30.0,
        cash=14.0,
        margin=0.4,
        ex=0.1,
        kf=0.3,
        ki=0.4,
        kd=0.1,
        variable=0.04,
        run=90.0,
        tax=0.2,
        h=0.25,
        rho=0.5,
        alpha=0.6,
        bridge=-10.0,
        units=10.0,
        price=18.0,
        kind="gross",
        base_s=130.0,
        base_g=0.3,
        base_m=0.38,
        pair_n=1,
    )


def test_adjacent_and_wrong_year():
    assert adjacent411("营业成本 3 1,013 2,101.1 4000", 1013, 2101.1) == 4000
    assert adjacent411("12 23 12 23 32", 12, 23) is None
    assert adjacent411("233 222 144", 222, 144) is None
    assert (
        read_pair411(
            [["2024A 2025A 2026E 2027E", "资本开支 1 2 3 4"]], "invest", 2026, {}
        )
        is None
    )
    assert read_pair411(
        [["2025A 2026E 2027E 2028E", "资本开支  (205) (152) (864) (1,028)"]],
        "invest",
        2026,
        {},
    )[0][2:] == [-864, -1028]


def test_late_ignored_and_break():
    assert clean411({"a": [2021]}, "a", 2021, 2024)
    assert not clean411({"a": [2021]}, "a", 2018, 2021)
    one = dict(ticker="x", at="20200429", x=0.1, y=0.03, dev=0.03, ret=0.01)
    two = dict(one, at="20200701", y=100.0)
    v = fit411([one, two], "20200630")
    assert v["size"] == 1 and v["growth"] == pytest.approx(0.30)
    assert v["margin"] == pytest.approx(1 / 3)
    assert slope411([dict(x=0.0, y=1.0)], "x", "y") is None


def test_zero_rates_no_tax_credit():
    assert earnings412(-12, 0.33) == -12
    assert earnings412(0, 0.5) == 0
    assert earnings412(10, 0.25) == 7.5


def test_peak_and_release():
    x = setup411()
    start = begin412(x)
    one = next412(x, 80, 0.40, start)
    assert (
        one["fixed"] == 0
        and one["customer"] == -2
        and one["stock"] == pytest.approx(-4.8)
    )
    assert one["delta_roc"] is None
    assert one["fees"] == pytest.approx(9.2)
    rec = next412(x, 96, 0.4, one)
    assert rec["fixed"] == 0 and rec["fee_peak"] == 100
    end = next412(x, 130, 0.4, rec)
    assert end["fixed"] == pytest.approx(9)
    assert end["delta_n"] == pytest.approx(end["rate_effect"] + end["scale_effect"])


def test_same_delay_not_repeated():
    x = setup411()
    a = next412(x, 100, 0.4, begin412(x), 30)
    b = next412(x, 100, 0.4, a, 30)
    assert a["k"] == pytest.approx(3000 / 365)
    assert b["k"] == 0
    assert next412(x, 100, 0.4, b)["k"] == pytest.approx(-a["k"])


def test_negative_cash_not_negative_terminal():
    x = setup411()
    seq = trajectory412(x)
    assert pv412(x, seq, 0.1)["ev"] > 0
    decline = trajectory412(x, m2=0.05, alpha=1)
    tail = pv412(x, decline, 0.1)
    assert "value" not in tail and tail["reason"]
    x["bridge"] = -1e6
    val = pv412(x, seq, 0.1)
    assert val["value"] < 0 and val["mos"] is None and val["space"] < -1


def test_currency_scaling():
    x = setup411()
    y = deepcopy(x)
    y["units"] *= 0.5
    assert (
        pv412(y, trajectory412(y), 0.1)["value"]
        == 2 * pv412(x, trajectory412(x), 0.1)["value"]
    )


@pytest.mark.parametrize("g,w", [(0.01, 0.1), (0.1, 0.1), (0.55, 0.1)])
def test_duration_formula_increasing_and_decreasing(g, w):
    x = setup411()
    start = begin412(x)
    r = next412(x, 120, 0.45, start)
    seq = [start, r]
    for n in range(10):
        assert scale_pv412(x, r, g, w, n) == pytest.approx(pv412(x, seq, w)["ev"])
        seq.append(next412(x, seq[-1]["s"] * (1 + g), r["m"], seq[-1]))


def test_duration_zero_unattainable_and_exact():
    assert years412(0, -10, 0.5) == 0
    assert years412(1, 0, 1.1) is None
    assert years412(200, 100, 0.5) is None
    assert years412(175, 100, 0.5) == 3
    assert years412(21, 10, 1) == 3
    assert years412(700, 100, 2) == 3


def test_cost_of_growth_can_cancel():
    x = setup411()
    r = next412(x, 120, 0.4, begin412(x))
    w = r["n"] / r["s"] / r["unit_k"]
    assert scale_pv412(x, r, 0.8, w, 6) == pytest.approx(scale_pv412(x, r, 0, w, 0))


@pytest.mark.parametrize("branch", ["price", "cost"])
def test_memory_limiting_values_and_no_double_count(branch):
    x = setup411()
    a = next(v for v in cycle412(x, 0.1, branch) if not v["keep"])
    assert memory415(x, 0.1, branch, 0) == pytest.approx(a["value"])
    assert memory415(x, 0.1, branch, 1) == pytest.approx(a["high"])
    assert all(
        memory415(x, 0.1, branch, k * 0.1) < memory415(x, 0.1, branch, (k + 1) * 0.1)
        for k in range(10)
    )
    if a["gm_needed"]:
        assert a["gm_gap"] == pytest.approx(0)


def test_censored_runs_never_count_as_failures():
    r = {
        "trails": [
            dict(seq=a, year=2015, firm="x")
            for a in [[0.5], [0.5, 0.4], [0.5, 0.5, 0.49], [0.5, 0.5, 0.5]]
        ]
    }
    v = list(runs413(r, [0.5]))[1]
    assert (v["full"], v["starts"], v["kept"], v["censored"]) == (2, 2, 1, 2)


def test_insufficient_sample_no_fitted_rate():
    assert project413({}, [], 1, "20190218") is None
    assert fits414([{}, {}]) is None
    assert half415(0) is None and half415(1) is None and half415(0.5) == 1


def test_self_financing_breaks_at_previous_peak():
    x = setup411()
    x["run"] = 115.0
    linked = next412(x, 170.0, 0.4, begin412(x))
    v = funding414(x, linked)
    assert v["max_sales"] > 115 and abs(v["residual"]) < 1e-8
    assert v["cash_gm_check"] == pytest.approx(0)
    x["kf"] = 0.0
    x["ki"] = 0.0
    assert "max_g" not in funding414(x, next412(x, 170.0, 0.4, begin412(x)))


def test_residual_keep_income_covariance():
    samples = [
        [dict(firm="a", s=2, m=0.1, op=1, n=3, k=4, cash=-1, cumulative=-1)],
        [dict(firm="b", s=8, m=0.4, op=1, n=2, k=0, cash=2, cumulative=2)],
    ]
    v = summarize414(samples, 1)
    assert v["s"] * v["m"] + v["gross_cov"] == pytest.approx(1.7)
    assert v["n"] - v["k"] == pytest.approx(v["cash"])
    assert v["cum_positive"] == 1


def test_price_required_bracket_and_inversion():
    x = setup411()
    b = trajectory412(x)[1]

    def f(a):
        return fixed415(x, b, 0.1, a, 10)["value"]

    goal = f(0.72)
    assert cross415(f, goal)["alpha"] == pytest.approx(0.72)
    assert "alpha" not in cross415(f, f(1) + 1)
    assert cross415(f, f(0) - 1)["alpha"] == 0
    assert f(1) == pytest.approx(
        (scale_pv412(x, b, b["g"], 0.1, 10) + x["bridge"]) / x["units"]
    )


def test_origin_not_adjusted_twice():
    x = setup411()
    f = dict(
        s0=90,
        sales=50.0,
        g=50 / 90 - 1,
        margin=0.39,
        core=14.5,
        net=11.6,
        cash=2.0,
        last="20250101",
        gm_date="20250102",
    )
    h = dict(firm="x", year=2023, ds=math.log(0.9), dm=0.01, label="20260101")
    v = transfer415(x, f, h)
    assert v["known"] == "20260101"
    assert v["s2"] == pytest.approx(50 * 1.3 * 0.9)
    assert v["m2"] == pytest.approx(0.38)
    assert v["c12"] == pytest.approx(v["c2"] + f["cash"])

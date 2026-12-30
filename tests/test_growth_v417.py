from math import isclose
from mt1.growth_v417_reverse import reverse417
from mt1.growth_v417_worker import project417, eval417, slope417
from mt1.growth_v412_worker import pv412


def sample():
    return dict(
        ticker="demo",
        kind="gross",
        s0=100,
        gm=0.4,
        h=0.4,
        ex=0.2,
        variable=0.1,
        alpha=0.3,
        rho=0.5,
        tax=0.2,
        n0=16,
        kd=0.15,
        ki=0.1,
        kf=0.2,
        bridge=-5,
        units=10,
        price=15,
        excess=0,
        pairs=[],
        growth=0,
    )


def test_constant_profit():
    x = sample()
    y = eval417(x)
    assert isclose(y["v10"], (16 / 0.1 - 5) / 10)
    assert y["n_org"] == 0 and isclose(y["v_organic"], y["v10"])
    assert y["v_slow"] < y["v10"]


def test_delay_only_locks_increment():
    x = sample()
    p = project417(x, [0.2, 0], 30)
    assert isclose(p[0]["k"], 20 * (0.2 + 0.15 + 0.6 * 0.1))
    assert isclose(p[1]["k"], 120 * 30 / 365)
    assert p[2]["k"] == 0
    a = (
        sum(
            r["n"] / 1.12 ** (i + 1) - r["k"] / 1.12 ** max(1, i)
            for i, r in enumerate(p)
        )
        + p[-1]["n"] / 0.12 / 1.12**7
    )
    assert isclose(pv412(x, p, 0.12)["value"], (a - 5) / 10)


def test_growth_and_inverse():
    x = sample()
    assert isclose(slope417([(1, 2), (2, 1)]), 0.8)
    assert slope417([(0, 1)]) is None
    y = reverse417(x, 0.12, 30, 0.4, 0)
    assert y["state"] == "平价" and isclose(y["check"], x["price"])
    assert reverse417(x, 0.12, 30, 0.1, 0)["state"] == "无正稳态"
    x["price"] = 1
    assert reverse417(x, 0.12, 30, 0.4, 0)["state"] == "零增长覆盖"


def test_issuer_averages():
    x = sample()
    x["pairs"] = [(1.0, 0.1), (0.0, 0.2)]
    a = eval417(x)
    assert isclose(a["org_s28"], 170)
    assert not isclose(a["S28"], a["org_s28"])


def test_owner_minority_only_once():
    from mt1.growth_v417_owner import follow417

    x = dict(sample(), debt=5, bridge=-6, share=0.90)
    y = follow417(x, 0, 0, 0.4, 0.10)
    assert isclose(y["v"], (160 - 5) * 0.9 / 10)
    x["share"] = None
    y = follow417(x, 0, 0, 0.4, 0.10)
    assert isclose(y["v"], (160 - 6) / 10)


def test_no_capital_release_or_double_delay():
    from mt1.growth_v417_owner import follow417

    x = dict(sample(), debt=5, share=1)
    y = follow417(x, -0.1, 0, 0.4, 0.10)
    delay = follow417(x, -0.1, 0, 0.4, 0.10, 30)
    assert y["k27"] == 0 and y["k28"] == 0
    assert isclose(y["v"] - delay["v"], 90 * 30 / 365 / 1.1 / 10)


def test_flat_keeps_contraction():
    from mt1.growth_v417_cross import calculate

    z = calculate(dict(sample=[dict(sample(), g27=-0.03, g28=0)], code="foo"))
    a = z["out"][0]
    assert a["link_ttm"] == a["mid_history"] == a["mid_ttm"]
    assert a["delay_ttm"] < a["mid_ttm"]

from math import isclose, expm1, log1p
from mt1.growth_v416_worker import breakdown416, estimated416, calculate


def sample():
    return dict(
        s=1000,
        n=180,
        k=125,
        c27=120,
        price=14.5,
        bridge=0,
        g=0.4,
        unit_k=1.0,
        units=100,
        peak=1000,
        rho=0.5,
    )


def test_cash_identity():
    p = sample()
    w = 0.12
    v = 1 + w
    for speed in (1.0, 0.62):
        ans, price = breakdown416(p, w, speed, 7)
        # 逐年现金流，不用解析式，2029起经营回报率随超额衰减
        for a in (0, 0.5, 0.91, 1):
            cash = (p["c27"] - p["k"]) / v + p["n"] / v**2
            s = p["s"]
            for i in range(1, 801):
                delta = s * expm1(log1p(p["g"]) * speed**i) if i <= 7 else 0
                s += delta
                net = s * (w * p["unit_k"] + (0.18 - w * p["unit_k"]) * a**i)
                cash += net / v ** (i + 2) - delta * p["unit_k"] / v ** (i + 1)
            assert isclose(cash / 100, price(a))
        if ans.get("required"):
            assert isclose(price(ans["required"]), p["price"])
        assert ans["prior_life_price"] < p["price"] <= ans["life_price"]


def test_zero_spread_no_value_created():
    p = sample()
    p.update(n=100)
    a, val = breakdown416(p, 0.1, 1, 8)
    assert isclose(a["full"], a["no_expansion"])
    assert val(0) == val(1)
    assert "required" not in a


def test_unknown_is_not_zero():
    assert estimated416([], "20201231", 0.10, {})["coef"] is None
    train = [dict(company="p", length=1, closed="20250101", p=0.2, k=1, p1=0.31, k1=1)]
    result = calculate(
        dict(code="fake", test=[], history=train, plan=sample(), minimum={"0.1": 6})
    )
    assert result["code"] == "fake"
    row = next(x for x in result["stress"] if x["w"] == 0.1 and x["years"] == 6)
    assert row["coef"] > 1 and "proxy_value" not in row
    assert estimated416(train, "20241231", 0.1, {})["n"] == 0


def test_price_not_reachable():
    p = sample()
    p["price"] = 150
    a, val = breakdown416(p, 0.1, 0.6, 6)
    assert val(1) < p["price"]
    assert "life" not in a and "required" not in a

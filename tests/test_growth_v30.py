import math
import pytest

from mt1.growth_v30 import INPUT, cases, expected, threshold, read
from mt1.growth_v30_worker import calculate, roll, reverse, value


def sample():
    d = read(INPUT)["001309.SZ"]
    d.update(stock=410000000, price=101.5)
    return {
        k: calculate(dict(code=k, ticker="example", firm=d, scenario=s, rates=[0.1]))
        for k, s in cases(d).items()
        if k in ("flat", "stress", "weak", "prior_season", "late30", "supply")
    }


def test_roll():
    qty, book, cost, buy, loss = roll(4, 40, 1, 4, 5, 7)
    assert (qty, book, cost, buy, loss) == pytest.approx((4, 28, 9, 5, 8))
    assert 40 + buy - cost - loss == book
    assert roll(4, 40, 1, 0, 2, 10) == (3, 30, 10, 0, 0)


def test_probabilities():
    paths = sample()
    assert threshold(3, 5, 4) == 0.5 and threshold(5, 6, 2) is None
    for bad in (
        {},
        {"flat": 1},
        {"flat": 1.1, "stress": -0.1},
        {"flat": math.nan, "stress": 0.5},
    ):
        with pytest.raises(ValueError):
            expected({k: paths[k] for k in ("stress", "flat")}, bad)
    with pytest.raises(ValueError):
        expected(
            {k: paths[k] for k in ("prior_season", "flat")},
            {"prior_season": 0.5, "flat": 0.5},
        )
    r = expected(
        {k: paths[k] for k in ("stress", "flat")}, {"stress": 0.25, "flat": 0.75}
    )
    assert r["ebit_growth"] == pytest.approx(r["ebit"] / paths["flat"]["ebit26"] - 1)
    assert r["ebit"] == pytest.approx(
        0.25 * paths["stress"]["periods"][1]["ebit"]
        + 0.75 * paths["flat"]["periods"][1]["ebit"]
    )


def test_cash():
    r = sample()
    a, b = r["late30"]["periods"][1], r["stress"]["periods"][1]
    assert a["ebit"] == b["ebit"]
    assert a["fcff"] - b["fcff"] == pytest.approx(b["ar"] - a["ar"])
    assert b["revenue"] > r["supply"]["periods"][1]["revenue"]
    for x in r.values():
        for t, p in enumerate(x["periods"]):
            if t:
                assert p["inventory"] == pytest.approx(
                    x["periods"][t - 1]["inventory"]
                    + p["purchases"]
                    - p["cost"]
                    - p["loss"]
                )
                assert p["revenue"] == pytest.approx(
                    4 * r["flat"]["periods"][0]["revenue"]
                    + p["volume_effect"]
                    + p["price_effect"]
                )
            assert p["fcff"] == pytest.approx(
                p["nopat"] + p["da"] - p["capex"] - p["delta_wc"]
            )


def test_bridge():
    d = read(INPUT)["001309.SZ"]
    p = sample()["flat"]["periods"]
    v = value(d, p, 0.10)
    assert v["shares"] == 319718098
    assert v["book"]["per_share"] - v["core"]["per_share"] == pytest.approx(
        399999985.15 / 319718098
    )
    n = reverse(100, 30, 0.1, 5.0)
    assert 30 + n / 0.1 / 1.1**5 == pytest.approx(100)
    with pytest.raises(ValueError):
        value(d, p, 0)
    p[-1]["nopat"] = -1
    assert value(d, p, 0.1)["core"]["per_share"] is None

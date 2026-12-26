import pytest

from mt1.value_growth import CASES, T, point, reverse, scenario
from mt1.value_growth_pool import audit


@pytest.mark.parametrize("code,actual,anchor,shares,price", [
    ("688195.SH", (743685658.76, 96104230.88), 314292917.9, 129350000*1.4, 88.6),
    ("600132.SH", (12389910055.64, 1119260845.54), 1663118354.34, 483971198, 42.44),
])
def test_closure(code, actual, anchor, shares, price):
    lines, multiples, cases = CASES[code]
    assert T == 1102/365
    assert actual[1] == pytest.approx(lines[2]-lines[3]-lines[4])
    if code == "688195.SH":
        assert shares == pytest.approx(181090000)
        assert round(actual[1]/shares, 2) == .53
    for args in cases:
        s = scenario(actual, anchor, shares, price, lines, multiples, args)
        path = s["path"]
        assert path[0]["profit"] == actual[1]+s["q4_profit"]
        assert [r["year"] for r in path] == [2026, 2027, 2028, 2029]
        for i, row in enumerate(path[1:]):
            assert row["sales"] == pytest.approx(path[i]["sales"]*(1+args[2][i]/100)*(1+args[3][i]/100))
            assert row["shares"] == pytest.approx(shares*(1+args[-1]/100)**(i+1))
            assert row["eps"]*row["shares"] == pytest.approx(row["sales"]*row["margin"])
        for r in s["grid"]:
            factor = (1+r["rate"])**T
            assert r["pv"]*factor == pytest.approx(path[-1]["eps"]*r["pe"])
            for i, need in enumerate(r["required"], 1):
                assert need["profit"] == pytest.approx(path[0]["profit"]*(1+r["profit_cagr"])**i)
                assert need["sales"]*path[i]["margin"] == pytest.approx(need["profit"])
                assert path[i]["sales"]*need["margin"] == pytest.approx(need["profit"])
            assert need["eps"]*r["pe"]/factor == pytest.approx(price)


def test_loss():
    grid = reverse([point(y, 10, -1, 2) for y in range(2026, 2030)], 10, 20, .12)
    assert grid["pv"] is grid["profit_cagr"] is grid["required"][-1]["sales"] is None
    assert grid["required"][-1]["profit"] > 0


def test_period_and_vintage():
    r = dict(org_name=" a ", report_date="20261223", create_time=None,
             seen="2026-12-24T00:00:00+08:00", quarter="2027Q4", eps=1, op_rt=None, np=None)
    rows = [r, dict(r, org_name="a"), dict(r, org_name="  "), dict(r, org_name=None),
            dict(r, quarter="2029Q3"), dict(r, quarter="2028Q4", eps=-1),
            dict(r, quarter="2029Q4", seen="2026-12-25T16:48:00+08:00"),
            dict(r, quarter="2029Q4", create_time="2026-12-26 00:00:00"),
            dict(r, quarter="2029Q4", report_date="20261226")]
    out = audit(10, rows)
    assert out["2027"]["positive_eps"] == 1
    assert not out["2028"]["pe"] and not out["2029"]["eps"]
    assert not out["same_org_pe"] and not audit(None, rows)["2027"]["pe"]
    assert not audit(10, [])["2027"]["orgs"]


def test_later_restatement_not_backfilled():
    from mt1.value_growth import reported
    r = dict(end_date="20260930", ann_date="20261024", f_ann_date="20261024",
             revenue=100, n_income_attr_p=10)
    assert reported([r, dict(r, f_ann_date="20261226", revenue=110)], "20260930") == (100, 10)
    with pytest.raises(ValueError):
        reported([r], "20261231")

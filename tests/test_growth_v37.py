from math import exp, log
from statistics import mean
from pytest import approx, raises
from mt1.growth_v34 import DOC
from mt1.growth_v34_bridge import table
from mt1.growth_v37 import deviations
from mt1.growth_v37_bridge import quarterly, audit
from mt1.growth_v37_worker import describe, running, transfer, storage
from mt1.research_work import read

ROOT = DOC / "growth-v37"


def point(name, year, factor, date, held=False):
    return dict(
        id=name,
        year=year,
        z=[1, 0, 0, 0, 0, None, 0, 0, None],
        gm=0.3,
        base=1,
        y=[log(factor), 0],
        date=date,
        held=held,
    )


def test_asof_and_holdout():
    data = [
        point("b", 2016, 2, "20180401"),
        point("c", 2018, 4, "20200401"),
        point("z", 2018, 700, "20201229"),
        point("held", 2016, 500, "20180401", True),
        point("test", 2020, 3, "20220401", True),
    ]
    rows, _ = running(data, 9)
    (a,) = [r for r in rows if r["mode"] == "paired"]
    assert (a["n"], a["train"]) == (1, 2)
    assert a["growth"] == approx(2 * (2 * 4) ** 0.5 - 1)
    assert a["actual"] == approx(2)


def test_within_year_and_exclusions():
    data = [
        point("b", 2020, 2, "20220401"),
        point("c", 2020, 8, "20220401"),
        point("u", 2019, 100, "20210401"),
        point("x", 2020, 100, "20270401"),
        point("held", 2020, 100, "20220401", True),
    ]
    assert [exp(a["du"]) for a in deviations(data)] == approx([0.5, 2])


def test_dependence():
    u = log(2)
    a = describe([(u, u), (-u, -u)], 0.3)
    b = describe([(u, -u), (-u, u)], 0.3)
    assert a["growth"] == b["growth"]
    assert a["joint"] == 0 and b["joint"] == 0.5
    assert a["gross_per_base"] < b["gross_per_base"]


def test_independent_delivery():
    for rate in (-0.2, 0, 0.413):
        goal = 31 * sum((1 + rate) ** k for k in range(1, 5))
        assert quarterly(31, goal) == approx(rate)
    with raises(ValueError):
        quarterly(0, 1)


def test_cost_transfer():
    result = transfer(
        dict(variable=10, run=100),
        False,
        dict(sales=100, cost=70, core=15),
        [(0, 0), (log(2), 0)],
        20,
        120,
    )
    assert result["joint_up"] == 0.5 and result["core_mean"] == approx(25)


def test_monthly_ledger():
    f = read(DOC / "growth-v34/assumptions.json")["001309.SZ"]["firm"]
    s = read(ROOT / "drivers.json")["001309.SZ"]["weak"]
    p = storage(f, s)
    ls = p["logs"]
    assert len(ls) == 15
    assert ls[2]["stock"] == approx(f["stock"])
    assert p["sales"] == approx(sum(r["rev"] for r in ls[3:]))
    assert ls[2]["stock"] + sum(r["buy"] for r in ls[3:]) - p["cost"] == approx(
        ls[-1]["stock"]
    )
    assert ls[5]["rev"] > ls[6]["rev"]


def test_archive():
    rows = table(ROOT / "paths.csv")
    assert len({(r["ticker"], r["case"]) for r in rows}) == len(rows) == 32
    for r in rows:
        assert bool(r["draws"]) != r["ticker"].endswith("HK")
        assert float(r["sales"]) / float(r["base26"]) - 1 == approx(
            float(r["sales_growth"])
        )
    orders = table(ROOT / "orders.csv")
    assert {r["rpo27"] for r in orders} == {"", "0", "316000000"}
    (f,) = [r for r in orders if r["source"] == "激励目标情景"]
    assert float(f["delivery_or_share"]) == approx(0.94902943)


def test_tail():
    errors = table(ROOT / "errors.csv")
    for r in table(ROOT / "forecasts.csv"):
        if r["dims"] != "9" or r["mode"] != "paired":
            continue
        z = audit(r, errors)
        assert z["n"] == int(r["n"])
        if z["scope_docs"] and r["year"] == "2026" and r["task"] == "FY":
            assert z["without_two"] == approx(z["without_peak"])
    for m in table(ROOT / "metrics.csv"):
        if m["origin"] == "2020" and m["model"] == "9-paired":
            gap = [
                abs(float(r["new"]) - float(r["actual"]))
                for r in table(ROOT / "matched.csv")
                if r["task"] == m["task"]
            ]
            assert mean(gap) == approx(float(m["mae"]))

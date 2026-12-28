from math import isclose
import pytest

from mt1.growth_v31_worker import operating, distribution
from mt1.growth_v31_data import as_of, batches
from mt1.growth_v31_bridge import hurdles, implied

F = dict(
    nine=280,
    nine_core=30,
    q4=100,
    q4_core=12,
    run=400,
    cost=290,
    fixed=42,
    variable=20,
    engine=200,
    engine_cost=125,
    stock=100,
    ap=55,
    ar=70,
    da_rate=0.02,
    capex_rate=0.07,
    tax=0.2,
)


def test_driver_cash():
    a = operating(F, demand=0.2, capacity=0.1, asp=-0.03, fixed_growth=0.1)
    b = operating(
        F,
        demand=0.2,
        capacity=0.1,
        asp=-0.03,
        fixed_growth=0.1,
        delay=30,
        inventory_days=15,
    )
    assert a["sales"] == pytest.approx(400 + 20 - 6.6)
    assert a["core"] == b["core"]
    assert isclose(a["cash"] - b["cash"], (413.4 * 30 + 302.5 * 15) / 365)
    assert isclose(
        a["sales"] - a["sales26"], a["quantity"] + a["price"] + a["base_effect"]
    )


def test_breaks():
    h = hurdles(F, -0.03, 0.1)
    q = h["growth_at_asp"]
    assert operating(F, demand=q, capacity=q, asp=-0.03, fixed_growth=0.1)[
        "core"
    ] == pytest.approx(42)
    assert operating(
        F, demand=0.1, capacity=0.1, asp=h["asp_at_growth10"], fixed_growth=0.1
    )["core"] == pytest.approx(42)
    assert implied(413.4, 400, 200, -0.03) == pytest.approx(0.1)
    assert hurdles(F, -0.6, 0.1)["growth_at_asp"] is None


def test_loss():
    r = operating(F, asp=-0.8)
    assert r["core"] == r["after_tax"] < 0
    assert operating(F | {"nine_core": -50})["core_growth"] is None


def test_announcements():
    entry = dict(
        report_type="1",
        end_date="20250930",
        ann_date="20251030",
        f_ann_date="20251031",
        v=0,
    )

    def q(rows):
        return as_of(rows, 2025, "0930", ["v"])

    assert q([entry | {"v": 123, "f_ann_date": "20251229"}]) is None
    assert q([entry, entry]) == ("20251031", (0,))
    assert q([entry | {"v": None}]) is None
    assert q([entry, entry | {"v": 4}]) is None
    assert q([entry | {"v": 10, "ann_date": "20251202"}, entry])[1] == (0,)


def test_joint():
    a = dict(features=[0, 0, 0.2, 0, 0.1, 0.1], ticker="A", year=2024)
    data = [a | dict(outcome=[1, 0.1, -0.2]), a | dict(outcome=[-0.5, -0.1, 0.2])] * 2
    r = distribution(data, [a])[0]
    assert r["neighbors"] == 4
    assert r["pred"] == 0.25
    assert r["profit"] == pytest.approx(0.2)
    assert r["positive_joint"] == 0


def test_exclude_future_and_held():
    records = {
        str(y): dict(sales=y, inventory=1, q3=100, cfo=1, capex=0, profit=1)
        for y in range(2022, 2027)
    }
    panel = {c: dict(years=records) for c in ["601138.SH", "test"]}
    first = next(batches(panel))[1]
    assert [(r["ticker"], r["year"]) for r in first["train"]] == [("test", 2023)]
    assert all("outcome" not in row for row in first["targets"])


def test_registered_tables():
    """独立按留档数值验算，不重算生产模型。"""
    import csv
    import gzip
    from statistics import mean
    from mt1.growth_v31 import DOC
    from mt1.research_work import read

    def rows(name):
        with (DOC / name).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    assert len(rows("portfolio.csv")) == 77
    for r in rows("scenarios.csv"):
        assert float(r["sales"]) - float(r["sales26"]) == pytest.approx(
            sum(float(r[k]) for k in ["quantity", "price", "base_effect"])
        )
        assert float(r["cash"]) == pytest.approx(
            float(r["after_tax"])
            - sum(float(r[k]) for k in ["net_invest", "delta_ar", "delta_stock_ap"])
        )
    firms = read(DOC / "inputs.json")
    for r in rows("breaks.csv"):
        f = firms[r["ticker"]]["firm"]
        for qty, price in [
            (float(r["growth_at_asp"]), -0.03),
            (0.1, float(r["asp_at_growth10"])),
        ]:
            sales = f["run"] - f["engine"] + f["engine"] * (1 + qty) * (1 + price)
            assert sales - f["cost"] - qty * f["engine_cost"] - f[
                "variable"
            ] * sales / f["run"] - 1.1 * f["fixed"] == pytest.approx(
                f["nine_core"] + f["q4_core"]
            )
    estimates = rows("forward.csv")
    held = {x["ticker"] for x in estimates}
    for r in estimates:
        a = [v for v in rows("neighbors.csv") if v["ticker"] == r["ticker"]]
        assert all(int(v["year"]) < 2026 and v["analog"] not in held for v in a)
        assert mean(float(v["growth"]) for v in a) == pytest.approx(float(r["pred"]))
        assert mean(float(v["cash"]) for v in a) == pytest.approx(float(r["cash_next"]))
        assert mean(float(v["profit"]) for v in a) == pytest.approx(
            float(r["profit_next"])
        )
    with gzip.open(DOC / "backtest.csv.gz", "rt", encoding="utf-8-sig") as s:
        real = [x for x in csv.DictReader(s) if x["actual"]]
    assert len(real) == 1524
    assert mean(
        abs(float(x["actual"]) - float(x["pred"])) for x in real
    ) == pytest.approx(read(DOC / "metrics.json")["all"]["pred"]["mae"])
    assert (
        sum(float(x["actual"]) > float(x["pred"]) for x in real if x["ticker"] in held)
        == 12
    )

from math import log
from pathlib import Path
from statistics import mean
import pytest

from mt1.growth_v34_bridge import table
from mt1.growth_v40_worker import inverse40, pv, quote40, rolling, mix, event, firm40
from mt1.research_work import read

ROOT = Path(__file__).resolve().parents[1] / "docs" / "growth-v40"


def point(code, held, t, growth, at, scope=None):
    return dict(
        id=code,
        held=held,
        year=t,
        scope=scope,
        date=at,
        u=log(1 + growth) if at else None,
        gm=0.3,
        gm1=0.31,
        cashrate=0.2,
        z=[1] * 12,
    )


def test_no_late_or_held_or_event_leak():
    pts = [
        point("a", False, 2022, 0.20, "20240401"),
        point("b", False, 2023, 0.60, "20250401", "20251231"),
        point("c", True, 2024, 0.10, "20260430"),
        point("d", True, 2025, 0, None),
        point("d", True, 2026, 0, None),
    ]
    rows = rolling(pts, 12, True)["predictions"]
    assert [r["n"] for r in rows] == [1, 2, 1]
    assert [r["sales"] for r in rows] == pytest.approx([0.2, 0.4, 0.2])
    assert rolling(pts, 9, False)["predictions"][-1]["n"] == 2


def test_joint_bins_and_calibration():
    a = point("a", True, 2024, 0.2, "20260430")
    assert event(a) == 3
    assert event(dict(a, cashrate=0)) == 2
    assert event(dict(a, gm1=0.10)) == 1
    assert event(dict(a, gm1=0.10, cashrate=-0.01)) == 0
    sample = dict(sector=[1, 0, 0, 0], local=[0, 0, 0, 1])
    assert mix([dict(sample, event=k) for k in (0, 3, 3, 3)]) == pytest.approx(0.75)
    assert mix([]) == 0


@pytest.mark.parametrize("growth", [0, 0.10, 0.88])
@pytest.mark.parametrize("roic", [0.10, 0.20])
def test_explicit_years(growth, roic):
    rate = 0.10
    present = 21 / 1.1
    profit = 50
    for j in range(1, 5):
        present -= profit * growth / roic / (1 + rate) ** j
        profit *= 1 + growth
        present += profit / (1 + rate) ** (j + 1)
    present += profit / rate / 1.1**5
    assert pv(21, 50, rate, growth, roic) == pytest.approx(present)
    if roic == rate:
        assert present == pytest.approx((21 + 50 / rate) / 1.1)
        assert inverse40(21, 50, rate, roic, present) is None
    else:
        assert inverse40(21, 50, rate, roic, present) == pytest.approx(growth)


def test_tax_after_losses():
    f = dict(
        base=100,
        cost_rate=0.70,
        variable=0,
        fixed=30,
        capex_rate=0.1,
        depr=10,
        run=100,
        recv=0,
        netstock=0,
        tax=0.2,
        price=1,
        shares=25,
        fx=1,
        bridge=0,
        name="test",
    )
    x = dict(
        code="x",
        f=f,
        cases={},
        draws=[dict(weight=0.5, mult=1, cost_ratio=k / 0.7) for k in [0.5, 0.9]],
    )
    z = firm40(x)["valuations"][0]
    assert z["core"] == pytest.approx(0)
    assert z["nopat"] == pytest.approx(-2)
    assert z["flat"] is z["rate"] is None
    assert quote40(f, dict(core=5, cash=-80, sales=100), 0.10, 0.2)["margin"] is None


def test_frozen_examples():
    x = read(ROOT / "inputs.json")
    parts = table(ROOT / "changes.csv")
    assert len(parts) == 32
    for p in parts:
        c = p["ticker"]
        assert float(p["final"]) == pytest.approx(
            x[c]["cases"][p["case"]]["sales"], abs=0.05
        )
    values = table(ROOT / "values.csv")
    assert len(values) == 38 * 9
    for p in values:
        b = x[p["ticker"]]["f"]
        assert (float(p["cash"]) + float(p["required"]) / float(p["wacc"])) / (
            1 + float(p["wacc"])
        ) + b["bridge"] == pytest.approx(b["price"] * b["shares"] * b["fx"])
        if float(p["rate"]) > 0:
            assert float(p["back"]) == pytest.approx(b["price"])
        else:
            assert float(p["flat"]) >= b["price"]


def test_frozen_draws_and_backtest():
    paths = table(ROOT / "paths.csv")
    assert len(paths) == 352
    vals = table(ROOT / "values.csv")
    for c in {p["ticker"] for p in paths}:
        a = [p for p in paths if p["ticker"] == c]
        assert sum(float(p["weight"]) for p in a) == pytest.approx(1)
        z = next(v for v in vals if v["ticker"] == c and v["case"] == "stat")
        for k in ("sales", "cash", "core"):
            assert sum(float(r[k]) * float(r["weight"]) for r in a) == pytest.approx(
                float(z[k])
            )
    rows = table(ROOT / "forecasts.csv")
    ref = table(ROOT.parent / "growth-v37" / "matched.csv")
    for task in ("FY", "9M"):
        sample = [
            r
            for r in rows
            if r["method"] == "scope12" and r["task"] == task and r["outcome"]
        ]
        old = {(r["ticker"], r["origin"]): r for r in ref if r["task"] == task}
        for r in sample:
            prior = old[r["ticker"], r["year"]]
            assert float(prior["actual"]) == pytest.approx(float(r["real"]))
            assert bool(int(prior["joint_hit"])) == (int(r["outcome"]) >= 2)
        stat = next(
            v
            for v in table(ROOT / "scores.csv")
            if v["task"] == task and v["method"] == "scope12"
        )
        assert mean(
            abs(float(r["sales"]) - float(r["real"])) for r in sample
        ) == pytest.approx(float(stat["mae"]))


def test_duration_minimum_year_and_reversion():
    inputs = read(ROOT / "inputs.json")
    for p in table(ROOT / "durability.csv"):
        f = inputs[p["ticker"]]["f"]
        bar, n, w = (float(p[k]) for k in ("need", "nopat", "wacc"))
        j = int(p["years20"])
        z = n
        for i in range(j):
            assert z < bar
            z += n * 0.20 * (1 - w / 0.30) * (1.20 / (1 + w)) ** i
        assert z >= bar
        a = (float(p["needed_gm"]) - f["variable"]) * float(p["sales"]) - f["fixed"]
        assert a - max(a, 0) * f["tax"] == pytest.approx(bar)
        if p["normalized"]:
            v = (
                f["bridge"] + (float(p["cash"]) + float(p["normalized"]) / w) / (1 + w)
            ) / (f["shares"] * f["fx"])
            assert v == pytest.approx(float(p["normalized_value"]))

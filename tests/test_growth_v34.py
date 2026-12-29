from math import log
from statistics import mean
from mt1.growth_v34 import first, panel, settings
from mt1.growth_v34_bridge import inverse
from mt1.growth_v34_worker import forecast, shipment, fit
import pytest


def test_first_disclosure():
    r = dict(
        report_type="1",
        end_date="20250930",
        ann_date="20251026",
        f_ann_date="20251030",
        sales=0,
    )
    late = dict(r, f_ann_date="20260101", sales=5)
    assert first([r, late], "20250930", "20251028", ["sales"]) is None
    assert first([late, r], "20250930", "20261228", ["sales"]) == ("20251030", 0)
    assert first([r, dict(r, sales=1)], "20250930", "20251228", ["sales"]) is None
    assert first([dict(r, sales=None)], "20250930", "20251228", ["sales"]) is None


def test_holdout_and_annual_bridge():
    row = dict(
        t=2022,
        group="g",
        held=False,
        gm=0.2,
        history=[None, ["d", 100, 40], ["d", 65, 34]],
        labels={"FY": None, "9M": None},
    )
    sample = [
        dict(row, ticker=str(i), held=i == 2, x=[z, 0, 0, 0, 0, None])
        for i, z in enumerate([0.2, 0.1, 5])
    ]
    a, b, c = panel(sample, "FY")
    assert a["x"][6] == 0.1 and b["x"][6] == 0.2
    assert c["x"][6] == pytest.approx(0.15)
    assert c["x"][-1] is None
    assert c["base"] == 135 and panel(sample, "9M")[2]["base"] == 100


def test_rolling_no_future_labels_or_holdings():
    def series(y):
        return [
            dict(
                t=t,
                ticker="P",
                held=False,
                x=[0] * 10,
                known=str(t + 2) + "0420",
                y=[log(1.1) if t < 2019 else y, 0],
            )
            for t in range(2015, 2021)
        ] + [
            dict(
                t=2020,
                ticker="H",
                held=True,
                x=[0] * 10,
                known="20220420",
                base=100,
                gm=0.2,
                y=[y, 0],
            )
        ]

    a = forecast(series(1), "FY", 10)[0]
    b = forecast(series(-1), "FY", 10)[0]
    assert a["train"] == 4 and a["calibration"] == 1
    assert a["expected"] == b["expected"] == pytest.approx(0.1)
    assert a["gross"] == pytest.approx(22)
    assert a["actual"] != b["actual"]


def test_missing_feature_is_not_zero_observation():
    r = [dict(x=[x], y=[i, 0]) for i, x in enumerate([None, 0, 2])]
    f = fit(r, 1)
    assert f(r[0])[0] == mean(range(3))
    assert f(r[1])[0] < f(r[0])[0]


def test_delivery_and_inverse():
    assert shipment(0.5, 0.1, 0.2, 0.9) == pytest.approx(1.08)
    assert shipment(0.2, -0.1, 0.4, 0.8) == pytest.approx(1.2 * 0.9 * 0.8)
    assert inverse(0.15, 0.275, 150, 275, 450) == pytest.approx(0.45)


def test_coordinates():
    for group in ["memory", "vehicle", "server", "optics", "terminal", "board"]:
        assert len(settings("c", group)) == 6
    assert settings("c", "terminal")["transmit"]["pc"] < 0
    assert settings("c", "optics")["transmit"]["market"] == pytest.approx(
        14400 / 7822 - 1
    )
